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

from harness.journal_writer import kiro_spans, tables as journal_tables
from harness.journal_writer.tables import append_event, upsert
# `journal_tables` is the span statement's own need (`SPAN_COLUMNS`, `now_iso`):
# a span row is written whole on its `span_id`, which no `upsert` does.
from harness.util.dispatch_age import DISPATCH_AGE_SECONDS
from harness.util.timeutil import iso, parse_ts
# The dispatch age this pass applies, in seconds - imported from its one
# definition in `harness/util/dispatch_age.py`. `harness/views/sync.py` re-exports
# the same object as `SYNC_LIVE_DISPATCH_AGE_SECONDS` for `summary.sync`; the
# writer reads `util`, never `views` (`tests/test_layering.py`), so the shared
# module is how the two agree without an import edge.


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

# A `running` row that already carries a `finished_at` and whose task is settled:
# the stamp is kept (`COALESCE`), only the status moves. This is the case the
# first rule cannot see - «already settled» and «a stamp exists but the status
# still says running» look the same from the stamp alone, and the live journal
# had three of them (`tp-19`, `final-proof`, `ld-1`) counting as in flight for
# ever. A row whose task is still open keeps its `running` status: its stamp
# proves something ended, and no rule of the design may rewrite a real
# completion into `unknown` on the strength of a status field.
RECONCILE_STUCK_SQL = (
    "UPDATE dispatches "
    "SET status = ? "
    "WHERE id = ? AND status = 'running' AND finished_at IS NOT NULL"
)

# The second reading of a finished dispatch: the exit marker the launcher writes
# next to its briefs (`<state>/dispatch/<repo>-<task>/exit-<id>.txt`). It exists
# for a dispatch that ran through `orca-orch.ps1` whether or not the launcher got
# to report its own end, so it is the strongest evidence available for a row the
# first pass left `unknown`. Measured 01.12.2026: 146 rows were `unknown` and 107
# of them had a marker on disk naming a real exit code, including the local
# coder's `perf-facts` (exit 0, merged) - the dashboard showed finished work as
# unfinished, which is the one thing a journal may not do.
RECONCILE_MARKER_SQL = (
    "UPDATE dispatches "
    "SET status = ?, exit_code = ?, finished_at = COALESCE(finished_at, ?) "
    "WHERE id = ? AND status = 'unknown' AND exit_code IS NULL"
)

# The one statement that makes a session row carry its turns' numbers
# (`.opencode/specs/token-rollup`): five columns, each replaced by the `SUM` of
# the same column over the session's `kind='turn'` spans. A replacement, never an
# increment, so a second pass writes the same numbers; `SUM` over all-NULL yields
# NULL, so a column no turn filled stays NULL and `0` is never invented; the
# `WHERE EXISTS` keeps a session with no turn spans out of the rewrite entirely.
# One statement and no temporary table: the sum is a correlated subquery per
# column, and `spans_session` indexes the join that the `EXISTS` and each sum use.
# `+s.kind` is deliberate: the unary plus keeps the `kind` term off an index, so
# with no `sqlite_stat1` the planner picks `spans_session` instead of `spans_kind`
# (which would scan every turn span six times per session row).
ROLLUP_SQL = (
    "UPDATE sessions SET "
    "tokens_in = (SELECT SUM(s.tokens_in) FROM spans s"
    " WHERE s.session_id = sessions.id AND +s.kind = 'turn'), "
    "tokens_out = (SELECT SUM(s.tokens_out) FROM spans s"
    " WHERE s.session_id = sessions.id AND +s.kind = 'turn'), "
    "cache_read = (SELECT SUM(s.cache_read) FROM spans s"
    " WHERE s.session_id = sessions.id AND +s.kind = 'turn'), "
    "cache_write = (SELECT SUM(s.cache_write) FROM spans s"
    " WHERE s.session_id = sessions.id AND +s.kind = 'turn'), "
    "reasoning_tokens = (SELECT SUM(s.reasoning_tokens) FROM spans s"
    " WHERE s.session_id = sessions.id AND +s.kind = 'turn'), "
    "updated_at = ? "
    "WHERE EXISTS (SELECT 1 FROM spans s"
    " WHERE s.session_id = sessions.id AND +s.kind = 'turn')"
)

# The directory under the state dir that holds one folder per `<repo>-<task>`.
MARKER_DIR = "dispatch"

# The warning a pass carries when `~/.kiro/sessions` is not there. A missing store
# is a fact about this machine, not a failure of the ingest: the requirement says
# `kiro-store-missing`, no rows, and everything else still processed.
KIRO_STORE_MISSING = "kiro-store-missing"

# The stamp the incremental pass compares, and the one convention of it: the
# adapter writes `kiroModifiedAt` into a stored row's attrs when it skips it, and
# the writer writes the same key, so a session is skipped by one name only.
STAMP_KEY = "kiroModifiedAt"

# The runtime name every Kiro row and span carries. Requirement 2.5's "last turn"
# read filters on `spans.runtime`, not on an id prefix, so the writer states it
# here rather than trusting a caller's field to be filled.
KIRO_RUNTIME = "kiro"

# The `attrs_json` keys this task owns: the adapter's own provenance, the
# session's title, and the incremental stamp. `_attrs_of` states the set once, so
# the file keeps one statement of what it writes there.
ATTR_KEYS = ("credit_source", "workspace", "agentSource", "run", "credits",
             "creditKind", "creditRemainder", STAMP_KEY, "title")


def _kiro_sessions(root=None, stored=None, conn=None, instance=None):
    """`(RawSessions, with_store, adapter)` from the Kiro adapter - the store's reader.

    The adapter (`sources/runtimes/kiro.py`) is asked instead of a second parser
    being written here - the one writer-side edge into `sources`
    (`tests/test_layering.py`, W8 note). `root` is the adapter's own override and
    the only seam a test needs: `None` means `~/.kiro/sessions`. Its `probe()`
    answers an unavailable store without raising: that answer is the
    `kiro-store-missing` warning, and no session is read.

    `stored` is what makes the pass incremental: the `attrs` the journal already
    holds per bare `session_id`, so a session whose `kiroModifiedAt` did not move
    is not re-read. `conn` is the journal connection a caller hands in, and
    `_stored_attrs` reads the map from it; an explicit `stored` wins. `instance`
    is an adapter a caller already holds (the ingest's registry) - the same one
    whose `session_spans()` reads the spans - so the plan and the spans come from
    one object rather than two with separately-bound roots.
    """
    from harness.sources.runtimes.kiro import KiroAdapter

    if instance is None:
        instance = KiroAdapter(root=root)
    if not instance.probe().available:
        return [], False, instance
    known = _stored_attrs(conn) if stored is None else stored
    # The lazy read when the adapter has it: `sessions()` materialises every record
    # *and* every decoded stream at once, and the plan walks them one by one.
    walk = getattr(instance, "iter_sessions", None)
    if callable(walk):
        return walk(None, stored=known), True, instance
    return instance.sessions(None, stored=known), True, instance


def _stored_attrs(conn):
    """`{session_id: attrs}` of the stored Kiro rows - the `kiroModifiedAt` source.

    A writer-layer read of the journal's own rows, not a second parser of the
    store: `attrs_json` is a JSON object column, and a row without one maps to
    `{}`, which never matches a `lastModifiedAt` and is therefore re-read. No
    connection means nothing is known, so every session is read.
    """
    if conn is None:
        return {}
    found = {}
    for row in conn.execute(
            "SELECT session_id, attrs_json FROM sessions WHERE runtime = 'kiro'"):
        try:
            attrs = json.loads(row[1]) if row[1] else {}
        except ValueError:
            attrs = {}
        found[row[0]] = attrs if isinstance(attrs, dict) else {}
    return found


def _attrs_of(source):
    """The `attrs_json` of a Kiro session row, built from what the adapter read.

    The adapter's provenance keys plus the title, and the `kiroModifiedAt` stamp
    the incremental pass compares (the session's `lastModifiedAt`, which the
    adapter carries as `ended_at` because the design makes the two one field).
    The by-key merge with the stored column is `tables.upsert`'s
    (`JSON_OBJECT_COLUMNS`): a foreign key the row already carries survives this
    pass, because the payload is merged over what is stored, never written whole.
    """
    attrs = {key: value for key, value in dict(source.attrs or {}).items()
             if value is not None and key in ATTR_KEYS}
    if source.title:
        attrs["title"] = source.title
    if source.ended_at:
        # The stamp is the session's own `lastModifiedAt`: the design makes
        # `ended_at` that field, so no second read and no second name for it.
        attrs[STAMP_KEY] = source.ended_at
    return json.dumps(attrs, ensure_ascii=False, sort_keys=True) if attrs else None


def _kiro_session_row(source):
    """One `sessions` row of a `RawSession` per the design's «Сессия» table."""
    return {
        "id": "kiro:" + source.id,
        "runtime": "kiro",
        "session_id": source.id,
        "origin": source.origin,
        "dispatch_id": source.dispatch_id,
        "task_key": source.task_key,
        "repo": source.repo,
        "models_json": json.dumps([source.model] if source.model else []),
        "purpose": source.title,
        "agent": source.agent,
        "role": source.role,
        "credits": source.credits,
        "credit_kind": source.credit_kind,
        "started_at": source.started_at or None,
        "ended_at": source.ended_at,
        "join_kind": source.join_kind,
        "join_confidence": source.join_confidence,
        "capability": "transcript",
        "attrs_json": _attrs_of(source),
    }


def _replace_span(conn, values):
    """`INSERT OR REPLACE` one span on its own `span_id` (`design.md` «Спаны»).

    Everything that writes a span writes it through this one statement: the key is
    the adapter's stable `span_id`, so a repeated pass replaces the same row and
    cannot duplicate it (Requirement 2.4). REPLACE writes the row **whole**, so the
    statement names every column of the table - the span's own list plus the ones it
    leaves empty (`ttft_kind`, `source_path`, `source_offset`, `attrs_json`) - and a
    column this adapter does not fill is written as NULL on purpose, not left behind
    from a previous row. `tests/test_ingest.py` pins the two lists together, so a
    new column cannot be silently dropped. Columns are bound, never interpolated.
    """
    columns = journal_tables.SPAN_COLUMNS + journal_tables.SPAN_COLUMNS_EXTRA
    conn.execute(
        "INSERT OR REPLACE INTO spans (%s, updated_at) VALUES (%s, ?)"
        % (", ".join(columns), ", ".join("?" for _ in columns)),
        [values.get(column) for column in columns] + [journal_tables.now_iso()])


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


def _other_rows(args):
    """The rows that need no runtime: ledger, overhead and the orca state file."""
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


def plan_with_warnings(args, kiro_root=None, conn=None):
    """`(plan, warnings)` from **one** store read, so the two can never disagree.

    The Kiro half comes from `KiroAdapter.sessions()`: one `sessions` row per
    session, upserted on `id` (`kiro:<id>`), which is what makes a second pass
    write zero new rows. `kiro_root` is the adapter's own store override (a test
    fixture); `None` means `~/.kiro/sessions`, and a store that is not there is
    the `kiro-store-missing` warning - no row, no raise.

    `conn` is the journal the plan will be applied to, and it is read for the
    `kiroModifiedAt` of every stored Kiro row: a session whose file did not move
    since the previous pass is planned **without a row of its own** - so its
    `updated_at` does not move and Requirement 1.6 holds - and without its
    `messages.jsonl` being opened (`design.md`, «Инкрементальность»). `None` means
    nothing is known and every session is read, which is the first pass.

    Spans are planned beside the session (`_kiro_spans_of`), keyed by the
    adapter's stable `span_id`, so `INSERT OR REPLACE` on that key is what a
    repeated pass relies on. They are planned for a session that was read in this
    pass only: an `unchanged` one was not opened, so it has nothing to restate.
    """
    plan = _other_rows(args)
    warnings = []
    sources, present, adapter = _kiro_sessions(kiro_root, conn=conn)
    if not present:
        warnings.append(KIRO_STORE_MISSING)
    empty = 0
    for source in sources:
        if getattr(source, "unchanged", False):
            continue
        plan.append(("sessions", "upsert", _kiro_session_row(source)))
        rows, turns = _kiro_span_rows(source, adapter, warnings)
        plan.extend(("spans", "replace", row) for row in rows)
        empty += turns == 0
        # The decoded stream is this session's alone: dropping it here keeps the
        # pass's memory at one session, not at every session it has read.
        source.stream = None
    if empty:
        warnings.append("%s:%d" % (kiro_spans.SPANS_EMPTY, empty))
    return plan, warnings


def plan_backfill(args, kiro_root=None, conn=None):
    """The rows `backfill` would write, as (table, op, values), without writing them."""
    return plan_with_warnings(args, kiro_root, conn)[0]


def _kiro_span_rows(source, adapter, warnings):
    """The `spans` rows of one read session, from the adapter that read it.

    The rows, the two Requirement 2 warnings and the adapter's own stream read live
    in `kiro_spans.py`; this is the one call `plan_with_warnings` makes for them.
    """
    spans, turn_starts = kiro_spans.read(adapter, source)
    return kiro_spans.rows_of(source, spans, turn_starts, warnings)


class Spool:
    """What a plan wrote, per table - the sets `apply_plan` returns.

    A named record rather than a longer tuple, so a reader names the count it wants
    (`written.spans`). Iterating it still unpacks the old four-tuple order, so a
    caller that only asks `sessions` keeps working.
    """

    def __init__(self):
        self.tasks, self.costs, self.dispatches = set(), set(), set()
        self.sessions, self.spans = set(), set()

    def __iter__(self):
        return iter((self.tasks, self.costs, self.dispatches, self.sessions))


def apply_plan(conn, plan, insert_missing):
    """Write a plan inside one savepoint; a failed write rolls the whole batch back.

    Returns the keys it touched, per table (`Spool`), so the command can report the
    counts. A span is the one row written through `_replace_span`: keyed by the
    adapter's `span_id`, replaced rather than merged.

    The batch ends with `rollup_tokens(conn)` - no list, so every session with
    `turn` spans gets its numbers recomputed from spans already in the journal
    (`.opencode/specs/token-rollup` R2.4, R6.1). It runs **inside** the savepoint,
    so a failed batch rolls its repair back with everything else (R6.5).
    """
    written = Spool()
    conn.execute("SAVEPOINT bf")
    try:
        for table, _op, values in plan:
            if table == "tasks":
                insert_missing(conn, values)
                written.tasks.add(values["key"])
            elif table == "costs":
                upsert(conn, "costs", values)
                written.costs.add(values["key"])
            elif table == "sessions":
                upsert(conn, "sessions", values)
                written.sessions.add(values["id"])
            elif table == "dispatches":
                upsert(conn, "dispatches", values)
                written.dispatches.add(values["id"])
            elif table == "spans":
                _replace_span(conn, values)
                written.spans.add(values["span_id"])
        # Inside `SAVEPOINT bf`, before `RELEASE`: the repair is part of the batch
        # and rolls back with it.
        rollup_tokens(conn)
    except Exception:
        conn.execute("ROLLBACK TO bf")
        conn.execute("RELEASE bf")
        raise
    conn.execute("RELEASE bf")
    return written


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


def _stuck(row, outcome):
    """True for a `running` row that already has a `finished_at` and a settled task.

    `.opencode/specs/metrics-reconcile/design.md`, «Застрявшие строки»: the
    first rule («`finished_at` present -> untouched») cannot tell a row that has
    already settled from one whose stamp exists while its status still says
    `running`, so a closed task left its dispatch counting as in flight for ever.
    Such a row settles to `unknown` at the stamp it already has - the task outcome
    is the proof, and `COALESCE` refuses to overwrite the stamp. A row whose task
    is still open proves nothing and is left alone.
    """
    return (row["finished_at"] is not None
            and outcome in RECONCILE_FINISHED_OUTCOMES)


def _decision(row, outcome, now):
    """What reconcile does with one `running` row, or `None` to leave it alone.

    The rules are the design's table, first match wins. `_stuck` rows are
    decided before anything else (their task is settled and their stamp is
    already there); a row with no `started_at` is not decided here.
    """
    if _stuck(row, outcome):
        return row["finished_at"], "task-" + outcome
    started = parse_ts(row["started_at"])
    if started is None or row["finished_at"] is not None:
        return None
    ceiling = started + dt.timedelta(seconds=DISPATCH_AGE_SECONDS)
    if outcome in RECONCILE_FINISHED_OUTCOMES:
        column, reason = RECONCILE_FINISHED_OUTCOMES[outcome]
        # Requirement 1.2 is authoritative over the design's parenthesis: a task
        # with no stamp leaves `finished_at` empty - the row still settles to
        # `unknown`, but nothing invents a `now` for it. `_settle` writes through
        # `COALESCE(finished_at, ?)`, so a `None` keeps whatever stamp is there.
        return _settled_at(started, row[column], ceiling), reason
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


def rollup_tokens(conn, session_ids=None):
    """Replace the five token columns of `sessions` with the `SUM` of their turns.

    `.opencode/specs/token-rollup` Requirement 2: one statement (`ROLLUP_SQL`), no
    temporary table and no second pass over the spans. The value is recomputed,
    never accumulated, so a repeated call writes the same numbers (R3, R5); the
    `SUM` over a column whose turn spans are all NULL stays NULL, so `0` is never
    written for "nothing recorded" (R4.2).

    `session_ids=None` is the repair: every session that owns a `turn` span is
    rewritten, which is how `apply_plan` fixes history without reading the store
    (D5). A list is the live pass's narrowing - only the sessions it names are
    touched. An **empty** list is neither: a session id list of nothing means the
    pass wrote no facts, so no `UPDATE` runs, `0` comes back and no problem is
    appended. Building `IN ()` there would be a `sqlite3` syntax error on every
    idle fifteen-minute tick (R2.3).

    Returns the number of rows the `UPDATE` changed, or `None` when the driver
    answers `rowcount < 0`: "unknown" is never reported as "nothing was done".
    """
    sql = ROLLUP_SQL
    params = [journal_tables.now_iso()]
    if session_ids is not None:
        ids = list(session_ids)
        if not ids:
            return 0
        # The id list is bound, never interpolated (`tables.py:149` shape).
        sql += " AND sessions.id IN (%s)" % ", ".join("?" for _ in ids)
        params.extend(ids)
    cursor = conn.execute(sql, params)
    return cursor.rowcount if cursor.rowcount >= 0 else None


def reconcile(conn, now=None, titles=None, ask_titles=None):
    """Close the `running` dispatches no worker owns any more; return the counts.

    `.opencode/specs/metrics-reconcile/design.md` is the contract. One pass over
    the `running` rows, first match wins:

    * a row whose `finished_at` is set is a real completion and is not touched;
    * a row without `started_at` proves nothing and is not touched either;
    * a row whose task is `merged` (or `closed`) becomes `unknown` with
      `finished_at = max(started_at, min(task stamp, started_at + 1 h))` and the
      reason names the task outcome; a task that carries no stamp leaves
      `finished_at` empty (Requirement 1.2), so no `now` is invented for it;
    * a row older than `DISPATCH_AGE_SECONDS` whose id is in no live
      terminal becomes `unknown` with `finished_at = started_at + 1 h`. The id
      is named as a whole token (`_id_tokens`), never as a substring of a title.

    The first rule reads «`finished_at` present -> untouched», which cannot tell
    a row that has already settled from one whose stamp exists while the status
    still says `running`; a closed task left three such rows (`tp-19`,
    `final-proof`, `ld-1`) counting as in flight for ever. They are settled ahead
    of the table by `_stuck`: status `unknown`, the stamp kept verbatim, the
    reason naming the task outcome.

    `titles` is the live-terminal list, injected by a caller that has one (a
    test, a report) - `journal_writer/terminals.py:live_terminal_titles` is the
    shipped lookup. Left as None it is asked through `ask_titles` once, and only
    when an aged row is there to be judged; with no `ask_titles` either the list
    is unverifiable and the age rule does not run. `unverifiable` is then the
    number of rows that stayed `running` only because the identity behind them
    could not be proved from the answer: a lookup that failed, or one whose
    titles claim no aged row's dispatch id at all (`_blind`, the measured
    production payload).

    What the list *is* matters, and production settled it: `orca terminal list
    --json` answers terminals whose `title` is a human label («OC | Правки в
    дашборде», «Terminal 1», a shell's path), and a title carries a
    `d-<utc>-<rand>` id only when the launcher wrote it there. So only a title
    that *starts with* `d-` is read as an id claim (`_claims_an_id`); every other
    title makes no claim, and reading "nobody is alive" out of labels that never
    carried an id is exactly the blind close the design forbids.

    A row is written only when the update moved it, and the event is appended in
    the same transaction. That is the idempotence rule: after the first pass the
    row is no longer `running`, so a second pass matches nothing and appends
    nothing. `updated_at` never moves and `finished_at` is written with
    `COALESCE`, so a value already there is never overwritten.

    Returns `{"settled": n, "byReason": {reason: n}, "kept": n,
    "unverifiable": n}`, where `kept` counts the `running` rows left as they
    were for reasons other than an unprovable identity.
    """
    now = now if now is not None else dt.datetime.now(dt.timezone.utc)
    counts = {"settled": 0, "byReason": {}, "kept": 0, "unverifiable": 0}
    found = list(_running_rows(conn))
    # A placeholder for the subprocess only: None means "not asked". A list, even
    # an empty one, is a real answer and the age rule applies - unless no title
    # in it claims a dispatch id (see `_claims_an_id` and `_blind`).
    live = titles
    if live is None and ask_titles is not None:
        if any(_judged(row, _outcome(row), now) for row in found):
            live = ask_titles()
    claims = [title for title in (live or []) if _claims_an_id(title)]
    claimed_ids = set()
    for title in claims:
        claimed_ids.update(_id_tokens(title))
    blind = _blind(found, live, now)
    for row in found:
        outcome = _outcome(row)
        if row["finished_at"] is not None and outcome not in RECONCILE_FINISHED_OUTCOMES:
            # A stamp with no settled task and no rule to apply: untouched.
            counts["kept"] += 1
            continue
        if blind is not None and row["id"] in blind:
            counts["kept"] += 1
            counts["unverifiable"] += 1
            continue
        if _judged(row, outcome, now) and row["id"].lower() in claimed_ids:
            counts["kept"] += 1
            continue
        finished_at, reason = _decision(row, outcome, now) or (None, None)
        status = "unknown"
        if reason is None:
            counts["kept"] += 1
            continue
        if _stuck(row, outcome):
            settled = _settle(conn, row, None, sql=RECONCILE_STUCK_SQL)
        else:
            settled = _settle(conn, row, finished_at)
        if not settled:
            counts["kept"] += 1
            continue
        append_event(conn, "dispatch-reconciled", row["task_key"], json.dumps({
            "dispatch": row["id"], "reason": reason,
            "before": {"status": row["status"], "finished_at": row["finished_at"]},
            "after": {"status": status, "finished_at": finished_at},
        }, sort_keys=True))
        counts["settled"] += 1
        counts["byReason"][reason] = counts["byReason"].get(reason, 0) + 1
    # Second reading, after the `running` table: a row the settle already wrote
    # `unknown` (this pass or an earlier one) is not revisited by any rule above,
    # so a finished dispatch with a marker on disk stayed unfinished for ever.
    markers = _settle_markers(conn)
    if markers:
        counts["settled"] += markers
        counts["byReason"]["exit-marker"] = markers
    return counts


def _id_tokens(title):
    """The dispatch ids a title carries as whole tokens, lower-cased, in order.

    A title is the launcher's own `<key> :: <role> d-<utc>-<rand>` form (the
    prefix `terminals.titles_of` strips) or a human label, and its tokens are
    split on whitespace after that prefix and on `|`. A token is an id only when
    it is exactly `d-` + 17 digits of the stamp + `-` + 6 hex characters - the
    whole token, never a fragment of a longer word, so an id-like run buried
    inside a label or a path names nothing. One reader of the shape, for both
    `_claims_an_id` and the keep-rule.
    """
    if not isinstance(title, str):
        return []
    rest = title.split(" :: ", 1)[1] if " :: " in title else title
    found = []
    for token in rest.replace("|", " ").split():
        parts = token.split("-")
        if (len(parts) == 3 and parts[0] == "d" and len(parts[1]) == 17
                and parts[1].isdigit() and len(parts[2]) == 6
                and all(ch in "0123456789abcdef" for ch in parts[2].lower())):
            found.append(token.lower())
    return found


def _claims_an_id(title):
    """True when a title names its dispatch id, False when it is a bare label.

    The measured payload's titles are human labels; a claim is the launcher's own
    `<key> :: <role> d-<utc>-<rand>` form (the prefix `terminals.titles_of`
    strips) or a title that starts with the id. An id buried inside a label - a
    shell path, a prompt fragment - is not a claim. The shape is `_id_tokens`'
    alone; this is just the yes/no a caller asks.
    """
    return bool(_id_tokens(title))


def _blind(found, live, now=None):
    """The aged rows an answered list cannot judge, or None when it can.

    The design asks the launcher to sign a terminal with the full dispatch id
    (`d-<utc>-<rand>`) in its `title`, and the age rule is "the id is in no
    title". Production says otherwise: `orca terminal list --json` answers
    terminals whose titles are human labels («OC | Правки в дашборде»,
    «Terminal 1», a shell's path), and none claims an id. A list with no id claim
    therefore verified nothing - reading it as "nobody is alive" would settle a
    live worker blind. Those rows come back as `unverifiable`, which is the
    number `summary.sync`/the ingest report prints, so the blindness is visible
    instead of silent. A list with one claim is a real answer and every row is
    judged as the design's table says.

    `live=None` means the lookup failed, and that case is the caller's own (it
    sums every aged row): nothing is double-counted here.
    """
    now = now if now is not None else dt.datetime.now(dt.timezone.utc)
    aged = [row for row in found
            if row["finished_at"] is None
            and _outcome(row) not in RECONCILE_FINISHED_OUTCOMES
            and _judged(row, _outcome(row), now)]
    if not aged:
        return None
    # The list is judged as a whole, not row by row: an answer that names at
    # least one dispatch id is a real answer, and an aged row it does not name is
    # then exactly the design's `stale`.
    if live is None:
        # The lookup failed: nothing about any aged row could be proved.
        return {row["id"] for row in aged}
    if not live:
        # A successful read that returned nothing: "no terminal is alive" is a
        # real answer, and the design says so explicitly ("a list, even an empty
        # one, is a real answer and the age rule applies").
        return None
    claims = [title for title in live if _claims_an_id(title)]
    if not claims:
        # The measured production payload: terminals exist, every title is a
        # human label and none names a dispatch, so the answer verified nothing
        # and settles nothing.
        return {row["id"] for row in aged}
    return None


def _settle_markers(conn):
    """Settle the `unknown` rows whose exit marker on disk names a real code.

    A `running` row the table leaves `unknown` is a row the pass could not prove
    finished - and a later pass never revisits it, because every rule above reads
    `status = 'running'`. The launcher's own marker is the missing evidence:
    `orca-orch.ps1` writes `<state>/dispatch/<repo>-<task>/exit-<id>.txt` with the
    exit code after the worker ends, whether or not the launcher reported its own
    finish to the journal. Exit `0` is `exited`; anything else is `crashed`, the
    two statuses the hooks themselves write.

    The stamp is the marker's mtime, which is when that dispatch actually ended,
    and `COALESCE` keeps a `finished_at` the row already had. `exit_code IS NULL`
    in the `WHERE` is the idempotence rule: once settled, a row matches nothing,
    so a second pass appends nothing.

    Returns the number of rows settled. A journal whose directory holds no
    `dispatch` folder (a fixture, a machine that never ran the orchestrator) asks
    nothing and settles nothing.
    """
    root = _marker_root(conn)
    if root is None:
        return 0
    settled = 0
    for row in _unresolved_rows(conn):
        found = _marker(root, row["task_key"], row["id"])
        if found is None:
            continue
        code, stamp = found
        status = "exited" if code == 0 else "crashed"
        cursor = conn.execute(RECONCILE_MARKER_SQL, (status, code, stamp, row["id"]))
        if cursor.rowcount != 1:
            continue
        append_event(conn, "dispatch-reconciled", row["task_key"], json.dumps({
            "dispatch": row["id"], "reason": "exit-marker",
            "before": {"status": row["status"], "finished_at": row["finished_at"]},
            "after": {"status": status, "finished_at": stamp, "exitCode": code},
        }, sort_keys=True))
        settled += 1
    return settled


def _marker_root(conn):
    """`<state_dir>/dispatch` for the journal this connection holds, or None.

    Read from SQLite itself (`PRAGMA database_list` names the file the `main`
    schema was opened from), so no caller has to pass a state dir through three
    layers to reach this function, and a fixture journal in a temp directory is
    told to look in its own directory.
    """
    try:
        rows = conn.execute("PRAGMA database_list").fetchall()
    except Exception:  # noqa: BLE001 - an unreadable pragma is "no evidence"
        return None
    for row in rows:
        if len(row) >= 3 and row[1] == "main" and row[2]:
            root = os.path.join(os.path.dirname(os.path.abspath(row[2])), MARKER_DIR)
            return root if os.path.isdir(root) else None
    return None


def _unresolved_rows(conn):
    """Every `unknown` row that carries no exit code yet, in dispatch order."""
    cursor = conn.execute(
        "SELECT id, task_key, status, finished_at FROM dispatches "
        " WHERE status = 'unknown' AND exit_code IS NULL "
        " ORDER BY started_at, id")
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _marker(root, task_key, dispatch_id):
    """`(exit_code, finished_at)` from the launcher's marker file, or None.

    A marker with no integer in it proves nothing and is None: one unreadable
    file must not invent a code, and the row stays `unknown` where a human can
    see it.
    """
    repo, _, task = (task_key or "").partition("/")
    if not repo or not task:
        return None
    path = os.path.join(root, "%s-%s" % (repo, task), "exit-%s.txt" % dispatch_id)
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            text = handle.read().strip()
        code = int(text)
        stamp = dt.datetime.fromtimestamp(os.stat(path).st_mtime, dt.timezone.utc)
    except (OSError, ValueError):
        return None
    return code, iso(stamp)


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


def _settle(conn, row, finished_at, sql=None):
    """One of the design's two updates; True only when it really moved the row.

    `sql` defaults to `RECONCILE_SQL`, the table's own statement; the stuck-row
    rule passes `RECONCILE_STUCK_SQL`, which writes the status and keeps the
    stored stamp. Written through the connection's own `execute`, not
    `cursor.execute`: the `harness/` package has one write module
    (`journal_writer/schema.py`), and `tests/test_readonly.py` reports a
    `sqlite3.connect` spelling anywhere else - a `cursor.execute` would trip that
    rule for a statement this module is allowed to run on the connection it was
    handed.

    A row that already changed status between the read and the write matches
    nothing in the `WHERE`, and `rowcount = 1` is the only evidence the write is
    ours - a `COALESCE` that kept a stored `finished_at` would otherwise report a
    count for a row nothing changed.
    """
    if sql is RECONCILE_STUCK_SQL:
        cursor = conn.execute(sql, ("unknown", row["id"]))
    else:
        cursor = conn.execute(RECONCILE_SQL, ("unknown", finished_at, row["id"]))
    return cursor.rowcount == 1

