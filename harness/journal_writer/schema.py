"""The journal's schema, the table metadata the upsert reads, and the connection.

`schema_version 2` is the contract the dashboard reads back through
`harness/sources/journal.py`: the tables, their columns and the indexes are
exactly what `test_harness_db.py` asserts, because that test drives the real CLI
and compares what landed in the file. Version 2 adds the trace tables of
`.opencode/specs/telemetry-plane/design.md` (`sessions`, `spans`, `judgements`,
`telemetry_meta`) and three `dispatches` columns; it adds nothing to the version 1
tables beyond those columns, so a version 1 file keeps every row it had.

`COLUMNS` and `CONFLICT_KEYS` are the writer's own view of the same tables: the
upsert needs to know which columns a table owns and which of them identify a
row, and `describe_upsert` prints both in a `--dry-run`.
"""
import os
import sqlite3

from harness.journal_writer.paths import Unavailable, db_path_of

SCHEMA_VERSION = 2

# The version 1 DDL, unchanged: a file written before the trace tables still
# opens, and `ensure_schema` upgrades it in place.
SCHEMA_SQL_V1 = """
CREATE TABLE IF NOT EXISTS schema_meta (version INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS tasks (
  key TEXT PRIMARY KEY, repo TEXT, task TEXT, spec TEXT, task_num TEXT,
  base TEXT, base_commit TEXT, branch TEXT, parent TEXT, status TEXT,
  created_at TEXT, closed_at TEXT, merged_at TEXT, merge_head TEXT,
  last_commit_at TEXT, last_commit_sha TEXT,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_status ON tasks(status);

CREATE TABLE IF NOT EXISTS dispatches (
  id TEXT PRIMARY KEY, task_key TEXT NOT NULL, role TEXT, agent TEXT,
  runtime TEXT, model TEXT, brief_path TEXT, started_at TEXT, finished_at TEXT,
  exit_code INTEGER, status TEXT, credits REAL, cost_rub REAL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS dispatches_task ON dispatches(task_key);

CREATE TABLE IF NOT EXISTS gates (
  id TEXT PRIMARY KEY, task_key TEXT NOT NULL, kind TEXT, model TEXT,
  verdict TEXT, started_at TEXT, finished_at TEXT, credits REAL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS gates_task ON gates(task_key);

CREATE TABLE IF NOT EXISTS spec_items (
  repo TEXT NOT NULL, spec TEXT NOT NULL, num TEXT NOT NULL, marker TEXT NOT NULL,
  updated_at TEXT NOT NULL, PRIMARY KEY (repo, spec, num)
);

CREATE TABLE IF NOT EXISTS costs (
  key TEXT PRIMARY KEY, repo TEXT, spec TEXT, task TEXT, created_at TEXT,
  runtime TEXT, model TEXT, cost_rub REAL, cost_work_rub REAL,
  cost_gate_routine_rub REAL, cost_gate_deep_rub REAL,
  credits REAL, tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER,
  currency TEXT, parts_json TEXT, updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
  task_key TEXT, payload TEXT
);
CREATE INDEX IF NOT EXISTS events_at ON events(at);
"""

# The version 2 trace tables, copied from `design.md` («Схема v2») and given the
# `IF NOT EXISTS` the rest of the writer's DDL carries so a second `init` is a
# no-op by construction rather than by luck.
SCHEMA_SQL_V2 = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,                 -- runtime:session_id
  runtime TEXT NOT NULL, session_id TEXT NOT NULL,
  origin TEXT NOT NULL,                -- dispatch|interactive|automation|subagent|probe
  dispatch_id TEXT, task_key TEXT, repo TEXT, spec TEXT,
  agent TEXT, role TEXT,               -- role только у dispatch
  models_json TEXT, provider TEXT, purpose TEXT, attribution_json TEXT,
  started_at TEXT, ended_at TEXT, last_event_at TEXT,
  turns INTEGER, tool_calls INTEGER, tool_errors INTEGER,
  tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER,
  cache_write INTEGER, reasoning_tokens INTEGER,
  cost_rub REAL, cost_kind TEXT, credits REAL, credit_kind TEXT,
  parent_session_id TEXT, join_kind TEXT, join_confidence REAL,
  liveness TEXT, capability TEXT NOT NULL, attrs_json TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_origin_at ON sessions(origin, started_at);
CREATE INDEX IF NOT EXISTS sessions_dispatch ON sessions(dispatch_id);
CREATE INDEX IF NOT EXISTS sessions_live ON sessions(liveness, last_event_at);

CREATE TABLE IF NOT EXISTS spans (
  span_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
  dispatch_id TEXT, task_key TEXT, repo TEXT, spec TEXT,
  runtime TEXT, agent TEXT, model TEXT, kind TEXT NOT NULL,     -- session|turn|tool|interaction
  ordinal INTEGER, parent_span_id TEXT,
  started_at TEXT, ended_at TEXT, duration_ms INTEGER,
  status TEXT, error_class TEXT, finish_reason TEXT,
  tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER,
  cache_write INTEGER, reasoning_tokens INTEGER,
  cost_rub REAL, credits REAL, ttft_ms INTEGER, ttft_kind TEXT,
  tool_name TEXT, tool_call_id TEXT, tool_ok INTEGER,
  source_path TEXT, source_offset INTEGER,
  join_kind TEXT, join_confidence REAL, capability TEXT NOT NULL,
  attrs_json TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS spans_session ON spans(session_id);
CREATE INDEX IF NOT EXISTS spans_kind ON spans(kind);

CREATE TABLE IF NOT EXISTS judgements (
  id TEXT PRIMARY KEY, session_id TEXT, span_id TEXT,
  judge_model TEXT, rubric TEXT, rubric_version TEXT,
  score REAL, verdict TEXT, rationale TEXT,
  cost_rub REAL, evidence_path TEXT, created_at TEXT, updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telemetry_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL,
                                           updated_at TEXT NOT NULL);

-- harness-in-vm 8: the presence snapshot the ingest writes (design, «Схема
-- журнала»). One row per terminal handle; `received_at` is the snapshot's own
-- `pushedAt`, so "is this terminal confirmed" is "now minus received_at <= TTL".
-- A row the next snapshot no longer names is kept: its age is data, not noise.
-- The column list is `PRESENCE_COLUMNS`, in this order.
CREATE TABLE IF NOT EXISTS presence (
  handle TEXT PRIMARY KEY, title TEXT NOT NULL, status TEXT,
  last_output_at TEXT, dispatch_id TEXT, received_at TEXT NOT NULL,
  source TEXT, dispatch_known INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS presence_received ON presence(received_at);
"""

SCHEMA_SQL = SCHEMA_SQL_V1 + SCHEMA_SQL_V2

# `dispatches` columns version 2 added. `ensure_schema` reads
# `PRAGMA table_info` and runs one `ALTER TABLE` per column that is still
# missing, because `CREATE TABLE IF NOT EXISTS` never widens a table that exists.
DISPATCH_COLUMNS_V2 = {
    "session_id": "TEXT",
    "join_kind": "TEXT",
    "capability": "TEXT",
}

# harness-in-vm 8: the sender's own event id, kept beside the journal's
# `INTEGER AUTOINCREMENT` key so no existing reader of `events` changes (R4.2).
# `events.id` keeps its type; the idempotency key is this column's unique index,
# created after the column exists (a v1 file has neither).
EVENT_COLUMNS_V2 = {"external_id": "TEXT"}
EVENTS_EXTERNAL_INDEX = "events_external"

# The presence snapshot's columns, in table order. `handle` is the identity: a
# later snapshot replaces a row, and a row its snapshot no longer names is left
# alone so its age keeps growing (`agents.presence`, R4.3).
PRESENCE_COLUMNS = ("handle", "title", "status", "last_output_at", "dispatch_id",
                    "received_at", "source", "dispatch_known")

# Columns each table owns, in schema order. `updated_at` is added automatically.
COLUMNS = {
    "schema_meta": ["version"],
    "tasks": ["repo", "task", "spec", "task_num", "base", "base_commit", "branch",
              "parent", "status", "created_at", "closed_at", "merged_at", "merge_head",
              "last_commit_at", "last_commit_sha"],
    "dispatches": ["task_key", "role", "agent", "runtime", "model", "brief_path",
                   "started_at", "finished_at", "exit_code", "status", "credits", "cost_rub",
                   "session_id", "join_kind", "capability"],
    "gates": ["task_key", "kind", "model", "verdict", "started_at", "finished_at", "credits"],
    "spec_items": ["repo", "spec", "num", "marker"],
    "costs": ["repo", "spec", "task", "created_at", "runtime", "model", "cost_rub",
              "cost_work_rub", "cost_gate_routine_rub", "cost_gate_deep_rub", "credits",
              "tokens_in", "tokens_out", "cache_read", "currency", "parts_json"],
    "events": ["at", "kind", "task_key", "payload"],
    "sessions": ["runtime", "session_id", "origin", "dispatch_id", "task_key", "repo",
                 "spec", "agent", "role", "models_json", "provider", "purpose",
                 "attribution_json", "started_at", "ended_at", "last_event_at", "turns",
                 "tool_calls", "tool_errors", "tokens_in", "tokens_out", "cache_read",
                 "cache_write", "reasoning_tokens", "cost_rub", "cost_kind", "credits",
                 "credit_kind", "parent_session_id", "join_kind", "join_confidence",
                 "liveness", "capability", "attrs_json"],
    "spans": ["session_id", "dispatch_id", "task_key", "repo", "spec", "runtime", "agent",
              "model", "kind", "ordinal", "parent_span_id", "started_at", "ended_at",
              "duration_ms", "status", "error_class", "finish_reason", "tokens_in",
              "tokens_out", "cache_read", "cache_write", "reasoning_tokens", "cost_rub",
              "credits", "ttft_ms", "ttft_kind", "tool_name", "tool_call_id", "tool_ok",
              "source_path", "source_offset", "join_kind", "join_confidence", "capability",
              "attrs_json"],
    "judgements": ["session_id", "span_id", "judge_model", "rubric", "rubric_version",
                   "score", "verdict", "rationale", "cost_rub", "evidence_path",
                   "created_at"],
    "telemetry_meta": ["value"],
}

CONFLICT_KEYS = {
    "tasks": ["key"],
    "dispatches": ["id"],
    "gates": ["id"],
    "spec_items": ["repo", "spec", "num"],
    "costs": ["key"],
    "sessions": ["id"],
    "spans": ["span_id"],
    "judgements": ["id"],
    "telemetry_meta": ["key"],
}

# The three reads `query --name` offers. They name the questions the hooks and
# `harness-ledger.ps1` ask, so a caller never hand-rolls the same SELECT twice.
QUERY_PRESETS = {
    "tasks-active": "SELECT * FROM tasks WHERE closed_at IS NULL ORDER BY key",
    "dispatching": "SELECT * FROM dispatches WHERE status = 'running' ORDER BY id",
    "gates-recent": ("SELECT * FROM gates "
                     "ORDER BY COALESCE(finished_at, started_at, updated_at) DESC LIMIT 50"),
}


def connect(args, create=True):
    """Open the DB, or raise Unavailable. Never lets a storage error escape."""
    path = db_path_of(args)
    if not create and not os.path.exists(path):
        raise Unavailable("database missing: %s" % path)
    try:
        conn = sqlite3.connect(path, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        if create:
            conn.execute("PRAGMA journal_mode=WAL")
        return conn
    except (sqlite3.Error, OSError) as exc:
        raise Unavailable("%s: %s" % (path, exc))


def _add_missing_dispatch_columns(conn):
    """`ALTER TABLE dispatches ADD COLUMN` for the columns a version 1 file lacks.

    `PRAGMA table_info` is the only honest answer to "does this file have the
    column": the DDL ran with `IF NOT EXISTS`, so an old `dispatches` survived it
    untouched. One ALTER per missing column, so a file that already has all three
    - a version 2 file - takes no write at all.
    """
    present = {row["name"] for row in conn.execute("PRAGMA table_info(dispatches)")}
    for name, sql_type in DISPATCH_COLUMNS_V2.items():
        if name not in present:
            conn.execute("ALTER TABLE dispatches ADD COLUMN %s %s" % (name, sql_type))


def _add_missing_event_columns(conn):
    """`events.external_id` for a file that predates it, then its unique index.

    Both steps are idempotent: the ALTER runs only when `PRAGMA table_info` does
    not name the column, and the index is created with `IF NOT EXISTS` after the
    column exists - it cannot be folded into `SCHEMA_SQL_V2`, because on a v1
    file the script runs before this ALTER and would name a missing column.
    """
    present = {row["name"] for row in conn.execute("PRAGMA table_info(events)")}
    for name, sql_type in EVENT_COLUMNS_V2.items():
        if name not in present:
            conn.execute("ALTER TABLE events ADD COLUMN %s %s" % (name, sql_type))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS %s ON events(external_id)"
                 % EVENTS_EXTERNAL_INDEX)


def _write_version(conn):
    """`schema_meta` holds exactly one row: insert it, or move it to SCHEMA_VERSION."""
    row = conn.execute("SELECT version FROM schema_meta LIMIT 1").fetchone()
    if row is None:
        conn.execute("INSERT INTO schema_meta (version) VALUES (?)", (SCHEMA_VERSION,))
    elif int(row["version"]) != SCHEMA_VERSION:
        conn.execute("UPDATE schema_meta SET version = ?", (SCHEMA_VERSION,))


def ensure_schema(conn):
    """Create or upgrade to `SCHEMA_VERSION` in place; never loses a row.

    A version 1 file gets the four trace tables, the three `dispatches` columns
    and the version bump; every existing row stays where it was, and a second run
    finds nothing missing and writes nothing.
    """
    conn.executescript(SCHEMA_SQL)
    _add_missing_dispatch_columns(conn)
    _add_missing_event_columns(conn)
    _write_version(conn)
    row = conn.execute("SELECT version FROM schema_meta LIMIT 1").fetchone()
    return row["version"]


def finish(conn):
    """`executescript` self-commits its own block only; keep every later write too."""
    try:
        conn.commit()
    except sqlite3.Error:
        pass


def shutdown(conn):
    """Commit, then close without ever raising: a close that throws loses the file."""
    finish(conn)
    try:
        conn.close()
    except BaseException:  # noqa: BLE001 - a teardown never fails a completed write
        pass


# -- the ingest's write path (`harness-in-vm` 8) ---------------------------- #
#
# The HTTP handler owns the routes and the codes; every statement it needs is
# here, in the module that already owns the one writable connection to the
# journal (`tests/test_readonly.py` names this path, and only this one). The
# handler never spells a table's columns and never opens a file.

def connect_path(path, create=True):
    """A writable connection at `path`, or `Unavailable` - never a raw error."""
    try:
        conn = sqlite3.connect(path, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        if create:
            conn.execute("PRAGMA journal_mode=WAL")
        return conn
    except (sqlite3.Error, OSError) as exc:
        raise Unavailable("%s: %s" % (path, exc))


def open_writer(path):
    """The ingest's connection to the journal, schema ensured.

    A database that cannot be opened *or* upgraded is `Unavailable`, which the
    handler turns into `503` ("try later") instead of `500` (R4.8). The first
    push on a fresh `harness-store` volume creates the file and every table -
    `CREATE TABLE IF NOT EXISTS` plus the two additive migrations, nothing else.
    """
    conn = connect_path(path)
    try:
        ensure_schema(conn)
    except (sqlite3.Error, OSError) as exc:
        shutdown(conn)
        raise Unavailable("%s: %s" % (path, exc))
    return conn


def last_presence_at(conn):
    """`MAX(presence.received_at)`: the pushedAt of the last accepted snapshot."""
    row = conn.execute("SELECT MAX(received_at) FROM presence").fetchone()
    return row[0] if row is not None else None


def dispatch_ids(conn):
    """Every dispatch id in the journal, for the `dispatchId in title` rule."""
    return [row[0] for row in conn.execute("SELECT id FROM dispatches")]


def resolve_dispatch(title, dispatch_id, ids):
    """`(dispatch_id, known)`: the id the title proves and the journal confirms.

    The launcher signs a terminal with the full dispatch id inside its `title`
    (`journal_writer/terminals.py:5-7`), and the sender's `dispatchId` is not
    trusted as a link on its own (R4.6): an id is known only when it appears in
    the title *and* the journal has a row for it. A title with no journal id is
    accepted with `known=False`, and the sent id is kept so the page can say
    which one the sender claimed.
    """
    sent = dispatch_id or ""
    if sent and sent in title and sent in ids:
        return sent, True
    for one in ids:
        if one and one in title:
            return one, True
    return sent, False


def _transaction(conn, statements):
    """Run `statements` (a callable) inside one write transaction, then commit."""
    conn.execute("BEGIN")
    try:
        result = statements()
        conn.execute("COMMIT")
        return result
    except sqlite3.Error:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise


def write_presence(conn, source, received_at, rows):
    """Replace this snapshot's rows by `handle`; returns how many were written.

    One transaction, so a failure halfway leaves the previous snapshot intact.
    A handle this snapshot does not name keeps its row (and its older
    `received_at`): the read side reports age, it never deletes evidence.
    """
    def statements():
        for row in rows:
            conn.execute(
                "INSERT INTO presence (%s) VALUES (%s)"
                " ON CONFLICT(handle) DO UPDATE SET title = excluded.title,"
                " status = excluded.status, last_output_at = excluded.last_output_at,"
                " dispatch_id = excluded.dispatch_id, received_at = excluded.received_at,"
                " source = excluded.source, dispatch_known = excluded.dispatch_known"
                % (", ".join(PRESENCE_COLUMNS),
                   ", ".join("?" for _ in PRESENCE_COLUMNS)),
                (row["handle"], row["title"], row.get("status"),
                 row.get("last_output_at"), row.get("dispatch_id"), received_at,
                 source, 1 if row.get("dispatch_known") else 0))
        return len(rows)

    return _transaction(conn, statements)


def insert_events(conn, events):
    """Insert events whose `external_id` is new; `(accepted, duplicate)`.

    `events.id` stays the journal's own `INTEGER AUTOINCREMENT`; the sender's id
    lives in `external_id` and its unique index is the idempotency key, so a
    whole batch re-sent after a timeout lands once (R4.2).
    """
    def statements():
        accepted = duplicate = 0
        for event in events:
            cursor = conn.execute(
                "INSERT INTO events (at, kind, task_key, payload, external_id)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT(external_id) DO NOTHING",
                (event["at"], event["kind"], event.get("task_key"),
                 event.get("payload"), event["id"]))
            if cursor.rowcount:
                accepted += 1
            else:
                duplicate += 1
        return accepted, duplicate

    return _transaction(conn, statements)

