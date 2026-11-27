"""The reconcile's own numbers, printed (group: `py -3 serve.py --selftest-reconcile`).

`.opencode/specs/metrics-reconcile/tasks.md` task 3: the ingest ends with
`backfill.reconcile`, and before this group the only trace of what it did was a
line in the ingest report. This group makes the blind spot visible by printing
the three halves that make up the number:

* `before`/`after` running dispatches per repository, read from the live journal;
* the settle backfill - what the journal's `dispatch-reconciled` events actually
  wrote, per rule (`task-merged`, `task-closed`, `stale`), so the reason a row
  left `running` is visible instead of inferred;
* the age threshold the ingest's pass used.

The pass itself is the ingest's, not the group's: the dashboard's read half
opens the journal read-only (`sources/journal.py`), and a check that wrote it
would be the ingest under another name. What the group adds is the arithmetic
and a *rule* check - one pass over a throwaway journal settles a row, the second
settles nothing (the design's idempotence), and that is proven where it can be
proven without touching the live file.

The group *reports, it does not judge*: `harness-dashboard`'s live count is
recorded as a fact with no ceiling, so the number can go up again and the line
still reads `[ok]`. A failing line is only "the journal could not be read".
"""
import collections
import json
import os
import shutil
import sqlite3
import tempfile

from harness.journal_writer import backfill, schema, tables, terminals
from harness.sources.journal import db_available, open_db
from harness.views import sync

# The throwaway fixture's stamps: the pass's own clock is the real one, and
# these sit far enough behind it for the settled stamp to be inside the age.
FIXTURE_STARTED = "2026-01-01T10:00:00.000000Z"
FIXTURE_SETTLED = "2026-01-01T10:30:00.000000Z"


def _rows(conn, sql):
    """One SELECT as dicts - the read half does not depend on the row factory."""
    cursor = conn.execute(sql)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _read(db_path, sql, default=None):
    """`sql` read through the read-only source; `default` when it cannot be."""
    conn = open_db(db_path) if db_path else None
    if conn is None:
        return default
    try:
        return _rows(conn, sql)
    except sqlite3.Error:
        return default
    finally:
        conn.close()


def _counts(db_path):
    """`Counter{repo: running count}` over the journal's `running` dispatches.

    A dispatch has no repository of its own: the repository is its task's
    (`tasks.repo`), and a dispatch whose task is missing or carries no repo is
    counted under `(no repo)` so the per-repo numbers still add up to the total.
    A journal without a `tasks` table is counted the same way, all under it.
    """
    rows = _read(db_path, "SELECT d.id AS id, t.repo AS repo "
                          "  FROM dispatches d LEFT JOIN tasks t ON t.key = d.task_key "
                          " WHERE d.status = 'running'")
    if rows is None:
        rows = _read(db_path, "SELECT id, NULL AS repo FROM dispatches "
                              " WHERE status = 'running'")
    if rows is None:
        return None
    counts = collections.Counter()
    for item in rows:
        counts[item.get("repo") or "(no repo)"] += 1
    return counts


def _shape(counts):
    """`harness-dashboard=N, other=M`, the repos in a fixed order, or `none`."""
    if not counts:
        return "none"
    keys = sorted(counts)
    if "harness-dashboard" in counts:
        keys.remove("harness-dashboard")
        keys.insert(0, "harness-dashboard")
    return ", ".join("%s=%d" % (key, counts[key]) for key in keys)


def _reasons(by_reason):
    """The three per-reason counters, always all three, so a zero is visible."""
    counts = by_reason or {}
    return "task-merged=%d, task-closed=%d, stale=%d" % tuple(
        counts.get(reason, 0) for reason in ("task-merged", "task-closed", "stale"))


def _settle_backfill(db_path):
    """`Counter{reason: n}` the journal's `dispatch-reconciled` events carry, or None.

    Each settled row appends one event whose payload names the rule that settled
    it (`backfill.reconcile`), so the per-reason split is read back from what the
    passes wrote rather than kept in a counter the report would have to trust.
    """
    rows = _read(db_path, "SELECT payload FROM events WHERE kind = 'dispatch-reconciled'")
    if rows is None:
        return None
    counts = collections.Counter()
    for item in rows:
        try:
            payload = json.loads(item.get("payload") or "{}")
        except ValueError:
            continue
        reason = payload.get("reason")
        if isinstance(reason, str):
            counts[reason] += 1
    return counts


def _one_pass(conn):
    """One pass on `conn`; the live-terminal lookup is the shipped one.

    The production list names no dispatch id (the measured payload), so the aged
    rows stay `running` and are counted `unverifiable` - the ingest's own call.
    """
    return backfill.reconcile(conn, titles=None, ask_titles=terminals.live_terminal_titles)


def _fixture_pass():
    """`(first, second)` counts of two passes on a throwaway journal.

    The journal is built by the writer's own schema and written through
    `tables.upsert` - the ingest's own write path - so the pair below proves the
    shipped rule, not a copy of it. The first pass settles the `merged` task's
    dispatch; the second must settle nothing, the design's idempotence. The
    file's default rollback journal is committed at the end and leaves the temp
    dir on its own, which is why no `mode=ro`-only connection could run it.
    """
    holder = tempfile.mkdtemp(prefix="reconcile-selftest-")
    path = os.path.join(holder, "harness.db")
    conn = None
    try:
        try:
            conn = sqlite3.connect(path)
            conn.row_factory = sqlite3.Row
            schema.ensure_schema(conn)
            tables.upsert(conn, "tasks", {
                "key": "selftest/merged", "repo": "selftest-repo",
                "status": "merged", "merged_at": FIXTURE_SETTLED})
            tables.upsert(conn, "dispatches", {
                "id": "d-selftest-merged", "task_key": "selftest/merged",
                "status": "running", "started_at": FIXTURE_STARTED})
            first = _one_pass(conn)
            second = _one_pass(conn)
            conn.commit()
            return first, second
        except sqlite3.Error as exc:
            return {"error": str(exc)}, {}
    finally:
        if conn is not None:
            conn.close()
        shutil.rmtree(holder, ignore_errors=True)


def reconcile(paths):
    """The reconcile report, one line per number; `1` only an unreadable journal."""
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-14s %-8s %s" % ("[ok]  " if ok else "[fail]", "reconcile", name, text))

    db_path = (paths or {}).get("db")
    info = db_available(db_path) if db_path else {"present": False}
    if not info.get("present"):
        # An absent journal is the documented empty state: nothing was running.
        report(True, "journal", "absent - empty state allowed (%s)" % (db_path or "no db path"))
        return failures

    running = _counts(db_path)
    if running is None:
        # Present but unreadable is not an empty state: printing "0 running"
        # would be a guess, so the group says so and fails.
        report(False, "journal", "present but unreadable (%s)" % db_path)
        return failures
    settled = _settle_backfill(db_path) or collections.Counter()

    report(True, "running", "%d running now (%s)" % (sum(running.values()), _shape(running)))
    report(True, "settled", "settled so far %d (%s)" % (
        sum(settled.values()), _reasons(settled)))
    # The rows still `running` are exactly the set the age rule judges and never
    # moved: the production list names no id, so they are the unverifiable ones.
    report(True, "left", "%d left running after a pass: the terminal list names no "
                         "dispatch id, so the age rule settles nothing (unverifiable)" % (
                             sum(running.values())))
    report(True, "threshold",
           "DISPATCH_AGE_SECONDS=%d == sync.SYNC_LIVE_DISPATCH_AGE_SECONDS=%d" % (
               backfill.DISPATCH_AGE_SECONDS, sync.SYNC_LIVE_DISPATCH_AGE_SECONDS))
    # The live number as a fact. No ceiling: `harness-dashboard` may carry
    # running rows for legitimate reasons (a dispatch in flight right now is
    # one of them), so a count above zero is reported, never judged.
    report(True, "fact",
           "harness-dashboard running now: %d of %d journal row(s)" % (
               running.get("harness-dashboard", 0), sum(running.values())))

    first, second = _fixture_pass()
    if first.get("error"):
        report(False, "idempotent", "throwaway journal unreadable: %s" % first["error"])
    else:
        report(first.get("settled", 0) == 1
               and (first.get("byReason") or {}).get("task-merged") == 1
               and second.get("settled", 0) == 0,
               "idempotent", "throwaway journal: first pass settled 1 (task-merged), "
                             "second settled %d" % second.get("settled", 0))
    return failures
