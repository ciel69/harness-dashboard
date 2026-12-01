"""`views/kiro.py` - `summary.kiro`: what the Kiro sessions cost, and how much of it was measured.

`.opencode/specs/metrics-sections/design.md` («`summary.kiro`») is the contract and
this module is the whole of it. The section answers one question - how many Kiro
sessions the last thirty days hold, what they were, what they cost in credits and
what those credits are worth as rubles - and it names, in `note`, the one trap it
may never fall into: **Kiro credits are separate from `cost.creditsRub` and are
never added to it.** The note is part of the contract, not decoration.

Two decisions the section makes, both written out in the design:

* **the kind of a call is its `purpose`.** The ingest puts the session's own
  `title` in that column, so `method="purpose"` is the contract saying out loud
  where the kind came from; the section never invents a second classifier.
* **the rate is taken from the credits valuation, never from `summary.credits`.**
  The `rateRef` with the most credits is the valuation's dominant price (a tie
  goes to the ascending `rateRef`), and `ratePerCredit = rub / credits` of that
  reference. Without any reference the section prices at the constant below and
  says `estimated=true`.

`failed` is the dispatch's verdict, not the session's: a session with a
`dispatch_id` is judged by the journal's `dispatches` row it names - an
`exit_code` that is not null and not zero, or a `status` of `failed`/`crashed` -
and a session with no `dispatch_id` is `ungraded`, never failed. A row the
reconcile closed carries an empty `exit_code` (it has no process of its own to
exit); that empty code is not a failure either.

No file and no table is opened here: the session rows arrive on the `Snapshot`
(`snapshot.journal_sessions`), the dispatches in the block's `journal` read, and
the credits block is handed in - `harness.sources` never enters `views/`
(requirement 2.7).
"""
from __future__ import annotations

import datetime as dt
import json

from harness.util.timeutil import parse_ts

# The window the section reports over, in days, by `started_at`.
WINDOW_DAYS = 30

# The one runtime this section is about.
RUNTIME = "kiro"

# The rate the section falls back to when the valuation has no reference at all:
# the price the note's hand-written figure was measured against, and `estimated`
# says it is a constant and not a reading.
FALLBACK_RATE = 1.6446

# The fallback's own confidence flag: no reference -> the rate is an estimate.
FALLBACK_ESTIMATED = True

# The ingest's method: the kind of a call is the session's `purpose` (its title).
METHOD = "purpose"

# The empty marker the section answers with when the journal holds no session.
EMPTY_MARKER = "kiro-empty"

# The note the contract carries: the one sentence that keeps two credit figures
# from being summed into one wrong number.
NOTE = "Kiro credits are separate from cost.creditsRub; never add them"

# A dispatch's failed statuses, beside the exit code that is the primary signal.
# `timeout` is the watchdog's kill (requirement 6.4, `harness-watchdog.ps1`): the
# session's dispatch was stopped for crossing a threshold, so the session did not
# finish the work it was bought for - a failed call, not a free one. The decision
# and its reason are written up in the README.
FAILED_STATUSES = frozenset({"failed", "crashed", "timeout"})


def build_block(snapshot, dispatches, credits, now):
    """The `summary.kiro` section: thirty days of Kiro sessions, by kind and model.

    `snapshot` is the build's read of the journal's `sessions` rows
    (`snapshot.journal_sessions`, a `{"sessions", "warnings"}` read); `dispatches`
    is the block's `journal` read (rows keyed by `id`, the table `failed` is
    judged in); `credits` is the `summary.credits` block the collector built -
    never read out of a summary - and only its `valuation.rateRefs` is used.
    `now` is the request clock the window counts back from.

    An empty journal is the section's own empty state: `EMPTY_MARKER` is `true`
    in the block, so a reader can tell "no session" from "sessions that cost
    nothing"; with at least one session it is `false`.
    """
    moment = _reference(now)
    since = moment - dt.timedelta(days=WINDOW_DAYS)
    rows = _session_rows(snapshot, since, moment)
    by_id = _dispatch_index(dispatches)
    rate, estimated = _rate_of(credits)
    groups = {}
    days = {}
    total_credits = 0.0
    for row in rows:
        group = _group_key(row)
        credits_of = _credits_of(row)
        total_credits += credits_of
        verdict = _verdict(row, by_id)
        seen = groups.get(group)
        if seen is None:
            seen = groups[group] = {"kind": group[0], "model": group[1],
                                    "sessions": 0, "failed": 0, "ungraded": 0,
                                    "credits": 0.0}
        seen["sessions"] += 1
        seen[verdict] = seen.get(verdict, 0) + 1
        seen["credits"] += credits_of
        day = str(row.get("started_at") or "")[:10]
        bucket = days.setdefault(day, {"date": day, "sessions": 0, "failed": 0,
                                       "credits": 0.0})
        bucket["sessions"] += 1
        bucket["failed"] += 1 if verdict == "failed" else 0
        bucket["credits"] += credits_of
    block = {
        "windowDays": WINDOW_DAYS,
        "totalSessions": len(rows),
        "totalCredits": round2(total_credits),
        "rubEstimated": round2(total_credits * rate) if rows else 0.0,
        "estimated": bool(rows) and bool(estimated),
        "method": METHOD,
        # `_group_key` answers `None` for a session the ingest could not name, and a
        # tuple with `None` in one position cannot be ordered against a tuple with a
        # string there: one unnamed session beside the named ones would raise and
        # take the whole block down. The sort compares the text it prints.
        "groups": [_group_done(groups[key], rate)
                   for key in sorted(groups, key=_group_sort)],
        "days": [_day_done(days[key]) for key in sorted(days)],
        "note": NOTE,
        # The section's own empty state marker ("the journal holds no Kiro
        # session", not "the sessions were free"): the same key is `false` when
        # there are rows, so a client reads the state from one path that is
        # always there.
        EMPTY_MARKER: not rows,
    }
    return block


def _reference(now):
    """`now` as an aware UTC datetime; the wall clock when it is `None`."""
    if now is None:
        return dt.datetime.now(dt.timezone.utc)
    if isinstance(now, str):
        parsed = parse_ts(now)
        return parsed if parsed is not None else dt.datetime.now(dt.timezone.utc)
    if isinstance(now, dt.datetime):
        return now.replace(tzinfo=dt.timezone.utc) if now.tzinfo is None \
            else now.astimezone(dt.timezone.utc)
    return dt.datetime(now.year, now.month, now.day, tzinfo=dt.timezone.utc)


def _session_rows(snapshot, since, moment):
    """The window's `runtime='kiro'` rows, oldest first.

    A row without a readable `started_at` cannot be placed in the window and is
    left out: the section is cut by start, and a row with no start would have to
    be filed under a guess.
    """
    read = getattr(snapshot, "journal_sessions", None) or {}
    out = []
    for row in (read.get("sessions") or ()):
        if row.get("runtime") != RUNTIME:
            continue
        started = parse_ts(row.get("started_at"))
        if started is None or started < since or started > moment:
            continue
        out.append(row)
    out.sort(key=lambda row: (str(row.get("started_at") or ""), row.get("id") or ""))
    return out


def _dispatch_index(dispatches):
    """The journal's dispatches by id, so a session's verdict is one lookup."""
    state = dispatches or {}
    return {row.get("id"): row for row in (state.get("dispatches") or ())
            if row.get("id")}


def _verdict(row, by_id):
    """`failed`, `ungraded` or `ok` for one session, by the design's rule.

    A session with no `dispatch_id` is `ungraded`, never failed: the journal has
    no verdict to give it. A session whose dispatch is unknown to the journal is
    `ungraded` too - the rule needs *the* row, not an id. An empty `exit_code` on
    a reconcile-closed row is not a failure; it is what a row with no process of
    its own reports.
    """
    dispatch_id = row.get("dispatch_id")
    if not dispatch_id:
        return "ungraded"
    dispatch = by_id.get(dispatch_id)
    if dispatch is None:
        return "ungraded"
    code = dispatch.get("exit_code")
    if code is not None and str(code).strip() != "":
        try:
            if int(code) != 0:
                return "failed"
        except (TypeError, ValueError):
            return "failed"
    if str(dispatch.get("status") or "").strip().lower() in FAILED_STATUSES:
        return "failed"
    return "ok"


def _group_key(row):
    """`(kind, model)`: the call kind from `purpose`, the model from `models_json[0]`.

    The ingest puts the session's title in `purpose`, so the kind is that title
    (empty when there is none). The model is the first entry of `models_json`;
    a row whose JSON is not a list of models yields `None`, which the section
    keeps as "the model was not recorded" rather than guessing one.
    """
    return (_text(row.get("purpose")), _first_model(row.get("models_json")))


def _group_sort(key):
    """A `(kind, model)` key made orderable: `None` sorts as the empty string."""
    return tuple(value or "" for value in key)


def _first_model(value):
    """The first model of a `models_json` cell, or `None`."""
    models = _models(value)
    for model in models:
        text = _text(model)
        if text:
            return text
    return None


def _models(value):
    """A `models_json` cell as a list; a plain name is a one-model list."""
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return [value]
    if isinstance(parsed, list):
        return parsed
    return [parsed]


def _text(value):
    """A cell as trimmed text; `None` for an absent or empty one."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _credits_of(row):
    """The credits of one session as a float; a row without credits is zero."""
    try:
        return float(row.get("credits") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _rate_of(credits):
    """`(rubPerCredit, estimated)` from the credits block's valuation, by the rule.

    The `rateRef` with the most credits wins; a tie goes to the ascending
    `rateRef`, which is what the sort makes true. Without any reference (no
    valuation, an empty list, a reference with no credits) the section prices at
    `FALLBACK_RATE` and answers `estimated=True`.
    """
    valuation = ((credits or {}).get("valuation") or {})
    refs = [ref for ref in (valuation.get("rateRefs") or ())
            if isinstance(ref, dict)]
    priced = []
    for ref in refs:
        try:
            ref_credits = float(ref.get("credits") or 0.0)
            ref_rub = float(ref.get("rub") or 0.0)
        except (TypeError, ValueError):
            continue
        if ref_credits <= 0 or ref_rub <= 0:
            # No credits, or credits at no price: neither is a rate. Pricing at 0.0
            # would zero every `rubEstimated` while still claiming `estimated=False`.
            continue
        priced.append((ref_credits, str(ref.get("rateRef") or ""), ref_rub))
    if not priced:
        return FALLBACK_RATE, FALLBACK_ESTIMATED
    # Most credits first; at equal credits the ascending `rateRef` wins, so the
    # sort key negates the credits and reads the name forward.
    counted, _, rub = sorted(priced, key=lambda item: (-item[0], item[1]))[0]
    return rub / counted, False


def _group_done(group, rate):
    """One `groups[]` row, priced at the section's rate."""
    return {"kind": group["kind"], "model": group["model"],
            "sessions": group["sessions"], "failed": group["failed"],
            "ungraded": group["ungraded"], "credits": round2(group["credits"]),
            "rubEstimated": round2(group["credits"] * rate)}


def _day_done(day):
    """One `days[]` row, credits rounded once."""
    return {"date": day["date"], "sessions": day["sessions"],
            "failed": day["failed"], "credits": round2(day["credits"])}


def round2(value):
    """Two decimals, the shape the section prints credits and rubles in."""
    return None if value is None else round(float(value), 2)
