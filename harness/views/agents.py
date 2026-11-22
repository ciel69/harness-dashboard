"""`views/agents.py` - the `summary.agents` block: one row per agent, and the owner.

`.opencode/specs/telemetry-plane` task 10, requirement 5 and the design's
"Контракт KPI агента": the owner declares agents in `harness-agents.jsonl`
(`sources/agents_contract.py` reads it), and this block turns the recorded
sessions into their KPIs. Four rules decide whether a number means anything, and
each one is a decision here rather than a detail of the arithmetic:

* **Only dispatch sessions with a strong join count** (requirement 5.1). An
  interactive session is the owner working, not an agent working; mixing the two
  makes every agent look busier and slower than it is. A session whose
  `join_confidence` is below `STRONG_JOIN` - and every session without a
  dispatch id, whatever its confidence says - is removed from the sample and
  **counted** in `excluded`, so a session that fell out is visible instead of
  silently dropped.
* **A capability the runtime does not have is `"not-in-runtime"`, never `0`.**
  Kiro records no time-to-first-token, so its TTFT cell says so; a zero would
  read as "measured as zero" (P1).
* **A KPI over too few sessions is `"partial"` and says how many it had.** A
  rate over two sessions is noise with a decimal point.
* **The owner row is separate** and never merges into an agent's figures: it
  counts the interactive sessions, always labelled `estimate`.

Where the figures come from: `totalRub` and the `merged` count of the dispatch
rows are the journal's own (`ledger.py` prices the envelope, `outcome` is the
task's), so `cost_per_dispatch` priced per merged task is arithmetic over
figures the journal already keeps. `turns_per_dispatch` is the store's own
`turn_count`, and `tool_error_rate` needs the adapter's tool spans, so the
snapshot's session facts carry it as `tool_errors` - absent when no adapter read
the session, which is the capability answer, not a zero.

Read-only by construction, and it opens no file: the contract arrives off the
`Snapshot` (requirement 2.7 keeps `harness.sources` out of `views/`).
"""
from __future__ import annotations

from harness.util.numbers import percentile, round1, round2, round4
from harness.views.agents_vocab import (
    ESTIMATED, MIN_SAMPLE, NOT_CAPTURED, NOT_IN_RUNTIME, OK, OWNER, PARTIAL,
    STATE_WORDS, STRONG_JOIN, STRONG_JOIN_KINDS, UNPRICED, capability_of,
    estimated_only, supported, uncaptured_only)

# The `totalRub` key the journal row carries once `ledger.py` has normalised it,
# and the session fact's own `cost_rub` (money-rules: `cost_rub` + `cost_kind`).
COST_KEYS = ("cost_rub", "totalRub", "costRub")

# The sort of a figure the owner row carries: conversations are never measured
# in rubles (9.6, requirement 5.4 of `money-rules`), so the row says `estimate`.
OWNER_KIND = "estimate"


def _number(value):
    """A real counter as a float, or None (a bool and a string are not counters)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _stamp(row):
    """The row's own clock: a session fact's `started_at`, or the journal's parsed day.

    The two readers disagree on the name because they answer different
    questions - a session fact exists before any task saw it, a journal row is
    the dispatch - so both spellings are read here rather than one being
    guessed. A row with no clock at all cannot be placed in a window and is
    filtered out only when a window was actually asked for.
    """
    return row.get("started_at") or row.get("createdAtParsed") or ""


def _in_window(row, since, until):
    """True when `row`'s stamp falls inside `[since, until]` (each optional)."""
    stamp = _stamp(row)
    if not stamp:
        return since is None and until is None
    day = str(stamp)[:10]
    return (since is None or day >= since) and (until is None or day <= until)


def _cost(row):
    """The journal row's priced rubles, or None when the row is not priced."""
    for key in COST_KEYS:
        value = _number(row.get(key))
        if value is not None:
            return value
    return None


def _turns(row):
    """The session's turn count, or None when the store never counted one."""
    value = _number(row.get("turn_count"))
    return int(value) if value is not None else None


def _tool_errors(row):
    """`(errors, calls)` of the session's tool spans, or None when no adapter ran."""
    errors, calls = _number(row.get("tool_errors")), _number(row.get("tool_calls"))
    if errors is None or calls is None:
        return None
    return int(errors), int(calls)


def _strong(row, allow_dir_window):
    """Requirement 5.1: a dispatch session whose join is a fact, not a guess."""
    if row.get("origin") != "dispatch":
        return False
    if not str(row.get("dispatch_id") or "").strip():
        return False
    kind = row.get("join_kind")
    confidence = _number(row.get("join_confidence"))
    if kind in STRONG_JOIN_KINDS:
        return True
    if allow_dir_window and kind == "dir-window":
        return True
    return confidence is not None and confidence >= STRONG_JOIN


def _of_agent(rows, name):
    """The sessions an agent's row may count: dispatch, strong join, its own label."""
    return [row for row in rows
            if _strong(row, False) and str(row.get("agent") or "") == name]


def _capability_note(runtimes):
    """`{runtime: capability}` for the runtimes an agent is declared for."""
    return {name: capability_of(name) for name in runtimes}


def _cell_absent(state, reason, runtimes=None):
    """The one shape every "no number, and why" gap cell has: either gap."""
    cell = {"state": state, "value": None, "n": 0, "reason": reason,
            "word": STATE_WORDS[state]}
    if runtimes is not None:
        cell["runtimes"] = list(runtimes)
    return cell


def _cell_partial(n, reason):
    """The one shape every "too few sessions" cell has."""
    return {"state": PARTIAL, "value": None, "n": n, "reason": reason,
            "word": STATE_WORDS[PARTIAL]}


def _cell(value, n, unit=None, state=OK):
    """A measured cell: the number, its sample, and the unit the contract names."""
    cell = {"state": state, "value": value, "n": n, "word": STATE_WORDS[state]}
    if unit:
        cell["unit"] = unit
    return cell


def _cost_sample(rows):
    """`(prices, unpriced)` over `rows` - two samples, never one.

    A dispatch whose price the money read does not carry is not a dispatch that
    cost nothing: adding it to the sum as a `0.0` and counting it in `n` shrinks
    the average and reports an agent cheaper than it is (`telemetry-plane` P1:
    a metric with no source is `null`, never `0`). So
    the sum runs over the priced dispatches only, `n` is how many those were,
    and the unpriced ones are returned beside them to be printed next to the
    figure - a count a reader can see, not a silent shortening of the sample.

    Called with two samples, because they answer two questions: the KPI's
    average is over the **merged** dispatches (`cost_per_dispatch` is per merged
    task), while the row's coverage count is over **every** dispatch - a
    dispatch still in flight has its price, and "0 unpriced" beside five
    dispatches that carried no price would be the same lie the other way round.
    """
    prices, unpriced = [], 0
    for row in rows:
        cost = _cost(row)
        if cost is None:
            unpriced += 1
        else:
            prices.append(cost)
    return prices, unpriced


def _aggregate(kpi, sessions, merged, runtimes=()):
    """One KPI of one agent: `(value, n, unpriced)` or a state cell, never a guess.

    `runtimes` decides one thing only: whether a number computed on this run is
    an estimate. Kiro publishes its TTFT as `estimated` (no event carries a time
    to first token), so a KPI of a metric whose only answering runtime estimates
    it carries `state: "estimated"` - the number is printed, and the label
    travels with it rather than being lost in a comment.
    """
    metric = kpi.get("metric")
    agg = str(kpi.get("agg") or "mean").strip().lower()
    unit = kpi.get("unit")
    state = ESTIMATED if estimated_only(runtimes, metric) else OK
    unpriced, values = 0, []
    if metric == "cost_per_dispatch":
        values, unpriced = _cost_sample(merged)
    elif metric == "turns_per_dispatch":
        values = [turns for turns in (_turns(row) for row in sessions) if turns is not None]
        agg = "p90"
    elif metric == "tool_error_rate":
        pairs = [pair for pair in (_tool_errors(row) for row in sessions) if pair]
        calls = sum(calls for _errors, calls in pairs)
        if not calls:
            return _cell_partial(0, "no tool spans recorded"), 0, 0
        return _cell(round4(sum(errors for errors, _calls in pairs) / float(calls)),
                     len(pairs), unit), len(pairs), 0
    else:
        # A metric this block cannot compute yet (the judge's score, a claimed
        # block) is named rather than printed as a zero - and by whose gap it
        # is: a runtime that holds the stamp with no read yet is `not-captured`
        # (ours), one that has none is `not-runtime`. An `estimated` capability
        # counts as held: kiro approximates its TTFT from stamps it does have.
        if uncaptured_only(runtimes, metric) or estimated_only(runtimes, metric):
            return _cell_absent(NOT_CAPTURED, "%s: %s holds it, no read captures it yet"
                                % (metric, "/".join(runtimes) or "the runtime"),
                                runtimes), 0, 0
        return _cell_absent(NOT_IN_RUNTIME, "%s is not measured here" % (metric or "?"),
                            kpi.get("runtimes") or ()), 0, 0
    n = len(values)
    # Nothing priced in a sample that has dispatches is `unpriced`, not `partial`:
    # an average over zero prices is arithmetic over nothing.
    if not n:
        if unpriced:
            return _cell_absent(UNPRICED, "%d merged dispatch(es), none priced" % unpriced,
                                runtimes), 0, unpriced
        return _cell_partial(0, "no session carries %s" % metric), 0, 0
    if n < MIN_SAMPLE:
        return _cell_partial(n, "%d sessions, %d needed" % (n, MIN_SAMPLE)), n, unpriced
    if agg == "p90":
        value = percentile(values, 0.9)
    elif agg == "p50":
        value = percentile(values, 0.5)
    elif agg in ("sum/merged", "sum", "total"):
        value = sum(values) / n if metric == "cost_per_dispatch" else sum(values)
    else:
        value = sum(values) / n
    return _cell(round1(value) if metric == "cost_per_dispatch" else round2(value),
                 n, unit, state), n, unpriced


def _kpi_rows(agent, sessions, merged):
    """Every KPI the contract declares for one agent, in the owner's order.

    `configured` and `computed` drive the row's own "KPI частичный: 3 из 4"
    (requirement 5.2): a KPI the screen cannot show - its runtime cannot answer
    it, our read has not captured it, the sample is too small or none of it is
    priced - counts as configured and not computed. The cell's own state says
    which of those it was, so the label is about coverage and the state about
    the cause.
    """
    runtimes = agent.get("runtimes") or []
    kpis, configured, computed = [], 0, 0
    for kpi in agent.get("kpis") or []:
        metric = kpi.get("metric")
        configured += 1
        head = {"id": kpi.get("id") or metric, "target": kpi.get("target"),
                "limit": kpi.get("limit"), "unit": kpi.get("unit"),
                "direction": kpi.get("direction")}
        if uncaptured_only(runtimes, metric):
            cell = _cell_absent(NOT_CAPTURED, "%s: %s holds it, no read captures it yet"
                                % (metric, "/".join(runtimes)), runtimes)
        elif not supported(runtimes, metric):
            cell = _cell_absent(NOT_IN_RUNTIME, "%s: no runtime here records it" % metric,
                                runtimes)
        else:
            cell, _n, unpriced = _aggregate(kpi, sessions, merged, runtimes)
            if unpriced:
                cell = dict(cell, unpriced=unpriced)
        if cell["state"] not in (PARTIAL, NOT_IN_RUNTIME, NOT_CAPTURED, UNPRICED):
            computed += 1
        kpis.append(dict(head, **cell))
    return kpis, configured, computed, runtimes


def _excluded(rows, name):
    """Sessions labelled for `name` that the strong-join rule removed, by reason."""
    drop = {"interactive": 0, "weak-join": 0, "no-dispatch": 0}
    for row in rows:
        if str(row.get("agent") or "") != name:
            continue
        if row.get("origin") != "dispatch":
            drop["interactive"] += 1
        elif not str(row.get("dispatch_id") or "").strip():
            drop["no-dispatch"] += 1
        elif not _strong(row, False):
            drop["weak-join"] += 1
    drop["total"] = sum(drop[key] for key in ("interactive", "weak-join", "no-dispatch"))
    return drop


def _agent_row(agent, rows):
    """One row of the screen: the contract's agent, its sample and its KPIs."""
    name = agent["agent"]
    sessions = _of_agent(rows, name)
    merged = [row for row in sessions if row.get("outcome") == "merged"]
    kpis, configured, computed, runtimes = _kpi_rows(agent, sessions, merged)
    prices, _ = _cost_sample(merged)
    _, unpriced = _cost_sample(sessions)
    turns = [turns for turns in (_turns(row) for row in sessions) if turns is not None]
    return {
        "agent": name,
        "class": agent.get("class"),
        "runtimes": runtimes,
        "report": agent.get("report", True),
        "sessions": len(sessions),
        # `merged` is the journal's own outcome, never a second rule: a dispatch
        # counts here exactly when the ledger says `merged` (a task closed
        # without merging is `closed`, and does not count).
        "merged": len(merged),
        "dispatches": len(sessions),
        # `totalRub` and `unpriced` travel together and answer two questions: the
        # sum is over merged, priced dispatches (the KPI's own sample), the count
        # is how many of the agent's dispatches carry no price at all.
        "totalRub": round4(sum(prices)) if prices else None,
        "unpriced": unpriced,
        "turns": sum(turns) if turns else None,
        "kpis": kpis,
        "kpiPartial": {"computed": computed, "configured": configured,
                       "label": "KPI частичный: %d из %d" % (computed, configured)
                       if computed < configured else None},
        "capability": _capability_note(runtimes),
        "excluded": _excluded(rows, name),
    }


def _owner_row(rows):
    """The owner's row: interactive conversations, separate from every agent (9.6)."""
    owner = [row for row in rows if row.get("origin") == "interactive"]
    priced = [cost for cost in (_cost(row) for row in owner) if cost is not None]
    turns = [turns for turns in (_turns(row) for row in owner) if turns is not None]
    return {
        "agent": OWNER,
        "class": OWNER,
        "runtimes": sorted({str(row.get("runtime")) for row in owner
                            if row.get("runtime")}),
        "report": False,
        "sessions": len(owner),
        "merged": None,
        "dispatches": None,
        "totalRub": round4(sum(priced)) if priced else None,
        "rubKind": OWNER_KIND,
        "turns": sum(turns) if turns else None,
        "kpis": [],
        "kpiPartial": {"computed": 0, "configured": 0, "label": None},
        "capability": {},
        # The owner's own sessions are the row itself, so nothing is "excluded".
        "excluded": {"interactive": 0, "weak-join": 0, "no-dispatch": 0, "total": 0},
    }


def build_agents_block(agents, session_facts, window=None):
    """The `summary.agents` block: `{agents, owner, samples, warnings}`.

    `agents` is the contract the snapshot read (one row per declared agent),
    `session_facts` the same `{"sessions", "warnings"}` dict `summary.sessions`
    renders, and `window` an optional `{"from", "to"}` of `YYYY-MM-DD` days.

    An absent contract is an **empty block with a warning**, never an error
    (requirement 5.3): `rows` is empty, `warning` names the file, and the screen
    prints the empty state. `samples` says how many sessions were counted and
    how many were removed by the strong-join rule, so a small sample is visible
    before anybody reads a KPI.
    """
    facts = (session_facts or {}).get("sessions") or []
    since = (window or {}).get("from")
    until = (window or {}).get("to")
    rows = [fact for fact in facts if _in_window(fact, since, until)]
    declared = list(agents or [])
    warnings = []
    if not declared:
        warnings.append("agents-contract-missing")
    agents_out = [_agent_row(agent, rows) for agent in declared]
    counted = sum(row["sessions"] for row in agents_out)
    excluded = sum(row["excluded"]["total"] for row in agents_out)
    return {
        "agents": agents_out,
        "owner": _owner_row(rows),
        "count": len(agents_out),
        "samples": {"sessions": len(rows), "counted": counted, "excluded": excluded,
                    "cancelled": sum(row["dispatches"] - row["merged"]
                                     for row in agents_out),
                    "minSample": MIN_SAMPLE, "strongJoin": STRONG_JOIN},
        "window": {"from": since, "to": until},
        "warnings": warnings + list((session_facts or {}).get("warnings") or []),
    }


__all__ = ["MIN_SAMPLE", "NOT_CAPTURED", "NOT_IN_RUNTIME", "OWNER", "PARTIAL",
           "STRONG_JOIN", "UNPRICED", "build_agents_block"]
