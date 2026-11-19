#!/usr/bin/env python3
"""harness-db.py - the only writer of `state/harness.db` (SQLite, schema_version 1).

The orchestrator hooks call this script at the moment an event happens; the
dashboard server only reads the same file. Standard library only: sqlite3 for
storage, argparse for the CLI, json for payloads and output.

Exit codes: 0 = written (or the plan printed), 2 = bad arguments (a quoted
`sqlite3` command line is bad arguments too), 3 = the database is unavailable.
Code 3 never tracebacks; the same invocation is appended to
`harness-db-outbox.jsonl` next to the DB, and every successful command drains
that queue first.

Commands:

    harness-db.py init
    harness-db.py task       --key K [--repo --task --spec --task-num --base --base-commit
                                      --branch --parent --status --created-at --closed-at
                                      --merged-at --merge-head --last-commit-at --last-commit-sha]
    harness-db.py dispatch   --id D --task K [--role --agent --runtime --model --brief
                                      --started-at --finished-at --exit-code --status
                                      --credits --cost-rub]
    harness-db.py gate       --id G --task K --kind routine|deep [--model --verdict
                                      --started-at --finished-at --credits]
    harness-db.py spec-item  --repo R --spec S --num N --marker " "|"~"|"x"
    harness-db.py event      --kind K [--task KEY] [--payload-json JSON | --payload-file PATH]
    harness-db.py backfill   --ledger PATH --overhead PATH --state PATH
    harness-db.py query      --sql SQL | --name tasks-active|dispatching|gates-recent
    harness-db.py <command>  [--db PATH] [--dry-run]

`--db` and `--dry-run` are accepted on either side of the command word. Every
writing command prints one line of JSON {"ok": true, "table": ..., "key": ...};
`--dry-run` prints {"ok": true, "dryRun": true, ...} with the tables, columns and
parameters it would write, and writes nothing at all.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sqlite3
import sys

SCHEMA_VERSION = 1
OUTBOX_NAME = "harness-db-outbox.jsonl"
DB_NAME = "harness.db"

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

QUERY_PRESETS = {
    "tasks-active": "SELECT * FROM tasks WHERE closed_at IS NULL ORDER BY key",
    "dispatching": "SELECT * FROM dispatches WHERE status = 'running' ORDER BY id",
    "gates-recent": ("SELECT * FROM gates "
                     "ORDER BY COALESCE(finished_at, started_at, updated_at) DESC LIMIT 50"),
}

# `query` must never become a second writer, and a mis-quoted
# `sqlite3 harness.db "select ..."` degenerates into a bare path (exit code 2).
READ_ONLY_VERBS = ("select", "with", "pragma")


# --------------------------------------------------------------------------- helpers

def now_iso():
    """UTC timestamp with microseconds, the same shape the state file uses."""
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def default_state_dir():
    return os.path.join(os.path.expanduser("~"), ".config", "opencode", "state")


def db_path_of(args):
    path = getattr(args, "db", None)
    if path:
        return os.path.abspath(path)
    fallback = getattr(args, "_persisted_db", None)
    if fallback:
        return os.path.abspath(fallback)
    return os.path.join(default_state_dir(), DB_NAME)


def persist_db(args):
    """Remember where this invocation wrote, so a queued replay hits the same file."""
    setattr(args, "_persisted_db", db_path_of(args))


def state_dir_of(args):
    """The state directory: explicit `--outbox`/`HARNESS_DB_STATE_DIR`, else the default.

    Tests point this at a temp dir so they never touch the real
    `~/.config/opencode/state/harness-db-outbox.jsonl`.
    """
    explicit = getattr(args, "outbox", None)
    if explicit:
        return os.path.abspath(explicit)
    override = os.environ.get("HARNESS_DB_STATE_DIR")
    if override:
        return os.path.abspath(override)
    return default_state_dir()


def outbox_path_of(args):
    """The queue: `harness-db-outbox.jsonl` in the state directory.

    `--db P` only moves the DB; the queue stays where a later successful call will
    look for it. When the DB's own folder exists the queue lives there instead, so
    a per-test DB stays isolated; but a DB pointing at a folder that does not exist
    - a fresh machine, a moved state dir - must never take the queue with it.
    """
    db_folder = os.path.dirname(db_path_of(args))
    if getattr(args, "db", None) and os.path.isdir(db_folder):
        return os.path.join(db_folder, OUTBOX_NAME)
    return os.path.join(state_dir_of(args), OUTBOX_NAME)


class Unavailable(Exception):
    """The database cannot be opened, created or written (exit code 3)."""


class BadQuery(Exception):
    """The invocation is rejected before touching the database (exit code 2)."""


class CleanArgParser(argparse.ArgumentParser):
    """argparse that answers a bad command line with exit code 2, not 1."""

    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: error: %s\n" % (self.prog, message))
        raise SystemExit(2)


def warn(message):
    """`db-write-failed:` must survive a wrapper that only captured the command's own stderr."""
    sys.stderr.write(message + "\n")
    sys.stderr.flush()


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


def outbox_append(args, argv):
    """Record an invocation whose database was unavailable. Never raises.

    The queue is written to `outbox_path_of`; when that file cannot be created
    (a read-only home, a missing volume) the state directory is tried next, and if
    that also fails `outbox-failed:` goes to stderr. The call still exits 3 either
    way - a lost write is reported, never hidden.
    """
    line = json.dumps({"at": now_iso(), "argv": argv, "db": db_path_of(args)},
                      ensure_ascii=False)
    candidates = [outbox_path_of(args)]
    fallback = os.path.join(state_dir_of(args), OUTBOX_NAME)
    if fallback not in candidates:
        candidates.append(fallback)
    for target in candidates:
        try:
            with open(target, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            return True
        except OSError:
            continue
    warn("outbox-failed: could not queue %r in %s"
         % (argv[:1], " or ".join(candidates)))
    return False


def outbox_paths(args):
    """Every place a queue may have been written: next to the DB, then the state dir."""
    primary = outbox_path_of(args)
    fallback = os.path.join(state_dir_of(args), OUTBOX_NAME)
    return [primary] if fallback == primary else [primary, fallback]


def outbox_entries(args, only=None):
    """Every queued line as `(path, entry)`; `only` restricts it to files seen earlier."""
    entries = []
    for path in outbox_paths(args):
        if only is not None and path not in only:
            continue
        for entry in _read_outbox_file(path):
            entries.append((path, entry))
    return entries


def _ancestors(folder):
    while folder:
        yield folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return
        folder = parent


def _read_outbox_file(path):
    if not os.path.exists(path):
        return []
    entries = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw in handle:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    entry = json.loads(raw)
                except ValueError:
                    continue
                argv = entry.get("argv") if isinstance(entry, dict) else None
                if isinstance(argv, list) and argv:
                    entries.append([str(part) for part in argv])
    except OSError:
        return []
    return entries


def outbox_clear(args, paths=None):
    """Empty the queue files; a file that cannot be truncated is left for the next run."""
    for path in (paths if paths is not None else [outbox_path_of(args)]):
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            pass


def _strip_flags(argv):
    """An outbox argv minus the global flags: it replays against this DB, for real."""
    out, skip = [], False
    for part in argv:
        if skip:
            skip = False
            continue
        if part == "--dry-run":
            continue
        if part in ("--db", "--outbox"):
            skip = True
            continue
        if part.startswith("--db=") or part.startswith("--outbox="):
            continue
        out.append(part)
    return out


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


# --------------------------------------------------------------------------- CLI

COMMANDS = ("init", "task", "dispatch", "gate", "spec-item", "event", "backfill", "query")


def build_parser():
    """The one parser. `--db`/`--outbox`/`--dry-run` are accepted before or after the command."""
    common = CleanArgParser(add_help=False)
    common.add_argument("--db", metavar="PATH", default=None,
                        help="override the database location")
    common.add_argument("--outbox", metavar="DIR", default=None,
                        help="state directory holding harness-db-outbox.jsonl "
                             "(default: ~/.config/opencode/state, or $HARNESS_DB_STATE_DIR)")
    common.add_argument("--dry-run", action="store_true", default=False,
                        help="write nothing")

    parser = CleanArgParser(prog="harness-db.py",
                            description="Write and read state/harness.db (schema_version 1).")
    # A root copy of these flags is rejected on purpose: argparse keeps the last
    # action per dest, so a root `--db` would be overwritten by the subcommand's
    # default. `main` moves the flags behind the command before parsing, so both
    # `--db P task …` and `task … --db P` work without a confusing shadow.
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    sub.required = True

    sub.add_parser("init", parents=[common], help="create the schema (idempotent)")

    # No `--task`/`--task-num` column takes the dest `task`: argparse maps
    # `--task` to `args.task`, and that dest is the subcommand name.
    task = sub.add_parser("task", parents=[common], help="upsert a task row")
    task.add_argument("--key", required=True)
    task.add_argument("--task", dest="task_slug")
    for name in ["repo", "spec", "task-num", "base", "base-commit", "branch", "parent",
                 "status", "created-at", "closed-at", "merged-at", "merge-head",
                 "last-commit-at", "last-commit-sha"]:
        task.add_argument("--" + name)

    dispatch = sub.add_parser("dispatch", parents=[common], help="upsert a dispatch row")
    dispatch.add_argument("--id", required=True)
    dispatch.add_argument("--task", dest="task_key", required=True)
    for name in ["role", "agent", "runtime", "model", "brief", "started-at",
                 "finished-at", "exit-code", "status", "credits", "cost-rub"]:
        dispatch.add_argument("--" + name)

    gate = sub.add_parser("gate", parents=[common], help="upsert a gate row")
    gate.add_argument("--id", required=True)
    gate.add_argument("--task", dest="task_key", required=True)
    gate.add_argument("--kind", required=True, choices=["routine", "deep"])
    for name in ["model", "verdict", "started-at", "finished-at", "credits"]:
        gate.add_argument("--" + name)

    spec_item = sub.add_parser("spec-item", parents=[common], help="upsert a spec item marker")
    spec_item.add_argument("--repo", required=True)
    spec_item.add_argument("--spec", required=True)
    spec_item.add_argument("--num", required=True)
    spec_item.add_argument("--marker", required=True, choices=[" ", "~", "x"])

    event = sub.add_parser("event", parents=[common], help="append one event")
    event.add_argument("--kind", required=True)
    event.add_argument("--task", dest="task_key")
    # A file on purpose: PowerShell 5.1 splits an inline `--payload-json` value on
    # spaces, so `"verdict": "CHANGES REQUESTED"` silently lost the whole event.
    source = event.add_mutually_exclusive_group()
    source.add_argument("--payload-json")
    source.add_argument("--payload-file", metavar="PATH",
                        help="read the JSON payload from PATH (UTF-8, BOM tolerated)")

    backfill = sub.add_parser("backfill", parents=[common],
                              help="import ledger, overhead and state rows")
    backfill.add_argument("--ledger")
    backfill.add_argument("--overhead")
    backfill.add_argument("--state", default=None)

    query = sub.add_parser("query", parents=[common], help="read rows as JSON")
    selector = query.add_mutually_exclusive_group(required=True)
    selector.add_argument("--sql")
    selector.add_argument("--name", choices=sorted(QUERY_PRESETS))
    return parser


def _split_argv(argv):
    """`(flags_before_command, command, rest)` - the command word may sit anywhere."""
    for index, part in enumerate(argv):
        if part in COMMANDS:
            return argv[:index], part, argv[index + 1:]
    return list(argv), None, []


def _scan_flags(parts, parser=None):
    """`(dest, value)` for every global flag in `parts`; raises on anything else."""
    flags, index = [], 0
    while index < len(parts):
        part = parts[index]
        if part == "--dry-run":
            flags.append(("dry_run", True))
        elif part == "--db" and index + 1 < len(parts):
            flags.append(("db", parts[index + 1]))
            index += 1
        elif part.startswith("--db="):
            flags.append(("db", part.split("=", 1)[1]))
        elif part == "--outbox" and index + 1 < len(parts):
            flags.append(("outbox", parts[index + 1]))
            index += 1
        elif part.startswith("--outbox="):
            flags.append(("outbox", part.split("=", 1)[1]))
        elif part in ("-h", "--help"):
            (parser or build_parser()).print_help()
            raise SystemExit(0)
        else:
            raise BadQuery("unrecognized argument before the command: %r" % part)
        index += 1
    return flags


VALUE_FLAGS = ("db", "outbox")


def parse_args(argv):
    """Parse `[--db P] [--outbox D] [--dry-run] <command> …` in any flag order.

    A flag written before the command lands on the root parser, and argparse then
    keeps the *last* action per dest - the subcommand's, already defaulted - so the
    command word moves to the front and the pre-command flags move right after it.
    """
    argv = [str(part) for part in argv]
    before, command, rest = _split_argv(argv)
    if not command:
        return build_parser().parse_args(argv)  # argparse reports the missing command
    moved = []
    for dest, value in _scan_flags(before):
        moved.append("--" + dest.replace("_", "-"))
        if dest in VALUE_FLAGS:
            moved.append(value)
    return build_parser().parse_args([command] + moved + rest)


# --------------------------------------------------------------------------- writing

def describe_upsert(table, values):
    """(tables, columns, parameters) of the upsert that `values` would perform."""
    payload = {key: value for key, value in values.items() if value is not None}
    return {"table": table, "tables": [table],
            "columns": sorted(list(payload.keys()) + ["updated_at"]),
            "params": payload}


def upsert(conn, table, values, key_values=None):
    """`INSERT ... ON CONFLICT(...) DO UPDATE`, always refreshing updated_at.

    A column the call did not name keeps its stored value: a partial call
    (`dispatch … --status exited --finished-at …`) must not blank the price and
    the role the earlier call recorded, so the INSERT carries what the stored row
    had and the DO UPDATE then overrides it with this call's columns.
    """
    key_columns = CONFLICT_KEYS[table]
    if key_values is None:
        key_values = [values[column] for column in key_columns]
    payload = {name: value for name, value in values.items() if value is not None}
    payload["updated_at"] = now_iso()
    stored = conn.execute(
        "SELECT * FROM %s WHERE %s"
        % (table, " AND ".join("%s = ?" % column for column in key_columns)),
        key_values).fetchone()
    insert_payload = dict(payload)
    if stored is not None:
        insert_payload = {column: stored[column] for column in COLUMNS[table]}
        insert_payload.update({column: stored[column] for column in key_columns})
        insert_payload.update(payload)
        insert_payload["updated_at"] = payload["updated_at"]
    columns = list(insert_payload.keys())
    placeholders = ", ".join("?" for _ in columns)
    updates = ", ".join("%s = excluded.%s" % (col, col)
                        for col in columns if col not in key_columns)
    conn.execute(
        "INSERT INTO %s (%s) VALUES (%s) ON CONFLICT(%s) DO UPDATE SET %s"
        % (table, ", ".join(columns), placeholders, ", ".join(key_columns), updates),
        [insert_payload[col] for col in columns])


def insert_missing_task(conn, values):
    """`INSERT OR IGNORE` for backfill: creates a task row, never revises one."""
    payload = {key: value for key, value in values.items() if value is not None}
    payload["updated_at"] = now_iso()
    columns = list(payload.keys())
    placeholders = ", ".join("?" for _ in columns)
    conn.execute("INSERT OR IGNORE INTO tasks (%s) VALUES (%s)"
                 % (", ".join(columns), placeholders),
                 [payload[col] for col in columns])


def append_event(conn, kind, task_key=None, payload=None):
    cursor = conn.execute(
        "INSERT INTO events (at, kind, task_key, payload) VALUES (?, ?, ?, ?)",
        (now_iso(), kind, task_key, payload))
    return cursor.lastrowid


# --------------------------------------------------------------------------- backfill sources

def _rows_from_jsonl(path):
    rows = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                rows.append(value)
    return rows


def _ledger_cost_row(row):
    parts = {key: row.get(key) for key in ("parts", "unreconciled")
             if row.get(key) is not None}
    return {
        "key": str(row.get("key")),
        "repo": row.get("repo"),
        "spec": row.get("spec"),
        "task": row.get("task"),
        "created_at": row.get("createdAt"),
        "runtime": row.get("runtime"),
        "model": row.get("model"),
        "cost_rub": row.get("costRub"),
        "cost_work_rub": row.get("costWorkRub"),
        "cost_gate_routine_rub": row.get("costGateRoutineRub"),
        "cost_gate_deep_rub": row.get("costGateDeepRub"),
        "credits": row.get("credits"),
        "tokens_in": row.get("tokensIn"),
        "tokens_out": row.get("tokensOut"),
        "cache_read": row.get("cacheRead"),
        "currency": row.get("currency"),
        "parts_json": json.dumps(parts, ensure_ascii=False) if parts else None,
    }


def _ledger_dispatch_row(row):
    return {
        "id": "ledger:" + str(row.get("key")),
        "task_key": str(row.get("key")),
        "role": "ledger",
        "agent": row.get("agent"),
        "runtime": row.get("runtime"),
        "model": row.get("model"),
        "started_at": row.get("createdAt"),
        "status": row.get("outcome"),
        "credits": row.get("credits"),
        "cost_rub": row.get("costRub"),
    }


def _ledger_task_row(row):
    """Lifecycle columns for a *missing* task row; an existing one is never updated.

    The ledger keeps only `outcome`; a closed row is written with `status` set and
    `closed_at`/`merged_at` empty, so the hooks own the clock from then on.
    """
    outcome = str(row.get("outcome") or "")
    return {
        "key": str(row.get("key")),
        "repo": row.get("repo"),
        "task": row.get("task"),
        "spec": row.get("spec"),
        "task_num": row.get("taskNum"),
        "base": row.get("base"),
        "base_commit": row.get("baseCommit"),
        "parent": row.get("parent") or None,
        "status": outcome or None,
        "created_at": row.get("createdAt"),
        "closed_at": None,
        "merged_at": None,
        "merge_head": row.get("mergeHead") or None,
    }


def _state_task_row(record):
    """A lifecycle row from `orca-orch.json` for tasks the ledger omits."""
    state = record.get("state")
    return {
        "key": str(record.get("key")),
        "repo": record.get("repo"),
        "task": record.get("task"),
        "spec": record.get("spec"),
        "task_num": record.get("taskNum"),
        "base": record.get("base") or record.get("baseBranch"),
        "base_commit": record.get("baseCommit"),
        "branch": record.get("branch"),
        "parent": record.get("parent") or None,
        "status": state or record.get("status") or None,
        "created_at": record.get("createdAt"),
        "closed_at": record.get("closedAt") or None,
        "merged_at": record.get("mergedAt") or None,
        "merge_head": record.get("mergeHead") or None,
        "last_commit_at": record.get("lastCommitAt") or None,
        "last_commit_sha": record.get("lastCommitSha") or None,
    }


def _overhead_cost_row(row):
    kind = str(row.get("kind") or "")
    parts = {"kind": kind, "priced": row.get("priced"),
             "unpricedReason": row.get("unpricedReason"), "provider": row.get("provider")}
    if row.get("parts") is not None:
        parts["parts"] = row.get("parts")
    return {
        "key": str(row.get("key")),
        "repo": row.get("repo"),
        "created_at": row.get("at"),
        "model": row.get("model"),
        "cost_rub": row.get("costRub"),
        "credits": row.get("credits"),
        "tokens_in": row.get("tokensIn"),
        "tokens_out": row.get("tokensOut"),
        "cache_read": row.get("cacheRead"),
        "currency": (row.get("currency") or "").upper() or None,
        "parts_json": json.dumps(parts, ensure_ascii=False),
    }


def plan_backfill(args):
    """The rows `backfill` would write, as (table, op, values), without writing them."""
    plan = []
    if args.ledger and os.path.exists(args.ledger):
        for row in _rows_from_jsonl(args.ledger):
            if not row.get("key"):
                continue
            plan.append(("tasks", "insert-or-ignore", _ledger_task_row(row)))
            plan.append(("costs", "upsert", _ledger_cost_row(row)))
            plan.append(("dispatches", "upsert", _ledger_dispatch_row(row)))
    if args.overhead and os.path.exists(args.overhead):
        for row in _rows_from_jsonl(args.overhead):
            if not row.get("key"):
                continue
            plan.append(("costs", "upsert", _overhead_cost_row(row)))
    if args.state and os.path.exists(args.state):
        with open(args.state, "r", encoding="utf-8") as handle:
            state = json.load(handle)
        tasks = state.get("tasks") or {}
        records = tasks.values() if isinstance(tasks, dict) else tasks
        for record in records:
            if not isinstance(record, dict):
                continue
            # dict-keyed state files carry the key on the mapping, not the record
            key = record.get("key")
            if not key and isinstance(tasks, dict):
                key = next((name for name, value in tasks.items() if value is record), None)
            if not key:
                continue
            plan.append(("tasks", "insert-or-ignore", _state_task_row(dict(record, key=key))))
    return plan


# --------------------------------------------------------------------------- commands

def cmd_init(conn, args):
    if args.dry_run:
        return {"ok": True, "dryRun": True, "table": "schema_meta",
                "key": str(SCHEMA_VERSION), "tables": sorted(COLUMNS.keys()),
                "columns": ["version"], "params": {"version": SCHEMA_VERSION}}
    version = ensure_schema(conn)
    return {"ok": True, "table": "schema_meta", "key": str(version)}


def cmd_task(conn, args):
    values = {
        "key": args.key, "repo": args.repo, "task": args.task_slug, "spec": args.spec,
        "task_num": args.task_num, "base": args.base, "base_commit": args.base_commit,
        "branch": args.branch, "parent": args.parent, "status": args.status,
        "created_at": args.created_at, "closed_at": args.closed_at,
        "merged_at": args.merged_at, "merge_head": args.merge_head,
        "last_commit_at": args.last_commit_at, "last_commit_sha": args.last_commit_sha,
    }
    if args.dry_run:
        out = {"ok": True, "dryRun": True, "key": args.key}
        out.update(describe_upsert("tasks", values))
        return out
    upsert(conn, "tasks", values)
    return {"ok": True, "table": "tasks", "key": args.key}


def _num(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise BadQuery("not a number: %r" % (value,))


def _int(value):
    number = _num(value)
    return None if number is None else int(number)


def cmd_dispatch(conn, args):
    values = {
        "id": args.id, "task_key": args.task_key, "role": args.role, "agent": args.agent,
        "runtime": args.runtime, "model": args.model, "brief_path": args.brief,
        "started_at": args.started_at, "finished_at": args.finished_at,
        "exit_code": _int(args.exit_code), "status": args.status,
        "credits": _num(args.credits), "cost_rub": _num(args.cost_rub),
    }
    if args.dry_run:
        out = {"ok": True, "dryRun": True, "key": args.id}
        out.update(describe_upsert("dispatches", values))
        return out
    upsert(conn, "dispatches", values)
    return {"ok": True, "table": "dispatches", "key": args.id}


def cmd_gate(conn, args):
    values = {
        "id": args.id, "task_key": args.task_key, "kind": args.kind, "model": args.model,
        "verdict": args.verdict, "started_at": args.started_at,
        "finished_at": args.finished_at, "credits": _num(args.credits),
    }
    if args.dry_run:
        out = {"ok": True, "dryRun": True, "key": args.id}
        out.update(describe_upsert("gates", values))
        return out
    upsert(conn, "gates", values)
    return {"ok": True, "table": "gates", "key": args.id}


def cmd_spec_item(conn, args):
    key = "%s/%s/%s" % (args.repo, args.spec, args.num)
    values = {"repo": args.repo, "spec": args.spec, "num": args.num, "marker": args.marker}
    if args.dry_run:
        out = {"ok": True, "dryRun": True, "key": key}
        out.update(describe_upsert("spec_items", values))
        return out
    upsert(conn, "spec_items", values)
    return {"ok": True, "table": "spec_items", "key": key}


def _payload_from_file(path):
    """The stored payload string for `--payload-file PATH`.

    Read as UTF-8 with a BOM tolerated (`utf-8-sig`): a hook that writes the file
    with PowerShell's `Out-File -Encoding utf8` leaves one on the front. Anything
    that is not a JSON object is bad arguments, exactly like `--payload-json`.
    """
    if not os.path.isfile(path):
        raise BadQuery("payload file not found: %s" % path)
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise BadQuery("payload file unreadable: %s: %s" % (path, exc))
    try:
        value = json.loads(text)
    except ValueError:
        raise BadQuery("--payload-file %s is not valid JSON" % path)
    if not isinstance(value, dict):
        raise BadQuery("--payload-file %s is not a JSON object" % path)
    return json.dumps(value, sort_keys=True)


def cmd_event(conn, args):
    payload = args.payload_json
    if payload is not None:
        try:
            json.loads(payload)
        except ValueError:
            raise BadQuery("--payload-json is not valid JSON")
    else:
        payload_file = getattr(args, "payload_file", None)
        if payload_file is not None:
            payload = _payload_from_file(payload_file)
    if args.dry_run:
        return {"ok": True, "dryRun": True, "table": "events", "key": "",
                "tables": ["events"], "columns": COLUMNS["events"],
                "params": {"kind": args.kind, "task_key": args.task_key, "payload": payload}}
    event_id = append_event(conn, args.kind, args.task_key, payload)
    return {"ok": True, "table": "events", "key": str(event_id)}


def cmd_backfill(conn, args):
    if not (args.ledger or args.overhead or args.state):
        raise BadQuery("backfill needs --ledger, --overhead or --state")
    plan = plan_backfill(args)
    if args.dry_run:
        return {"ok": True, "dryRun": True, "table": "costs", "key": "",
                "tables": sorted({entry[0] for entry in plan}),
                "columns": sorted({col for entry in plan for col in entry[2]}),
                "params": {"rows": len(plan)},
                "plan": [{"table": table, "op": op, "key": values.get("key")}
                         for table, op, values in plan]}
    cost_keys, task_keys, dispatch_ids = set(), set(), set()
    conn.execute("SAVEPOINT bf")
    try:
        for table, _op, values in plan:
            if table == "tasks":
                insert_missing_task(conn, values)
                task_keys.add(values["key"])
            elif table == "costs":
                upsert(conn, "costs", values)
                cost_keys.add(values["key"])
            elif table == "dispatches":
                upsert(conn, "dispatches", values)
                dispatch_ids.add(values["id"])
    except sqlite3.Error:
        conn.execute("ROLLBACK TO bf")
        conn.execute("RELEASE bf")
        raise
    conn.execute("RELEASE bf")
    return {"ok": True, "table": "costs", "key": str(len(cost_keys)),
            "tasks": len(task_keys), "costs": len(cost_keys), "dispatches": len(dispatch_ids)}


def cmd_query(conn, args):
    sql = QUERY_PRESETS[args.name] if args.name else args.sql
    verb = sql.lstrip().lower()
    if not verb.startswith(READ_ONLY_VERBS):
        raise BadQuery("query is read-only: %r is not a select" % (sql.strip()[:40],))
    try:
        rows = [dict(row) for row in conn.execute(sql).fetchall()]
    except (sqlite3.Error, sqlite3.Warning) as exc:
        raise BadQuery(str(exc))
    return {"ok": True, "table": "query", "key": args.name or "", "rows": rows}


HANDLERS = {
    "init": cmd_init,
    "task": cmd_task,
    "dispatch": cmd_dispatch,
    "gate": cmd_gate,
    "spec-item": cmd_spec_item,
    "event": cmd_event,
    "backfill": cmd_backfill,
    "query": cmd_query,
}


# --------------------------------------------------------------------------- outbox replay

class _Target:
    """The `args`-shaped carrier `connect` needs: one database path, nothing else."""

    def __init__(self, path):
        self.db = path
        self._persisted_db = path


# `query` is read-only and `init` is unnecessary: the schema exists by definition
# once a connection succeeds.
REPLAYABLE = {"task", "dispatch", "gate", "spec-item", "event", "backfill"}


def replay_outbox(args, only=None):
    """Run every queued invocation, top to bottom; only what is still lost stays.

    The queued argv carries no `--db`: it replays against *this* DB, from *this*
    working directory, for real (a queued line is never a dry run).
    """
    entries = outbox_entries(args, only=only)
    if not entries:
        return 0
    replayed, leftover, touched = 0, [], set()
    for path, entry in entries:
        touched.add(path)
        try:
            parsed = parse_args([part for part in _strip_flags(entry)
                                 if part not in ("--dry-run",)])
            command = parsed.command
        except (SystemExit, BadQuery):
            continue  # an unreplayable line never blocks the rest of the queue
        if command not in REPLAYABLE:
            continue
        try:
            # Connect to *this* invocation's DB: the queued argv names its own
            # (possibly unreachable) path, and that path is what failed.
            conn = connect(_Target(db_path_of(args)))
            try:
                ensure_schema(conn)
                HANDLERS[command](conn, parsed)
                finish(conn)
            finally:
                shutdown(conn)
        except (Unavailable, BadQuery, sqlite3.Error):
            leftover.append((path, entry))
            continue
        replayed += 1
    outbox_clear(args, sorted(touched))
    for path, entry in leftover:
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"at": now_iso(), "argv": entry},
                                        ensure_ascii=False) + "\n")
        except OSError:
            pass
    return replayed


# --------------------------------------------------------------------------- main

def main(argv=None):
    argv = [str(part) for part in (sys.argv[1:] if argv is None else argv)]
    try:
        # parse_args already moved every pre-command flag behind the command word.
        args = parse_args(argv)
    except BadQuery as exc:
        sys.stderr.write("bad arguments: %s\n" % exc)
        return 2
    command, dry_run = args.command, args.dry_run

    if dry_run:
        # A dry run writes nothing, the outbox included.
        args._persisted_db = db_path_of(args)
    else:
        persist_db(args)
        if command != "query":
            # Only queues that exist *before* this call are drained: a file this
            # call has to create belongs to a write it lost, for the next call.
            seen = {path for path in outbox_paths(args) if os.path.exists(path)}
            try:
                replay_outbox(args, only=seen)
            except Exception:
                pass  # a broken queue never blocks a fresh write
        # The drain targets the same DB this invocation was pointed at.
        persist_db(args)

    try:
        conn = connect(args, create=(command != "query"))
    except Unavailable as exc:
        if not dry_run:
            outbox_append(args, argv)  # a dry run writes nothing, the queue included
        sys.stderr.write("db-write-failed: %s\n" % exc)
        return 3

    try:
        if command != "init" and not dry_run:
            ensure_schema(conn)
        result = HANDLERS[command](conn, args)
        finish(conn)
    except BadQuery as exc:
        sys.stderr.write("bad arguments: %s\n" % exc)
        return 2
    except sqlite3.Error as exc:
        if not dry_run:
            outbox_append(args, argv)
        sys.stderr.write("db-write-failed: %s\n" % exc)
        return 3
    except Exception as exc:  # a storage surprise must not traceback inside a hook
        if not dry_run:
            outbox_append(args, argv)
        sys.stderr.write("db-write-failed: %s: %s\n" % (type(exc).__name__, exc))
        return 3
    finally:
        shutdown(conn)

    emit(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
