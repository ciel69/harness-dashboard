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

The end of a pass is `reconcile`, which is `backfill.reconcile` behind this one
export: the ingest calls the journal half it was given, never `backfill`
directly, and the live-terminal lookup stays `terminals.live_terminal_titles` -
the module that owns the one `subprocess` call. A pass whose lookup cannot answer
runs the task-based rules alone and reports the aged rows it could not verify.

Before that, `rollup` is the same arrangement for the token columns: the pass
names the sessions it wrote, and `backfill.rollup_tokens` recomputes their five
columns from the `turn` spans (`.opencode/specs/token-rollup`).
"""
from __future__ import annotations

import datetime as dt
import json

from harness.journal_writer import backfill, commands, terminals
from harness.journal_writer.schema import connect as open_connection
from harness.journal_writer.schema import ensure_schema, finish, shutdown
from harness.util.timeutil import parse_ts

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
    rewrites the same rows and the counts do not move. A fact may also carry its
    transcript spans under `spans`; those go through `write_spans`, which counts
    what it wrote (`SPANS_WRITABLE` decides whether anything lands).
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


def rollup(conn, session_ids, problems):
    """Recompute the named sessions' token columns; inside the ingest pass.

    The thin front of `backfill.rollup_tokens` (`.opencode/specs/token-rollup`
    R2.3, D3): the pass names its own sessions and the journal half owns the SQL,
    so `telemetry` never reaches `backfill` or `sqlite3`. A list is whatever the
    pass wrote this tick; an empty one runs no `UPDATE` and returns `0` (an idle
    tick is not a failure). `None` would mean every session with `turn` spans and
    is the repair's own call, not this wrapper's business.

    Never raises: a rollup that throws is a `rollup-failed` problem and `None`,
    because the caller is a fifteen-minute timer and "unknown" must not read as
    `0`.
    """
    try:
        return backfill.rollup_tokens(conn, session_ids)
    except Exception as exc:  # noqa: BLE001 - a rollup never crashes the pass
        problems.append("rollup-failed: %s: %s" % (type(exc).__name__, exc))
        return None


def reconcile(conn, now, problems):
    """One dispatch-reconcile pass over the journal `conn` holds; the counts.

    The end of an ingest (`backfill.reconcile`, `.opencode/specs/metrics-reconcile/
    design.md`): after the facts are written, every `running` dispatch whose task
    is `merged`/`closed` or whose id is in no live terminal is settled. `now` is
    the pass's own clock and decides the age rule only.

    The live-terminal lookup is this module's, not the caller's: an ingest layer
    may not reach `terminals`, so the pass that wants the age rule asks here. A
    lookup that cannot answer (`None`) disables the age rule and nothing else -
    the task-based rules run anyway, and the aged rows it left `running` come back
    as `unverifiable` - so a broken `orca` call never stops a merge from settling.

    Never raises: a reconcile that throws is a `reconcile-failed` problem and the
    counts it would have returned as zeros, because the caller is a timer.
    """
    try:
        return backfill.reconcile(conn, now=_moment(now), ask_titles=terminals.live_terminal_titles)
    except Exception as exc:  # noqa: BLE001 - a reconcile never crashes the pass
        problems.append("reconcile-failed: %s: %s" % (type(exc).__name__, exc))
        return {"settled": 0, "byReason": {}, "kept": 0, "unverifiable": 0}


def _moment(now):
    """The pass's clock as an aware datetime; a stamp is parsed, an instant kept.

    `ingest` hands its `now` through as it was given (a timer's instant, a test's
    ISO stamp), and the reconcile's age rule subtracts it from parsed stamps, so
    the one place that adapts it is here, at the drop into `backfill`. `None`
    stays `None` and the reconcile reads the wall clock, as its own default says.
    """
    if now is None or isinstance(now, dt.datetime):
        return now
    return parse_ts(now)


# The `spans` write-freeze, lifted (`metrics-kiro-ingest` task 3). It was kept
# false while the trace halves were being re-plumbed, so an ingest pass left the
# table exactly as it found it and the two halves' rows stayed comparable; the
# switch's own comment said it was meant to be turned back on once they settled,
# and Requirement 2 of `metrics-kiro-ingest` is the thing that needs written
# spans (a turn span per `turn_start`, `spans.runtime='kiro'`).
#
# This is still the **one** place the ingest's span writer passes through:
# `telemetry/ingest.py` calls `write_spans` for every span it reads, so the switch
# decides whether the table moves, and there is no second write path. A pass now
# writes `tool` and `interaction` spans beside the Kiro `sessions` rows and
# `backfill`'s own span plan; nothing else about a pass changed.
SPANS_WRITABLE = True


def write_spans(conn, fact, problems):
    """The spans one record contributes, through `cmd_span`; the count written.

    `SPANS_WRITABLE` is the one switch this passes through (`True` since
    `metrics-kiro-ingest` task 3); while it was false the function wrote nothing
    and returned 0 for every shape, so a pass left the `spans` table untouched.

    Two shapes reach here, and both upsert on `span_id`, so a repeated write
    rewrites one row:

    * one **span record** (`telemetry/ingest.py` reads a session's spans and hands
      them over one at a time): `span_id`, `session_id`, `kind`, `status`,
      `duration_ms`, the tool fields and `attrs`.
    * a **session fact** (the shape `write_facts` writes) carries an `id` and its
      transcript spans under `spans`; an envelope fact has none, by contract
      (P1: an envelope session has no spans, and no metric is invented for it).

    A span record is recognised by carrying its own `span_id` and no `id`; a
    session record never does, because its key is `runtime:session_id`.
    """
    if not SPANS_WRITABLE:
        return 0
    if fact.get("span_id") and not fact.get("id"):
        return _write_one(conn, fact, problems)
    written = 0
    for span in fact.get("spans") or []:
        written += _write_one(conn, span, fact, problems)
    return written


def _write_one(conn, span, fact=None, problems=None):
    """One span row through `cmd_span`; a bad row is a problem, never a raise."""
    problems = problems if problems is not None else []
    try:
        commands.cmd_span(conn, _SpanArgs(span, fact))
        return 1
    except Exception as exc:  # noqa: BLE001 - one bad row never stops the pass
        problems.append("span-unwritable: %s: %s"
                        % (span.get("span_id"), "%s: %s" % (type(exc).__name__, exc)))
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


class _SpanArgs:
    """`cmd_span`'s `args`, filled from one span dict, or from a fact's span.

    A transcript span (`Span` record) comes from an adapter and its session is
    the fact; `session_id` is explicit first, the fact's own `id` second.
    """

    def __init__(self, span, fact=None):
        fact = fact or {}
        self.dry_run = False
        self.span_id = span.get("span_id")
        self.session_id = (span.get("session_id") or fact.get("id")
                           or span.get("session"))
        self.dispatch_id = span.get("dispatch_id") or fact.get("dispatch_id")
        self.task_key = span.get("task_key") or fact.get("task_key")
        self.repo = span.get("repo") or fact.get("repo")
        self.spec = span.get("spec") or fact.get("spec")
        self.runtime = span.get("runtime") or fact.get("runtime")
        self.agent = span.get("agent") or fact.get("agent")
        self.model = span.get("model") or fact.get("model")
        self.kind = span.get("kind")
        self.ordinal = span.get("ordinal")
        self.parent_span_id = span.get("parent_span_id")
        self.started_at = span.get("started_at")
        self.ended_at = span.get("ended_at")
        self.duration_ms = span.get("duration_ms")
        self.status = span.get("status")
        self.error_class = span.get("error_class")
        self.finish_reason = span.get("finish_reason")
        self.tokens_in = span.get("tokens_in")
        self.tokens_out = span.get("tokens_out")
        self.cache_read = span.get("tokens_cache_read", span.get("cache_read"))
        self.cache_write = span.get("tokens_cache_write", span.get("cache_write"))
        self.reasoning_tokens = span.get("tokens_reasoning", span.get("reasoning_tokens"))
        self.cost_rub = span.get("cost_rub")
        self.credits = span.get("credits")
        self.ttft_ms = span.get("ttft_ms")
        self.ttft_kind = span.get("ttft_kind")
        self.tool_name = span.get("tool_name")
        self.tool_call_id = span.get("tool_call_id")
        self.tool_ok = span.get("tool_ok")
        self.source_path = span.get("source_path")
        self.source_offset = span.get("source_offset")
        self.join_kind = span.get("join_kind")
        self.join_confidence = span.get("join_confidence")
        self.capability = span.get("capability") or "envelope"
        self.attrs_json = _json(span.get("attrs"))


__all__ = ["SPANS_WRITABLE", "close", "connect", "read_cursor", "reconcile",
           "rollup", "write_cursor", "write_facts", "write_spans"]
