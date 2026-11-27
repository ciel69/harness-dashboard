"""`views/agents_window.py` - the window and the journal's indices for `summary.agents`.

Two rules of the section, split out of `views/agents.py` for the 400-line budget:

* **the window** (requirement 1.7): one stamp rule places a dispatch, a session
  fact or a gate in the thirty-day window, and every source is cut by it the
  same way - a gate is evidence about work in that window;
* **the journal's shape**: a `dispatches` row's `role` is only how the process
  was started (`work`, `gate:routine`), its `agent` is the profile name - the
  role of the section; a `gates` row has no role column at all and is attributed
  through the task it judged; and `merged` is the journal's task status, never a
  dispatch's own status.
"""
from __future__ import annotations

from harness.util.timeutil import parse_ts


def in_window(stamp, since, moment=None):
    """True when `stamp` is inside `[since, moment]`; an unknown stamp is out."""
    when = parse_ts(stamp)
    if when is None:
        return False
    return when >= since and (moment is None or when <= moment)


def row_stamp(row):
    """The stamp a dispatch, a session row, a session fact or a gate is placed by.

    A session fact carried `startedAt` when it had one, and the store's
    `last_event_at` - its newest turn - is what places it otherwise.
    """
    return (row.get("started_at") or row.get("startedAt")
            or row.get("last_event_at") or row.get("finished_at"))


def dispatch_index(rows, since):
    """`{role: [dispatch row, ...]}` for the dispatches the window holds."""
    out = {}
    for row in rows:
        role = text(row.get("agent"))
        if not role or not in_window(row_stamp(row), since):
            continue
        out.setdefault(role, []).append(row)
    return out


def task_roles(rows):
    """`{task_key: agent}`: the profile a task was worked as, from its dispatches.

    A `role == "work"` row is the task's real worker and outweighs a gate's own
    reviewer row (`gate:routine`) for the same task.
    """
    out, worker = {}, set()
    for row in rows:
        key, agent = row.get("task_key"), text(row.get("agent"))
        if not key or not agent:
            continue
        if str(row.get("role") or "").strip().lower() == "work" and key not in worker:
            worker.add(key)
            out[key] = agent
        elif key not in worker:
            out.setdefault(key, agent)
    return out


def gate_index(state, by_task, since):
    """`{role: [gate row, ...]}`: the window's gates, by the task they judged.

    A `gates` row has no role column; `task_key` joins the role through the
    dispatches that worked the task (`task_roles`). A gate whose task worked
    nobody, or which sits outside the window, names no role.
    """
    out = {}
    for row in (state or {}).get("gates") or ():
        role = by_task.get(row.get("task_key"))
        if role and in_window(row_stamp(row), since):
            out.setdefault(role, []).append(row)
    return out


def merged_tasks(tasks):
    """The keys of the journal's tasks whose status is `merged` (`state["tasks"]`).

    `merged` is a task count, never a dispatch one: a dispatch's status is how
    the process ended (`exited`, `crashed`, `unknown`), so it is never `merged`.
    """
    return {row.get("key") for row in tasks
            if str(row.get("status") or "").strip().lower() == "merged"}


def text(value):
    """A stripped non-empty string, or `None`."""
    return value.strip() or None if isinstance(value, str) else None
