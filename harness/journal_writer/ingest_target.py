"""`journal_writer/ingest_target.py` - the journal half of one telemetry ingest pass.

The ingest (`harness/telemetry/ingest.py`) decides *what* is new; the journal is
the only thing that knows *how* to write it. `tests/test_layering.py` keeps the
`telemetry` layer off `journal_writer` (telemetry may reach `util`, `domain`,
`sources.base` and itself), and `test_readonly.py` lets only this layer open a
`harness.db` for writing - so the connection, the commands and the row shapes
live here, and the ingest reaches them through this module.

Nothing here decides the window or the cursor value: `read_cursor` returns what
is stored, `write_cursor` stores what it is given, and `write_facts` writes the
facts it is handed. Every failure is appended to the caller's `problems` list and
never raised, because the caller is a fifteen-minute timer.
"""
from __future__ import annotations

import json

from harness.journal_writer import commands
from harness.journal_writer.schema import connect as open_connection
from harness.journal_writer.schema import ensure_schema, finish, shutdown

# The journal needs a db path in an args-shaped carrier; `connect` and
# `db_path_of` read `db` / `_persisted_db`, and nothing else touches `outbox`.
_ARGS = type("JournalTarget", (), {"db": None, "_persisted_db": None, "outbox": None})


def _target(db_path):
    target = _ARGS()
    target.db = db_path
    target._persisted_db = db_path
    return target


def connect(db_path, problems):
    """An open, schema-current journal connection, or None (with a problem)."""
    try:
        conn = open_connection(_target(db_path), create=True)
        ensure_schema(conn)
        return conn
    except Exception as exc:  # noqa: BLE001 - an unreachable db is a problem, not a crash
        problems.append("db-unavailable: %s: %s" % (type(exc).__name__, exc))
        return None


def close(conn):
    """Commit and close without ever raising (`shutdown` already never throws)."""
    try:
        finish(conn)
    finally:
        shutdown(conn)


def read_cursor(conn, key):
    """The stored cursor text for `key`, or None when the row is not there yet."""
    row = conn.execute("SELECT value FROM telemetry_meta WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    # A `sqlite3.Row` or a plain tuple, depending on the connection's factory.
    try:
        return row["value"]
    except (TypeError, IndexError):
        return row[0]


def write_cursor(conn, key, value, problems):
    """Upsert the cursor through `cmd_telemetry_meta`; a failure is a problem."""
    try:
        commands.cmd_telemetry_meta(conn, _MetaArgs(key, value))
        finish(conn)
    except Exception as exc:  # noqa: BLE001
        problems.append("cursor-unwritable: %s: %s" % (type(exc).__name__, exc))


def write_facts(conn, facts, problems):
    """Write one session row per fact, through `cmd_session`; return the counts.

    Each fact already carries `id = runtime:session_id` (the key `cmd_session`
    builds and the writer upserts on), so a second pass over the same window
    rewrites the same rows and the counts do not move. The floor has no spans;
    `spans` counts what `write_spans` returned.
    """
    sessions = spans = 0
    for fact in facts:
        try:
            commands.cmd_session(conn, _SessionArgs(fact))
            sessions += 1
        except Exception as exc:  # noqa: BLE001 - one bad row never stops the pass
            problems.append("session-unwritable: %s: %s"
                            % (fact.get("id"), "%s: %s" % (type(exc).__name__, exc)))
            continue
        spans += write_spans(conn, fact, problems)
    if sessions:
        finish(conn)
    return {"sessions": sessions, "spans": spans}


def write_spans(conn, fact, problems):
    """The spans a session contributes; the envelope floor has none, by contract.

    Today every fact comes from the envelope path (`capability: "envelope"`), and
    the design's floor is explicit: an envelope session has no spans, and no
    metric is invented for it (P1). The registry's two adapters (`claude`,
    `codex`) are unavailable stubs, so a registry round-trip would write zero
    rows either way - and a pass that writes nothing must not pretend it read
    something. The adapter task (task 6) owns the first real span and grows this
    function, not this pass.
    """
    return 0


def _json(value):
    """A dict/list as a stored JSON string, or None - never the string `None`."""
    return None if value is None else json.dumps(value, sort_keys=True)


class _MetaArgs:
    """The three attributes `cmd_telemetry_meta` reads."""

    def __init__(self, key, value):
        self.key, self.value, self.dry_run = key, value, False


class _SessionArgs:
    """`cmd_session`'s `args`, filled from one fact; a missing key is `None`.

    `runtime` / `session_id` are split back out of the fact's `id` because the
    command rebuilds `runtime:session_id` as its key - they are the same pair the
    reader put there, so the rebuilt key is byte-identical.
    """

    def __init__(self, fact):
        runtime, _, session_id = str(fact.get("id") or "").partition(":")
        self.dry_run = False
        self.runtime = runtime or None
        self.session_id = session_id or None
        self.origin = fact.get("origin") or "interactive"
        self.capability = fact.get("capability") or "envelope"
        self.dispatch_id = fact.get("dispatch_id")
        self.task_key = fact.get("task_key")
        self.repo = fact.get("repo")
        self.spec = fact.get("spec")
        self.agent = fact.get("agent")
        self.role = fact.get("role")
        self.models_json = _json(fact.get("models"))
        self.provider = fact.get("provider")
        self.purpose = fact.get("purpose")
        self.attribution_json = _json(fact.get("attribution"))
        self.started_at = fact.get("started_at")
        self.ended_at = fact.get("ended_at")
        self.last_event_at = fact.get("last_event_at")
        self.turns = fact.get("turn_count")
        self.tool_calls = fact.get("tool_calls")
        self.tool_errors = fact.get("tool_errors")
        self.tokens_in = fact.get("tokens_in")
        self.tokens_out = fact.get("tokens_out")
        self.cache_read = fact.get("cache_read")
        self.cache_write = fact.get("cache_write")
        self.reasoning_tokens = fact.get("reasoning_tokens")
        self.cost_rub = fact.get("cost_rub")
        self.cost_kind = fact.get("cost_kind")
        self.credits = fact.get("credits")
        self.credit_kind = fact.get("credit_kind")
        self.parent_session_id = fact.get("parent_session_id")
        self.join_kind = fact.get("join_kind")
        self.join_confidence = fact.get("join_confidence")
        self.liveness = fact.get("liveness")
        self.attrs_json = _json(fact.get("attrs"))


__all__ = ["close", "connect", "read_cursor", "write_cursor", "write_facts"]
