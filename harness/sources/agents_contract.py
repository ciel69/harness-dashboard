"""`sources/agents_contract.py` - who an agent is: `harness-agents.jsonl`, read only.

`docs/telemetry-plane.md` section 6 and `.opencode/specs/telemetry-plane/design.md`
("Контракт KPI агента"): the owner writes one line per agent into
`~/.config/opencode/state/harness-agents.jsonl`, and the dashboard only reads it.
A row is:

    {"agent": "backend", "class": "worker", "runtimes": ["opencode", "kiro"],
     "report": true,
     "kpis": [{"id": "cost_per_merged", "metric": "cost_per_dispatch",
               "agg": "sum/merged", "target": 40, "limit": 60, "unit": "RUB",
               "direction": "lower"}, ...]}

Requirement 5.3: an agent the file does not name has no KPI at all, so this
module never invents one - it answers the rows the file holds and nothing more.
The file is **optional**: no file is an empty block with a warning, never an
error (an owner machine before the first contract line is a normal state).

Three decisions are made here rather than left to a caller:

* **A row without a name is not an agent.** A line with no `agent` string (or a
  line that is not a JSON object) is a warning naming the line number, dropped -
  a nameless row would otherwise aggregate the sessions of every agent at once.
* **`report` defaults to true.** Requirement 5.4 reads `"report": false` as "this
  agent produces no `METRICS:` block, so its absence is not a defect"; the
  absence of the key means the block is required, which is the owner's ruling
  (20.11.2026), so the default is the strict one.
* **`kpis` is a list of dicts and nothing else.** A row whose `kpis` is missing
  keeps an empty list: an agent with no metrics declared is visible with its
  session counts and no KPI cell, rather than a made-up set.

Read-only by construction: one `SourceCache.read_jsonl` (`open(..., "r")`).
"""
from __future__ import annotations

from harness.sources.base import SourceResult

# The contract file's name inside the state directory, beside `harness-rules.jsonl`.
AGENTS_FILE = "harness-agents.jsonl"

# Requirement 5.3: the one warning an absent file produces. Not an error: the
# owner has not written a contract yet, and the screen says so instead of failing.
AGENTS_MISSING = "agents-contract-missing"

# The one row field a contract entry cannot be without.
AGENT_KEY = "agent"


def _text(value):
    """A stripped non-empty string, or None."""
    return value.strip() or None if isinstance(value, str) else None


def _kpis(value):
    """The agent's KPI rows: every dict of the list, everything else dropped."""
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, dict)]


def _runtimes(value):
    """The runtimes an agent is declared for, in the owner's own spelling."""
    if not isinstance(value, list):
        return []
    return [name for name in (_text(item) for item in value) if name]


def load_agents(cache, path):
    """`SourceResult(data=[agent row, ...], problems, present)` - one row per agent.

    Each data row is `{agent, class, runtimes, report, kpis}`; `class` and the
    KPI fields are kept as the owner wrote them, because the block that renders
    them prints the contract rather than re-reading it.
    """
    raw = cache.read_jsonl(path)
    if raw is None:
        return SourceResult(data=[], problems=[], present=False)
    agents, seen, problems = [], set(), []
    for index, row in enumerate(raw, 1):
        name = _text(row.get(AGENT_KEY))
        if name is None:
            problems.append("agents-contract-row-%d: agent %d: missing agent" % (index, index))
            continue
        if name in seen:
            problems.append("agents-contract-row-%d: agent %d: duplicate %s"
                            % (index, index, name))
            continue
        seen.add(name)
        agents.append({
            "agent": name,
            "class": _text(row.get("class")),
            "runtimes": _runtimes(row.get("runtimes")),
            # The owner's ruling: the block is required unless the row says not.
            "report": row.get("report") is not False,
            "kpis": _kpis(row.get("kpis")),
        })
    return SourceResult(data=agents, problems=problems, present=True)


__all__ = ["AGENTS_FILE", "AGENTS_MISSING", "load_agents"]
