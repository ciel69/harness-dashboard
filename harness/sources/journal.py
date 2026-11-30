"""`sources/journal.py` - the read-only journal source, written in full.

The body is the carrier's, verbatim, with two edits the wave allows: the return
value is a `SourceResult` and each problem is a `Problem`. `sqlite3` appears only
here, only with a URI that carries the read-only mode, and only through the one
connection `db_uri` and `open_db` build together.

`build_db_rows`, `build_claims`, `db_outcome` and `empty_claim` live in
`sources/journal_rows.py` (the 400-line budget, requirement 5.1) and are
re-exported at the top so a caller still imports them from here.
"""
import os
import re
import sqlite3
from urllib.parse import quote

from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.journal_rows import (  # noqa: F401  (re-exported)
    build_claims,
    build_db_rows,
    db_outcome,
    empty_claim,
)
from harness.sources.specs_on_disk import _spec_item_key, spec_stamp
from harness.util.timeutil import parse_ts

DB_FILE = "harness.db"
DB_SCHEMA_VERSION = 2
# The versions this reader can read. A version 1 file has every table the board
# renders and only lacks the trace tables, so an older journal is a readable one,
# not an error: the check is "in the set", never "== DB_SCHEMA_VERSION".
DB_SCHEMA_READABLE = (1, DB_SCHEMA_VERSION)
DB_TIMEOUT_SEC = 1.0
# Requirement 2.3/2.5: a claim is stuck only past this many minutes of `[~]`
# with no commit of its own. The journal being old is its own block (`sync`).
CLAIM_STALE_MINUTES = 40.0
# What a journal row borrows from its ledger row until `backfill` prices it in
# `costs` (Requirement 3.1). Money only - the lifecycle stays the journal's.
MONEY_FIELDS = (
    "costRub", "costReported", "costWorkRub", "costGateRoutineRub", "costGateDeepRub",
    "costPriced", "costUnpriced", "costForeign", "costUnfiltered",
    "tokensIn", "tokensOut", "cacheRead", "credits", "creditsWork", "creditsGate",
    "creditCap", "overCap",
)
# What a journal row borrows from its ledger row: the journal owns the
# lifecycle, the producer owns the friction measurements. Money has its own
# list because it is borrowed under its own condition.
HISTORY_FIELDS = (
    "fixRounds", "continuations", "workMinutesMax", "workMinutesSum",
    "minutesToFirstGate", "minutesTotal", "tzUnknown",
)

# The `sessions` columns the sections that read that table need (design,
# `summary.kiro`; `agents-presence` D-2): one read of that table, named here so
# the section never reads a column the reader forgot to select. The last six are
# `agents.presence`'s (age, liveness, project) - selected here rather than through
# a second, wide `journal` read. A version 1 journal has no such table and
# answers an empty list instead of failing.
SESSION_COLUMNS = (
    "id", "runtime", "session_id", "models_json", "purpose", "credits",
    "credit_kind", "started_at", "ended_at", "dispatch_id", "agent", "role",
    "origin", "attrs_json",
    "last_event_at", "liveness", "repo", "spec", "task_key", "parent_session_id",
)


def db_problem(code, detail, path=""):
    """One journal problem: `db-unreadable` for a failed read, `journal-absent`."""
    return Problem(code=code, source=path, detail=detail)


# path -> ((db stamp, wal stamp), MAX(id)). The id can only move when the file moves,
# and an append always moves it, so one stat per call replaces one sqlite open per call.
_WATERMARK = {}


def _stamp(path):
    """`(stamp of the database, stamp of its `-wal`)` - both `None` when absent."""
    return (file_fingerprint(path), file_fingerprint(path + "-wal"))


def fingerprint(path):
    """`MAX(events.id)` of the journal, or None when there is no journal to read.

    The event id is a monotone counter the writer bumps on every hook, so it is
    the journal's mtime: a task row rewritten without an event still carries its
    own `updated_at`, but every lifecycle change writes an event first.

    The open is gated by the file's own stamp, because the scheduler asks for
    this value twenty times a second and a `SELECT MAX(id)` is one sqlite open
    each time: every lifecycle change writes an event first, and an append always
    changes the size and mtime of the database or of its WAL file (sqlite in WAL
    mode appends there and leaves the main file alone), so an unchanged stamp
    means an unchanged id. `None` ("no journal to read") and `0` ("a journal with
    no event") keep their meaning exactly.
    """
    stamp = _stamp(path)
    cached = _WATERMARK.get(path)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    conn = open_db(path)
    if conn is None:
        # Never cached: "there is no journal" is retried on the next call, so a
        # transient lock or a file that has just appeared is not frozen at None.
        return None
    try:
        row = conn.execute("SELECT MAX(id) FROM events").fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    value = int(row[0]) if row is not None and row[0] is not None else 0
    _WATERMARK[path] = (stamp, value)
    return value


def db_uri(path):
    """The percent-encoded path half of the one URI this module opens.

    Every path part is percent-encoded, because a `?` or `#` in a folder name
    would otherwise become a query string and open the wrong file.
    """
    if not path or not os.path.isfile(path):
        return None
    full = os.path.abspath(path).replace(os.sep, "/")
    if re.match(r"^[A-Za-z]:/", full):
        full = "/" + full
    return quote(full, safe="/:")


# The one connection string this module opens, and the only one in the package.
# `db_uri` returns the encoded path and `open_db` formats it into this, so the
# read-only mode is written once and no caller can choose it.
READ_ONLY = "file:%s?mode=ro"


def open_db(path):
    """Read-only connection to the journal, or None when there is nothing to read.

    A missing file is a state (`source = "files"`), a locked or half-written one
    is a warning: neither may ever raise into a request.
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

def db_rows(conn, sql, params=()):
    """One SELECT as dicts; an exception is the caller's to turn into a warning."""
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def db_rows_if_present(conn, table, sql):
    """`db_rows`, or `[]` when the table is not in this file (a version 1 journal).

    The schema version says which tables *should* exist; this asks the file which
    ones *do*, so a journal written by an older writer reads as empty trace, not
    as `db-unreadable`.
    """
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,)).fetchone()
    if exists is None:
        return []
    return db_rows(conn, sql)


def schema_problem(version):
    """`schema-unsupported` when the journal is a version this reader cannot read.

    `None` (no `schema_meta` row at all) is not a version problem: a file that
    cannot be probed already reads as `db-unreadable` or absent.
    """
    if version is None or int(version) in DB_SCHEMA_READABLE:
        return None
    detail = "schema-unsupported: version %s, this reader knows %s" % (
        version, ", ".join(str(item) for item in DB_SCHEMA_READABLE))
    return db_problem("schema-unsupported", detail)


def db_available(path):
    """`{path, present, schemaVersion, tasks, dispatches}` - is there a journal to read?

    `tasks`/`dispatches` are row counts, so a fresh schema with nothing in it
    reads as "present but empty" and the server keeps the files path.
    """
    info = {"path": path, "present": False, "schemaVersion": None,
            "tasks": 0, "dispatches": 0, "error": None}
    conn = open_db(path)
    if conn is None:
        return info
    info["present"] = True
    try:
        row = conn.execute("SELECT version FROM schema_meta LIMIT 1").fetchone()
        info["schemaVersion"] = int(row[0]) if row is not None else None
        info["tasks"] = int(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])
        info["dispatches"] = int(
            conn.execute("SELECT COUNT(*) FROM dispatches").fetchone()[0])
    except sqlite3.Error as exc:
        info["present"] = False
        info["error"] = str(exc)
    finally:
        conn.close()
    return info


EMPTY_STATE = {"tasks": [], "rows": [], "dispatches": [], "gates": [], "specItems": [],
               "events": [], "sessions": [], "spans": [], "judgements": [],
               "claims": {}, "warning": None, "historyFromFiles": 0}


def load_db_state(path, orca_keys=None, file_rows=None, now=None, violations_of=None):
    """Everything `/api/state` needs from the journal, or None when unavailable.

    One call, one connection, one consistent read. `info` always comes back so
    the freshness of the source can be reported even when reading a table
    failed: the rows then fall back to the snapshot instead of disappearing.

    `file_rows` is the ledger snapshot, keyed by `key`. The journal owns the
    lifecycle; the ledger still owns the history and the money, so a task the
    journal does not know yet is added from the file, and a journal row with no
    `costs` entry borrows the file's money fields until `backfill` prices it.

    `violations_of` is `harness.domain.violations.row_violations`, handed in by
    the caller: a source may import `harness.domain.models` only (2.1).
    """
    info = db_available(path)
    if info.get("error"):
        # A journal that is there but cannot be probed is a broken source, not an
        # absent one: the files fallback still renders, and the warning names the
        # table that failed instead of the journal quietly disappearing.
        detail = "db-unreadable: %s" % info["error"]
        return SourceResult(data=dict(EMPTY_STATE, info=info, warning=detail),
                            problems=[db_problem("db-unreadable", detail, path)],
                            present=True)
    unsupported = schema_problem(info.get("schemaVersion"))
    if unsupported is not None:
        # A newer writer than this reader: say so once, render the files path, and
        # never read half a schema whose columns have changed under us.
        return SourceResult(data=dict(EMPTY_STATE, info=info, warning=unsupported.detail),
                            problems=[unsupported], present=True)
    if not info.get("present") or not info.get("tasks"):
        return SourceResult(data=dict(EMPTY_STATE, info=info), problems=[],
                            present=bool(info.get("present")))
    conn = open_db(path)
    if conn is None:  # raced with the writer removing the file
        info["present"] = False
        return SourceResult(data=dict(EMPTY_STATE, info=info), problems=[], present=False)
    try:
        tasks = db_rows(conn, "SELECT * FROM tasks ORDER BY key")
        dispatches = db_rows(
            conn, "SELECT * FROM dispatches ORDER BY COALESCE(started_at, '')")
        gates = db_rows(conn, "SELECT * FROM gates ORDER BY COALESCE(started_at, '')")
        costs = db_rows(conn, "SELECT * FROM costs")
        spec_items = db_rows(conn, "SELECT repo, spec, num, marker, updated_at FROM spec_items")
        stamp = conn.execute(
            "SELECT MAX(at) FROM events").fetchone()
        last_event = stamp[0] if stamp is not None else None
        updated = conn.execute("SELECT MAX(updated_at) FROM tasks").fetchone()
        last_task = updated[0] if updated is not None else None
        events = db_rows(conn, "SELECT id, at, kind, task_key, payload FROM events "
                               "ORDER BY id")
        # Version 2's trace rows. A version 1 file has none of these tables, so
        # the read is guarded per table: an older journal is read for the board,
        # not rejected for the rows it predates.
        sessions = db_rows_if_present(conn, "sessions", "SELECT * FROM sessions ORDER BY id")
        spans = db_rows_if_present(conn, "spans",
                                   "SELECT * FROM spans ORDER BY session_id, kind, ordinal, span_id")
        judgements = db_rows_if_present(conn, "judgements",
                                        "SELECT * FROM judgements ORDER BY id")
    except sqlite3.Error as exc:
        detail = "db-unreadable: %s" % exc
        return SourceResult(data=dict(EMPTY_STATE, info=info, warning=detail),
                            problems=[db_problem("db-unreadable", detail, path)],
                            present=True)
    finally:
        conn.close()

    newest = max([stamp for stamp in (parse_ts(last_event), parse_ts(last_task))
                  if stamp is not None], default=None)
    info["lastEventAt"] = spec_stamp(newest) if newest else None
    # One row per task item, so the map is keyed by all three columns of the
    # `spec_items` primary key; a spec alone would hand every task of that spec
    # the last marker written for it.
    spec_map = {}
    for row in spec_items:
        item_key = _spec_item_key(row.get("repo"), row.get("spec"), row.get("num"))
        if item_key is not None:
            spec_map[item_key] = row.get("marker")
    # `claim.startedAt` is the task's latest dispatch (Requirement 2.2): a task
    # without one has no start at all, and its minutes stay null - never 0.
    latest = {}
    for item in dispatches:
        started = parse_ts(item.get("started_at"))
        if started is None:
            continue
        key = item.get("task_key")
        if key not in latest or started > latest[key]:
            latest[key] = started
    starts = {key: spec_stamp(moment) for key, moment in latest.items()}
    claims = build_claims(tasks, spec_map, starts, now=now)
    rows = build_db_rows(tasks, dispatches, gates, costs, spec_map,
                         violations_of=violations_of)
    # `orphan` (Requirement 2.2): a task claimed in `spec_items` that Orca does
    # not know at all. `orca_keys` is `orca-orch.json`'s own key set; with no
    # state file every row would look orphaned, so an empty set claims nothing.
    for key, claim in claims.items():
        claim["orphan"] = bool(orca_keys) and claim["specMarker"] == "~" \
            and key not in orca_keys
    borrowed = _borrow_from_files(rows, file_rows, violations_of)
    info["historyFromFiles"] = borrowed
    return SourceResult(data={"info": info, "tasks": tasks, "rows": rows,
                              "dispatches": dispatches, "gates": gates, "costs": costs,
                              "specItems": spec_items, "events": events, "claims": claims,
                              "sessions": sessions, "spans": spans,
                              "judgements": judgements,
                              "warning": None, "historyFromFiles": borrowed},
                        present=True)


def read_journal_sessions(path):
    """The journal's `sessions` rows, for the two sections that read them.

    `.opencode/specs/metrics-sections/design.md` (`summary.kiro`, the
    `journal_sessions` paragraph): the `sessions` table is the same file
    `load_db_state` already opens `mode=ro`, so this is one read of that table and
    nothing else - no tasks, no money, no claims. The columns are exactly
    `SESSION_COLUMNS` above - the ones `summary.kiro` and `summary.sessions` need
    plus the six `agents.presence` prints (`last_event_at`, `liveness`, `repo`,
    `spec`, `task_key`, `parent_session_id`); a version 1 journal has no
    `sessions` table and answers an empty list, not an error.

    Returns `{"sessions": [...], "warnings": [...]}` - one row per session as its
    own column dict, and the rendered problems that turned a read into a warning
    (a file that will not open, a table a read failed on). Missing file and empty
    table are the empty state with no warning.
    """
    warnings = []
    conn = open_db(path)
    if conn is None:
        return {"sessions": [], "warnings": warnings}
    try:
        rows = db_rows_if_present(
            conn, "sessions",
            "SELECT %s FROM sessions ORDER BY id" % ", ".join(SESSION_COLUMNS))
    except sqlite3.Error as exc:
        warnings.append(db_problem("db-unreadable", "db-unreadable: %s" % exc, path).render())
        rows = []
    finally:
        conn.close()
    return {"sessions": rows, "warnings": warnings}


def _borrow_from_files(rows, file_rows, violations_of):
    """Fill a journal row from its ledger row; return how many rows borrowed.

    One task is one row: journal keys win, the rest of the history is appended
    from the snapshot with the empty claim (the journal never dispatched them,
    so there is nothing true to say about them).
    """
    if not file_rows:
        return 0
    borrowed = 0
    known = {row.get("key") for row in rows}
    journal_by_key = {row.get("key"): row for row in rows}
    for key, file_row in file_rows.items():
        if key not in known:
            carried = dict(file_row)
            carried["source"] = "files"
            carried["claim"] = empty_claim()
            rows.append(carried)
            continue
        row = journal_by_key[key]
        if row.get("costReported") is None:
            for field in MONEY_FIELDS:
                if row.get(field) is None and file_row.get(field) is not None:
                    row[field] = file_row.get(field)
        # Friction is borrowed under its own condition, outside the money
        # `continue`: a row whose cost the journal already knows still has no
        # rework, continuation or gate latency of its own. A value that is not
        # None wins, and `0` is a value - a measured zero is never replaced by
        # a remembered two.
        took = False
        for field in HISTORY_FIELDS:
            if row.get(field) is None and file_row.get(field) is not None:
                row[field] = file_row.get(field)
                took = True
        # One row counts once, however many fields it borrowed: the number is
        # "how many rows came from the snapshot", not a value count.
        if took:
            borrowed += 1
        # `violationKinds` is derived from the row, so it is only true after the
        # borrow: recompute it once the friction fields are in place.
        row["violationKinds"] = violations_of(row)
    return borrowed
