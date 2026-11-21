"""The journal's schema, the table metadata the upsert reads, and the connection.

`schema_version 1` is the contract the dashboard reads back through
`harness/sources/journal.py`: the tables, their columns and the indexes are
exactly what `test_harness_db.py` asserts, because that test drives the real CLI
and compares what landed in the file.

`COLUMNS` and `CONFLICT_KEYS` are the writer's own view of the same tables: the
upsert needs to know which columns a table owns and which of them identify a
row, and `describe_upsert` prints both in a `--dry-run`.
"""
import os
import sqlite3

from harness.journal_writer.paths import Unavailable, db_path_of

SCHEMA_VERSION = 1

SCHEMA_SQL = """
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

# Columns each table owns, in schema order. `updated_at` is added automatically.
COLUMNS = {
    "schema_meta": ["version"],
    "tasks": ["repo", "task", "spec", "task_num", "base", "base_commit", "branch",
              "parent", "status", "created_at", "closed_at", "merged_at", "merge_head",
              "last_commit_at", "last_commit_sha"],
    "dispatches": ["task_key", "role", "agent", "runtime", "model", "brief_path",
                   "started_at", "finished_at", "exit_code", "status", "credits", "cost_rub"],
    "gates": ["task_key", "kind", "model", "verdict", "started_at", "finished_at", "credits"],
    "spec_items": ["repo", "spec", "num", "marker"],
    "costs": ["repo", "spec", "task", "created_at", "runtime", "model", "cost_rub",
              "cost_work_rub", "cost_gate_routine_rub", "cost_gate_deep_rub", "credits",
              "tokens_in", "tokens_out", "cache_read", "currency", "parts_json"],
    "events": ["at", "kind", "task_key", "payload"],
}

CONFLICT_KEYS = {
    "tasks": ["key"],
    "dispatches": ["id"],
    "gates": ["id"],
    "spec_items": ["repo", "spec", "num"],
    "costs": ["key"],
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


def ensure_schema(conn):
    conn.executescript(SCHEMA_SQL)
    row = conn.execute("SELECT version FROM schema_meta LIMIT 1").fetchone()
    if row is None:
        conn.execute("INSERT INTO schema_meta (version) VALUES (?)", (SCHEMA_VERSION,))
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
