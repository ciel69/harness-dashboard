#!/usr/bin/env python3
"""repair-span-session.py - one-off repair: spans written under a raw session id.

The adapters used to write `spans.session_id` as the **store's** session id
(`ses_dfc1b8...`), while `sessions.id` is the runtime-scoped record id
(`opencode:ses_dfc1b8...`). The drill-down tree, the tool-error count and the
TTFT column all read `spans JOIN sessions`, so every joined query returned
nothing: the live journal held 4 701 such spans with a join count of 0.

The adapters now write the record form (see `sources/runtimes/opencode._form`);
this script repairs the rows already written. A row moves when its
`session_id` names a session that exists in record form - the runtime is read
from the row's own `span_id`, whose first segment is always the runtime - and
the record id is `runtime:raw`. A row whose session record does not exist is
**left alone**: the repair never invents a session, and the router re-ingest
of that session write its span under the record id anyway.

The `span_id` of a moved row is rewritten with the same prefix substitution
(`runtime:raw:...` -> `runtime:runtime:raw:...`), so a later re-ingest upserts
the same row instead of adding a second one. The rewrite is idempotent.

    py -3 scripts/repair-span-session.py --db PATH [--dry-run]

`--db` is required: the live journal is only written by the timer, so a repair
is proven on a copy and the owner runs it for real. `--dry-run` prints the two
counts and the sample pairs and writes nothing. Exit codes: 0 done (or dry
run), 2 bad arguments, 3 the database is unreadable.

Read-only apart from the one UPDATE; no connection is opened to anything else.
"""
import argparse
import os
import sqlite3
import sys


def _rows(conn):
    """`(span_id, session_id)` of every span, ordered for a stable report."""
    return [tuple(row) for row in conn.execute(
        "SELECT span_id, session_id FROM spans ORDER BY span_id")]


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


def _runtime_of(span_id):
    """The runtime segment of a span id: its first `:`-delimited part, or None."""
    head = str(span_id or "").split(":", 1)[0]
    return head if len(span_id or "") > len(head) else None


def plan(conn):
    """`[(span_id, old_session_id, new_session_id, new_span_id)]` that can join.

    A row is a candidate when its `session_id` is not itself a session record
    and `runtime:session_id` is one. Everything else - an already-correct row, a
    live span from the plugin, a row whose session was never ingested - is not
    in the plan and is counted as untouched by `repair`.
    """
    known = {row[0] for row in conn.execute("SELECT id FROM sessions")}
    moves = []
    for span_id, session_id in _rows(conn):
        raw = str(session_id or "")
        if not raw or raw in known:
            continue
        runtime = _runtime_of(span_id)
        if not runtime:
            continue
        record = _record_id(runtime, raw)
        if record not in known:
            continue
        new_span = _record_span(span_id, runtime, raw)
        moves.append((span_id, session_id, record, new_span))
    return moves


def join_count(conn):
    """`(joined, total)`: spans whose `session_id` is a `sessions.id`."""
    joined = conn.execute(
        "SELECT COUNT(*) FROM spans WHERE session_id IN (SELECT id FROM sessions)"
    ).fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0]
    return int(joined), int(total)


def apply(conn, moves):
    """Rewrite the plan in memory first, then one `span_id` update per moved row.

    The record form moves the runtime segment *inside* a span id, so writing
    the new id under the old primary key first - and deleting the old key
    second - never counts a row twice and never hits the key of a row it is
    about to rewrite. An identical plan applied a second time is a no-op.
    """
    for old_span, _old, record, new_span in moves:
        conn.execute("UPDATE spans SET span_id = ?, session_id = ? WHERE span_id = ?",
                     (new_span, record, old_span))
    conn.commit()


def repair(db_path, dry_run=False):
    """`{before, after, moved, left, total, sample}` over the journal at `db_path`."""
    conn = sqlite3.connect(db_path, timeout=5.0, isolation_level=None)
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        before = join_count(conn)
        moves = plan(conn)
        if not dry_run and moves:
            apply(conn, moves)
        after = join_count(conn)
    finally:
        conn.close()
    return {"before": before[0], "before_total": before[1],
            "after": after[0], "after_total": after[1],
            "moved": len(moves), "left": before[1] - len(moves),
            "sample": [{"span_id": old_span, "from": old, "to": record}
                       for old_span, old, record, _new in moves[:3]]}


def _report(result):
    """One human block: the join count before and after, then one id pair."""
    sys.stdout.write("join before: %d of %d spans\n"
                     % (result["before"], result["before_total"]))
    sys.stdout.write("join after:  %d of %d spans\n"
                     % (result["after"], result["after_total"]))
    sys.stdout.write("moved: %d, left alone: %d\n" % (result["moved"], result["left"]))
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
        return 2
    if not os.path.isfile(args.db):
        sys.stderr.write("repair-span-session: not a file: %s\n" % args.db)
        return 3
    try:
        result = repair(args.db, dry_run=args.dry_run)
    except sqlite3.Error as exc:
        sys.stderr.write("repair-span-session: unreadable: %s\n" % exc)
        return 3
    _report(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
