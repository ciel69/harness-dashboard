"""`views/sync.py` - `summary.sync`: where the rows came from, and how alive it is.

The journal is the lifecycle on the db path, the ledger snapshot is it on the
files path, and this block is the one place that says which one answered and
what the lag means. W3b1 moves `build_sync` and the four rules it reads
(`running_dispatch_keys`, `count_running_dispatches`, `stalled_dispatch_starts`,
`distinct_keys`) verbatim, and adds `build_sync_block(snapshot, rows, db_rows,
now)`: `info`, the claims and the dispatch estimate come off the `Snapshot`.

`rows` and `db_rows` stay explicit because they are what `build_state` built
from the journal (every row carrying its claim) rather than a snapshot field.
"""
from __future__ import annotations

import datetime as dt

from harness.views.state import DB_SCHEMA_VERSION
from harness.util.numbers import round2
from harness.util.timeutil import parse_ts


SYNC_STALE_LAG_SECONDS = 120.0
SYNC_IDLE_LAG_SECONDS = 600.0
# The dispatch age, in seconds (3600 s = one hour), is the harness ceiling for one
# dispatch: how long a `running` row may stay in flight before it is younger than
# the cut no longer. `.opencode/specs/metrics-reconcile/design.md` uses the one
# number as both the ceiling and the age rule; the ingest writer
# (`journal_writer/backfill.py`) imports it rather than keeping a copy, so the
# reconcile and `summary.sync` can never disagree about where the boundary is.
SYNC_LIVE_DISPATCH_AGE_SECONDS = 3600.0
# A dispatch stalls only past the harness ceiling for one dispatch: a worker
# still inside its 40-minute budget has produced nothing yet, and that is the
# normal shape of work, not a stall. Same cut as `CLAIM_STALE_MINUTES`.
SYNC_STALL_MINUTES = 40.0
SYNC_FINISHED_OUTCOMES = ("merged", "closed")


def running_dispatch_keys(dispatches, rows, now=None):
    """The task keys of the dispatches that are in flight right now.

    The journal keeps `status='running'` on rows the producer's backfill inserted
    and never updated when the dispatch ended (`harness-db.py` inserts with
    `INSERT OR IGNORE`, and the hook only writes a finished row when the row was
    absent). So `status` alone counts phantom rows, and a dispatch counts only
    when all four hold:

    1. `status` is `running` (a row the hooks never touched is not proven live);
    2. `finished_at` is empty;
    3. `started_at` is within the last `SYNC_LIVE_DISPATCH_AGE_SECONDS` (60 min);
    4. the row's task outcome is neither `merged` nor `closed`.

    A row with no `started_at` is not counted: an unknown start cannot prove the
    work is alive. The resulting list repeats a key once per counted dispatch, so
    its length is `runningDispatches` - a worker and its gate can be live on one
    task at the same time, and that is two dispatches over one task. A caller
    that wants the task names wants `distinct_keys()` below, never this list.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    outcomes = {row.get("key"): row.get("outcome") for row in rows or []}
    keys = []
    for item in dispatches or []:
        if str(item.get("status") or "").strip().lower() != "running":
            continue
        started = parse_ts(item.get("started_at"))
        if started is None or parse_ts(item.get("finished_at")) is not None:
            continue
        if (now - started).total_seconds() > SYNC_LIVE_DISPATCH_AGE_SECONDS:
            continue
        key = item.get("task_key")
        if outcomes.get(key) in SYNC_FINISHED_OUTCOMES:
            continue
        keys.append(key)
    return keys


def count_running_dispatches(dispatches, rows, now=None):
    """How many dispatches are in flight right now: `len(running_dispatch_keys)`."""
    return len(running_dispatch_keys(dispatches, rows, now))


def stalled_dispatch_starts(dispatches, rows, now=None):
    """`task_key -> start` for the dispatches that stalled, oldest start to task.

    Silence is not a stall: a worker writes no journal event between its start
    and its finish, so elapsed lag alone says nothing about its health. A row is
    stalled only when all six hold, and the first four are the very same tests
    `running_dispatch_keys` applies - a row can be stalled only if it would also
    be counted as running:

    1. `status` is `running`;
    2. `finished_at` is empty;
    3. `started_at` is within the last `SYNC_LIVE_DISPATCH_AGE_SECONDS` (60 min),
       so a dispatch already past the live cutoff counts as running nowhere and
       its silence never turns the board red;
    4. the row's task outcome is neither `merged` nor `closed`;
    5. `started_at` is more than `SYNC_STALL_MINUTES` (40 min) ago - the harness
       ceiling for one dispatch;
    6. the task has no commit after that start: `last_commit_at` is empty or not
       newer than `started_at` - the journal's own measure of "produced nothing".

    The four live conditions are tested on the row itself, never through the set
    of keys `running_dispatch_keys` returns: that set only proves *some* dispatch
    on the task is alive. A 61-minute phantom row and a 5-minute live worker on
    one key both land in that set, so testing the key would read the phantom as
    live and paint a healthy task red. A row with no `started_at` proves neither
    elapsed time nor a commit ordering, so it cannot stall. The value is the
    earliest start per task, so `stallMinutes` reads from the dispatch that has
    been silent longest.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    commits = {row.get("key"): parse_ts(row.get("lastCommitAt")
                                        or row.get("last_commit_at"))
               for row in rows or []}
    outcomes = {row.get("key"): row.get("outcome") for row in rows or []}
    oldest = {}
    for item in dispatches or []:
        key = item.get("task_key")
        # Conditions 1-4, verbatim the tests `running_dispatch_keys` applies, but
        # on this row rather than on the task key: a phantom is skipped by its own
        # 61-minute start even while a live worker holds the same key.
        if str(item.get("status") or "").strip().lower() != "running":
            continue
        started = parse_ts(item.get("started_at"))
        if started is None or parse_ts(item.get("finished_at")) is not None:
            continue
        if (now - started).total_seconds() > SYNC_LIVE_DISPATCH_AGE_SECONDS:
            continue
        if outcomes.get(key) in SYNC_FINISHED_OUTCOMES:
            continue
        # Conditions 5-6: past the 40-minute budget with no commit since it began.
        if (now - started).total_seconds() <= SYNC_STALL_MINUTES * 60.0:
            continue
        commit = commits.get(key)
        if commit is not None and commit > started:
            continue
        if key not in oldest or started < oldest[key]:
            oldest[key] = started
    return oldest


def distinct_keys(keys):
    """`keys` without repeats, in order of first appearance.

    Two readings of the same rows, and both are wanted: how many dispatches are
    on the wire (`len(keys)`) and which tasks they belong to (`len(distinct)`).
    A worker plus its gate on one task is four dispatch rows over two names, and
    a board that prints the task names must not print a task twice.
    """
    seen = set()
    ordered = []
    for key in keys or []:
        if key in seen:
            continue
        seen.add(key)
        ordered.append(key)
    return ordered


def build_sync(info, db_rows, rows, now=None, error=None, history_from_files=0,
               dispatches=None):
    """`summary.sync`: where the rows came from and how alive that source is.

    `lastEventAt` is the newest thing the journal knows - its events or a task
    update, whichever is later. On the db path `state` says what the lag means:

    - `stale` - at least one dispatch is stalled (`stalledKeys` is not empty):
      work in flight past its budget that has committed nothing. This is the
      only meaning of red.
    - `idle` - nothing is running and the lag passed `SYNC_IDLE_LAG_SECONDS`
      (600 s): a quiet harness, which is normal and must render quietly, never
      red.
    - `fresh` - anything else, and silence with a live worker is `fresh`:
      a worker writes no journal event between its start and its finish, so
      elapsed silence alone is never a stall.

    `stalledKeys` lists the task keys of the stalled dispatches - distinct, in
    order of first appearance - and `stallMinutes` is the whole minutes since
    the oldest stalled start, `null` when nothing is stalled.
    `stalled_dispatch_starts` owns the rule: a live dispatch whose start is more
    than `SYNC_STALL_MINUTES` (40 min) ago and whose task has no commit after
    that start.

    `runningDispatches` counts only dispatches that are alive by
    `running_dispatch_keys`: `status='running'`, no `finished_at`, a `started_at`
    within the last 60 minutes, and a task outcome still open. `runningKeys`
    lists the same rows' `task_key`s as a set of tasks - distinct, in order of
    first appearance - so one live worker plus its live gate on one task shows
    one name and a count of two. The two numbers answer two questions: how many
    dispatches are on the wire, and which tasks are busy. Neither is derived
    from the other.

    `historyFromFiles` is the honesty flag of the friction numbers: how many rows
    took at least one friction field from the ledger snapshot instead of the
    journal (a row that borrowed three facts still counts once, so the number
    never exceeds `tasks`).
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    source = "db" if db_rows else "files"
    last = parse_ts(info.get("lastEventAt"))
    lag = round2((max((now - last).total_seconds(), 0.0))) if last else None
    state = "fresh"
    running = 0
    running_rows = []
    stalled = {}
    open_tasks = 0
    if source == "db":
        idle_after = SYNC_IDLE_LAG_SECONDS
        running_rows = running_dispatch_keys(dispatches, rows, now)
        open_tasks = sum(1 for row in rows
                         if row.get("outcome") not in ("merged", "closed"))
        running = len(running_rows)
        # Red needs a stalled dispatch, not silence: a quiet journal with a live
        # worker is `fresh`. `idle` is only about a harness with nothing running.
        stalled = stalled_dispatch_starts(dispatches, rows, now)
        quiet = lag is not None and lag >= idle_after
        if stalled:
            state = "stale"
        elif running == 0 and quiet:
            state = "idle"
    stall_minutes = None
    if stalled:
        oldest = min(stalled.values())
        stall_minutes = int((now - oldest).total_seconds() // 60)
    return {
        "source": source,
        # The files path reports its own freshness in `summary.freshness`; here
        # the block only has to name the source honestly.
        "state": state,
        "lastEventAt": info.get("lastEventAt"),
        "lagSeconds": lag,
        # Stalled work: in flight past its budget with nothing committed since it
        # started. The keys are task names, the minutes read from the oldest of
        # them. Empty and null on the files path (no dispatch table there).
        "stalledKeys": distinct_keys(stalled),
        "stallMinutes": stall_minutes,
        # Work in flight, and what `idle` is idle about. On the files path there
        # is no dispatch table to read, so both are 0 there.
        "runningDispatches": running,
        # The keys behind that number, name per task: a task with a worker and a
        # gate in flight appears once here and twice above. Empty on the files
        # path for the same reason.
        "runningKeys": distinct_keys(running_rows),
        "openTasks": open_tasks,
        "tasks": len(db_rows) if source == "db" else len(rows),
        "dispatches": int(info.get("dispatches") or 0),
        "schemaVersion": info.get("schemaVersion"),
        "schemaExpected": DB_SCHEMA_VERSION,
        # Rows whose friction came from the snapshot, not from the journal.
        # On the files path there is nothing to borrow from, so it is 0 there.
        "historyFromFiles": int(history_from_files or 0) if source == "db" else 0,
        "warnings": [error] if error else [],
    }


def build_sync_block(snapshot, rows, db_rows, now=None):
    """`summary.sync` for a `Snapshot`.

    The journal's `info` and the dispatch estimate are the snapshot's own reads;
    `rows` and `db_rows` are the two lists `build_state` assembled so every row
    carries its claim, and `now` is the request clock the lag is measured from.
    """
    journal = snapshot.journal or {}
    return build_sync(journal.get("info") or {}, db_rows, rows,
                      now=now,
                      history_from_files=journal.get("historyFromFiles"),
                      dispatches=journal.get("dispatches"))

