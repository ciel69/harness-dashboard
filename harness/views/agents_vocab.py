"""`views/agents_vocab.py` - the KPI vocabulary of the Agents screen (tp-10a).

Split out of `views/agents.py` for one mechanical reason: the module budget
(`tests/test_module_budget.py`) is 400 lines, and the block's arithmetic plus the
capability matrix do not fit. The seam is real as well - this module holds *what
a cell can say*, the block holds *what a cell says*.

The capability matrix is the one non-obvious half. `views/` may not reach the
adapters (requirement 2.7), so the runtimes' `capability` dicts are restated
here: a runtime absent from `RUNTIME_CAPABILITY` is treated as publishing
nothing, which is the `envelope` floor (P1: `not-in-runtime`, never `0`).

Read-only by construction: two tables and their names, no import but stdlib.
"""

# Requirement 5.1: the two join steps a metric may be computed on. `dir-window`
# (0.8) and below are guesses about which task a session belonged to, so an
# agent's KPI is not computed on them unless the confidence itself says a fact.
STRONG_JOIN_KINDS = ("session-id", "hook")
STRONG_JOIN = 0.9

# The sample a KPI needs before its number stops being noise (requirement 5.2).
MIN_SAMPLE = 5

# The states a cell carries instead of a number (5.2, P1). They are five, and
# the screen needs five different sentences - two pairs of them used to share a
# word (tp-10a, round three):
#
# * `not-runtime` - the runtime cannot answer this at all (Kiro records no
#   TTFT: no event carries the stamp). Nothing the dashboard does will change it.
# * `not-captured` - the dashboard has not built the read yet (no adapter fills
#   `ttft_ms` as a span). It is our gap, not the runtime's, and it closes when
#   the read ships.
# * `unpriced` - the sample exists but no dispatch in it carries a price, so an
#   average would be arithmetic over nothing. Its `n` is the unpriced count.
# * `partial` - the sample is real and priced, but under `MIN_SAMPLE`.
# * `ok` / `estimated` - a number, measured or approximated by its runtime.
NOT_IN_RUNTIME = "not-runtime"
NOT_CAPTURED = "not-captured"
UNPRICED = "unpriced"
PARTIAL = "partial"
ESTIMATED = "estimated"
OK = "ok"

# The one word each state prints, so `tp-10b` renders the state and never
# invents a sentence of its own. English here, like every payload string.
STATE_WORDS = {
    OK: "measured",
    ESTIMATED: "estimated",
    PARTIAL: "partial sample",
    UNPRICED: "unpriced",
    NOT_CAPTURED: "not captured yet",
    NOT_IN_RUNTIME: "not in runtime",
}

# The owner's row: not an agent, a subject of accounting of its own (9.6).
OWNER = "owner"

# The capability a metric needs in a runtime's `capability` dict, by metric name.
# A metric not named here is computed from the journal or the session row and
# needs no adapter.
METRIC_CAPABILITY = {
    "turns_per_dispatch": "turns",
    "tool_error_rate": "tools",
    "ttft_p90": "ttft",
    "token_counts": "tokens",
}

# What each runtime publishes (telemetry-plane section 4). `none` and an absent
# entry are a missing capability; `direct` is a number; `estimated` is a number
# the runtime approximates (kiro's TTFT) and the cell is labelled `estimated`.
# `claude`/`codex` are the deferred stubs whose `probe()` says `available: false`.
#
# OpenCode's TTFT is `captured` (tp-10a, round three): the store's turns carry
# `time.firstToken` (`tests/fixtures/opencode_store.assistant`), so the runtime
# does hold the stamp - what is missing is the read that turns it into spans, and
# that is `not-captured`, never "the runtime cannot". Kiro's stays `estimated`:
# it is derived from message stamps rather than read from a token event, so the
# runtime holds it too and only the read is missing.
RUNTIME_CAPABILITY = {
    "opencode": {"ttft": "captured", "tokens": "direct", "tools": "direct",
                 "turns": "direct"},
    "kiro": {"ttft": "estimated", "tokens": "none", "tools": "direct", "turns": "direct"},
    "claude": {"ttft": None, "tokens": None, "tools": None, "turns": None},
    "codex": {"ttft": None, "tokens": None, "tools": None, "turns": None},
}

# The envelope floor: a runtime nobody publishes a capability for.
NOTHING = {"ttft": None, "tokens": None, "tools": None, "turns": None}

# A capability whose value means "the runtime holds the stamp, no read reads it".
CAPTURED = "captured"


def capability_of(runtime):
    """The capability dict a runtime publishes; an unknown runtime has nothing."""
    return RUNTIME_CAPABILITY.get(runtime) or dict(NOTHING)


def supported(runtimes, metric):
    """True when at least one declared runtime can answer `metric` at all."""
    need = METRIC_CAPABILITY.get(metric)
    if need is None:
        return True
    return any(capability_of(name).get(need) not in (None, "none") for name in runtimes)


def uncaptured_only(runtimes, metric):
    """True when every runtime that holds `metric` needs a read we have not built.

    `captured` is not "the runtime cannot" - it is "we have not read it yet" - so
    the cell that meets it says `not-captured` and not `not-runtime`.
    """
    need = METRIC_CAPABILITY.get(metric)
    if need is None:
        return False
    answers = [capability_of(name).get(need) for name in runtimes]
    answers = [value for value in answers if value not in (None, "none")]
    return bool(answers) and all(value == CAPTURED for value in answers)


def estimated_only(runtimes, metric):
    """True when every runtime that can answer `metric` only approximates it."""
    need = METRIC_CAPABILITY.get(metric)
    if need is None:
        return False
    answers = [capability_of(name).get(need) for name in runtimes]
    answers = [value for value in answers if value not in (None, "none")]
    return bool(answers) and all(value == ESTIMATED for value in answers)


__all__ = ["CAPTURED", "ESTIMATED", "METRIC_CAPABILITY", "MIN_SAMPLE",
           "NOT_CAPTURED", "NOT_IN_RUNTIME", "OK", "OWNER", "PARTIAL", "STATE_WORDS",
           "STRONG_JOIN", "STRONG_JOIN_KINDS", "UNPRICED", "capability_of",
           "estimated_only", "supported", "uncaptured_only"]
