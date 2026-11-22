"""`views/efficiency_groups.py` - who a row belongs to, and what money it carries.

Split out of `views/efficiency.py` for the module budget
(`tests/test_module_budget.py`, 400 lines); the seam is real as well - this
module answers *"which group is this row in, and what does it cost"*, the block
answers *"what do we print for that group"*.

Grouping follows task 10's rule, restated here because the block and the Agents
screen must not disagree about who an agent's session is: only an
`origin = dispatch` session with a dispatch id and a strong join is an agent's.
Everything else - the owner's interactive work, unattributed sessions, weak
joins - is one remainder group, so no row is dropped and the sums close.

Money is read one key at a time (`costRub`, `cost_rub`) and labelled
`measured` / `estimate` / `unpriced` (`docs/money-rules.md` M7: an estimate never
takes the place of a measured figure, and an absent price is not a zero).

Read-only, imports `util`, the frictions' own vocabulary and `views.agents`'
`COST_KEYS` - one spelling of the price keys for the whole views layer.
"""
from __future__ import annotations

from harness.util.numbers import round4
from harness.views.agents import COST_KEYS
from harness.views.agents_vocab import STRONG_JOIN, STRONG_JOIN_KINDS

# The three sorts a group's rubles may carry (M7).
MEASURED = "measured"
ESTIMATE = "estimate"
UNPRICED = "unpriced"

# The row name for a session no project could be read off.
UNKNOWN_REPO = "(unknown)"


def number(value):
    """A real counter as a float, or None (a bool and a string are not counters)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def cost(row):
    """The row's priced rubles, or None when the row carries no price at all."""
    for key in COST_KEYS:
        value = number(row.get(key))
        if value is not None:
            return value
    return None


def rub(row):
    """The row's rubles in the money block's own reading, or None when unpriced.

    A ledger row is priced when `costReported > 0`, and it then speaks in
    `costRub`; a session fact may carry only `cost_rub`. Both spellings are read
    here so the sum and the label can never disagree about a row.
    """
    if (row.get("costReported") or 0) > 0 and number(row.get("costRub")) is not None:
        return number(row.get("costRub"))
    return cost(row)


def stamp(row):
    """The row's own clock: a session fact's `started_at`, or the journal's day."""
    return row.get("started_at") or row.get("createdAtParsed") or ""


def in_window(row, since, until):
    """True when `row`'s stamp falls inside `[since, until]` (each optional, YYYY-MM-DD)."""
    day = str(stamp(row))[:10]
    if not day:
        return since is None and until is None
    return (since is None or day >= since) and (until is None or day <= until)


def strong(row):
    """Task 10's rule: a dispatch session whose join is a fact, not a guess."""
    if row.get("origin") != "dispatch":
        return False
    if not str(row.get("dispatch_id") or "").strip():
        return False
    kind = row.get("join_kind")
    confidence = number(row.get("join_confidence"))
    if kind in STRONG_JOIN_KINDS:
        return True
    return confidence is not None and confidence >= STRONG_JOIN


def group(facts, rows, window):
    """`({(project, agent): [rows]}, other_rows)` for one window.

    An agent group takes the strong dispatch sessions; everything else falls to
    `other`, which is returned as a plain list so the block puts it in one row.
    A journal row is added to the group named by its own `repo` and `agent`; a
    row that names no agent is `other`.
    """
    since, until = window
    groups, other = {}, []
    for fact in facts:
        if not in_window(fact, since, until):
            continue
        agent = str(fact.get("agent") or "").strip()
        if not agent or not strong(fact):
            other.append(fact)
            continue
        groups.setdefault((fact.get("repo") or UNKNOWN_REPO, agent), []).append(fact)
    for row in rows:
        if not in_window(row, since, until):
            continue
        agent = str(row.get("agent") or "").strip()
        if not agent:
            other.append(row)
            continue
        groups.setdefault((row.get("repo") or UNKNOWN_REPO, agent), []).append(row)
    return groups, other


def kind_of(rows):
    """`measured` / `estimate` / `unpriced` for one group's rubles.

    A group with no price at all is `unpriced` (a zero would be a lie); a group
    whose every priced row is `costReported > 0` is `measured`; anything else is
    an `estimate`, the weakest claim its own sample supports.
    """
    priced = [(row, rub(row)) for row in rows if rub(row) is not None]
    if not priced:
        return UNPRICED
    if all((row.get("costReported") or 0) > 0 for row, _amount in priced):
        return MEASURED
    return ESTIMATE


def total(rows):
    """`(rubles, kind)` of one group: `None` rubles when nothing is priced.

    An **empty** group is not an unpriced one: it contributes `(0.0, measured)`
    so a block with only agent groups is not dragged to `unpriced` by the empty
    remainder row.
    """
    rows = list(rows)
    if not rows:
        return 0.0, MEASURED
    amounts = [amount for amount in (rub(row) for row in rows) if amount is not None]
    if not amounts:
        return None, UNPRICED
    return round4(sum(amounts)), kind_of(rows)


__all__ = ["ESTIMATE", "MEASURED", "UNKNOWN_REPO", "UNPRICED", "cost", "group",
           "in_window", "kind_of", "number", "rub", "stamp", "strong", "total"]
