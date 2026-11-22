"""`views/efficiency_matrix.py` - the agent x project matrix and each cell's sessions.

`.opencode/specs/telemetry-plane` task 12. `views/efficiency.build_efficiency_block`
is merged and gated and answers per agent (pooled) and per project; this module
adds the one thing the Agents screen's "by project" mode needs and the block does
not carry: **one cell per (agent, project)** with its own score and price, the
**Всего** row and column, the owner's row, and the sessions behind every cell.

It does no efficiency arithmetic of its own. A cell is scored by the block's own
`_score`, priced by its `_per_merge` and `groups_view.total`, over the members
`groups_view.group` returns - so a cell, a pooled agent row and a day are
counted by one rule, and the "суммарно" view and the matrix cannot disagree.

Three rules the shape enforces rather than the screen:

* **An absent pair is absent.** `cells[agent]` has a key only for the projects
  the agent worked in; a missing key is the screen's dash, never a `0 %`.
* **A total says whether it closes.** Every Всего entry carries `residual`: its
  own pooled rubles minus the sum of the cells it summarises, `0.0` when they
  agree. Rounding a pool and rounding its parts can differ by a penny; that
  penny is named, not hidden.
* **The owner is a row of its own.** The owner's work never enters an agent
  cell, a total, or any score; `owner` carries its money and sessions per
  project, `owner.total` is the block's own `other` row.

Sessions are capped per cell (`SESSION_CAP`, newest first) with the real count
beside them, so a busy pair costs a bounded payload and the screen can say
"shown N of M" instead of pretending the list is whole.
"""
from __future__ import annotations

from harness.util.numbers import round4
from harness.views import efficiency as eff
from harness.views import efficiency_groups as groups_view
from harness.views.activity_buckets import MIN_WORK_SAMPLE

SESSION_CAP = 25


def _session(row):
    """One member of a pair, as the sessions list prints it."""
    return {
        "id": row.get("id") or row.get("key"),
        "kind": "session" if row.get("session_id") else "task",
        "title": row.get("purpose") or row.get("title") or row.get("key"),
        "at": groups_view.stamp(row) or None,
        "origin": row.get("origin"),
        "outcome": row.get("outcome"),
        "rub": groups_view.rub(row),
        "rubKind": row.get("cost_kind")
        or ("measured" if (row.get("costReported") or 0) > 0 else eff.ESTIMATE),
    }


def _sessions(members):
    """`(list, count)`: the newest `SESSION_CAP` members and how many there are."""
    ordered = sorted(members, key=groups_view.stamp, reverse=True)
    return [_session(row) for row in ordered[:SESSION_CAP]], len(ordered)


def _cell(members, scored=True, sessions=False):
    """One cell: the block's own score and price over `members`.

    Only a cell a click can open carries its `sessions`; a total is a sum, and
    shipping its whole list again would triple the payload for nothing.
    """
    spent = groups_view.total(members)
    cell = {
        "tasks": len(members),
        "merged": sum(1 for row in members if row.get("outcome") == "merged"),
        "spendRub": spent[0],
        "rubKind": spent[1],
    }
    if sessions:
        cell["sessions"], cell["sessionsTotal"] = _sessions(members)
    if scored:
        score, _factors, tasks = eff._score(members)
        per_merge, per_merge_kind = eff._per_merge(members, spent)
        cell.update({"effScore": score,
                     "effSample": {"tasks": tasks, "needed": MIN_WORK_SAMPLE},
                     "rubPerMerge": per_merge, "rubPerMergeKind": per_merge_kind})
    return cell


def _with_residual(cell, parts):
    """`cell` plus `residual`: its rubles minus the sum of the `parts` it totals."""
    placed = sum(part["spendRub"] or 0.0 for part in parts)
    own = cell["spendRub"]
    cell["residual"] = 0.0 if own is None and not placed else round4((own or 0.0) - placed)
    return cell


def build_matrix(facts, rows, window, block):
    """The `matrix` member: agents down, projects across, totals and the owner."""
    grouped, other = groups_view.group(facts, list(rows or ()), window)
    agents = sorted({agent for _project, agent in grouped})
    projects = [entry["project"] for entry in block["projects"]]
    cells, by_project, by_agent = {}, {}, {}
    for (project, agent), members in grouped.items():
        cells.setdefault(agent, {})[project] = _cell(members, sessions=True)
        by_project.setdefault(project, []).extend(members)
        by_agent.setdefault(agent, []).extend(members)
    total_row = {project: _with_residual(
        _cell(members), [cells[agent][project] for agent in agents
                         if project in cells[agent]])
        for project, members in by_project.items()}
    total_col = {agent: _with_residual(_cell(members), list(cells[agent].values()))
                 for agent, members in by_agent.items()}
    everything = [row for members in grouped.values() for row in members]
    grand = _with_residual(_cell(everything), list(total_row.values())) if everything else None
    owner_cells = {}
    for row in other:
        owner_cells.setdefault(row.get("repo") or groups_view.UNKNOWN_REPO, []).append(row)
    return {
        "version": eff.VERSION,
        "agents": agents,
        "projects": projects,
        "cells": cells,
        "totalRow": total_row,
        "totalCol": total_col,
        "grand": grand,
        "owner": {"cells": {project: _cell(members, scored=False, sessions=True)
                            for project, members in owner_cells.items()},
                  "total": block["other"]},
        "residual": block["residual"],
    }


def build_efficiency_view(session_facts, rows=(), window=None, spans=(),
                          log_report=None):
    """`summary.efficiency`: the merged block, plus `matrix` for the by-project mode.

    `spans` are the journal's span rows; they reach the block's v2 half and the
    matrix does not use them (a cell is v1's score, by definition), so the v2
    reading and the v1 rows keep one window and one sample. `log_report` is the
    merged runtime log (`sources/logs.collect`) - the source `retry` names - and
    it is handed to the block too: without it that friction is always unmeasured
    on live data (`summary.py` passes `snapshot.logs`).
    """
    block = eff.build_efficiency_block(session_facts, rows, window, spans,
                                       log_report)
    if isinstance(window, dict):
        window = ((window or {}).get("from"), (window or {}).get("to"))
    facts = (session_facts or {}).get("sessions") or []
    block["matrix"] = build_matrix(facts, rows, window or (None, None), block)
    return block
