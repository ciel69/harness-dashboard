"""`sources/telemetry.py` - the two reconciliations telemetry-plane 6 asks for.

`docs/telemetry-plane.md` section 1.4 says the span token sum must agree with the
store's own counters and that a difference is an adapter defect; section 13 (P1)
names the figures. This module is that comparison as arithmetic, so it is testable
without a 15 GB store, and `scripts/harness-telemetry-check.py` is the one caller
that hands it `ccusage`.

**The comparison is two, because it has two owners** (tp-6 round three, conductor
measurement of 22 Nov 2026):

* **`token-drift` - fatal, exit 1.** The sum of a session's `turn` spans against
  the sum of *that session's own usage rows*, both built from **one** read of the
  transcript. One turn span is one assistant message carrying that message's
  `tokens` block, so the four counters (`input`, `output`, `cache_read`,
  `reasoning`) are equal by construction and the comparison is an equality, not a
  percentage. It fires when the adapter drops or duplicates a row, and the fix is
  then in the adapter. This is the adapter's **internal consistency**, not a
  verification of the store against anything.
* **`store-token-gap` - printed, exit 0.** Where the store's materialised
  `session_v2.tokens_*` column disagrees with the sum of its own message rows, the
  session and the two figures are named. This is a finding about OpenCode's
  storage, never about the adapter: two independent measurements of the same
  store, minutes apart, disagreed by 743 sessions (1 328 exact in one, 2 071 in
  the other), so the column is not a reproducible oracle and a check that failed
  on it would fail for a reason no code here can fix.

The old code compared the span sum against the column and folded the answer into
one fatal verdict, which made it fatal for something the adapter cannot control
and silent about the thing it can. Split, each half has one owner.

Three smaller decisions:

* **`token-drift` is an exact equality, per counter, with no tolerance.** The
  caller reads the transcript **once** and builds both sides from that one read
  (`transcript.read_transcript` -> `per_turn_counters` yields the rows in
  `time_created` order, and the spans are built from the same list), so the two
  sides cannot see two snapshots and an exact comparison cannot be tuned. The
  only tolerance left in this module is `store-token-gap`'s, over a column the
  adapter does not own.
* **`rate-drift` never fails the check.** A rate difference is a finding. A check
  that went red on it would be switched off within a week, and then the fatal
  half would stop being read too (the task's own words).
* **Nothing is summed by a second reader.** `row_token_sum` reads the counters
  `transcript.per_turn_counters` already decodes, so a span and a row sum cannot
  disagree about which rows exist.

Read-only by construction: no file, no connection, no import but stdlib.
"""
from __future__ import annotations

# The runtime this task reconciles; the one adapter whose raw data is here.
RUNTIME = "opencode"

# The verdicts of the two token comparisons. The first is fatal, the second is a
# finding: `store-token-gap` describes OpenCode's storage, not this adapter.
AGREE = "agree"
TOKEN_DRIFT = "token-drift"
STORE_GAP = "store-token-gap"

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

# The relative difference a **store-token-gap** comparison forgives: the column
# is OpenCode's own storage, not this module's, and two independent measurements
# of the same store minutes apart disagreed by 743 sessions. It is the original
# measurement's 2 % bar (`docs/telemetry-plane.md` 8.5) and is not moved to make
# a number green. `token-drift` does not use it - see `spans_cover_rows`.
TOLERANCE = TOKEN_AGREEMENT_TOLERANCE = 0.02

# The four counters a turn sum reports, under the store's own per-message names.
COUNTERS = ("input", "output", "cached", "reasoning")


def _within(implied, recorded):
    """True when `implied` is within `TOLERANCE` of `recorded` (zero-aware)."""
    if implied is None or recorded is None:
        return False
    if recorded == 0:
        return implied == 0
    return abs(implied - recorded) <= abs(recorded) * TOLERANCE


def turn_sum(spans):
    """The four counters summed over a session's `turn` spans, missing counted as 0."""
    totals = {name: 0 for name in COUNTERS}
    for span in spans:
        if span.kind != "turn":
            continue
        totals["input"] += span.tokens_in or 0
        totals["output"] += span.tokens_out or 0
        totals["cached"] += span.tokens_cache_read or 0
        totals["reasoning"] += span.tokens_reasoning or 0
    return totals


def row_token_sum(rows):
    """The four counters summed over usage rows, in `turn_sum`'s shape.

    `rows` are `(row, entry, counters)` exactly as `transcript.per_turn_counters`
    yields them - the counter names are the store's own, so the cache counter
    arrives as `cache_read` and is reported as `cached` here, the name
    `turn_sum` uses. A row whose counters are `{}` (no `tokens` block) contributes
    nothing, and a counter the block omits is skipped rather than read as zero.
    One reader for both sides is the point: a span sum and a row sum can never
    disagree about which rows exist.
    """
    totals = {name: 0 for name in COUNTERS}
    for _row, _entry, counters in rows:
        totals["input"] += counters.get("input") or 0
        totals["output"] += counters.get("output") or 0
        totals["cached"] += (counters.get("cache_read") or counters.get("cached") or 0)
        totals["reasoning"] += counters.get("reasoning") or 0
    return totals


def work_totals(spans):
    """`(turns, tool_calls, tool_errors)` of one session's spans."""
    turns = sum(1 for span in spans if span.kind == "turn")
    tools = [span for span in spans if span.kind == "tool"]
    return turns, len(tools), sum(1 for tool in tools if tool.tool_ok is False)


def compare_work(spans, fact):
    """Whether a session's spans reproduce the store's own work counters.

    `fact` is the session fact `session_facts.read_session_facts` produced for the
    same session (`turn_count`, `tool_calls`). Every assistant message is one
    turn and every `tool` part one call in both readers, so the two must be equal
    exactly - this is one of section 13's acceptance lines, and it is the figure
    a span count can be held to on this store.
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

    This is the arithmetic behind **both** comparisons: the caller chooses what it
    puts in `counters` - the session's own rows for `token-drift`, the store's
    materialised column for `store-token-gap` - and `compare_tokens` has no view
    of which one it was handed, so neither comparison can borrow the other's
    verdict.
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
    counted either way - a count of agreements must not be raised by a session
    that was never compared.
    """
    compared = [verdict for _session, verdict in rows if verdict is not None]
    if not compared:
        return None, 0
    agreed = sum(1 for verdict in compared if verdict == AGREE)
    return 100.0 * agreed / len(compared), len(compared)


def spans_cover_rows(span_total, row_total):
    """True when a span sum equals its rows on one counter - an exact equality.

    Both totals are built from **one** read of the transcript (the caller reads
    the rows once, builds the spans from those rows and sums the same rows), so
    there is no second snapshot to forgive and no tolerance to tune: the two
    numbers are equal or the adapter dropped / duplicated a row. The former
    `max(2 % * row_total, one_turn)` allowance is gone, because it let a whole
    heavy turn's `cache_read` excuse a lost `input` on every other counter.

    `None` on either side is "not comparable" and is False - the caller decides
    whether a session with no counters is comparable at all. Zero on both sides
    is a real agreement (`0 == 0`).
    """
    if span_total is None or row_total is None:
        return False
    return span_total == row_total


def store_gaps(rows):
    """`[(session, ahead_by_counter, behind_by_counter)]` of the store's own column.

    `rows` is `[(session, span_sum, column_sum_or_None)]`: the span sum and the
    materialised column sum for one session - both the store's own rows, so this
    is the one comparison where the store is judged against itself.

    **Both directions are reported.** `ahead` is a counter where the column is
    beyond its rows by more than `TOLERANCE` (a row the store counted and did not
    keep); `behind` is a counter where the column is short of its rows (a total
    that lagged a write, or rows the column never counted). A session is listed
    when either direction has a counter; a `None` column is not comparable and a
    `None` counter is skipped, never read as zero.
    """
    out = []
    for session, got, wanted in rows:
        if not wanted:
            continue
        ahead, behind = {}, {}
        for name in COUNTERS:
            if wanted.get(name) is None:
                continue
            difference = (wanted[name] or 0) - (got.get(name) or 0)
            if difference > 0 and not _within(got.get(name), wanted[name]):
                ahead[name] = difference
            elif difference < 0 and not _within(got.get(name), wanted[name]):
                behind[name] = -difference
        if ahead or behind:
            out.append((session, ahead, behind))
    return out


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
