"""`views/efficiency_buckets.py` - one row into a bucket, and a bucket into a score.

Split out of `views/efficiency.py` for the module budget
(`tests/test_module_budget.py`, 400 lines); the seam is real as well - this module
answers *"how is one row counted, and what does the counted day or group score"*,
the block answers *"which group is it in and what do we print for that group"*.

`bucket_efficiency` (`views/activity_buckets.py`) reads named counters off a dict;
`_fill` increments them by the same rules the day series uses, so a group row and a
day cannot count a rework, or a slow gate, by two different rules. Two scorings sit
on top of one filled bucket and differ in exactly one thing - the sample floor:

* `load_so_far` scores a **day** with no floor: `summary.days` prints a day's `eff`
  with none either, and a realistic day carries one or two tasks.
* `score_group` scores a **group** with `MIN_WORK_SAMPLE` tasks: four rows pooled
  across a window are noise with a decimal point.

Applying the group floor to a day hid every day of a live window and made the trend
draw "no point to draw" over data that had been scored.

The second seam is the money shape. `add_bucket_cost` and `groups_view.rub` read
`costRub` + `costReported`, which is what a ledger row and a token row carry; a
session fact carries `cost_rub` + `cost_kind` instead. `pricing_row` is the one
place that mapping lives.
"""
from __future__ import annotations

from harness.views import efficiency_groups as groups_view
from harness.views.activity_buckets import MIN_WORK_SAMPLE, add_bucket_cost, \
    add_bucket_tokens, bucket_efficiency
from harness.views.agents import COST_KEYS

# A session fact's `cost_kind` (`docs/telemetry-plane.md` 3.1) says whether its
# `cost_rub` is money the provider billed. Only these two sorts are priced: a
# `covered-by-residual` figure is already inside the provider invoice, and an
# `unknown` one was never converted, so neither may enter a bucket as a price.
PRICED_COST_KINDS = ("measured", "estimate")


def fresh_bucket():
    """An empty bucket with every counter `bucket_efficiency` reads.

    The names `summary.build_frame` fills for a day: `add_bucket_cost` the money
    counters, `add_bucket_tokens` the two token ones.
    """
    return {"total": 0, "merged": 0, "fix": 0, "over30": 0, "contTasks": 0,
            "violationRows": 0, "workSum": 0.0, "workCount": 0, "slowGate": 0,
            "priced": 0, "pricedMerged": 0, "cost": 0.0, "costWork": 0.0,
            "costGate": 0.0, "tokens": 0, "tokensMerged": 0}


def pricing_row(row):
    """`row` in the shape `add_bucket_cost` and `groups_view.rub` already read.

    The producer's facts (`sources/sessions.py`) carry `cost_rub` + `cost_kind`;
    the ledger rows and the token rows carry `costRub` + `costReported`. Without
    this one mapping the two halves of the block would price the same row from
    two different key sets - the bucket counters stuck at zero while the group
    total printed rubles - which is the drift this module exists to prevent.

    The mapping is a copy, never a mutation: `row` may be a journal row another
    block also reads. A row that already speaks the pricing keys is returned as
    is, so a ledger row is never rewritten from a session fact's spelling.
    """
    if "costReported" in row:
        return row
    if not any(key in row for key in COST_KEYS):
        return row
    pictured = dict(row)
    amount = groups_view.cost(row)
    kind = row.get("cost_kind")
    pictured["costRub"] = amount
    priced = amount is not None and (kind in PRICED_COST_KINDS
                                     if kind is not None else True)
    pictured["costReported"] = 1 if priced else 0
    return pictured


def fill(bucket, row):
    """One more row in `bucket`, counted by the rules the day series uses."""
    row = pricing_row(row)
    bucket["total"] += 1
    if row.get("outcome") == "merged":
        bucket["merged"] += 1
    if (row.get("fixRounds") or 0) > 0:
        bucket["fix"] += 1
    if (row.get("workMinutesMax") or 0) > 30.0:
        bucket["over30"] += 1
    if (row.get("continuations") or 0) > 0:
        bucket["contTasks"] += 1
    if row.get("violationKinds"):
        bucket["violationRows"] += 1
    if row.get("workMinutesMax") is not None:
        bucket["workSum"] += row["workMinutesMax"]
        bucket["workCount"] += 1
    if (row.get("minutesToFirstGate") or 0) > 90.0:
        bucket["slowGate"] += 1
    add_bucket_cost(bucket, row)
    add_bucket_tokens(bucket, row)


def filled(rows):
    """The bucket `rows` fill, by `fill` - the one bucket both scorings read."""
    bucket = fresh_bucket()
    for row in rows:
        fill(bucket, row)
    return bucket


def load_so_far(rows):
    """`(effScore, effFactors, tasks)` of one **day**: `bucket_efficiency`, no floor.

    `summary.days` prints a day's `eff` with no floor and a realistic day carries
    one or two tasks, so a day point and `summary.days[].eff` are one reading.
    """
    bucket = filled(rows)
    score, factors = bucket_efficiency(bucket)
    return score, factors, bucket["total"]


def score_group(rows):
    """`(effScore, effFactors, tasks)` of one group, floor at `MIN_WORK_SAMPLE`."""
    bucket = filled(rows)
    score, factors = bucket_efficiency(bucket)
    if bucket["total"] < MIN_WORK_SAMPLE:
        return None, {}, bucket["total"]
    return score, factors, bucket["total"]


__all__ = ["MIN_WORK_SAMPLE", "PRICED_COST_KINDS", "fill", "filled", "fresh_bucket",
           "load_so_far", "pricing_row", "score_group"]
