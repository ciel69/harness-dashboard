"""`sources/session_rows.py` - the session facts the ingest already materialised.

The cost this module removes, measured on the owner's machine 2026-12-01: the
store derivation (`sessions.read_session_facts` over `opencode.db`) reads 189 084
`session_message` rows - 785.8 MB of `data` - inside the thirty-day window and
decodes every one of them in Python: 5.458 s for 2 742 sessions. SQL aggregation
cannot reach the 1.5 s the Agents tab needs either (`json_each` over `$.content`
is 3.0 s on its own, and `tool_errors` per session is consumed by the page).

The ingest has already paid that cost once per session and written the answer
into `harness.db`'s `sessions` table (`journal_writer`). Reading that table back
is 0.030-0.056 s for the whole history - so the page serves the materialised
facts instead of re-deriving them. `sessions.read_session_facts` keeps the store
derivation as its fallback, because the ingest itself calls that reader with
`window_days=None` to *discover* sessions: a reader that served the ingest its
own table could never learn about a new session.

Three rules of the fallback path are kept, one of them cannot be, and the table
adds one signal of its own:

* **the mapping is the fact contract's**, one column per key (`turns` ->
  `turn_count`, `models_json` -> `models`, the last name of that list ->
  `model`), so a row answers exactly the dict the store derivation answers;
* **the window cuts on the start** (`started_at`, the materialised
  `time_created`), and a row without a start is placed by `last_event_at`,
  which is the rule `_window` applies through `time_updated`. This is the one
  place the rule is not identical: `last_event_at` is the newest message stamp,
  `time_updated` the session row's own, and only a start-less session can tell
  the two apart;
* **`liveness` is recomputed, from the store's own header**, with the existing
  `session_facts.liveness_of`, never copied from the stored `liveness` column:
  the verdict means "now minus the session's last activity", so the stored one
  is stale by the time the ingest lags. The moment, the archive flag and the
  terminal-idle flag come from the store's `session_v2` row (`time_updated`,
  `time_archived`, `idle_outcome`) - a few thousand rows, while the 4-5 s of the
  store path is `session_message`'s 785 MB - so both arms answer the same for
  the same session. Aged by `last_event_at` alone they do not: that is the
  newest *message*, and a row carries neither signal. Measured on the owner's
  machine 2026-12-01, thirty-day window (2 757 sessions): 5 verdicts differed,
  all `live` -> `stale`, and a session archived a minute ago read `live` here.
  A store that cannot be read leaves `last_event_at` as the only stamp there is,
  and that is what the row ages by.
* **the read says when it is stale.** The page prints money, and an empty
  window over a table nobody is writing any more renders exactly like an
  honestly empty one - the same empty «Агенты». So the newest `updated_at` of
  the whole table - the producer's own write stamp, refreshed by the writer on
  every row it writes - is aged against the caller's `now`, and a lag past
  `STALE_MINUTES` answers `journal-stale: <n> min` in `warnings`: a stated
  absence instead of a silent blank. `last_event_at` is the session's last
  event and says nothing about the producer: aged by it, any pause in agent
  activity longer than `STALE_MINUTES` (every night) named a healthy ingest as
  stopped. What the stamp does not cover: a pass that writes no session row at
  all leaves it where it was, so a completely idle machine still warns, and the
  sentence means "no ingest write for n minutes", not "no ingest pass". A
  per-pass heartbeat row would separate the two, and this table has none.

The population is the one the reader has always answered with: the `opencode`
runtime. The table also carries every other runtime the registry writes (Kiro,
481 sessions on the measured machine), and taking those would widen the block's
counts instead of only making them fast.
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
from typing import NamedTuple

from harness.sources.journal import DB_FILE, db_rows, open_db
from harness.sources.session_facts import (
    _columns, _json, _now_utc, _selected_sql, liveness_of, priced_only)
from harness.sources.sqlite_snapshot import open_readonly
from harness.util.timeutil import parse_ts

# The table the writer upserts one row per `runtime:session_id` into.
FACTS_TABLE = "sessions"

# The runtime this read serves: `read_session_facts` reads the OpenCode store,
# so its population is the OpenCode sessions and this read must not widen it.
FACTS_RUNTIME = "opencode"

# The columns the fact contract needs, named once: the mapping below is the
# contract's own table, and a column that disappears makes the read fall back
# (`select` raises) instead of answering a fact with a missing key. `updated_at`
# is not a fact key: it is the producer's write stamp, the one column the
# staleness half ages (`stale_warning`).
FACT_COLUMNS = (
    "id", "runtime", "session_id", "origin", "dispatch_id", "task_key", "repo",
    "purpose", "agent", "join_kind", "join_confidence", "started_at", "ended_at",
    "last_event_at", "turns", "tool_calls", "tool_errors", "cost_rub", "cost_kind",
    "models_json", "parent_session_id", "capability", "updated_at",
)

# The store's cheap half: the session header `liveness` is judged from. Read from
# `session_v2`, never from the message table that costs 4-5 s.
HEADER_COLUMNS = ("time_updated", "time_archived", "idle_outcome")


class Served(NamedTuple):
    """What the materialised read answers: the facts, and the warnings on them."""

    facts: list
    warnings: list


# Minutes the table may lag behind the caller's clock before the read says so.
# The ingest is a fifteen-minute timer (`scripts/harness-ingest.py`), so this is
# four consecutive passes that wrote nothing: long enough that a slow or skipped
# pass does not warn about a healthy screen, and short enough that a stopped
# producer is named while the reader is still looking at a page that prints
# money. It ages the producer's own last write (`updated_at`), never the age of
# agent activity (`last_event_at`): agents quiet for a night are not a stopped
# ingest. A pass that writes no session row at all leaves the stamp alone - the
# docstring says what that still cannot tell apart.
STALE_MINUTES = 60


def _ms(stamp):
    """An ISO-8601 stamp as epoch milliseconds (`liveness_of`'s input), or None."""
    moment = parse_ts(stamp)
    return None if moment is None else int(moment.timestamp() * 1000)


def _models(row):
    """`models_json` as the list of model names it holds; anything else is empty."""
    names = _json(row.get("models_json"))
    if not isinstance(names, list):
        return []
    return [name.strip() for name in names if isinstance(name, str) and name.strip()]


def _moment_of(row, header):
    """The store's `time_updated` (ms) when the header was read, else the row's event."""
    moment = header.get("time_updated")
    if isinstance(moment, (int, float)) and not isinstance(moment, bool) and moment > 0:
        return moment
    return _ms(row.get("last_event_at"))


def fact_of(row, now=None, header=None):
    """One `sessions` row as the fact dict `read_session_facts` answers with.

    `header` is the same session's `session_v2` row (`time_updated`,
    `time_archived`, `idle_outcome`) when the store could be read, and the
    liveness verdict is then the derivation's own - same moment, same two flags,
    same `liveness_of` call. The materialised row alone cannot answer it:
    `last_event_at` is the newest *message* while the store ages a session by its
    own `time_updated`, and the row carries neither the archive nor the idle
    flag, so an archived or terminal-idle session would read `live` here. With no
    header the row's own event is the only stamp there is, and the verdict ages
    by that.
    """
    models = _models(row)
    header = header or {}
    live, age = liveness_of(_moment_of(row, header), header.get("time_archived"),
                            header.get("idle_outcome"), now=now)
    return {
        "id": row.get("id"),
        "runtime": row.get("runtime"),
        "session_id": row.get("session_id"),
        "origin": row.get("origin"),
        "repo": row.get("repo"),
        "purpose": row.get("purpose"),
        "agent": row.get("agent"),
        "dispatch_id": row.get("dispatch_id"),
        "task_key": row.get("task_key"),
        "join_kind": row.get("join_kind"),
        "join_confidence": row.get("join_confidence"),
        "model": models[-1] if models else None,
        "models": models,
        "started_at": row.get("started_at"),
        "ended_at": row.get("ended_at"),
        "last_event_at": row.get("last_event_at"),
        "turn_count": row.get("turns"),
        "tool_calls": row.get("tool_calls"),
        "tool_errors": row.get("tool_errors"),
        "cost_rub": row.get("cost_rub"),
        "cost_kind": row.get("cost_kind"),
        "parent_session_id": row.get("parent_session_id"),
        "liveness": live,
        "liveness_age_minutes": age,
        "capability": row.get("capability"),
    }


def in_window(row, since=None):
    """True when the row is inside the window that starts at `since`.

    The rule of `sessions._window`, exactly: a session is placed by its start
    (epoch milliseconds, the store integer comparison), a session whose
    start is missing or non-positive is placed by the last event it has, and
    one with neither stamp is unknown rather than old - it stays. `since` is
    `None` for all history; a timestamp is placed by `_ms`.
    """
    if since is None:
        return True
    started = _ms(row.get("started_at"))
    if started is not None and started > 0:
        return started >= int(since.timestamp() * 1000)
    last = _ms(row.get("last_event_at"))
    return last is None or last <= 0 or last >= int(since.timestamp() * 1000)


def money_totals(costs):
    """`{session: cost}` from the money read's rows, or a map already in that shape.

    `read_sessions` answers one row per (session, provider) pair, so a session
    that switched provider has two rows: they are added, which is the same sum
    the fact would have taken over its own message rows, because the two readers
    price the same rows. `read_session_facts` prices both of its paths through
    this map, so a fallback fact and a materialised fact cannot be priced two
    ways.
    """
    if not isinstance(costs, (dict, list, tuple)):
        return {}
    if isinstance(costs, dict):
        rows = costs.get("rows")
        if rows is None:
            return dict(costs)
        costs = rows
    totals = {}
    for row in costs or ():
        session = row.get("session") if isinstance(row, dict) else None
        cost = row.get("cost") if isinstance(row, dict) else None
        if not session or isinstance(cost, bool) or not isinstance(cost, (int, float)):
            continue
        totals[session] = totals.get(session, 0.0) + float(cost)
    return totals


def _rows(path):
    """Every `sessions` row of this runtime, or None: "read the store instead".

    Each inability to read is None: no file, no `sessions` table (a version 1
    journal), or a table whose shape moved under this reader. **An empty answer
    is one of them**: a fresh journal, a cleared one and a first ingest that has
    written nothing all look the same, and the store may still hold every session
    the page prints - so an empty runtime set is "I cannot answer", never the
    ingest's answer, and the derivation below runs. A stopped ingest with rows in
    the table is a different case and stays stated by `stale_warning`.
    """
    if not path:
        return None
    connection = open_db(path)
    if connection is None:
        return None
    try:
        rows = db_rows(
            connection,
            "select %s from %s" % (", ".join(FACT_COLUMNS), FACTS_TABLE))
    except sqlite3.Error:
        # No `sessions` table (a version 1 journal) or a shape that moved: the
        # table cannot serve, which is the store's turn, not an empty answer.
        return None
    finally:
        connection.close()
    rows = [row for row in rows if row.get("runtime") == FACTS_RUNTIME]
    return rows or None


def _headers(store):
    """`{session_id: header}` from the store's `session_v2`, or `{}`.

    The cheap half of the store, and the reason the materialised read can answer
    the same `liveness` as the derivation: `session_v2` is a few thousand rows
    while the 4-5 s of the store path is `session_message`'s 785 MB. The store is
    a foreign WAL database, so it is read through `sqlite_snapshot`'s copy
    (`mode="snapshot"`, spelled at the call) - the fourth read path that used to
    open it directly and, in the container, would have read it across the mount
    (R9.1, R9.5). A store that is absent, unreadable or shaped differently
    answers `{}` - the row's own event is then the only stamp, which is what this
    read answered before the header was read, never a crash (R9.8).
    """
    if not store or not os.path.isfile(store):
        return {}
    try:
        connection = open_readonly(store, mode="snapshot")
    except sqlite3.Error:
        return {}
    try:
        columns = _columns(connection, "session_v2")
        if not columns:
            return {}
        wanted = ("id",) + HEADER_COLUMNS
        return {row[0]: dict(zip(wanted, row)) for row in connection.execute(
            "select %s from session_v2" % _selected_sql(wanted, columns))}
    except sqlite3.Error:
        return {}
    finally:
        connection.close()


def newest_write(rows):
    """The newest `updated_at` of `rows` as an aware UTC datetime, or None.

    `updated_at` is the writer's own stamp, refreshed on every row it writes
    (`journal_writer/tables.upsert`), so the newest of them is when the ingest
    last answered at all. `last_event_at` is not that: it is the session's last
    event, and it stops whenever the agents do.

    `None` is "no row carries a write stamp" - an empty table, or rows without
    one alike. That is not staleness: there is no stamp to age, so the read stays
    quiet rather than inventing a lag.
    """
    stamps = [moment for moment in (parse_ts(row.get("updated_at")) for row in rows)
              if moment is not None]
    return max(stamps) if stamps else None


def stale_warning(rows, now=None):
    """`journal-stale: <n> min` when the table's newest write is older than the bound.

    The one signal that separates a stopped ingest from an honestly empty
    window: the page prints money, and both render the same empty «Агенты»
    otherwise. Aged from the caller's `now`, so a replay is deterministic; the
    rule is `STALE_MINUTES` over the whole table, never the window, because it is
    the producer's lag that is measured and not the age of the rows the window
    drops.
    """
    newest = newest_write(rows)
    if newest is None:
        return None
    age = (_now_utc(now) - newest).total_seconds() / 60.0
    if age < STALE_MINUTES:
        return None
    return "journal-stale: %d min" % int(age)


def read_served(state_dir=None, now=None, window_days=None, costs=None, store=None):
    """`Served(facts, warnings)`, or None when the journal cannot answer at all.

    The facts are priced and ordered as the reader orders them. Both halves are
    built here so a caller cannot take the facts and lose the staleness the read
    is obliged to state: `read_facts` is the facts-only half for the `--selftest`
    row-count comparison.

    `None` means the journal could not answer and the caller derives from the
    store (`sessions.read_session_facts`); that includes a table with no row of
    this runtime at all, because an empty answer is indistinguishable from an
    ingest that has written nothing yet and the store may still hold the
    sessions. A non-empty table whose rows all fall outside the window is a real
    empty answer, and its staleness half says whether the producer stopped
    (`journal-stale`). `costs` is the money read's own rows, applied exactly
    as the store path applies them (`priced_only`): only a fact the money read
    carries is priced, and a dispatch it does not carry stays `None`, never zero.
    `store` is the OpenCode store, read for its `session_v2` header alone: that
    is what makes `liveness` the derivation's own answer.
    """
    rows = _rows(os.path.join(state_dir, DB_FILE) if state_dir else None)
    if rows is None:
        return None
    since = None if window_days is None else _now_utc(now) - dt.timedelta(days=window_days)
    headers = _headers(store)
    facts = [fact_of(row, now=now, header=headers.get(row.get("session_id")))
             for row in rows if in_window(row, since)]
    if costs is not None:
        facts = priced_only(facts, money_totals(costs))
    facts.sort(key=lambda row: (row.get("repo") or "", row.get("session_id") or ""))
    stale = stale_warning(rows, now=now)
    return Served(facts, [stale] if stale else [])


def read_facts(state_dir=None, now=None, window_days=None, costs=None, store=None):
    """`read_served`'s facts alone, or None when the journal cannot answer.

    Kept because `--selftest` compares the materialised row count against the
    store's; a caller that has to state the read's lag takes `read_served` and
    cannot silently drop the warning.
    """
    served = read_served(state_dir, now=now, window_days=window_days, costs=costs,
                         store=store)
    return None if served is None else served.facts
