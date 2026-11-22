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

# The states a cell carries instead of a number (5.2, P1).
NOT_IN_RUNTIME = "not-in-runtime"
PARTIAL = "partial"
ESTIMATED = "estimated"
OK = "ok"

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
RUNTIME_CAPABILITY = {
    "opencode": {"ttft": "none", "tokens": "direct", "tools": "direct", "turns": "direct"},
    "kiro": {"ttft": "estimated", "tokens": "none", "tools": "direct", "turns": "direct"},
    "claude": {"ttft": None, "tokens": None, "tools": None, "turns": None},
    "codex": {"ttft": None, "tokens": None, "tools": None, "turns": None},
}

# The envelope floor: a runtime nobody publishes a capability for.
NOTHING = {"ttft": None, "tokens": None, "tools": None, "turns": None}


def capability_of(runtime):
    """The capability dict a runtime publishes; an unknown runtime has nothing."""
    return RUNTIME_CAPABILITY.get(runtime) or dict(NOTHING)


def supported(runtimes, metric):
    """True when at least one declared runtime can answer `metric` at all."""
    need = METRIC_CAPABILITY.get(metric)
    if need is None:
        return True
    return any(capability_of(name).get(need) not in (None, "none") for name in runtimes)


def estimated_only(runtimes, metric):
    """True when every runtime that can answer `metric` only approximates it."""
    need = METRIC_CAPABILITY.get(metric)
    if need is None:
        return False
    answers = [capability_of(name).get(need) for name in runtimes]
    answers = [value for value in answers if value not in (None, "none")]
    return bool(answers) and all(value == ESTIMATED for value in answers)


__all__ = ["ESTIMATED", "METRIC_CAPABILITY", "MIN_SAMPLE", "NOT_IN_RUNTIME", "OK",
           "OWNER", "PARTIAL", "STRONG_JOIN", "STRONG_JOIN_KINDS", "capability_of",
           "estimated_only", "supported"]
