"""`views/efficiency_rubric.py` - v2's weights, its arithmetic, and its frictions.

Split out of `views/efficiency_v2.py` for the module budget: the seam is the
question as well as the size. This module answers **"what does one sample score
under v2, and out of which frictions"**; `efficiency_v2` answers **"what does the
block print for a window, a day and a trend"**.

`docs/telemetry-plane.md` 5.6.1 is the rubric. `WEIGHTS` is its published table
copied verbatim and is the only weight table v2 has. The arithmetic is
`bucket_efficiency`'s - each friction normalised by its zero level, clamped at 1,
weighted, divided by the weight of the frictions actually measured - so a
friction with no source narrows the rubric instead of scoring as a zero.
"""
from __future__ import annotations

from harness.util.numbers import percentile, round1

# Section 5.6.1's published weights, in its own order. An entry missing here is
# a friction v2 does not have; a friction measured but not listed is a bug,
# not a default - `_score` reads exactly these keys.
WEIGHTS = {
    "rework": 0.28,
    "time": 0.18,
    "toolErrorRate": 0.16,
    "turns": 0.12,
    "cont": 0.10,
    "interruptions": 0.06,
    "viol": 0.04,
    "gate": 0.03,
    "selfGate": 0.02,
    "retry": 0.01,
}

# The level at which a friction scores zero, scaled as v1's thresholds are
# (`views/activity_buckets.bucket_efficiency`): a share of rows over 50%, a mean
# over 60 minutes. The three levels v1 has no twin for were chosen **before** the
# first run and recorded with the weights (`META`): a p90 turn count over 90 (the
# KPI contract's own limit), and a provider-retry rate over 50 per 1000 turns.
ZERO_AT = {
    "share": 0.5,
    "minutes": 60.0,
    "turns": 90.0,
    "retriesPerThousand": 50.0,
}

# The frictions that arrive with the telemetry plane (5.6.1's own list). Five,
# not six: `stalled` has no `WEIGHTS` entry and nothing computes it (a "stalled"
# run is `summary.limits`, not an efficiency friction), so listing it would claim
# a friction that does not exist. It joins this list and `WEIGHTS` with its own
# source, in the same change - never one without the other.
TELEMETRY_FRICTIONS = ("toolErrorRate", "turns", "interruptions", "selfGate",
                       "retry")

# A score over the few frictions that happened to be visible is not a
# measurement of the sample. Below this share of `WEIGHTS` measured, the value is
# withheld with `partial` - a gap with a reason, not a number over a third of the
# rubric.
MIN_COVERAGE = 0.5


def _num(value):
    """A real counter as a float, or None (a bool and a string are not counters)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def failed(span):
    """True when a tool span says it failed: `tool_ok` false or an `error` status."""
    return span.get("tool_ok") in (0, False) or span.get("status") == "error"


def retry_count(log_report, spans):
    """Provider retries from the log, plus the ones the span rows carry.

    The log is the source 5.6.1 names for this friction (a provider retry has no
    span of its own); a span folded at any level is added where it exists, so a
    caller handing in both loses neither half.
    """
    data = log_report
    if data is not None and not isinstance(data, dict):
        data = getattr(data, "data", None)
    count = 0
    if isinstance(data, dict):
        raw = data.get("retries")
        if isinstance(raw, dict):
            count += sum(int(value or 0) for value in raw.values())
        elif raw:
            count += int(raw or 0)
    for span in spans or ():
        if span.get("retry_level") and span.get("retry_level") != "provider":
            count += 1
    return count


def telemetry(sessions, spans, log_report):
    """The telemetry frictions of one sample, as `{key: (penalty, raw_value)}`.

    A friction with no source is **absent**, never zero: no tool span means the
    error rate is unknown, and the weights renormalise over what is left. A turn
    count is its p90 `ordinal`, the KPI contract's own reading of "turns".
    """
    by_session = {}
    for span in spans:
        by_session.setdefault(span.get("session_id"), []).append(span)
    total = len(sessions) or 0
    tool_calls = tool_errors = interactions = self_gate = 0
    turns = []
    for session in sessions:
        for span in by_session.get(session.get("id")) or []:
            kind = span.get("kind")
            if kind == "tool":
                tool_calls += 1
                if failed(span):
                    tool_errors += 1
            elif kind == "turn":
                turns.append(span)
            elif kind == "interaction":
                interactions += 1
            if span.get("self_gate") in (1, True):
                self_gate += 1
        gate_calls = _num(session.get("gate_self_calls"))
        if gate_calls:
            self_gate += int(gate_calls)
    out = {}
    if tool_calls:
        raw = tool_errors / float(tool_calls)
        out["toolErrorRate"] = (raw / ZERO_AT["share"], raw)
    if turns and total:
        value = percentile([_num(span.get("ordinal")) or 0 for span in turns], 0.9)
        out["turns"] = (value / ZERO_AT["turns"], value)
    if total and interactions:
        raw = interactions / float(total)
        out["interruptions"] = (raw / ZERO_AT["share"], raw)
    if total:
        raw = self_gate / float(total)
        out["selfGate"] = (raw / ZERO_AT["share"], raw)
    if turns:
        retries = retry_count(log_report, spans)
        rate = retries / (len(turns) / 1000.0)
        out["retry"] = (rate / ZERO_AT["retriesPerThousand"], rate)
    return out


def ledger(bucket):
    """v1's five ledger frictions, as the same `{key: (penalty, raw_value)}` shape.

    v2 keeps rework, time, continuations, violations and gate latency - they are
    five of its ten keys - but weights them by its own table, so they are read
    here from the bucket `efficiency._fresh_bucket` fills rather than scored a
    second time by `bucket_efficiency`'s weights.
    """
    out = {}
    total = bucket["total"]
    if total:
        for key, count in (("rework", bucket["fix"]), ("cont", bucket["contTasks"]),
                           ("viol", bucket["violationRows"]),
                           ("gate", bucket["slowGate"])):
            out[key] = ((count / float(total)) / ZERO_AT["share"],
                        count / float(total))
    if bucket["workCount"] >= 5:
        mean = bucket["workSum"] / float(bucket["workCount"])
        out["time"] = (mean / ZERO_AT["minutes"], mean)
    return out


def score(ratios):
    """`(value, factors)`: 0..100 over `WEIGHTS`, renormalised over what was read.

    `bucket_efficiency`'s arithmetic with v2's weight table: each penalty is
    clamped at 1, weighted, divided by the weight of the frictions measured. No
    friction measured at all is `None` - 100 would be a claim nothing supports.
    """
    if not ratios:
        return None, {}
    weight = sum(WEIGHTS[key] for key in ratios if key in WEIGHTS)
    if not weight:
        return None, {}
    penalty = sum(min(1.0, ratios[key][0]) * WEIGHTS[key]
                  for key in ratios if key in WEIGHTS) / weight
    factors = {}
    for key, (raw_penalty, value) in ratios.items():
        factors[key] = {"penalty": round(min(1.0, raw_penalty), 3),
                        "raw": round(value, 3), "weight": WEIGHTS.get(key)}
    return round1(100.0 * (1.0 - penalty)), factors


def coverage(measured):
    """`{measured, of, weight, measuredKeys, missingKeys}` of one ratio mapping.

    `measured` is a ratio dict (`{key: (penalty, raw)}`) or its key list; both are
    accepted, because a caller that built the ratios by hand has the dict and a
    caller that merged two dicts has its keys - one reading, one answer.
    """
    keys = sorted(key for key in measured if key in WEIGHTS)
    missing = sorted(key for key in WEIGHTS if key not in keys)
    weight = (round1(100.0 * sum(WEIGHTS[key] for key in keys)
                     / sum(WEIGHTS.values())) if keys else 0.0)
    return {"measured": len(keys), "of": len(WEIGHTS), "weight": weight,
            "measuredKeys": keys, "missingKeys": missing}


def covered(value, cover):
    """`(value, partial)`: the score, or `None` when too little of the rubric ran."""
    if value is None:
        return None, True
    share = cover["measured"] / float(cover["of"]) if cover and cover["of"] else 1.0
    return (value, False) if share >= MIN_COVERAGE else (None, True)


__all__ = ["MIN_COVERAGE", "TELEMETRY_FRICTIONS", "WEIGHTS", "ZERO_AT", "covered",
           "coverage", "failed", "ledger", "retry_count", "score", "telemetry"]
