"""The row writers: one upsert per journal table, plus the append-only event.

Every writing command of the CLI ends up here. The rules they share:

* a column the call did not name keeps its stored value - a partial call
  (`dispatch … --status exited --finished-at …`) must not blank the price and
  the role the earlier call recorded;
* `updated_at` is refreshed by the writer, never by the caller, so a stale
  value on disk proves the upsert ran;
* `tests/test_harness_db.py` drives all of this through the script, so the
  statements are the ones that shipped.

One column is written under a guard: a stored `dispatches.status` outside
`DISPATCH_REOPENABLE_STATUSES` is never overwritten by `running`. The ingest
reconcile (`.opencode/specs/metrics-reconcile/design.md`, «Идемпотентность»)
settles a phantom dispatch to `unknown`; the backfill then writes that same
dispatch again - a ledger row carries the ledger's `outcome`, which is
`running` - and without the guard the row would be re-opened on every ingest,
reconciled again, and would append a `dispatch-reconciled` event on each pass.
"""
from harness.journal_writer.paths import now_iso
from harness.journal_writer.schema import COLUMNS, CONFLICT_KEYS

# The statuses an upsert may move a `dispatches` row *out of*, back to
# `running`: only a row that is still `running` stays writable that way, and the
# empty status is the not-yet-written row. Everything else is terminal evidence
# - `exited`, `unknown`, `merged`, `closed` - and wins over `running`.
DISPATCH_REOPENABLE_STATUSES = ("running", None)


def _keep_settled_status(table, payload, stored):
    """Drop `status='running'` when the stored dispatch has already moved on.

    `stored` is the row the upsert read back, or None for a fresh insert. Only
    `dispatches` has the guard: the journal's other tables have nothing that
    reconcile settles, and a `tasks.status` rewrite stays the caller's call.
    """
    if table != "dispatches" or stored is None:
        return
    if str(payload.get("status") or "").strip().lower() != "running":
        return
    if stored["status"] not in DISPATCH_REOPENABLE_STATUSES:
        payload.pop("status")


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

    One value is guarded rather than carried: a stored `dispatches.status` that
    is neither `running` nor empty is not overwritten with `running`
    (`_keep_settled_status`). A settled row stays settled; every other column
    still lands.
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
    _keep_settled_status(table, payload, stored)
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
