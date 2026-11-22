"""`telemetry/triggers.py` - when a session is worth a judge's look.

`.opencode/specs/telemetry-plane/tasks.md` task 14, requirement 6.1, design
section 9: the judge reads one *session* and costs about 0.2 RUB a run, so it
never reads every session. A session enters the review when **any** of six
named conditions holds - the ones where the numbers show a symptom and only a
reading can name the cause - plus a 10 % random sample of the rest, because a
judge that sees nothing but failures stops measuring the average.

Five decisions, and each is why this module is shaped the way it is:

* **A trigger is a predicate, and it answers with its reason.** ``TRIGGERS`` is
  a closed, ordered table of ``(name, predicate, describe)``: the predicate says
  whether it fired, ``describe`` says *what* it saw (``"40.0% of 3 tool calls
  failed (limit 5%)"``). The name is the id ``harness-agents.jsonl`` uses under
  ``judge.triggers``, so the evidence bundle and the judge read one list.
* **Several triggers fire on one session; the answer is a set.** A session that
  looped and then waited for a human fires ``tool_repeat`` *and*
  ``interventions``, and both reasons are kept: collapsing them into one name
  would hide half of why it was read.
* **A trigger with nothing to judge does not fire.** A session with no tool
  calls has no ``tool_error_rate``; a session with no price has no anomaly. The
  absence of a measurement is ``M4``'s ``null``, never a zero that would fire
  ``cost_anomaly`` on every unpriced session.
* **The sample is seeded, and the seed is the caller's.** ``random.Random(seed)``
  makes a run reproducible for a test; the same seed over the same rows decides
  the same way, and the *order* of the input never changes the draw because the
  sample is taken over the sorted session ids, not the input order.
* **The untriggered sessions are counted, never dropped.** ``select`` answers
  ``{"names": sorted(set), "reasons": {name: reason}, "triggered": [...],
  "untriggered": n, "sampled": [...]}``: ``untriggered`` is the number of quiet
  sessions the sample drew from, and ``sampled`` names the ones the draw
  actually chose, so "the sample covers what it claims" is checkable.

The layer is ``telemetry`` (`tests/test_layering.py`): stdlib only, no runtime
named, no store opened, and no transport imported - a trigger never spends a
rouble.
"""
from __future__ import annotations

import math
import random

# `docs/telemetry-plane.md` 5.1 / 9 - the owner-approved limits. They live here,
# in one place, so the trigger, a test and a screen cannot drift apart.
TOOL_ERROR_RATE_LIMIT = 0.05
TOOL_REPEAT_LIMIT = 10
# The share of the quiet remainder the judge reads, and what "rest" means here.
SAMPLE_RATE = 0.10
# A cost anomaly is measured against the other sessions *of the same stratum*:
# the same role for a dispatch, the same origin for everything else. A stratum
# with fewer rows than this has no p90 worth the name (a p90 over two rows is
# the larger of two), so no session in it is an anomaly.
P90_MIN_STRATUM = 5
P90_QUANTILE = 0.90

# The six trigger names, in the order the design lists them. `judge.triggers`
# in `harness-agents.jsonl` names them by these ids.
TRIGGER_GATE_FAILED = "gate_changes_requested"
TRIGGER_TOOL_ERRORS = "tool_error_rate"
TRIGGER_TOOL_REPEAT = "tool_repeat"
TRIGGER_COST_ANOMALY = "cost_anomaly"
TRIGGER_INTERVENTIONS = "interventions"
TRIGGER_USAGE_LIMIT = "usage_limit"

TRIGGER_NAMES = (
    TRIGGER_GATE_FAILED,
    TRIGGER_TOOL_ERRORS,
    TRIGGER_TOOL_REPEAT,
    TRIGGER_COST_ANOMALY,
    TRIGGER_INTERVENTIONS,
    TRIGGER_USAGE_LIMIT,
)

# A gate verdict recorded as a failure. Compared case- and space-insensitively,
# because the journal writes `CHANGES REQUESTED` and an older record may write
# `changes-requested`.
CHANGES_REQUESTED = "changesrequested"

# The `error_class` a provider's quota refusal lands in (`sources/logclass.py`).
USAGE_LIMIT = "usage-limit"


def _text(value):
    """A stripped string, or ``None`` for anything that is not one."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def _number(value):
    """A float from a number-like value, or ``None`` - never a zero from a gap."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _integer(value):
    """An int from an int-like value, or ``None``."""
    number = _number(value)
    return None if number is None else int(number)


def _gate_failed(fact, context):
    verdict = _text(fact.get("gate_verdict"))
    if verdict is None:
        return None
    if verdict.lower().replace("-", "").replace(" ", "") != CHANGES_REQUESTED:
        return None
    return "the gate returned %r" % (verdict,)


def _tool_error_rate(fact, context):
    """`tool_ok=0 / tool` over the session, above the approved 5 % (5.1)."""
    calls = _integer(fact.get("tool_calls"))
    errors = _integer(fact.get("tool_errors"))
    if calls is None or errors is None or calls <= 0:
        return None
    rate = errors / calls
    if rate <= TOOL_ERROR_RATE_LIMIT:
        return None
    return "%.1f%% of %d tool calls failed (limit %d%%)" % (
        rate * 100, calls, round(TOOL_ERROR_RATE_LIMIT * 100))


def _tool_repeat(fact, context):
    """The longest run of one `(tool, args)` pair - a loop past 10 calls."""
    repeat = _integer(fact.get("tool_repeat_max"))
    if repeat is None or repeat <= TOOL_REPEAT_LIMIT:
        return None
    return "%d repeats of one tool call (limit %d)" % (repeat, TOOL_REPEAT_LIMIT)


def _cost_of(fact):
    """The session's rubles: measured when priced, the estimate when it is not."""
    measured = _number(fact.get("cost_rub"))
    if measured is not None:
        return measured
    return _number(fact.get("estimate_rub"))


def _stratum(fact):
    """The comparison group: a dispatch is priced against its role, the rest
    against their origin (design section 9, trigger 4)."""
    role = _text(fact.get("role"))
    if _text(fact.get("origin")) == "dispatch" and role is not None:
        return "role:" + role
    origin = _text(fact.get("origin"))
    return "origin:" + origin if origin is not None else "origin:unknown"


def _quantile(values, share):
    """The nearest-rank quantile: the smallest value at or above `share` of the
    ordered list. No interpolation, so every answer is one of the real numbers.

    ``math.ceil`` rather than integer division: `-(-n * share // 1)` reintroduces
    a float, so for ``n=6`` and ``share=0.9`` it lands on rank 6 instead of 5 and
    the p90 becomes the maximum - a threshold nothing except the max can cross.
    """
    ordered = sorted(values)
    rank = max(1, math.ceil(len(ordered) * share))
    return ordered[min(rank, len(ordered)) - 1]


def cost_thresholds(facts):
    """`{stratum: p90}` for every stratum with enough rows to have one.

    A session priced above its stratum's p90 is an anomaly. A stratum with fewer
    than ``P90_MIN_STRATUM`` priced rows is absent from the map, which is how
    "no p90 worth the name" is spelled without inventing one. A p90 that equals
    the stratum's own maximum is absent too: on four prices plus one outlier the
    nearest rank *is* the outlier, and a threshold nothing can cross turns the
    trigger into a tautology instead of a measurement.
    """
    by_stratum = {}
    for fact in facts:
        cost = _cost_of(fact)
        if cost is not None:
            by_stratum.setdefault(_stratum(fact), []).append(cost)
    thresholds = {}
    for name, costs in by_stratum.items():
        if len(costs) < P90_MIN_STRATUM:
            continue
        p90 = _quantile(costs, P90_QUANTILE)
        if p90 < max(costs):
            thresholds[name] = p90
    return thresholds


def _cost_anomaly(fact, context):
    """Above the p90 of the session's own stratum (role for a dispatch)."""
    cost = _cost_of(fact)
    if cost is None:
        return None
    threshold = (context.get("p90") or {}).get(_stratum(fact))
    if threshold is None or cost <= threshold:
        return None
    return "%.2f RUB is above the %s p90 of %.2f RUB" % (cost, _stratum(fact), threshold)

def _interventions(fact, context):
    """A session that waited for a human: the numbers cannot say what it lacked."""
    count = _integer(fact.get("interventions"))
    if count is None or count <= 0:
        return None
    return "the agent waited for a human %d time(s)" % (count,)


def _usage_limit(fact, context):
    """The provider refused on quota: not the agent's failure, but the work is lost."""
    error_class = _text(fact.get("error_class"))
    if error_class is None or error_class.lower() != USAGE_LIMIT:
        return None
    return "the provider answered %r - the work is lost, not the agent's fault" % (
        error_class,)


# The closed table: `(name, predicate, describe)`. Each predicate takes the
# session record and the run's context (the p90 map) and answers a reason string
# or `None`; each describe is the same rule in words, for the one place that
# documents the vocabulary.
TRIGGERS = (
    (TRIGGER_GATE_FAILED, _gate_failed, "the gate returned CHANGES REQUESTED"),
    (TRIGGER_TOOL_ERRORS, _tool_error_rate,
     "tool_error_rate above 5 % of the session's tool calls"),
    (TRIGGER_TOOL_REPEAT, _tool_repeat,
     "one (tool, args) pair repeated more than 10 times"),
    (TRIGGER_COST_ANOMALY, _cost_anomaly,
     "cost or estimate above the p90 of the session's role or origin"),
    (TRIGGER_INTERVENTIONS, _interventions,
     "interventions_per_session above zero"),
    (TRIGGER_USAGE_LIMIT, _usage_limit,
     "error_class is usage-limit"),
)


def evaluate(fact, context=None):
    """Every trigger that fires on one session: ``{name: reason}``, may be empty.

    ``context`` carries ``p90`` (``cost_thresholds``) for the cost anomaly; a
    session evaluated without it simply cannot fire that one, which is the
    honest answer instead of a guess.
    """
    context = context or {}
    fired = {}
    for name, predicate, _describe in TRIGGERS:
        reason = predicate(fact or {}, context)
        if reason is not None:
            fired[name] = reason
    return fired


def _session_key(fact):
    """The stable id a sampled session is reported by."""
    return (_text(fact.get("id")) or _text(fact.get("session_id"))
            or "%s:%s" % (fact.get("runtime") or "?", fact.get("session_id") or "?"))


def select(facts, seed, sample=SAMPLE_RATE):
    """The sessions to judge: any fired trigger, plus a seeded sample of the rest.

    ``seed`` is required - there is no "random" answer here that a test could
    not reproduce. The sample is drawn over the *sorted* ids of the quiet
    sessions, so the input's order never changes the draw, and the number taken
    is ``int(len(quiet) * sample)`` - with `sample=0.1` and ten quiet sessions
    that is exactly one, and nine quiet sessions is none rather than a rounded-up
    one that would quietly double the budget.

    Returns ``{"names": [...], "reasons": {...}, "triggered": [{session, names,
    reasons}], "sampled": [id], "untriggered": n, "sample_size": n}``;
    ``untriggered`` counts the sessions the sample drew from, never a silent drop.
    """
    context = {"p90": cost_thresholds(facts)}
    triggered, quiet = [], []
    for fact in facts:
        fired = evaluate(fact, context)
        if fired:
            triggered.append({"session": _session_key(fact),
                              "names": sorted(fired),
                              "reasons": fired})
        else:
            quiet.append(fact)

    size = max(0, int(len(quiet) * sample))
    ordered = sorted(quiet, key=_session_key)
    chosen = random.Random(seed).sample(ordered, size) if size else []
    # Reported in id order: the draw is reproducible, and so is the list it
    # prints - a caller never has to sort it to compare two runs.
    sampled = sorted(_session_key(fact) for fact in chosen)

    names = sorted({name for item in triggered for name in item["names"]})
    reasons = {}
    for item in triggered:
        for name in item["names"]:
            reasons.setdefault(name, item["reasons"][name])
    return {
        "names": names,
        "reasons": reasons,
        "triggered": triggered,
        "sampled": sampled,
        "sample_size": len(sampled),
        "untriggered": len(quiet),
    }


__all__ = [
    "CHANGES_REQUESTED", "P90_MIN_STRATUM", "SAMPLE_RATE", "TOOL_ERROR_RATE_LIMIT",
    "TOOL_REPEAT_LIMIT", "TRIGGERS", "TRIGGER_NAMES", "cost_thresholds", "evaluate",
    "select",
]
