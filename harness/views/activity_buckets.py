"""`views/activity_buckets.py` - the day and week buckets of the summary.

`add_bucket_cost` adds a row's rubles to a bucket, `add_bucket_tokens` its
tokens, `token_block` totals the token columns of the payload, and
`bucket_efficiency` (with the weights and the minimum sample it
reads) turns the filled bucket into the `eff`/`effFactors` pair the chart
prints. `views/summary.py` builds the 12 week and 14 day buckets of the payload
with them, and the same rounding step finishes both series.

Tokens and money are independent: an unpriced row still carries exact tokens, so
`add_bucket_tokens` never asks whether the row was priced. The bodies are the
carrier's, moved verbatim; this module owns no logic of its own.
"""
from __future__ import annotations

from harness.domain.money import row_is_priced


def add_bucket_cost(bucket, row):
    """Rubles only, and only from rows whose price is known."""
    if not row_is_priced(row):
        return
    bucket["priced"] += 1
    bucket["cost"] += row.get("costRub") or 0.0
    bucket["costWork"] += row.get("costWorkRub") or 0.0
    bucket["costGate"] += (row.get("costGateRoutineRub") or 0.0) + (row.get("costGateDeepRub") or 0.0)
    if row.get("outcome") == "merged":
        bucket["pricedMerged"] += 1


def add_bucket_tokens(bucket, row):
    """Tokens are recorded independently of the price; a stored zero in input or
    output is the producer's 'not collected' and must not count as a measurement."""
    tokens_in = row.get("tokensIn")
    tokens_out = row.get("tokensOut")
    cache = row.get("cacheRead")
    if tokens_in is None and tokens_out is None and cache is None:
        return
    if not (tokens_in or 0) and not (tokens_out or 0):
        return
    bucket["tokens"] += (tokens_in or 0) + (tokens_out or 0) + (cache or 0)
    if row.get("outcome") == "merged":
        bucket["tokensMerged"] += 1


MIN_WORK_SAMPLE = 5

# How much each friction weighs. Rework leads because one rework costs a whole
# extra dispatch; time is the hours the task ate; the rest are per-row frictions.
EFF_WEIGHTS = {
    "rework": 0.40,
    "time": 0.25,
    "cont": 0.15,
    "viol": 0.10,
    "gate": 0.10,
}


def bucket_efficiency(bucket):
    """Harness efficiency for one bucket, 0..100, over five frictions.

    Each friction is a measured value divided by the level at which the bucket
    scores zero on it, clamped to 1, then combined with EFF_WEIGHTS:

        rework        share of rows that needed rework     / 50%   (x0.40)
        time          mean work minutes per task           / 60 min (x0.25)
        continuations share of rows continued after a gate / 50%   (x0.15)
        violations    share of rows that broke a rule      / 50%   (x0.10)
        gate latency  share of rows waiting > 90 min       / 50%   (x0.10)

    Money and tokens stay out: their coverage is partial, so including them
    would move the score for a reason that has nothing to do with the harness.
    A bucket without a given measurement skips that friction, the weights are
    renormalised over what is left, and the factor list says what counted.
    """
    ratios = {}

    if bucket["total"]:
        ratios["rework"] = ((bucket["fix"] / bucket["total"]) / 0.5, bucket["fix"] / bucket["total"])
    # Work minutes need a sample: a day with two measured rows out of thirty is
    # not a measurement of how long that day took.
    if bucket["workCount"] >= MIN_WORK_SAMPLE:
        mean_minutes = bucket["workSum"] / bucket["workCount"]
        ratios["time"] = (mean_minutes / 60.0, mean_minutes)
    if bucket["total"]:
        ratios["cont"] = ((bucket["contTasks"] / bucket["total"]) / 0.5, bucket["contTasks"] / bucket["total"])
        ratios["viol"] = ((bucket["violationRows"] / bucket["total"]) / 0.5, bucket["violationRows"] / bucket["total"])
        ratios["gate"] = ((bucket["slowGate"] / bucket["total"]) / 0.5, bucket["slowGate"] / bucket["total"])

    if not ratios:
        return None, {}

    weight = sum(EFF_WEIGHTS[key] for key in ratios)
    penalty = sum(min(1.0, raw_penalty) * EFF_WEIGHTS[key]
                  for key, (raw_penalty, _value) in ratios.items()) / weight
    score = round(100.0 * (1.0 - penalty), 1)

    factors = {}
    for key, (raw_penalty, value) in ratios.items():
        factors[key] = {
            "penalty": round(min(1.0, raw_penalty), 3),
            "raw": round(value, 3),
            "weight": EFF_WEIGHTS[key],
        }
    return score, factors


def token_block(rows, token_rows):
    """(in, out, cache, total, merged rows) of the token block of the payload.

    Tokens are recorded independently of the price: an unpriced row can still
    carry exact token counts, so this reads every row, not only the priced ones.
    """
    def token_sum(field):
        values = [row.get(field) for row in rows if row.get(field) is not None]
        return sum(values) if values else None

    tokens_in = token_sum("tokensIn")
    tokens_out = token_sum("tokensOut")
    tokens_cache = token_sum("cacheRead")
    tokens_total = None
    if tokens_in is not None or tokens_out is not None:
        tokens_total = (tokens_in or 0) + (tokens_out or 0) + (tokens_cache or 0)
    token_merged = [row for row in token_rows if row.get("outcome") == "merged"]
    return tokens_in, tokens_out, tokens_cache, tokens_total, token_merged
