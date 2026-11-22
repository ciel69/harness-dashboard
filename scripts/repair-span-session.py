#!/usr/bin/env python3
"""repair-span-session.py - one-off repair: spans written under a raw session id.

The adapters used to write `spans.session_id` as the **store's** session id
(`ses_dfc1b8...`), while `sessions.id` is the runtime-scoped record id
(`opencode:ses_dfc1b8...`). The drill-down tree, the tool-error count and the
TTFT column all read `spans JOIN sessions`, so every joined query returned
nothing: the live journal held 4 701 such spans with a join count of 0.

The adapters now write the record form (see `sources/runtimes/opencode._form`);
this script repairs the rows already written, and the timer keeps writing new
ones while it runs, so the repair is built for a table that holds *both* forms.

A row **moves** when both of these hold:

* its `session_id` is the store's raw id, and `runtime:session_id` is a session
  record - the runtime is read from the row's own `span_id`, whose first segment
  is always the runtime. A span whose raw id has no session record is left alone
  and counted: the repair never invents a session, and the router re-ingest of
  that session writes its span under the record id anyway.
* its record `span_id` (`runtime:raw:...` -> `runtime:runtime:raw:...`, the
  substitution the adapters' `_form` makes) is not already taken by another row.

A row that **already carries the record form** in its `span_id` - a new span from
the fixed adapter - is skipped, not prefixed again: when its `session_id` is
already `runtime:raw` the row is not touched at all, and when the `session_id`
is still raw (a row written between the two adapter commits) only the session is
fixed, never the id. So a second run is a no-op, and the docstring holds for
`session_id` as well as for `span_id`.

Where the same `span_id` exists twice, once raw and once namespaced, the
namespaced row is already right: the raw duplicate is **deleted** instead of
rewritten, in the same transaction, and counted separately (`duplicates`), as the
adapters' upsert on `span_id` would have done. The record `span_id` matters for
more than the key: `parent_span_id` of a moved row points at its turn's record id
too, and a parent that is not in the plan is left exactly as it was.

The whole repair is **one transaction, and the plan is inside it**. `BEGIN
IMMEDIATE` takes the write lock first, *then* `plan` reads the rows, then
`apply` rewrites them, then `COMMIT` - one lock over both halves. That ordering
is the whole point: planned outside the lock, a row the timer inserts between
plan and apply would be neither repaired nor reported, and a migration must
never miss a row silently. Inside the lock a concurrent insert either happened
before the plan (and is repaired with the rest) or waits for the `COMMIT` (and
its row is already namespaced by the fixed adapter, so it needs nothing). Every
statement runs on the one connection that holds the lock, so a reader - the
dashboard, the timer - sees the pre-repair snapshot until the `COMMIT` and the
repaired one after it, never a half-applied table; a failure rolls back and the
file is exactly what it was.

`apply` keeps the second, independent guard the brief allows: it recounts the
`spans` rows inside the transaction and refuses (`PlanDrift`) when the count has
drifted from the plan, so a plan and an apply that were ever split take no write.

A busy database is a **clean refusal**: `BEGIN` waits at most the busy timeout
(no spin, no retry loop) - whether the timer holds the lock at the first byte of
the lock or only at the `COMMIT` - and, when the lock is still not free, the
script exits 4 with a message and has written nothing.

    py -3 scripts/repair-span-session.py --db PATH [--dry-run]

`--db` is required: the live journal is only written by the timer, so a repair
is proven on a copy and the owner runs it for real. `--dry-run` prints the
counts and the sample pairs and writes nothing: it takes the same lock and runs
the same plan so its numbers are the ones a real run would apply, then rolls
back. Exit codes: 0 done (or dry run), 2 bad arguments, 3 the database is
unreadable, 4 the database is busy - nothing was written.
"""
import argparse
import os
import sqlite3
import sys

# Busy timeout in milliseconds: `BEGIN IMMEDIATE` waits this long for the timer's
# write lock and then refuses. Five seconds is long enough for the timer's one
# ingest pass to close its connection and short enough to be a refusal, not a spin.
BUSY_TIMEOUT_MS = 5000

EXIT_OK = 0
EXIT_BAD_ARGS = 2
EXIT_UNREADABLE = 3
EXIT_BUSY = 4


def _rows(conn):
    """`(span_id, session_id, parent_span_id)` of every span, by id for a stable report."""
    return [tuple(row) for row in conn.execute(
        "SELECT span_id, session_id, parent_span_id FROM spans ORDER BY span_id")]


def _namespaced(span_id, runtime):
    """True when a span id already carries the record form (`runtime:runtime:...`)."""
    prefix = runtime + ":" + runtime + ":"
    return str(span_id or "").startswith(prefix)


def _record_id(runtime, raw):
    """`runtime:raw`, unless `raw` is already record form (idempotent)."""
    prefix = runtime + ":"
    return raw if raw.startswith(prefix) else prefix + raw


def _record_span(span_id, runtime, raw):
    """The record form of a span id: the runtime segment repeated once.

    A span id is `<runtime>:<session>:<kind>:<hash>`, so the record form is
    `runtime:runtime:session:kind:hash` - the prefix substitution the adapters'
    `_form` makes. The session segment is located by position, never by search:
    a `tool_call_id` inside the hash suffix may contain the session text, and
    only the segment equal to `raw` is the session. An id without one is left.
    """
    parts = str(span_id or "").split(":")
    if len(parts) < 2 or parts[0] != runtime:
        return span_id
    for index in range(1, len(parts)):
        if parts[index] == raw:
            return ":".join(parts[:index] + [runtime] + parts[index:])
    return span_id


def _parent(plan_by_old, parent_id):
    """The record form of a parent id, from the row the plan already moves.

    `parent_span_id` was written from the *raw* span id, so an old `tool` row
    points at a turn id that no longer exists after the rewrite. The turn's new
    id is already in the plan keyed by its old one; a parent that is not in the
    plan (a live row, a row of another runtime) is left exactly as it was.
    """
    return plan_by_old.get(parent_id, parent_id)


def _runtime_of(span_id):
    """The runtime segment of a span id: its first `:`-delimited part, or None."""
    head = str(span_id or "").split(":", 1)[0]
    return head if len(span_id or "") > len(head) else None


def plan(conn):
    """`(moves, duplicates)` for the spans of the journal.

    `moves` is `[(span_id, old_session_id, new_session_id, new_span_id, new_parent)]`.
    A row is a candidate when its `session_id` is raw (not itself a session
    record) and `runtime:session_id` is one. A candidate whose record `span_id`
    already exists is **not** a move but a raw duplicate of a namespaced row:
    it goes to `duplicates` to be deleted. A row whose `span_id` already carries
    the record form is **skipped** - never prefixed twice - and only its
    `session_id` is fixed, as a plain session move. A live span from the plugin
    and a row whose session was never ingested enter neither list and are
    counted as untouched by `repair`.

    A candidate's `parent_span_id` is rewritten in the same pass when its parent
    is another planned row, so the drill-down tree keeps its turn->tool nesting.
    """
    known = {row[0] for row in conn.execute("SELECT id FROM sessions")}
    rows = _rows(conn)
    present = {row[0] for row in rows}
    moves = []
    duplicates = []
    skipped = []
    for span_id, session_id, parent in rows:
        raw = str(session_id or "")
        if not raw or raw in known:
            continue                      # already correct, or not a session id at all
        runtime = _runtime_of(span_id)
        if not runtime:
            continue
        record = _record_id(runtime, raw)
        if record not in known:
            continue                      # no session record: the repair invents nothing
        if _namespaced(span_id, runtime):
            skipped.append(span_id)       # the id is record form already: never prefix again
            moves.append([span_id, session_id, record, span_id, parent])
            continue
        new_span = _record_span(span_id, runtime, raw)
        if new_span != span_id and new_span in present:
            duplicates.append(span_id)    # the namespaced twin exists already
            continue
        moves.append([span_id, session_id, record, new_span, parent])
    renames = {move[0]: move[3] for move in moves if move[3] != move[0]}
    return ([tuple(move[:4]) + (_parent(renames, move[4]),) for move in moves],
            tuple(duplicates), tuple(skipped))


def candidates(conn):
    """How many `spans` rows a plan would have to look at: every row, by id.

    The guard's unit is the *rows the plan reads*, not the moves it emits: an
    interposed row can change the plan's input without adding a move (a namespaced
    twin already deleted, a session with no record), so counting moves would miss
    exactly the inserts this guard exists for. `repair` takes this count before
    `plan` and hands it to `apply`; a difference means another writer committed
    between the two reads - impossible under the held lock, and refused if a
    caller ever splits the halves.
    """
    return int(conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0])


def join_count(conn):
    """`(joined, total)`: spans whose `session_id` is a `sessions.id`."""
    joined = conn.execute(
        "SELECT COUNT(*) FROM spans WHERE session_id IN (SELECT id FROM sessions)"
    ).fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0]
    return int(joined), int(total)


class PlanDrift(Exception):
    """The `spans` rows changed between the plan and the apply: nothing is written."""


def apply(conn, moves, duplicates, planned_candidates=None):
    """Every rewrite and every duplicate delete, inside the caller's transaction.

    The caller has already run `BEGIN IMMEDIATE` on this same connection - the
    lock is held across the plan and this apply - so the statements below cannot
    race a concurrent insert; they are written as one block with the `COMMIT`
    here so a `repair` that starts a transaction of its own (a test, a caller
    that plans and applies by hand) still gets the whole thing or nothing.

    When `planned_candidates` is given, the row count is read again first and
    `PlanDrift` is raised - before a single row moves - if it moved. A
    `BEGIN IMMEDIATE` that no longer holds the lock (the timer grabbed it between
    a caller's split plan and apply) is the same refusal: `OperationalError`
    goes out untouched and `repair` turns it into exit 4.

    The record form moves the runtime segment *inside* a span id, so a new key can
    sit between two old ones while rows are still being rewritten; `spans` has
    no foreign key, and SQLite checks a primary key per statement rather than
    per transaction, so a duplicate is deleted only after its namespaced twin
    (a different key) is already in place. A `COMMIT` failure rolls the whole
    block back and the file keeps its old rows.
    """
    if planned_candidates is not None and candidates(conn) != planned_candidates:
        raise PlanDrift("spans rows changed: %d at the plan, %d now"
                        % (planned_candidates, candidates(conn)))
    try:
        for old_span, _old, record, new_span, parent in moves:
            conn.execute("UPDATE spans SET span_id = ?, session_id = ?,"
                         " parent_span_id = ? WHERE span_id = ?",
                         (new_span, record, parent, old_span))
        for span_id in duplicates:
            conn.execute("DELETE FROM spans WHERE span_id = ?", (span_id,))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def repair(db_path, dry_run=False):
    """`{before, after, moved, duplicates, left, skipped, total, sample}` over `db_path`.

    The write lock is taken **before** the plan and released after the apply, so
    what the plan decided is exactly what the apply rewrites. A dry run reads
    inside the same lock and commits nothing (`ROLLBACK`), so it reports the
    same plan a real run would apply; it still takes a lock, but never writes.
    """
    conn = sqlite3.connect(db_path, timeout=BUSY_TIMEOUT_MS / 1000.0,
                           isolation_level=None)
    try:
        conn.execute("PRAGMA busy_timeout=%d" % BUSY_TIMEOUT_MS)
        conn.execute("BEGIN IMMEDIATE")
        try:
            before = join_count(conn)
            expected = candidates(conn)
            moves, duplicates, skipped = plan(conn)
            if dry_run or not (moves or duplicates):
                conn.execute("ROLLBACK")
            else:
                apply(conn, moves, duplicates, planned_candidates=expected)
            after = join_count(conn)
        except BaseException:
            if conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass          # the lock was lost: the raise below carries the cause
            raise
    finally:
        conn.close()
    return {"before": before[0], "before_total": before[1],
            "after": after[0], "after_total": after[1],
            "moved": len(moves), "duplicates": len(duplicates),
            "skipped": len(skipped),
            "left": before[1] - len(moves) - len(duplicates),
            "sample": [{"span_id": old_span, "from": old, "to": record}
                       for old_span, old, record, _new, _parent in moves[:3]]}


def _report(result):
    """One human block: the join count before and after, then one id pair."""
    sys.stdout.write("join before: %d of %d spans\n"
                     % (result["before"], result["before_total"]))
    sys.stdout.write("join after:  %d of %d spans\n"
                     % (result["after"], result["after_total"]))
    sys.stdout.write("moved: %d, duplicates removed: %d, left alone: %d\n"
                     % (result["moved"], result["duplicates"], result["left"]))
    sys.stdout.write("ids already namespaced and skipped: %d\n" % result["skipped"])
    for pair in result["sample"]:
        sys.stdout.write("  %s\n    sessions.id  %s\n    spans.session_id  %s\n"
                         % (pair["span_id"], pair["to"], pair["from"]))


def main(argv=None):
    """Parse `--db` / `--dry-run`, repair, report; the exit codes are the contract."""
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--db", help="the journal to repair (required)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.db:
        sys.stderr.write("repair-span-session: --db is required\n")
        return EXIT_BAD_ARGS
    if not os.path.isfile(args.db):
        sys.stderr.write("repair-span-session: not a file: %s\n" % args.db)
        return EXIT_UNREADABLE
    try:
        result = repair(args.db, dry_run=args.dry_run)
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            sys.stderr.write("repair-span-session: database busy, nothing written: %s\n"
                             % exc)
            return EXIT_BUSY
        sys.stderr.write("repair-span-session: unreadable: %s\n" % exc)
        return EXIT_UNREADABLE
    except sqlite3.Error as exc:
        sys.stderr.write("repair-span-session: unreadable: %s\n" % exc)
        return EXIT_UNREADABLE
    _report(result)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
