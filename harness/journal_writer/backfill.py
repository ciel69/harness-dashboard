"""`backfill`: the ledger, the overhead file and `orca-orch.json` into the journal.

`backfill` imports history the hooks never saw. It is deliberately not a second
way to revise a task: a task it creates is written with `INSERT OR IGNORE`, so an
existing row keeps its lifecycle and only a missing one is filled in. Costs and
dispatches are ordinary upserts - re-running the same files rewrites the same
keys and leaves the counts where they were.

The translation from each source's naming to the journal's columns lives here,
apart from the command that applies it, so a `--dry-run` prints the real plan.
"""
import json
import os

from harness.journal_writer.tables import upsert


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


def _state_records(args):
    """`(key, record)` for every task `orca-orch.json` knows, in file order."""
    if not args.state or not os.path.exists(args.state):
        return []
    with open(args.state, "r", encoding="utf-8") as handle:
        state = json.load(handle)
    tasks = state.get("tasks") or {}
    records = tasks.values() if isinstance(tasks, dict) else tasks
    found = []
    for record in records:
        if not isinstance(record, dict):
            continue
        # dict-keyed state files carry the key on the mapping, not the record
        key = record.get("key")
        if not key and isinstance(tasks, dict):
            key = next((name for name, value in tasks.items() if value is record), None)
        if not key:
            continue
        found.append((key, dict(record, key=key)))
    return found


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
    for _key, record in _state_records(args):
        plan.append(("tasks", "insert-or-ignore", _state_task_row(record)))
    return plan


def apply_plan(conn, plan, insert_missing):
    """Write a plan inside one savepoint; a failed write rolls the whole batch back.

    Returns the keys it touched, per table, so the command can report the counts.
    """
    cost_keys, task_keys, dispatch_ids = set(), set(), set()
    conn.execute("SAVEPOINT bf")
    try:
        for table, _op, values in plan:
            if table == "tasks":
                insert_missing(conn, values)
                task_keys.add(values["key"])
            elif table == "costs":
                upsert(conn, "costs", values)
                cost_keys.add(values["key"])
            elif table == "dispatches":
                upsert(conn, "dispatches", values)
                dispatch_ids.add(values["id"])
    except Exception:
        conn.execute("ROLLBACK TO bf")
        conn.execute("RELEASE bf")
        raise
    conn.execute("RELEASE bf")
    return task_keys, cost_keys, dispatch_ids
