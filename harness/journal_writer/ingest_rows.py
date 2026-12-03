"""The ingest's two row writes: a presence snapshot and an event batch.

`harness-in-vm` 8 moves the journal into the `harness` process: the host sends
`POST /api/ingest/presence` and `POST /api/ingest/events`, and this module is
the only code that turns those bodies into rows. It is deliberately beside
`schema.py` rather than inside it:

* `schema.py` owns the DDL, the two additive migrations and the one writable
  connection (`tests/test_readonly.py` names that path and only that one);
* this module owns the statements and receives the connection already open, so
  it opens no file and spells no `sqlite3.connect` - which is also why the
  read-only scanner has nothing to exempt here.

The rules the two writes encode, both from `design.md` («Схема журнала»):

* **presence is a snapshot, not a diff.** A row named by this snapshot is
  replaced by `handle`; a row it does not name keeps its old `received_at`, and
  its age is what the page shows. `received_at` is the snapshot's own `pushedAt`
  (the monotonic watermark the `409` reads), never the server's clock.
* **an event's id is the sender's.** `events.id` stays the journal's
  `INTEGER AUTOINCREMENT`; the idempotency key is `external_id`, so a batch
  re-sent after a timeout lands once and no existing reader of `events` needs
  to change.
"""
from __future__ import annotations

import sqlite3

from harness.journal_writer.schema import PRESENCE_COLUMNS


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
