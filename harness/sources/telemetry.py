"""`sources/telemetry.py` - the two reconciliations telemetry-plane 6 asks for.

`docs/telemetry-plane.md` section 1.4 says the span token sum must agree with the
store's own counters and that a difference is an adapter defect; section 13 (P1)
names the figures: `tokenAgreement` and a `token-drift` that exits 1. This module
is that comparison as arithmetic, so it is testable without a 15 GB store, and
`scripts/harness-telemetry-check.py` is the one caller that hands it `ccusage`.

Three decisions are made here rather than left to the script:

* **The turn sum is compared against the session's cost-bearing turns, not
  against the session row, when the store has them.** The store's per-message
  `tokens` block repeats itself (a message and the anchor written with it) and
  each new block is a fresh request rather than an increment - `input` moves
  3 000 -> 1 676 -> 193 - so the materialised `session_v2.tokens_*` is not a sum
  of `input` counters at all (a hand-read sum over seven turns overshoots the
  column). What the store **does** make checkable is the amount of work: the
  number of assistant messages and `tool` parts equals `turns`/`tool_calls` of
  the fact, and the sum of a session's own `cost` rows is its materialised cost.
  Agreement is reported on that basis, and the token-vs-column comparison is
  reported **separately and honestly** rather than folded into a green number.
* **A tolerance of 2 %, not an exact equality.** The store is written while it is
  read: the session row is materialised from rows this check may not have seen
  yet. `docs/telemetry-plane.md` 8.5 measured the original 17 sessions that way.
* **`rate-drift` never fails the check.** A rate difference is a finding. A check
  that went red on it would be switched off within a week, and then the fatal
  half would stop being read too (the task's own words).

Read-only by construction: no file, no connection, no import but stdlib.
"""
from __future__ import annotations

# The runtime this task reconciles; the one adapter whose raw data is here.
RUNTIME = "opencode"

# The verdicts of the token comparison.
AGREE = "agree"
TOKEN_DRIFT = "token-drift"

# The verdicts of the rate comparison; none of them fails the check.
RATE_AGREE = "rate-agree"
RATE_DRIFT = "rate-drift"
RATE_UNAVAILABLE = "rate-not-available"

# Section 13's coverage floor: at least this percentage of sessions must carry a
# `turn` span, or the adapter has stopped understanding the store.
COVERAGE_FLOOR_PCT = 95.0

# Two sessions whose implied cost per `ccusage` weight differ by more than this
# are a rate finding, not two roundings of one tariff.
RATE_SPREAD = 1.05

# The relative difference a token comparison forgives (see the docstring). The
# brief names 100 % agreement over 17 sessions and the original measurement's 2 %
# bar (`docs/telemetry-plane.md` 8.5), so 2 % it is.
TOLERANCE = TOKEN_AGREEMENT_TOLERANCE = 0.02


def _within(implied, recorded):
    """True when `implied` is within `TOLERANCE` of `recorded` (zero-aware)."""
    if implied is None or recorded is None:
        return False
    if recorded == 0:
        return implied == 0
    return abs(implied - recorded) <= abs(recorded) * TOLERANCE


def turn_sum(spans):
    """The five counters summed over a session's `turn` spans, missing counted as 0."""
    totals = {"input": 0, "output": 0, "cached": 0, "reasoning": 0}
    for span in spans:
        if span.kind != "turn":
            continue
        totals["input"] += span.tokens_in or 0
        totals["output"] += span.tokens_out or 0
        totals["cached"] += span.tokens_cache_read or 0
        totals["reasoning"] += span.tokens_reasoning or 0
    return totals


def work_totals(spans):
    """`(turns, tool_calls, tool_errors)` of one session's spans."""
    turns = sum(1 for span in spans if span.kind == "turn")
    tools = [span for span in spans if span.kind == "tool"]
    return turns, len(tools), sum(1 for span in tools if span.tool_ok is False)


def compare_work(spans, fact):
    """Whether a session's spans reproduce the store's own work counters.

    `fact` is the session fact `session_facts.read_session_facts` produced for the
    same session (`turn_count`, `tool_calls`). Every assistant message is one
    turn and every `tool` part one call in both readers, so the two must be equal
    exactly - this is one of section 13's acceptance lines, and it is the figure
    a span sum can be held to on this store.
    """
    turns, tools, _errors = work_totals(spans)
    return turns == (fact.get("turn_count") or 0) and tools == (fact.get("tool_calls") or 0)


def compare_tokens(spans, counters):
    """Whether a turn sum agrees with a token block within `TOLERANCE`.

    `counters` is any block in the store's own shape
    (`{input, output, reasoning, cache: {read}}`) or the five flat names. A
    counter the block does not carry is skipped, never read as a zero; a block
    that carries no counter at all makes the comparison `None` - "not in the
    store" is an answer, not a pass.
    """
    if not counters:
        return None
    cache = counters.get("cache") if isinstance(counters.get("cache"), dict) else {}
    wanted = {
        "input": counters.get("input"),
        "output": counters.get("output"),
        "cached": counters.get("cache_read", cache.get("read")),
        "reasoning": counters.get("reasoning"),
    }
    wanted = {name: value for name, value in wanted.items() if value is not None}
    if not wanted:
        return None
    got = turn_sum(spans)
    return all(_within(got[name], value) for name, value in wanted.items())


def token_agreement(rows):
    """`(percent, compared)` over the sessions a token comparison could reach.

    `rows` is `[(session, verdict_or_None)]`, one per session tried. A `None`
    verdict is a session the store gives no comparable counter for and is not
    counted either way - an agreement percentage must not be raised by a session
    that was never compared.
    """
    compared = [verdict for _session, verdict in rows if verdict is not None]
    if not compared:
        return None, 0
    agreed = sum(1 for verdict in compared if verdict == AGREE)
    return 100.0 * agreed / len(compared), len(compared)


def coverage(rows):
    """`(percent, sessions_with_turns, sessions)` of the turn-span coverage."""
    total = len(rows)
    if not total:
        return None, 0, 0
    with_turns = sum(1 for _session, has_turns in rows if has_turns)
    return 100.0 * with_turns / total, with_turns, total


def rate_verdict(pairs):
    """`(verdict, detail)` of the implied-cost-to-weight ratios.

    `pairs` is `[(session, implied_cost, weight)]` of the sessions that have both.
    Fewer than two comparable sessions means the CLI knows too little to compare
    and the half is `rate-not-available`; a spread wider than `RATE_SPREAD` is
    `rate-drift`. Neither fails the check - the caller prints and keeps its exit
    code, because a wrong rate is a finding and a red build on it is a silence.
    """
    ratios = [implied / weight for _session, implied, weight in pairs
              if weight and weight > 0 and implied > 0]
    if len(ratios) < 2:
        return RATE_UNAVAILABLE, "fewer than two sessions carry both a price and a weight"
    spread = max(ratios) / min(ratios) if min(ratios) > 0 else float("inf")
    verdict = RATE_DRIFT if spread > RATE_SPREAD else RATE_AGREE
    return verdict, "%d sessions, implied/weight spread %.2fx" % (len(ratios), spread)
