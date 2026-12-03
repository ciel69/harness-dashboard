"""`sources/transcript.py` - the store rows one adapter needs, read once.

`docs/telemetry-plane.md` section 1.4: the OpenCode store already holds the
session row, so an adapter only has to turn its messages into spans. That means
the adapter needs two things off the store and nothing else - the session row
(identity, directory, clocks, the materialised token columns) and the message
rows - and **one module must own that SQL**, so a second connection with its own
`select` can never disagree with the fact reader about a column.

This module is that owner. It is split from `session_facts.py` because the module
budget (`tests/test_module_budget.py`) is 400 lines and the fact reader plus the
transcript reader do not fit; the split is the seam the two halves already had -
a fact is one row per session, a transcript is the messages of one session.

Three decisions are made here rather than left to a caller:

* **`session_id` narrows both tables.** An adapter collecting one session's
  spans must not read the 2 000 other sessions of a 15 GB store; the narrowed
  read goes through the primary key (`session_v2.id`) and the index
  (`session_message.session_id`).
* **The token counters are read in whatever shape a store has them**: five flat
  `tokens_*` columns on the live store, a `tokens` or `token_totals` block on
  another. A store with none leaves `token_totals` absent - "not there", never a
  zero (P1) - so a check can tell "no counter" from "counter is zero".
* **A missing store, a missing table or a failed read is `{}` plus
  `sessions-unavailable`, never a raise.** A foreign store is allowed to vanish
  under this module, exactly as it is under the money and fact readers.

Read-only by construction: `sources/sqlite_snapshot.open_readonly`, opened
`mode=ro` on the store itself or on a copy of it when `HARNESS_SQLITE_MODE`
names `snapshot` (harness-in-vm R9.1).
"""
from __future__ import annotations

import json
import os
import sqlite3

from harness.sources.sqlite_snapshot import open_readonly

# The warning an unreadable store produces. `sessions.UNAVAILABLE` owns the
# string; the literal is repeated here because importing it back would be a cycle
# (`sessions` imports `session_facts`, and both import this module).
UNAVAILABLE = "sessions-unavailable"

# `session_v2` columns the adapter reads: the identity, the directory the join
# ladder reads, and the two clocks. A foreign store may have fewer; a missing
# column is NULL, never a crash (`_selected_sql`).
TRANSCRIPT_COLUMNS = ("id", "directory", "time_created", "time_updated")

# `session_message` columns of one raw row, in the order this module reads them
# off the tuple. The row's own `time_created` is its append order: `seq` is
# shared across sessions and orders nothing inside one.
TRANSCRIPT_MESSAGE_COLUMNS = ("id", "session_id", "type", "time_created", "data")

# The five counters, in the order a caller reports them.
TOKEN_NAMES = ("input", "output", "cache_read", "cache_write", "reasoning")

# The materialised per-session counters, under the two block shapes a store uses.
TOKEN_TOTAL_COLUMNS = ("token_totals", "tokens")

# The flat `session_v2` columns a store writes one counter into.
FLAT_COUNTER_COLUMNS = {"input": "tokens_input", "output": "tokens_output",
                        "cache_read": "tokens_cache_read",
                        "cache_write": "tokens_cache_write",
                        "reasoning": "tokens_reasoning"}


def read_transcript(store=None, state_dir=None, since_ms=None, session_id=None):
    """`{session_id: {"session": row, "messages": [row, ...]}}` for an adapter.

    One pass over both tables of the store, joined in Python exactly as
    `read_session_facts` joins them. `store`/`state_dir` resolve through
    `sessions.resolve_store`, the one rule for where the store lives.

    `since_ms` drops sessions whose own `time_created` is older, at the session
    level: a session is read whole or not at all, so a span sum can never be
    compared against a truncated half. `session_id` narrows the same read to one
    session, messages included. A read failure returns `{}` and an
    `UNAVAILABLE` warning rather than raising.

    `messages` are raw tuples in `TRANSCRIPT_MESSAGE_COLUMNS` order; which of
    them becomes a span is the adapter's decision.
    """
    from harness.sources.session_facts import _columns, _selected_sql
    from harness.sources.sessions import resolve_store

    resolved = str(resolve_store(store, state_dir))
    if not resolved or not os.path.isfile(resolved):
        return {"sessions": {}, "warnings": [UNAVAILABLE]}
    try:
        # A foreign store: the container's `HARNESS_SQLITE_MODE=snapshot`
        # decides, and a bare process keeps today's direct read (R9.1/R9.2).
        connection = open_readonly(resolved)
    except sqlite3.Error:
        return {"sessions": {}, "warnings": [UNAVAILABLE]}
    empty = {"sessions": {}, "warnings": [UNAVAILABLE]}
    try:
        columns = _columns(connection, "session_v2")
        message_columns = _columns(connection, "session_message")
        if not columns or not message_columns:
            return empty
        params = (session_id,) if session_id else ()
        rows = {}
        for row in connection.execute(
                "select %s from session_v2%s" % (
                    _selected_sql(TRANSCRIPT_COLUMNS, columns),
                    " where id = ?" if "id" in columns and session_id else ""), params):
            item = dict(zip(TRANSCRIPT_COLUMNS, row))
            if since_ms is not None:
                created = _int(item["time_created"])
                if created is not None and created < since_ms:
                    continue
            rows[item["id"]] = item
        messages = {key: [] for key in rows}
        cursor = connection.execute(
            "select %s from session_message%s" % (
                _selected_sql(TRANSCRIPT_MESSAGE_COLUMNS, message_columns),
                " where session_id = ?"
                if "session_id" in message_columns and session_id else ""), params)
        while True:
            batch = cursor.fetchmany(20000)
            if not batch:
                break
            for row in batch:
                bucket = messages.get(row[1])
                if bucket is not None:
                    bucket.append(row)
        for key, counters in _column_totals(connection, columns, session_id).items():
            if key in rows:
                rows[key]["token_totals"] = counters
    except sqlite3.Error:
        return empty
    finally:
        connection.close()
    return {"sessions": {sid: {"session": row, "messages": messages[sid]}
                         for sid, row in rows.items()}, "warnings": []}


def _column_totals(connection, columns, session_id=None):
    """`{session: counters}` from the store's own token columns, or `{}`.

    A store with none of the counter columns answers `{}`: no session is
    comparable, which is an honest state, not an agreement of zeros.
    """
    if not columns & set(TOKEN_TOTAL_COLUMNS) and not columns & set(
            FLAT_COUNTER_COLUMNS.values()):
        return {}
    flat = [name for name, column in FLAT_COUNTER_COLUMNS.items() if column in columns]
    wanted = ("id",) + tuple(TOKEN_TOTAL_COLUMNS) + tuple(
        FLAT_COUNTER_COLUMNS[name] for name in flat)
    out = {}
    for row in connection.execute(
            "select %s from session_v2%s" % (
                ", ".join(name if name in columns else "NULL as %s" % name
                          for name in wanted),
                " where id = ?" if session_id else ""), (session_id,) if session_id else ()):
        item = dict(zip(wanted, row))
        counters = {}
        for key in TOKEN_TOTAL_COLUMNS:
            value = item.get(key)
            block = _decode(value)
            if isinstance(block, dict) and block:
                counters = token_counters({"tokens": block})
                break
        if not counters and flat:
            counters = {name: _int(item.get(FLAT_COUNTER_COLUMNS[name])) for name in flat}
        if any(value is not None for value in counters.values()):
            out[item["id"]] = counters
    return out


def _decode(value):
    """A JSON column value decoded, or the value itself when it is already a dict."""
    if not isinstance(value, (str, bytes, bytearray)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _int(value):
    """`value` as an int when it is a real counter, else None (never a 0 for unknown)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def message_entry(data):
    """A message's `data` column decoded as an object, or None when it is not one."""
    entry = data if isinstance(data, dict) else _decode(data)
    return entry if isinstance(entry, dict) else None


def token_counters(entry):
    """The five counters of an assistant row's `tokens` block, or `{}`.

    The store's shape is `{input, output, reasoning, cache: {read, write}}`; a
    counter that is absent stays `None` - "not in the store" - and never becomes
    a zero that would silently pass a reconciliation (P1).
    """
    tokens = entry.get("tokens") if isinstance(entry, dict) else None
    if not isinstance(tokens, dict):
        return {}
    cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
    return {
        "input": _int(tokens.get("input")),
        "output": _int(tokens.get("output")),
        "reasoning": _int(tokens.get("reasoning")),
        "cache_read": _int(cache.get("read")),
        "cache_write": _int(cache.get("write")),
    }


def message_model(entry):
    """The model id of a `{id, providerID}` block, or None."""
    model = entry.get("model") if isinstance(entry, dict) else None
    name = model.get("id") if isinstance(model, dict) else None
    return str(name).strip() or None if name else None


def message_times(entry):
    """`(created_ms, completed_ms, first_token_ms)` of one message, or Nones."""
    if not isinstance(entry, dict):
        return None, None, None
    times = entry.get("time") if isinstance(entry.get("time"), dict) else {}
    return (_int(times.get("created")), _int(times.get("completed")),
            _int(times.get("firstToken")))


def message_parts(entry):
    """The `tool` parts of an assistant message, in message order.

    A part is a tool call when its `type` is `tool`: `{id, name, state: {status}}`.
    A part of any other type (text, file, reasoning) is not a call and is skipped.
    """
    content = entry.get("content") if isinstance(entry, dict) else None
    if not isinstance(content, list):
        return []
    return [part for part in content
            if isinstance(part, dict) and part.get("type") == "tool"]


def per_turn_counters(rows):
    """`[(row, entry, counters)]` - the assistant rows, ordered, counters decoded.

    **Nothing is summed across rows here and nothing is differenced.** Measured
    on the live store, a session's message rows repeat their block (a message and
    the anchor written with it) and a later block is a *different request*, not
    an increment of the first: `input` moves 3 000 -> 1 676 -> 193. The
    materialised `session_v2.tokens_input` is therefore not a sum of a session's
    `input` counters, and an adapter that wrote a delta would invent a number the
    store never wrote. `telemetry.compare_work` is what a span count is held to
    instead.

    Rows come back in `time_created` order (the row's own clock; `seq` is shared
    across sessions and orders nothing inside one). A row whose data is not a
    JSON object is not a turn and is dropped, so the adapter and the fact reader
    agree on what a turn is.
    """
    ordered = sorted(rows, key=lambda row: (row[3] or 0, row[1]))
    out = []
    for row in ordered:
        entry = message_entry(row[4])
        if entry is not None:
            out.append((row, entry, token_counters(entry)))
    return out
