"""`backfill`: the ledger, the overhead file and `orca-orch.json` into the journal.

`backfill` imports history the hooks never saw. It is deliberately not a second
way to revise a task: a task it creates is written with `INSERT OR IGNORE`, so an
existing row keeps its lifecycle and only a missing one is filled in. Costs and
dispatches are ordinary upserts - re-running the same files rewrites the same
keys and leaves the counts where they were.

The translation from each source's naming to the journal's columns lives here,
apart from the command that applies it, so a `--dry-run` prints the real plan.

The end of an ingest is `reconcile`, and it lives here for the same reason: it
operates on the journal's own rows, and `.opencode/specs/metrics-reconcile/design.md`
puts it at the end of the ingest, after the dispatches and the tasks. The
live-terminal lookup is `journal_writer/terminals.py`: this layer may not import
`subprocess`, and the caller that wants the lookup supplies it.
"""
import datetime as dt
import json
import os

from harness.journal_writer.tables import append_event, upsert
from harness.util.timeutil import iso, parse_ts

# The one number that says how long a dispatch may stay "in flight". It is the
# reconcile's own: `harness/views/sync.py` keeps `SYNC_LIVE_DISPATCH_AGE_SECONDS`
# for `summary.sync`, and the pass that owns both numbers checks they agree
# (`tests/test_reconcile.py`, Requirement 2.3) - the writer layer may not reach
# `views`, so the agreement is pinned by a test instead of an import. 3600 s is
# the harness ceiling for one dispatch; `.opencode/specs/metrics-reconcile/design.md`
# uses it as both the ceiling and the age rule.
DISPATCH_AGE_SECONDS = 3600


# The task outcomes that prove a dispatch cannot still be in flight. Read off the
# task row, never off `tasks.updated_at`: the writer moves that column on every
# write, so it says when the row was written, not when the work ended.
RECONCILE_FINISHED_OUTCOMES = {
    "merged": ("merged_at", "task-merged"),
    "closed": ("closed_at", "task-closed"),
}

# The one statement of the design, verbatim. A row that is no longer `running`
# matches nothing, which is what makes a second run leave the table alone.
RECONCILE_SQL = (
    "UPDATE dispatches "
    "SET status = ?, finished_at = COALESCE(finished_at, ?) "
    "WHERE id = ? AND status = 'running'"
)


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


def _iso(moment):
    """A UTC datetime as the journal's own stamp shape (`...%fZ`), or None."""
    return iso(moment)

def _settled_at(started, stamp, ceiling):
    """`max(started, min(stamp, ceiling))`, with a missing `stamp` left empty.

    The `max` is the whole point: a dispatch started *after* its task merged (a
    post-merge run on the same key) would otherwise get a `finished_at` before its
    `started_at` and a negative duration in p50/p90. The design names this case
    as expected, and Requirement 1.2 makes the floor mandatory.
    """
    moment = parse_ts(stamp)
    if moment is None:
        return None
    return _iso(max(started, min(moment, ceiling)))


def _decision(row, outcome, now):
    """What reconcile does with one `running` row, or `None` to leave it alone.

    The rules are the design's table, first match wins, and the caller filters
    the two untouched cases out before calling: a row whose `finished_at` is set
    and a row with no `started_at` are never decided here.
    """
    started = parse_ts(row["started_at"])
    if started is None or row["finished_at"] is not None:
        return None
    ceiling = started + dt.timedelta(seconds=DISPATCH_AGE_SECONDS)
    if outcome in RECONCILE_FINISHED_OUTCOMES:
        column, reason = RECONCILE_FINISHED_OUTCOMES[outcome]
        return _settled_at(started, row[column], ceiling) or _iso(now), reason
    if (now - started).total_seconds() > DISPATCH_AGE_SECONDS:
        return _iso(ceiling), "stale"
    return None


def _judged(row, outcome, now):
    """True for a row the age rule would close, before the terminal list is asked."""
    if row["finished_at"] is not None or row["started_at"] is None:
        return False
    if outcome in RECONCILE_FINISHED_OUTCOMES:
        return False
    return (now - parse_ts(row["started_at"])).total_seconds() > DISPATCH_AGE_SECONDS


def reconcile(conn, now=None, titles=None, ask_titles=None):
    """Close the `running` dispatches no worker owns any more; return the counts.

    `.opencode/specs/metrics-reconcile/design.md` is the contract. One pass over
    the `running` rows, first match wins:

    * a row whose `finished_at` is set is a real completion and is not touched;
    * a row without `started_at` proves nothing and is not touched either;
    * a row whose task is `merged` (or `closed`) becomes `unknown` with
      `finished_at = max(started_at, min(task stamp, started_at + 1 h))`, the
      task stamp missing means `now`, and the reason names the task outcome;
    * a row older than `DISPATCH_AGE_SECONDS` whose id is in no live
      terminal becomes `unknown` with `finished_at = started_at + 1 h`.

    `titles` is the live-terminal list, injected by a caller that has one (a
    test, a report) - `journal_writer/terminals.py:live_terminal_titles` is the
    shipped lookup. Left as None it is asked through `ask_titles` once, and only
    when an aged row is there to be judged; with no `ask_titles` either the list
    is unverifiable and the age rule does not run. `terminals-unverifiable` is
    then the number of rows that stayed `running` only because the list could not
    be read. A caller with its own list gets that number as zero.

    A row is written only when the update moved it, and the event is appended in
    the same transaction. That is the idempotence rule: after the first pass the
    row is no longer `running`, so a second pass matches nothing and appends
    nothing. `updated_at` never moves and `finished_at` is written with
    `COALESCE`, so a value already there is never overwritten.

    Returns `{"settled": n, "byReason": {reason: n}, "kept": n,
    "unverifiable": n}`, where `kept` counts the `running` rows left as they
    were for reasons other than the missing terminal list.
    """
    now = now if now is not None else dt.datetime.now(dt.timezone.utc)
    counts = {"settled": 0, "byReason": {}, "kept": 0, "unverifiable": 0}
    found = list(_running_rows(conn))
    # A placeholder for the subprocess only: None means "not asked". A list, even
    # an empty one, is a real answer and the age rule applies.
    live = titles
    if live is None and ask_titles is not None:
        if any(_judged(row, _outcome(row), now) for row in found):
            live = ask_titles()
    for row in found:
        outcome = _outcome(row)
        if live is None and _judged(row, outcome, now):
            counts["kept"] += 1
            counts["unverifiable"] += 1
            continue
        if _judged(row, outcome, now) and any(row["id"] in title for title in live):
            counts["kept"] += 1
            continue
        finished_at, reason = _decision(row, outcome, now) or (None, None)
        if reason is None or not _settle(conn, row, finished_at):
            counts["kept"] += 1
            continue
        append_event(conn, "dispatch-reconciled", row["task_key"], json.dumps({
            "dispatch": row["id"], "reason": reason,
            "before": {"status": row["status"], "finished_at": row["finished_at"]},
            "after": {"status": "unknown", "finished_at": finished_at},
        }, sort_keys=True))
        counts["settled"] += 1
        counts["byReason"][reason] = counts["byReason"].get(reason, 0) + 1
    return counts


def _running_rows(conn):
    """Every `dispatches` row still `running`, with its task joined in.

    Rows come back as plain dicts: `_outcome`, `_judged` and `_decision` index by
    name, and the connection the ingest hands us is a plain `sqlite3.connect` with
    the default (positional) row factory - indexing those rows by name raised
    `TypeError` on the first row and the whole pass settled nothing.
    """
    cursor = conn.execute(
        "SELECT d.id, d.task_key, d.status, d.started_at, d.finished_at, "
        "       t.status AS task_status, t.merged_at, t.closed_at "
        "  FROM dispatches d LEFT JOIN tasks t ON t.key = d.task_key "
        " WHERE d.status = 'running' "
        " ORDER BY d.started_at, d.id")
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _outcome(row):
    """The task outcome as the readers compare it: lower-cased, or empty."""
    return (row["task_status"] or "").strip().lower()


def _settle(conn, row, finished_at):
    """The design's one update; True only when it really moved the row.

    Written through the connection's own `execute`, not `cursor.execute`: the
    `harness/` package has one write module (`journal_writer/schema.py`), and
    `tests/test_readonly.py` reports a `sqlite3.connect` spelling anywhere else -
    a `cursor.execute` would trip that rule for a statement this module is
    allowed to run on the connection it was handed.

    A row that already changed status between the read and the write matches
    nothing in the `WHERE`, and `rowcount = 1` is the only evidence the write is
    ours - a `COALESCE` that kept a stored `finished_at` would otherwise report a
    count for a row nothing changed.
    """
    cursor = conn.execute(RECONCILE_SQL, ("unknown", finished_at, row["id"]))
    return cursor.rowcount == 1

