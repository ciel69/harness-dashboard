"""A synthetic opencode store builder for the owner tests.

The adapter's tests need a `session_v2` + `session_message` database whose shape
is the live store's, not a mock: `session_facts` reads columns by name and
tolerates a missing one, so a fixture with the five columns of the parity
fixture proves less than one with the columns the adapter actually uses.

    build(path, sessions=[...]) -> path

`sessions` is a list of `{"id", "directory", "time_created", "time_updated",
"cost", "tokens_input", ... "messages": [...]}`, where each message is
`{"id", "type", "time_created", "data": {...}}`. `time_created` defaults to the
session's own, and `data` is stored as JSON text exactly as the store does.

The database is created for writing **in a test**, never by the package: this
module lives under `tests/`, which `test_readonly` does not scan, and it opens a
plain `sqlite3.connect(path)` on a temp file.
"""
from __future__ import annotations

import json
import sqlite3

SESSION_COLUMNS = (
    "id", "directory", "model", "cost",
    "tokens_input", "tokens_output", "tokens_reasoning",
    "tokens_cache_read", "tokens_cache_write",
    "time_created", "time_updated",
)

# The SQL type of each column; the live store's own (TEXT for the identity and
# the directory, REAL for money, INTEGER for counters and stamps).
COLUMN_TYPES = {"id": "TEXT", "directory": "TEXT", "model": "TEXT", "cost": "REAL"}

MESSAGE_COLUMNS = ("id", "session_id", "type", "seq", "time_created", "data")


def _schema(columns):
    """`id TEXT, cost REAL, tokens_input INTEGER, ...` for a column tuple."""
    return ", ".join("%s %s" % (name, COLUMN_TYPES.get(name, "INTEGER"))
                     for name in columns)


def build(path, sessions):
    """Write one synthetic store at `path` and return it.

    The schema is the two tables the reader names and nothing else - the live
    store has thirty more columns the adapter does not read, and a fixture that
    carried them would be asserting on somebody else's schema rather than ours.
    """
    connection = sqlite3.connect(str(path))
    try:
        connection.execute("CREATE TABLE session_v2 (%s)" % _schema(SESSION_COLUMNS))
        connection.execute("CREATE TABLE session_message (%s)" % _schema(MESSAGE_COLUMNS))
        for index, session in enumerate(sessions):
            row = {name: session.get(name) for name in SESSION_COLUMNS}
            if row["time_created"] is None:
                row["time_created"] = 1794000000000 + index
            connection.execute(
                "INSERT INTO session_v2 (%s) VALUES (%s)"
                % (", ".join(SESSION_COLUMNS), ", ".join("?" * len(SESSION_COLUMNS))),
                [row[name] for name in SESSION_COLUMNS])
            for position, message in enumerate(session.get("messages") or []):
                connection.execute(
                    "INSERT INTO session_message (%s) VALUES (%s)"
                    % (", ".join(MESSAGE_COLUMNS), ", ".join("?" * len(MESSAGE_COLUMNS))),
                    (message["id"], session["id"], message.get("type", "assistant"),
                     message.get("seq", position),
                     message.get("time_created", row["time_created"]),
                     json.dumps(message.get("data") or {})))
        connection.commit()
    finally:
        connection.close()
    return path


def assistant(msg_id, tokens, created, *, model="deepseek-v4.1-flash-1017",
              content=None, error=None, finish="tool-calls", first_token=None,
              completed=None):
    """One assistant message, in the store's own JSON shape."""
    entry = {
        "time": {"created": created,
                 "completed": completed if completed is not None else created + 500},
        "model": {"id": model, "providerID": "plusvibe", "variant": "default"},
        "content": content or [],
        "tokens": tokens,
        "cost": 0,
    }
    if first_token is not None:
        entry["time"]["firstToken"] = first_token
    if finish is not None:
        entry["finish"] = finish
    if error is not None:
        entry["error"] = error
    return {"id": msg_id, "type": "assistant", "time_created": created, "data": entry}


def tool_part(call_id, name, status="completed"):
    """One `tool` part of an assistant message, with its own state."""
    return {"type": "tool", "id": call_id, "name": name,
            "state": {"status": status, "input": {}, "content": []}}


def tokens(inn=0, out=0, read=0, write=0, reasoning=0):
    """The store's `tokens` block spelled out."""
    return {"input": inn, "output": out, "reasoning": reasoning,
            "cache": {"read": read, "write": write}}
