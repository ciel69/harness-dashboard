"""The row writers: one upsert per journal table, plus the append-only event.

Every writing command of the CLI ends up here. The rules they share:

* a column the call did not name keeps its stored value - a partial call
  (`dispatch … --status exited --finished-at …`) must not blank the price and
  the role the earlier call recorded;
* `updated_at` is refreshed by the writer, never by the caller, so a stale
  value on disk proves the upsert ran;
* `tests/test_harness_db.py` drives all of this through the script, so the
  statements are the ones that shipped.
"""
from harness.journal_writer.paths import now_iso
from harness.journal_writer.schema import COLUMNS, CONFLICT_KEYS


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
