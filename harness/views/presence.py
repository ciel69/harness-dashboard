"""`views/presence.py` - the `summary.presence` block (`agents-live` 1).

The question this block answers is "who works **now**, in which project", and it
is asked per session rather than per role: `summary.agents` is a thirty-day
aggregate of one role and cannot say what an agent is doing this minute
(`agents-live` design, D-1). The rows are the journal's own `sessions` table -
`agent`, `role`, `runtime`, `models_json`, `repo`, `spec`, `task_key`,
`last_event_at`, `liveness`, `parent_session_id` - which the `journal` read hands
over as `SELECT *` (`harness/sources/journal.py:268`, returned under `sessions`
at `:314-319`).

Three rules are the block's own, and each is stated once here:

* **Active is one rule**: `ageMinutes <= thresholdMinutes`. `liveness` is the
  journal's separate fact and is printed as it is; it never decides `active`
  (D-2, requirements 2.2 and 2.6). A second liveness rule in the renderer would
  disagree with the first on the first edit.
* **An idle row is printed as idle, not dropped for being old**: a session older
  than the threshold keeps its age instead of vanishing, because vanishing reads
  as "the agent is gone" (2.3), and a row whose `last_event_at` is unknown keeps
  `ageMinutes: null` instead of inventing zero (design, "Error handling"). The
  list itself is capped (`DEFAULT_ROW_LIMIT`): it is the head of the block's own
  order - the live sessions and the most recent ones - and a capped payload says
  so, so the panel can report a truncation instead of implying it has them all.
* **A subagent is its own row**: a non-empty `parent_session_id` marks the row
  and carries the parent's id, so `explore`/`reviewer` work is not printed as
  the productivity of whoever spawned it (D-3).

`matrix[]` is built from the rows of that one pass and from nothing else
(requirement 5.3): its `live` is the count of `active: true` under the same one
rule, so the two cannot disagree. It counts every session of the pass, not only
the `rows[]` the list prints, because a matrix cell is a count per agent x
project (`agents-live` D-5: "из них же строится матрица") and its shape is
bounded by the number of agent x project pairs - capping it would shrink the
project map for no saving at all.

Read-only by construction: `backend-structure` requirement 2.7 keeps
`harness.sources` out of `views/`, so the sessions rows arrive as plain dicts
from the caller - one `Snapshot`-shaped read, no second query.
"""
from __future__ import annotations

import json

from harness.util.timeutil import parse_ts

# The owner's threshold (requirements 2.2, design D-2): a session's last event
# no older than ten minutes is active. It answers "is the session alive", not
# `summary.stall`'s "was there a gap in a repository's occupation" - the two
# numbers must not be confused (assumption 3).
DEFAULT_THRESHOLD_MINUTES = 10

# The list's cap (owner's follow-up on the presence panel). The question is "who
# works **now**", so what the list must print is the live sessions and the most
# recent ones - not every session the journal ever recorded. `sessions` is read
# as `SELECT *` (`harness/sources/journal.py:268`), so without a cap this block's
# payload and the panel's scroll height grow with the journal's whole history,
# and no renderer-side window can fix that: the data has to be capped where it is
# produced. The cap is the head of the block's own order (`ageMinutes`) and needs
# no second rule - every active row sorts before every idle one, so "live plus
# recent" falls out of the one order, and two builds over the same input keep the
# same rows. A few hundred is a list a person can still scan; 200 keeps the panel
# honest without shipping a table nobody reads.
DEFAULT_ROW_LIMIT = 200

# The row a session outside every project directory gets, as `summary.sessions`
# prints it (requirement 5.2): a catalog session is a named line, not a gap.
CATALOG_LABEL = "(catalog)"


def build_block(sessions_rows, now, threshold_minutes=DEFAULT_THRESHOLD_MINUTES):
    """`summary.presence`: one row per session and the agent x project matrix.

    `sessions_rows` is the journal's `sessions` table as-is (the `journal`
    read's `data["sessions"]`), `now` the request clock, `threshold_minutes` the
    one definition of "active". Rows are ordered by `ageMinutes` ascending, then
    `agent`, then the session id - a determinate third key, so two refreshes of
    unchanged data cannot shuffle the list (requirement 2.7). A row with no age
    sorts last: it has no age, and putting it first would invent one.

    The list is then cut to `DEFAULT_ROW_LIMIT` rows - the head of that order,
    which is the live sessions and the most recent ones. `matrix[]` is still
    counted over the whole pass, so the project map keeps every session. When the
    cut actually dropped rows, the payload says so with three added fields -
    `truncated: true`, `rowLimit` (the cap) and `rowsTotal` (the rows the journal
    held) - and a journal under the cap carries none of them, so an uncapped
    payload is exactly the one this block has always sent (`/api/state`'s golden
    pins that shape byte for byte).
    """
    threshold = int(threshold_minutes)
    keyed = [(_sort_key(row, now, threshold), _row(row, now, threshold))
             for row in (sessions_rows or ())]
    keyed.sort(key=lambda pair: pair[0])
    ordered = [row for _, row in keyed]
    rows = ordered[:DEFAULT_ROW_LIMIT]
    block = {"thresholdMinutes": threshold, "rows": rows,
             "matrix": _matrix(ordered)}
    if len(rows) < len(ordered):
        block["truncated"] = True
        block["rowLimit"] = DEFAULT_ROW_LIMIT
        block["rowsTotal"] = len(ordered)
    return block


def _row(session, now, threshold):
    """One session as the contract's row: its facts, its age and its activity."""
    age = _age_minutes(session.get("last_event_at"), now)
    parent = _text(session.get("parent_session_id"))
    return {
        "agent": _text(session.get("agent")),
        "role": _text(session.get("role")),
        "runtime": _text(session.get("runtime")),
        "models": _models(session.get("models_json")),
        "repo": _text(session.get("repo")) or CATALOG_LABEL,
        "spec": _text(session.get("spec")),
        "taskKey": _text(session.get("task_key")),
        "ageMinutes": age,
        "active": age is not None and age <= threshold,
        # The journal's own liveness, printed as a fact: it does not move
        # `active` (requirement 2.6, design D-2).
        "liveness": _text(session.get("liveness")),
        "subagent": parent is not None,
        "parentSessionId": parent,
    }


def _sort_key(session, now, threshold):
    """`(age, agent, id)` for the order: `age` ascending, a missing one last."""
    age = _age_minutes(session.get("last_event_at"), now)
    return (age is None, age if age is not None else 0,
            _text(session.get("agent")) or "",
            str(session.get("id") or ""))


def _age_minutes(stamp, now):
    """Whole minutes between `stamp` and `now`; `None` when there is no age.

    A missing or unreadable stamp has no age at all, and a stamp ahead of `now`
    is a clock disagreement rather than "minus five minutes": both print the
    dash (design, "Error handling"), and both are inactive.
    """
    moment = parse_ts(stamp)
    if moment is None or now is None:
        return None
    minutes = int((now - moment).total_seconds() // 60)
    return minutes if minutes >= 0 else None


def _matrix(rows):
    """The agent x project cells: session count and live count per pair.

    Built from the full pass the caller already made (requirement 5.3) - every
    session in the journal, not only the rows the capped list prints - so the
    project map counts what the journal holds while the list stays a few hundred
    lines. A pair the table does not name sorts after the named ones,
    alphabetically, so two builds over the same sessions print the same cell
    order.
    """
    cells = {}
    for row in rows:
        key = (row.get("agent") or "", row.get("repo") or CATALOG_LABEL)
        cell = cells.get(key)
        if cell is None:
            cell = cells[key] = {"agent": row.get("agent"), "repo": key[1],
                                 "sessions": 0, "live": 0}
        cell["sessions"] += 1
        if row.get("active"):
            cell["live"] += 1
    return [cells[key] for key in sorted(cells)]


def _models(value):
    """A `models_json` cell as a list of model names; blank names are dropped.

    `views/kiro.py:_models` parses the same cell to a list but returns it as it
    was parsed (a bare name as a one-model list, a JSON list unchanged); this one
    goes further and trims every item, dropping the empty ones, so a row printed
    here names only the non-empty models the journal recorded.
    """
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [text for text in (_text(item) for item in value) if text]
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        parsed = value
    items = parsed if isinstance(parsed, list) else [parsed]
    return [text for text in (_text(item) for item in items) if text]


def _text(value):
    """A cell as trimmed text; `None` for an absent or empty one."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None
