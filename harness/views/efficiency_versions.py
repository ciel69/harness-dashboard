"""`views/efficiency_versions.py` - the v1/v2 halves beside the v1 block.

Split out of `views/efficiency.py` for the module budget (`tests/test_module_budget.py`,
400 lines); the seam is real as well - `efficiency` answers *"what does each agent
and project score"*, this module answers *"what does the same sample score under
the other rubric, and where does the trend break"* (`telemetry-plane` 5.6.1,
task 13).

Nothing here recomputes v1. `v1_row` and `days_out` read the v1 score the block
already produced (its pooled `_score`) and only add the day series and the
version label; `v2_row` hands the block's own `_fill` and `_score`'s inputs to
`efficiency_v2`, which owns the v2 weights. The three members are **beside** the
v1 block, never in place of it: 5.6.1 rule 5 forbids rescoring the past.
"""
from __future__ import annotations

from harness.util.numbers import round4
from harness.views import efficiency_groups as groups_view
from harness.views import efficiency_v2 as eff_v2

# The version label of the block's own score (`efficiency.VERSION`); spelled here
# as the constant it is, so a refusal or a boundary can name both rubrics.
V1 = eff_v2.V1


def efficiency_ratio(merge_share, spend_share):
    """`mergeShare / spendShare`, and `null` when **either** share is zero.

    A group with no merges against a real spend is not "infinitely efficient":
    it has no merge to speak of, so the ratio has no meaning and says so. The
    same for a group that spent nothing measurable - both are an absent
    denominator, so both are one rule. Moved here from `efficiency.py` for the
    module budget; the block calls it, so one quotient has one definition.
    """
    if not merge_share or not spend_share:
        return None
    return round4(merge_share / spend_share)


def v1_row(score, sampled, window):
    """The block's own reading, labelled: its pooled score, its sample, its window.

    `score` is `efficiency._score` over **every** row of the block (the agent
    groups and the remainder concatenated) - the same function a pooled agent
    row uses, at the harness's own grain rather than an agent's, so the v1 header
    and the v1 rows cannot disagree about how a row is counted.
    """
    since, until = (window or (None, None))
    return {"version": V1, "value": score, "tasks": sampled,
            "window": {"from": since, "to": until}, "days": []}


def days_out(rows, window, score_of):
    """v1's day series over the window: `[{date, version, value, tasks}]`.

    `score_of(day_rows)` is the block's day reading - `efficiency_buckets.
    load_so_far`, which is `_score`'s bucket with no `MIN_WORK_SAMPLE` floor: a
    realistic day carries one or two tasks, and a bucket for a day scores one.
    A day with no score at all is left out - the trend never draws a point that
    was not measured.

    A row is stamped by `groups_view.stamp` (`started_at or createdAtParsed`),
    the clock the groups and `efficiency_v2._in_window` read: a session fact with
    a `started_at` and no `createdAtParsed` used to land on no day at all, which
    is how the trend went empty over a window that had data.
    """
    since, until = (window or (None, None))
    by_day = {}
    for row in rows or ():
        day = str(groups_view.stamp(row))[:10]
        if not day or (since and day < since) or (until and day > until):
            continue
        by_day.setdefault(day, []).append(row)
    out = []
    for day in sorted(by_day):
        score, _factors, sampled = score_of(by_day[day])
        if score is not None:
            out.append({"date": day, "version": V1, "value": score, "tasks": sampled})
    return out


def v2_row(facts, rows, spans, log_report, window, v1_value, fill):
    """The `effV2` member: v2 over the same sample, with the refusal beside it."""
    return eff_v2.readings(facts, rows, spans, log_report, fill, window, v1_value)


def sample_of(facts, rows, spans, log_report):
    """The `sample_of(day)` `eff_v2.daily` reads: one ledger day's own rows.

    A day's sample is the journal rows stamped that day and the facts started
    that day; both are read through `groups_view.stamp` (`started_at or
    createdAtParsed`), the clock the groups and `days_out` read, so a day's
    sample and a day's series point are the same rows. A span carries no day of
    its own, so it joins through its session. The log has no day split and is
    handed in whole - `retry` is the one friction that reads it, and the rubric
    says so.
    """
    def of_day(day):
        date = str(day.get("date") or day.get("start") or "")[:10]
        day_facts = [fact for fact in facts
                     if str(groups_view.stamp(fact))[:10] == date]
        day_rows = [row for row in rows
                    if str(groups_view.stamp(row))[:10] == date]
        return {"sessions": day_facts, "rows": day_rows,
                "spans": eff_v2.spans_for(spans, [f.get("id") for f in day_facts]),
                "log": log_report}
    return of_day


def trend_row(days, facts, rows, spans, log_report, fill):
    """The `trend` member: v1's days before the boundary, v2's after it.

    `days` is the block's own `v1.days` (`{date, version, value, tasks}`), never
    the summary's 14-day buckets: those print `eff: null` for a day under
    `MIN_WORK_SAMPLE` measured rows, and reading them here is how a window full
    of scored days drew `"no point to draw"`.
    """
    return eff_v2.daily(days, sample_of(facts, rows, spans, log_report), fill)


__all__ = ["V1", "days_out", "efficiency_ratio", "sample_of", "trend_row", "v1_row",
           "v2_row"]
