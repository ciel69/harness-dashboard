"""One command per journal write, and the read-only `query` they are checked by.

Each `cmd_*` takes `(conn, args)` and returns the one JSON object the CLI prints.
`--dry-run` is decided per command, never by the caller: a dry run returns the
same shape with `dryRun: true` and the tables/columns/params it would write, and
the connection it was handed is never used for a write.

`query` is the exception: it must never become a second writer, and a mis-quoted
`sqlite3 harness.db "select ..."` degenerates into a bare path, which is bad
arguments (exit code 2) rather than an empty result.
"""
import json
import os
import sqlite3

from harness.journal_writer.backfill import apply_plan, plan_backfill
from harness.journal_writer.paths import BadQuery
from harness.journal_writer.schema import (
    COLUMNS,
    QUERY_PRESETS,
    SCHEMA_VERSION,
    ensure_schema,
)
from harness.journal_writer.tables import (
    append_event,
    describe_upsert,
    insert_missing_task,
    upsert,
)

# `query` accepts exactly these verbs; anything else is a write and is refused.
READ_ONLY_VERBS = ("select", "with", "pragma")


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
    task_keys, cost_keys, dispatch_ids = apply_plan(conn, plan, insert_missing_task)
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
