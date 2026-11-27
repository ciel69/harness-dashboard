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

from harness.journal_writer.backfill import apply_plan, plan_with_warnings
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


def _text(value):
    """A flag is text; an empty flag is "not given", the way `upsert` reads None."""
    return value if value not in (None, "") else None


def cmd_dispatch(conn, args):
    values = {
        "id": args.id, "task_key": args.task_key, "role": args.role, "agent": args.agent,
        "runtime": args.runtime, "model": args.model, "brief_path": args.brief,
        "started_at": args.started_at, "finished_at": args.finished_at,
        "exit_code": _int(args.exit_code), "status": args.status,
        "credits": _num(args.credits), "cost_rub": _num(args.cost_rub),
        # v2: the trace link (requirement 4.1) - the session this dispatch ran in,
        # how sure that link is, and what the runtime can measure at all.
        "session_id": _text(args.session_id), "join_kind": _text(args.join_kind),
        "capability": _text(args.capability),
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


def cmd_session(conn, args):
    """One trace session, keyed `runtime:session_id` (`design.md` «Схема v2»)."""
    key = "%s:%s" % (args.runtime, args.session_id)
    values = {
        "id": key, "runtime": args.runtime, "session_id": args.session_id,
        "origin": args.origin, "dispatch_id": _text(args.dispatch_id),
        "task_key": _text(args.task_key), "repo": _text(args.repo),
        "spec": _text(args.spec), "agent": _text(args.agent), "role": _text(args.role),
        "models_json": _text(args.models_json), "provider": _text(args.provider),
        "purpose": _text(args.purpose),
        "attribution_json": _text(args.attribution_json),
        "started_at": _text(args.started_at), "ended_at": _text(args.ended_at),
        "last_event_at": _text(args.last_event_at),
        "turns": _int(args.turns), "tool_calls": _int(args.tool_calls),
        "tool_errors": _int(args.tool_errors), "tokens_in": _int(args.tokens_in),
        "tokens_out": _int(args.tokens_out), "cache_read": _int(args.cache_read),
        "cache_write": _int(args.cache_write),
        "reasoning_tokens": _int(args.reasoning_tokens),
        "cost_rub": _num(args.cost_rub), "cost_kind": _text(args.cost_kind),
        "credits": _num(args.credits), "credit_kind": _text(args.credit_kind),
        "parent_session_id": _text(args.parent_session_id),
        "join_kind": _text(args.join_kind),
        "join_confidence": _num(args.join_confidence),
        "liveness": _text(args.liveness), "capability": args.capability,
        "attrs_json": _text(args.attrs_json),
    }
    if args.dry_run:
        out = {"ok": True, "dryRun": True, "key": key}
        out.update(describe_upsert("sessions", values))
        return out
    upsert(conn, "sessions", values)
    return {"ok": True, "table": "sessions", "key": key}


def cmd_span(conn, args):
    """One trace span, keyed `<runtime>:<session>:<kind>:<ordinal>` (requirement 2.2).

    The key is the caller's `--span-id`, so the same transcript parsed twice
    lands on the same row and the second payload wins.
    """
    values = {
        "span_id": args.span_id, "session_id": args.session_id,
        "dispatch_id": _text(args.dispatch_id), "task_key": _text(args.task_key),
        "repo": _text(args.repo), "spec": _text(args.spec),
        "runtime": _text(args.runtime), "agent": _text(args.agent),
        "model": _text(args.model), "kind": args.kind,
        "ordinal": _int(args.ordinal), "parent_span_id": _text(args.parent_span_id),
        "started_at": _text(args.started_at), "ended_at": _text(args.ended_at),
        "duration_ms": _int(args.duration_ms), "status": _text(args.status),
        "error_class": _text(args.error_class),
        "finish_reason": _text(args.finish_reason),
        "tokens_in": _int(args.tokens_in), "tokens_out": _int(args.tokens_out),
        "cache_read": _int(args.cache_read), "cache_write": _int(args.cache_write),
        "reasoning_tokens": _int(args.reasoning_tokens),
        "cost_rub": _num(args.cost_rub), "credits": _num(args.credits),
        "ttft_ms": _int(args.ttft_ms), "ttft_kind": _text(args.ttft_kind),
        "tool_name": _text(args.tool_name), "tool_call_id": _text(args.tool_call_id),
        "tool_ok": _int(args.tool_ok), "source_path": _text(args.source_path),
        "source_offset": _int(args.source_offset), "join_kind": _text(args.join_kind),
        "join_confidence": _num(args.join_confidence),
        "capability": args.capability, "attrs_json": _text(args.attrs_json),
    }
    if args.dry_run:
        out = {"ok": True, "dryRun": True, "key": args.span_id}
        out.update(describe_upsert("spans", values))
        return out
    upsert(conn, "spans", values)
    return {"ok": True, "table": "spans", "key": args.span_id}


def cmd_judgement(conn, args):
    """One judge verdict on a session or a span (requirement 6.2)."""
    values = {
        "id": args.id, "session_id": _text(args.session_id),
        "span_id": _text(args.span_id), "judge_model": _text(args.judge_model),
        "rubric": _text(args.rubric), "rubric_version": _text(args.rubric_version),
        "score": _num(args.score), "verdict": _text(args.verdict),
        "rationale": _text(args.rationale), "cost_rub": _num(args.cost_rub),
        "evidence_path": _text(args.evidence_path),
        "created_at": _text(args.created_at),
    }
    if args.dry_run:
        out = {"ok": True, "dryRun": True, "key": args.id}
        out.update(describe_upsert("judgements", values))
        return out
    upsert(conn, "judgements", values)
    return {"ok": True, "table": "judgements", "key": args.id}


def cmd_telemetry_meta(conn, args):
    """One `key = value` row of the ingest watermark (requirement 7.5)."""
    values = {"key": args.key, "value": args.value}
    if args.dry_run:
        out = {"ok": True, "dryRun": True, "key": args.key}
        out.update(describe_upsert("telemetry_meta", values))
        return out
    upsert(conn, "telemetry_meta", values)
    return {"ok": True, "table": "telemetry_meta", "key": args.key}


def cmd_backfill(conn, args):
    if not (args.ledger or args.overhead or args.state):
        raise BadQuery("backfill needs --ledger, --overhead or --state")
    plan, warnings = plan_with_warnings(args, conn=conn)
    if args.dry_run:
        return {"ok": True, "dryRun": True, "table": "costs", "key": "",
                "tables": sorted({entry[0] for entry in plan}),
                "columns": sorted({col for entry in plan for col in entry[2]}),
                "params": {"rows": len(plan)}, "warnings": warnings,
                "plan": [{"table": table, "op": op,
                          "key": values.get("key") or values.get("id")
                          or values.get("span_id")}
                         for table, op, values in plan]}
    written = apply_plan(conn, plan, insert_missing_task)
    return {"ok": True, "table": "costs", "key": str(len(written.costs)),
            "tasks": len(written.tasks), "costs": len(written.costs),
            "dispatches": len(written.dispatches), "sessions": len(written.sessions),
            "spans": len(written.spans), "warnings": warnings}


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
    "session": cmd_session,
    "span": cmd_span,
    "judgement": cmd_judgement,
    "telemetry-meta": cmd_telemetry_meta,
    "event": cmd_event,
    "backfill": cmd_backfill,
    "query": cmd_query,
}
