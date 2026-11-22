"""`views/efficiency_v2.py` - the second version of the efficiency index.

`docs/telemetry-plane.md` 5.6.1 and `.opencode/specs/telemetry-plane` task 13.
`views/efficiency.py` scores v1 over the **five frictions the ledger can see**;
this module scores v2, which keeps those five and adds the six the telemetry
plane makes visible. The rubric itself - the weights, the zero levels, the
friction arithmetic - lives in `views/efficiency_rubric.py`; this module answers
what a *window*, a *day* and a *trend* print.

Four decisions decide whether a v2 number means anything, and each one is a rule
of the code rather than a paragraph in the spec:

* **The weights were recorded before the first measurement.** `rubric.WEIGHTS` is
  section 5.6.1's published table copied verbatim; `rule_entry()` is the row
  written into `harness-rules.jsonl` **before** the first score, and
  `tests/test_efficiency_v2.py` pins that its `validFrom` predates every v2
  score. A weight chosen after seeing the data is a fit, not a measurement.
* **No source, no score.** v2 needs spans; before the telemetry plane there were
  none, so a window or a day with no span is `None` **with the reason in words**,
  never a zero - a zero would read as "measured as terrible".
* **The trend breaks at the switch.** A series that crosses `BOUNDARY` carries
  the break label at the boundary date and draws no line across it: two rubrics
  are not one curve.
* **v1 against v2 is refused, not computed.** `refusal` returns an object naming
  both versions; nothing here ever subtracts one rubric from the other.

Read-only: it takes the rows a caller read and opens nothing.
"""
from __future__ import annotations

from harness.views import efficiency_rubric as rubric

# The two versions this block speaks. `V1` is named only where a refusal or a
# boundary has to say which rubric it will not mix with `v2`.
V1 = "v1"
V2 = "v2"
VERSIONS = (V1, V2)

# The rubric is re-exported under the names the block and the tests read, so a
# caller never has to know the arithmetic was split into a second module.
WEIGHTS = rubric.WEIGHTS
ZERO_AT = rubric.ZERO_AT
TELEMETRY_FRICTIONS = rubric.TELEMETRY_FRICTIONS
MIN_COVERAGE = rubric.MIN_COVERAGE

# The switch: v1 stops here, v2 starts after it. A series that straddles this
# date carries the break label and no line is drawn across it. The date is the
# day the spans first exist for the live store (task 13's own window), recorded
# as a constant rather than inferred per run, so a later window cannot move a
# historical verdict.
BOUNDARY = "2026-11-22"
BREAK_LABEL = "definition changed: v1 -> v2"

# The rule id the weights are registered under. `proposed` is the honest status
# of "recorded, waiting for the first review cycle" (`sources/rules.RULE_STATUSES`);
# `active` would claim a review that has not run.
WEIGHTS_RULE = "eff-v2-weights"
META = {
    "validFrom": BOUNDARY,
    "versions": list(VERSIONS),
    "weights": dict(WEIGHTS),
    "zeroAt": dict(ZERO_AT),
    "boundary": BOUNDARY,
}


def rule_entry():
    """The `harness-rules.jsonl` row that records the v2 weights.

    Written **before** the first score and never rewritten by a run: the weights
    are the rule, and a rule that changes with the data is a fit. The shape is
    `sources/rules.load_rules`'s required four (`id`, `status`, `metric`, `text`)
    plus `weights`, `zeroAt`, `validFrom`, `where` and `boundary`, which the
    loader passes through untouched.
    """
    return {
        "id": WEIGHTS_RULE,
        "status": "proposed",
        "metric": "efficiency:weights-v2",
        "text": ("v2 efficiency weights are recorded before the first measurement "
                 "(telemetry-plane 5.6.1 rule 3): %s."
                 % "; ".join("%s %.2f" % (key, WEIGHTS[key]) for key in WEIGHTS)),
        "validFrom": BOUNDARY,
        "boundary": BOUNDARY,
        "where": "docs/telemetry-plane.md#561",
        "weights": dict(WEIGHTS),
        "zeroAt": dict(ZERO_AT),
        "thresholds": {"min_tasks": 10},
    }


def _window(window):
    """`(from, to)` of a window dict or a two-tuple; an absent bound stays None."""
    if isinstance(window, dict):
        return (window or {}).get("from"), (window or {}).get("to")
    if isinstance(window, (list, tuple)) and len(window) == 2:
        return window[0], window[1]
    return None, None


def _in_window(row, since, until):
    """True when `row` falls inside `[since, until]` (each bound optional)."""
    day = str(row.get("started_at") or row.get("createdAtParsed") or "")[:10]
    if not day:
        return since is None and until is None
    return (since is None or day >= since) and (until is None or day <= until)


def spans_for(spans, session_ids):
    """The span rows whose `session_id` is one of `session_ids`."""
    wanted = set(session_ids or ())
    return [span for span in spans or () if span.get("session_id") in wanted]


def _bucket(sessions, rows, fill):
    """A v1 bucket (`efficiency._fresh_bucket`) filled by `fill` over the sample."""
    bucket = {"total": 0, "merged": 0, "fix": 0, "over30": 0, "contTasks": 0,
              "violationRows": 0, "workSum": 0.0, "workCount": 0, "slowGate": 0,
              "priced": 0, "pricedMerged": 0, "cost": 0.0, "costWork": 0.0,
              "costGate": 0.0, "tokens": 0, "tokensMerged": 0}
    for row in list(sessions or ()) + list(rows or ()):
        fill(bucket, row)
    return bucket


def score_v2(sessions=(), rows=(), spans=(), log_report=None, fill=None,
             tasks=None):
    """`{version, value, factors, sample, reason, coverage}`: v2 over one sample.

    The sample is the session facts (and journal rows) of a window or a day;
    `spans` are the span rows of those sessions, `log_report` the merged log
    read. `fill` is `efficiency._fill`, handed in because which column of a row
    is `fixRounds` is that module's decision, not this one's. `tasks` counts
    ledger tasks with **no session fact** - they enter the sample size and the
    ledger-side frictions, never the per-session telemetry.

    `value` is `None` with `reason` when the sample has no span, when no task is
    in it, or when too little of the rubric was measured (`partial`): each says
    which in words, so a screen never has to guess why a number is missing.
    """
    spans = list(spans or ())
    sample = len(list(sessions or ())) + int(tasks or 0)
    empty_cover = rubric.coverage({})
    head = {"version": V2, "weights": WEIGHTS_RULE, "factors": {},
            "sample": {"tasks": sample, "spans": len(spans),
                       "sessions": len(list(sessions or ()))},
            "measured": empty_cover["measuredKeys"],
            "missing": empty_cover["missingKeys"], "coverage": empty_cover}
    if not spans:
        return dict(head, value=None, partial=True, reason=(
            "no spans in this window: v2 reads the telemetry plane, which has "
            "no data before %s" % BOUNDARY))
    if not sample:
        return dict(head, value=None, partial=True,
                    reason="no task in this sample: nothing to score")
    ratios = {}
    if fill:
        ratios.update(rubric.ledger(_bucket(sessions, rows, fill)))
    ratios.update(rubric.telemetry(sessions, spans, log_report))
    value, factors = rubric.score(ratios)
    cover = rubric.coverage(ratios.keys())
    value, partial = rubric.covered(value, cover)
    reason = None
    if partial:
        reason = ("partial: %d of %d frictions measured (%.0f%% of the weight); "
                  "not enough of the rubric is visible to score the sample"
                  % (cover["measured"], cover["of"], cover["weight"]))
    return dict(head, value=value, factors=factors, reason=reason, partial=partial,
                measured=cover["measuredKeys"], missing=cover["missingKeys"],
                coverage=cover)


def sampled_v2(sample, fill=None, tasks=None):
    """`score_v2` over a prepared sample dict - the shape `daily` works in."""
    sample = sample or {}
    return score_v2(sample.get("sessions") or (), sample.get("rows") or (),
                    sample.get("spans") or (), sample.get("log"), fill,
                    sample.get("tasks") or tasks)


def readings(sessions, rows, spans, log_report=None, fill=None, window=None,
             v1=None, tasks=None):
    """`{version, v1, v2, versions, refused}`: both readings of one sample, labelled.

    v1's score is the caller's (`v1`, the block's own `effScore`): this module
    never recomputes v1, and scoring v1 with v2's weights would be the very
    mixing 5.6.1 forbids. The two are never merged and never differenced:
    `refused` (the refusal object) is present exactly when **both** carry a
    number, so a reader that wanted a delta is handed the refusal instead of one.
    """
    since, until = _window(window)
    picked = [fact for fact in sessions or () if _in_window(fact, since, until)]
    picked_rows = [row for row in rows or () if _in_window(row, since, until)]
    ids = [fact.get("id") for fact in picked]
    reading = score_v2(picked, picked_rows, spans_for(spans, ids), log_report,
                       fill, tasks)
    both = v1 is not None and reading["value"] is not None
    return {
        "version": V2,
        "versions": list(VERSIONS),
        "v1": {"version": V1, "value": v1},
        "v2": reading,
        "refused": refusal(V1, V2) if both else None,
    }


def daily(points, sample_of, fill=None, boundary=BOUNDARY):
    """The `trend` member of a block, from the day series it already carries.

    `points` are the block's own day series (`v1.days`, `{date, version, value,
    tasks}`, oldest first) - not the summary's 14-day buckets: a bucket's `eff`
    is `bucket_efficiency` with `MIN_WORK_SAMPLE` on the time friction
    (`workCount`), a *group* floor, so a day with one or two measured tasks
    prints `eff: null` while it is scored, and reading that `eff` here is how a
    window full of scored days drew `"no point to draw"`. `sample_of(day)`
    returns the `{sessions, rows, spans, log, tasks}` a v2 reading needs for that
    day - supplied by the caller, because which rows belong to a day is the
    snapshot's answer, not this module's.
    A day before `boundary` is drawn at its v1 `value`; a day on or after it is
    scored by v2. A day with no reading at all (no span, nothing to score) is
    **not drawn** - a gap is a gap, not a zero - and the sentence that explains
    it travels in `blank`.
    """
    ordered, blank = [], []
    for day in points or []:
        date = str(day.get("date") or day.get("start") or "")[:10]
        if not date:
            continue
        if date < boundary:
            if day.get("value") is not None:
                ordered.append({"date": date, "version": V1, "value": day["value"]})
            continue
        reading = sampled_v2(sample_of(day) if sample_of else {}, fill)
        if reading["value"] is None:
            blank.append({"date": date, "version": V2, "reason": reading["reason"]})
            continue
        ordered.append({"date": date, "version": V2, "value": reading["value"]})
    out = trend(ordered, boundary)
    out["blank"] = blank
    out["blankReason"] = blank[0]["reason"] if blank else None
    return out


def refusal(for_version, against_version):
    """The object a v1-against-v2 request gets: a refusal, never a difference.

    Two rubrics are not a trend (5.6.1 rule 4): the same sessions scored by four
    and then six frictions differ because the rubric differs, not because the
    harness changed. The object names both versions, says what was asked, and
    carries `reason` in words; `value` is `None`, so a caller that reads the
    field instead of the type prints a gap rather than a number.
    """
    return {
        "refused": True,
        "kind": "version-mismatch",
        "asked": "compare",
        "versions": [for_version, against_version],
        "value": None,
        "reason": ("%s against %s is refused: two different rubrics are not a "
                   "trend - v2 adds six telemetry frictions and its own weights, "
                   "so a delta would measure the change of definition, not the "
                   "change of the harness" % (for_version, against_version)),
    }


def compare(version, other):
    """Refuse v1-against-v2; the same version is `None` (no comparison needed).

    A caller that genuinely wants a delta passes both labels and gets either the
    refusal object (different rubrics) or `None` (one rubric: the delta is its
    own caller's arithmetic, not this module's).
    """
    return None if version == other else refusal(version, other)


def breakpoint_crosses(start, end, boundary=BOUNDARY):
    """True when a series `[start, end]` has days on both sides of `boundary`."""
    if not start or not end or not boundary:
        return False
    return start < boundary <= end


def trend(points, boundary=BOUNDARY):
    """The trend block, broken at `boundary`: `{boundary, breakLabel, segments, ...}`.

    `points` are labelled readings, oldest first, each `{date, version, value}`.
    The series is split into segments where the version changes, so no line can
    be drawn across the change; `break` names the boundary date and the label
    when the points actually straddle it and is `None` when the window sits
    wholly on one side - a break never crossed is not announced.
    """
    ordered = [dict(point) for point in points or () if point.get("date")]
    ordered.sort(key=lambda point: str(point["date"]))
    segments, current = [], []
    for point in ordered:
        if current and point.get("version") != current[-1].get("version"):
            segments.append(current)
            current = []
        current.append(point)
    if current:
        segments.append(current)
    dates = [str(point["date"]) for point in ordered]
    crossed = bool(dates) and len(segments) > 1 \
        and breakpoint_crosses(dates[0], dates[-1], boundary)
    if crossed:
        headline = ("%s at %s: the line stops there, it is not drawn through"
                    % (BREAK_LABEL, boundary))
    elif segments:
        headline = ("one rubric across this window (%s); no break to draw"
                    % segments[0][0].get("version"))
    else:
        headline = "no point to draw"
    return {
        "boundary": boundary,
        "breakLabel": BREAK_LABEL,
        "break": ({"date": boundary, "label": BREAK_LABEL} if crossed else None),
        "segments": segments,
        "versions": [segment[0].get("version") for segment in segments],
        "drawnAcross": False,
        "headline": headline,
    }


__all__ = ["BOUNDARY", "BREAK_LABEL", "META", "MIN_COVERAGE", "TELEMETRY_FRICTIONS",
           "V1", "V2", "VERSIONS", "WEIGHTS", "WEIGHTS_RULE", "ZERO_AT",
           "breakpoint_crosses", "compare", "daily", "readings", "refusal",
           "rule_entry", "sampled_v2", "score_v2", "spans_for", "trend"]
