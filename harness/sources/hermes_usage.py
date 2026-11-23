"""`sources/hermes_usage.py` - Hermes tokens and cost, read from its own `state.db`.

`.opencode/specs/otel-metrics` requirement 1.5 and task 21 (design D8). Hermes
publishes its lifecycle over OTLP, but by its own docstrings that plane carries
no arguments, no session history and **no usage** - so the numbers live in one
SQLite file instead, `%LOCALAPPDATA%\\hermes\\state.db`, table
`session_model_usage`. This module is the fallback rung of the D8 ladder: rung 1
(`sqlquery`) has no SQLite driver in `otelcol-contrib` and rung 2
(`hermes -z --usage-file PATH`) writes one **object**, not one line per call, so
there is nothing for `filelog` to parse. The cell is therefore `DD:` - shown in
this dashboard and marked "from state.db, not Grafana", never in Grafana.

What the number means, straight from `hermes_state_usage.py`:

* A row is written **only** by the incremental path (`_record_model_usage` runs
  when `absolute` is false), and that path *accumulates* its delta into the row
  with `input_tokens = input_tokens + excluded.input_tokens`. So every row here
  is a **delta**, and a session total sums its delta rows (requirement 7.9).
* The gateway's cumulative path (`absolute=True`) never touches this table - it
  overwrites the `sessions` counters alone. A caller that already carries
  cumulative totals marks its own rows with `HERMES_MODE` (see below); those are
  the **last** value, never a sum, or one session is counted twice.
* `estimated_cost_usd` and `actual_cost_usd` are separate columns and a row can
  carry both. The billed figure wins only when `cost_status`/`cost_source`
  confirm a fact (`actual_cost_usd` with a non-zero amount); otherwise the
  estimate is shown and labelled `estimate` (requirement 7.8).

A missing column or a NULL is an **absent** field, not `0` (requirement 5): the
readers below put `None` where SQL would put a zero, and a `0` that the store
really holds stays `0`. Nothing here writes: one `file:...?mode=ro` connection,
named columns only, closed in `finally`.
"""
from __future__ import annotations

import os
import sqlite3
from urllib.parse import quote

from harness.sources.base import Problem, SourceResult, file_fingerprint

USAGE_TABLE = "session_model_usage"

# Every column this module selects, named one by one. `SELECT *` would drag
# message text and tool arguments into the dashboard (requirement 8.6), so the
# query is spelled out and the probe below reads exactly this list.
USAGE_COLUMNS = (
    "session_id", "model", "billing_provider", "billing_mode", "task",
    "api_call_count", "input_tokens", "output_tokens",
    "cache_read_tokens", "cache_write_tokens", "reasoning_tokens",
    "estimated_cost_usd", "actual_cost_usd", "cost_status", "cost_source",
    "first_seen", "last_seen",
)

USAGE_SQL = "SELECT %s FROM %s WHERE session_id = ?" % (
    ", ".join(USAGE_COLUMNS), USAGE_TABLE)

TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens",
                "cache_write_tokens", "reasoning_tokens")

# The two accounting paths of `hermes_state_usage.py`. A row's mode is a
# property of the write path, and D8 forbids deriving it: `HERMES_MODE` votes
# `delta` and nothing else is summed.
MODE_DELTA = "delta"
MODE_CUMULATIVE = "cumulative"
MODE_COLUMN = "HERMES_MODE"

# `cost_status` values measured in the live store (2026-11-23): NULL (4),
# `estimated` (4), `unknown` (2). `estimated` means someone priced the call from
# a snapshot; `unknown` means nobody could - and its zero is not a bill.
COST_ESTIMATED = "estimated"
COST_CONFIRMED = "confirmed"

# `mode=ro` and only `mode=ro`: the same spelling `sources/journal.py` uses, so
# `tests/test_readonly.py` sees a reader and not a writer.
READ_ONLY = "file:%s?mode=ro"
DB_TIMEOUT_SEC = 5.0


def db_uri(path):
    """`file:/...` for one database path, or None when there is no file.

    Every part is percent-encoded, because a `?` or `#` in a Windows profile
    folder would otherwise become a query string and open the wrong file.
    """
    if not path:
        return None
    if not os.path.isfile(path):
        return None
    full = os.path.abspath(path).replace(os.sep, "/")
    if len(full) > 1 and full[1] == ":":
        full = "/" + full
    return quote(full, safe="/:")


def open_db(path):
    """Read-only connection to Hermes' `state.db`, or None when it is not there.

    A missing file is a state, a locked or half-written one is a warning: a
    `state.db` held by a running Hermes must not raise into a request.
    """
    uri = db_uri(path)
    if uri is None:
        return None
    try:
        conn = sqlite3.connect(READ_ONLY % uri, uri=True, timeout=DB_TIMEOUT_SEC)
        conn.row_factory = sqlite3.Row
        return conn
    except (sqlite3.Error, OSError):
        return None


def fingerprint(path):
    """`(mtime_ns, size)` of `state.db`, or None when it cannot be read."""
    return file_fingerprint(path)


def _number(value):
    """One stored cell as Python, keeping "absent" absent.

    `0` is a measured zero and stays `0`; only NULL and an unreadable string
    become `None`, which is what "not recorded, not zero" means downstream.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _row_mode(row):
    """The accounting path a row was written by, from the row itself.

    `session_model_usage` has no mode column: the incremental writer is the only
    thing that writes it, so the default is `delta`. A caller that regroups rows
    from another write path marks them instead of letting the reader guess.
    """
    return row.get(MODE_COLUMN) or MODE_DELTA


def _cost(row):
    """`(amount, status)` for one row: the bill when confirmed, else the estimate.

    `actual_cost_usd` is believed only when a `cost_status`/`cost_source` names a
    fact and the amount is not zero. An `unknown`/`none` row is neither billed
    nor estimated - its amount is absent, not `free`.
    """
    estimated = _number(row.get("estimated_cost_usd"))
    actual = _number(row.get("actual_cost_usd"))
    status = (row.get("cost_status") or "").strip()
    source = (row.get("cost_source") or "").strip()
    if actual is not None and actual > 0 and status and status != "unknown" \
            and source and source != "none":
        return actual, COST_CONFIRMED
    if status == "unknown" or source == "none":
        return None, None
    if estimated is None:
        return None, None
    return estimated, COST_ESTIMATED


def aggregate_session(rows):
    """One session's total over its `session_model_usage` rows (requirement 7.9).

    Delta rows are summed; cumulative rows stand for the running total and the
    **last** one wins, so a session written by both paths adds up once. The two
    paths describe the same calls, so the total is the larger of the summed
    delta and the newest cumulative, never their sum. A counter that is NULL in
    every contributing row stays `None`; a session with no rows at all has no
    totals, which is why nothing here falls back to a zero.
    """
    deltas = [row for row in rows if _row_mode(row) == MODE_DELTA]
    cumulative = [row for row in rows if _row_mode(row) == MODE_CUMULATIVE]
    totals = {}
    for field in TOKEN_FIELDS:
        summed = _sum_or_none(deltas, field)
        running = _newest(cumulative, field)
        totals[field] = _stronger(summed, running)
    totals["api_call_count"] = _stronger(_sum_or_none(deltas, "api_call_count"),
                                        _newest(cumulative, "api_call_count"))
    totals["cost_usd"], totals["cost_status"] = _aggregate_cost(deltas, cumulative)
    return totals


def _stronger(summed, running):
    """The larger of the two paths, or whichever one exists; None if neither."""
    present = [value for value in (summed, running) if value is not None]
    return max(present) if present else None


def _sum_or_none(rows, field):
    values = [value for value in (_number(row.get(field)) for row in rows)
              if value is not None]
    return sum(values) if values else None


def _newest(rows, field):
    if not rows:
        return None
    newest = max(rows, key=lambda row: (_number(row.get("last_seen")) or 0))
    return _number(newest.get(field))


def _aggregate_cost(deltas, cumulative):
    """Sum of the delta rows' cost, or the newest cumulative value."""
    statuses = set()
    delta_total = None
    if deltas:
        amounts = []
        for row in deltas:
            amount, status = _cost(row)
            if amount is not None:
                amounts.append(amount)
                statuses.add(status)
        if amounts:
            delta_total = sum(amounts)
    running = None
    if cumulative:
        newest = max(cumulative, key=lambda row: (_number(row.get("last_seen")) or 0))
        running, status = _cost(newest)
        if status:
            statuses.add(status)
    candidates = [value for value in (delta_total, running) if value is not None]
    amount = max(candidates) if candidates else None
    if amount is None:
        return None, None
    status = COST_CONFIRMED if statuses == {COST_CONFIRMED} else COST_ESTIMATED
    return amount, status


def _plain_row(row):
    """One stored row as a dict, without leaking the internal mode marker."""
    return {name: row.get(name) for name in USAGE_COLUMNS
            if name not in ("first_seen", "last_seen")}


def load_sessions(path, session_ids):
    """Totals for each named Hermes session, plus the rows they were built from.

    `SourceResult.data` is one entry per **known** session:
    `{session_id, task, model, provider, billing_mode, totals, rows, source}`.
    A session the store does not know is absent from the list, never a zero-filled
    entry: an empty result and a session worth nothing must not look the same.
    """
    wanted = [session for session in (session_ids or []) if session]
    conn = open_db(path)
    if conn is None:
        return SourceResult(data=[], problems=[], present=False)
    try:
        found = {}
        for session_id in wanted:
            rows = [dict(row) for row in conn.execute(USAGE_SQL, (session_id,)).fetchall()]
            if rows:
                found[session_id] = rows
    except sqlite3.Error as exc:
        detail = "hermes-usage-unreadable: %s" % exc
        return SourceResult(data=[], problems=[Problem(
            code="hermes-usage-unreadable", source=str(path), detail=detail)],
            present=True)
    finally:
        conn.close()
    sessions = []
    for session_id in wanted:
        rows = found.get(session_id)
        if not rows:
            continue
        # The main loop is `task = ''`; the labelling row is that one, so a
        # session is named after its main-loop task and not after `vision`.
        main = [row for row in rows if not (row.get("task") or "").strip()]
        label = (main or rows)[-1]
        sessions.append({
            "session_id": session_id,
            "task": label.get("task") or "",
            "model": next((row.get("model") for row in rows if row.get("model")), None),
            "provider": next((row.get("billing_provider") for row in rows
                              if row.get("billing_provider")), None),
            "billing_mode": next((row.get("billing_mode") for row in rows
                                  if row.get("billing_mode")), None),
            "totals": aggregate_session(rows),
            "rows": [_plain_row(row) for row in rows],
            "source": "DD",
        })
    return SourceResult(data=sessions, problems=[], present=True)


def load_by_task(path):
    """Every session in the store, keyed by its `task` value, totals included.

    The `task` column names the work that spent the tokens, which is the label a
    named Hermes session shows by. Two sessions can share a task, so the caller
    gets a list per task and not a single collapsed number.
    """
    conn = open_db(path)
    if conn is None:
        return SourceResult(data={}, problems=[], present=False)
    try:
        ids = [row[0] for row in conn.execute(
            "SELECT DISTINCT session_id FROM %s" % USAGE_TABLE).fetchall()]
    except sqlite3.Error as exc:
        detail = "hermes-usage-unreadable: %s" % exc
        return SourceResult(data={}, problems=[Problem(
            code="hermes-usage-unreadable", source=str(path), detail=detail)],
            present=True)
    finally:
        conn.close()
    result = load_sessions(path, ids)
    by_task = {}
    for session in result.data:
        by_task.setdefault(session.get("task") or "", []).append(session)
    return SourceResult(data=by_task, problems=result.problems, present=result.present)
