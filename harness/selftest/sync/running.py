"""`sync.state`: is anything running, and is it stalled (one line).

The colour of the board is decided here, so the cases are exhaustive on purpose:
one live row plus one row per broken condition, each violator alone, the stall
budget, and the phantom a backfill can leave next to a live worker. This is the
row the pinned output prints as a single very long line, so every sub-case folds
into one boolean instead of a line of its own.
"""
from harness.selftest.support import load_db_state  # noqa: F401  (the one reader)
from harness.sources.journal_rows import empty_claim
from harness.views.sync import build_sync


def check_running(journal, report):
    """Case 4 `state` and case 4b `sync idle-vs-stale`, in that order."""
    # 4. state: an open task alone is not red. A board quiet for more than ten
    # minutes with nothing running is `idle`; one that recorded something a
    # minute ago is fresh. (The stale half of the rule is the case below.)
    idle_paths = journal.make_db(tasks=[journal.task("demo/s", status="active")],
                                 last_event=journal.ago(15))
    _, _, idle_sync = journal.state_of(idle_paths)
    fresh_paths = journal.make_db(tasks=[journal.task("demo/s", status="active")],
                                  last_event=journal.ago(1))
    _, _, fresh_sync = journal.state_of(fresh_paths)
    report(idle_sync["state"] == "idle" and idle_sync["lagSeconds"] > 600
           and fresh_sync["state"] == "fresh",
           "state", "open task, last event 15 min ago, nothing running -> idle; "
           "1 min ago -> fresh")

    # 4b. `sync idle-vs-stale`: a quiet night is not a dead writer. Red needs a
    # dispatch still in flight, and a dispatch is in flight only when all four
    # hold: `status='running'`, no `finished_at`, a `started_at` within the last
    # hour, and a task that is not finished.
    #
    # These demo tasks carry no `last_commit_at`, so a live row past 40 minutes
    # would be red by the stall rule below. The violators here all start 5
    # minutes ago, so none of them is stalled and the mixed case is fresh; the
    # colour is pinned separately by `over_budget` and by `phantom_next_to_live`
    # (a 61-minute phantom next to a live worker on the same key must stay fresh,
    # because a stalled row must first be a running one).
    #
    # Mutation coverage: one live row plus four rows that each break exactly one
    # condition (and one row with no `started_at`). Dropping any single condition
    # lets its own row through, so the count becomes 2 instead of 1 and this case
    # fails - the expected `1` below is the only thing standing between a dropped
    # filter and a silent regression.
    def sync_for(minutes, dispatches=(), commits=None, tasks=None):
        paths = journal.make_db(
            tasks=tasks or [journal.task("demo/s", status="active", **(commits or {})),
                            journal.task("demo/m", status="merged")],
            dispatches=list(dispatches), last_event=journal.ago(minutes))
        journal_state = journal.read(paths)
        rows = journal_state["rows"]
        for row in rows:
            row["claim"] = journal_state["claims"].get(row.get("key")) or empty_claim()
        # A snapshot the case controls: `state_of` reads through a cache the live
        # request fills, and this case must judge `build_sync`, not that cache.
        # `now` is passed by keyword so a future argument cannot shift the clock.
        return build_sync(journal_state["info"], journal_state["rows"], rows, now=None,
                          dispatches=journal_state["dispatches"])

    def live(name, key="demo/s", started=5, **kw):
        """One dispatch row on an open task, live unless `kw` breaks it."""
        item = {"id": "d-" + name, "task_key": key,
                "started_at": journal.ago(started) if started is not None else None,
                "status": "running"}
        item.update(kw)
        return item

    # The one live row.
    live_row = live("live")
    # Condition 1: `status` is not `running` - the row the hooks never touched.
    # Condition 2: `finished_at` is set - the dispatch already ended.
    # Condition 3: started 61 min ago - past the 60-minute cutoff.
    # Condition 4: the task is merged - a finished outcome, never in flight.
    # Plus the row whose start was never written, which proves nothing and so is
    # not counted either.
    violators = [
        live("exited", **{"status": "exited"}),
        live("finished", finished_at=journal.ago(1)),
        live("old", started=61),
        live("merged", key="demo/m"),
        live("nostart", started=None),
    ]
    mixed = sync_for(15, dispatches=[live_row] + violators)
    mixed_keys = mixed["runningKeys"]
    # Each violator on its own, so a condition that stops working names itself
    # instead of hiding inside the mixed journal.
    alone = {"condition 1 (status)": sync_for(15, dispatches=[violators[0]]),
             "condition 2 (finished_at)": sync_for(15, dispatches=[violators[1]]),
             "condition 3 (60 min)": sync_for(15, dispatches=[violators[2]]),
             "condition 4 (task outcome)": sync_for(15, dispatches=[violators[3]]),
             "no started_at": sync_for(15, dispatches=[violators[4]])}

    running_stale = sync_for(5, dispatches=[live("stale")])
    # One task, two dispatches: a worker plus its gate. The names are one, the
    # count is two - the case that showed `runningKeys` as ["k", "k"].
    same_task = sync_for(5, dispatches=[live("worker"), live("gate", role="gate")])
    quiet_idle = sync_for(15)
    fresh_sync2 = sync_for(0.5, dispatches=[live("fresh", started=0.1)])
    crashed = sync_for(15, dispatches=[live("crashed", started=13 * 60)])
    # The stall rule: silence is not a stall, elapsed budget plus no commit is.
    # A task with a commit after the dispatch start is the healthy in-flight
    # worker the owner's board used to turn red on.
    caught_up = [journal.task("demo/s", status="active", last_commit_at=journal.ago(10))]
    stopped = sync_for(15, dispatches=[live("s45", started=45)], tasks=caught_up)
    over_budget = sync_for(15, dispatches=[live("s45", started=45)])
    inside_budget = sync_for(15, dispatches=[live("s20", started=20)])
    # The pathology this stall rule exists to survive: the producer's backfill
    # left a phantom row (INSERT OR IGNORE, status `running`, no `finished_at`)
    # whose start is 61 minutes old, sitting on the SAME key as the live worker
    # started 5 minutes ago. The phantom passes every stall test; the task must
    # stay fresh, because a row can be stalled only if it would count as running,
    # and the 61-minute phantom counts as running nowhere.
    phantom_next_to_live = sync_for(
        5, dispatches=[live("phantom", started=61), live("live", started=5)])
    quiet_700 = sync_for(700 / 60.0)
    keys_ok = (running_stale["runningKeys"] == ["demo/s"]
               and mixed_keys == ["demo/s"]
               and same_task["runningKeys"] == ["demo/s"]
               and same_task["runningDispatches"] == 2
               and quiet_idle["runningKeys"] == []
               and crashed["runningKeys"] == [])
    live_ok = (running_stale["state"] == "fresh"
               and running_stale["runningDispatches"] == 1
               and running_stale["openTasks"] == 1
               and quiet_idle["state"] == "idle" and quiet_idle["runningDispatches"] == 0
               and fresh_sync2["state"] == "fresh"
               and fresh_sync2["runningDispatches"] == 1
               and crashed["state"] == "idle" and crashed["runningDispatches"] == 0
               and crashed["lagSeconds"] > 600)
    # 45 min in flight with no commit: named and red. The same dispatch with a
    # commit after its start: fresh, silence notwithstanding. 20 min in flight
    # with no commit: inside the 40-minute budget, fresh. Nothing running and
    # 700 s of silence: idle, never red.
    stall_ok = (over_budget["state"] == "stale"
                and over_budget["stalledKeys"] == ["demo/s"]
                and over_budget["stallMinutes"] == 45
                and stopped["state"] == "fresh"
                and stopped["stalledKeys"] == []
                and stopped["stallMinutes"] is None
                and inside_budget["state"] == "fresh"
                and inside_budget["stalledKeys"] == []
                and inside_budget["runningDispatches"] == 1
                and quiet_700["state"] == "idle"
                and quiet_700["lagSeconds"] > 600
                and quiet_700["stalledKeys"] == [])
    # A phantom next to a live worker on one key: the phantom is 61 minutes old
    # and commits nothing, but it is not running anywhere, so the healthy task
    # stays fresh. This is the assertion that stops the old key-based rule from
    # coming back: under it this case is `stale` with stalledKeys ['demo/s'].
    phantom_ok = (phantom_next_to_live["state"] == "fresh"
                  and phantom_next_to_live["stalledKeys"] == []
                  and phantom_next_to_live["stallMinutes"] is None
                  and phantom_next_to_live["runningDispatches"] == 1
                  and phantom_next_to_live["runningKeys"] == ["demo/s"])
    # One live row and one row per broken condition: only the live row is
    # counted, so the count stays 1 - drop any condition and its row joins it,
    # the count becomes 2 and this fails. The colour follows the row, not the
    # key: every violator here carries a 5-minute start, so no row is stalled
    # and the state is `fresh` even though the journal's own lag is 15 minutes.
    mixed_ok = (mixed["state"] == "fresh" and mixed["runningDispatches"] == 1
                and mixed["openTasks"] == 1 and mixed["stalledKeys"] == []
                and mixed["stallMinutes"] is None)
    alone_ok = all(case["runningDispatches"] == 0 and case["runningKeys"] == []
                   and case["state"] == "idle" for case in alone.values())
    report(live_ok and mixed_ok and alone_ok and keys_ok and stall_ok and phantom_ok,
           "sync idle-vs-stale", "".join(
               ("running + 300 s lag -> stale; no running -> idle; ",
                "30 s lag -> fresh; started 13 h ago -> not counted; ",
                "1 live + 5 rows breaking status, finished_at, 60 min, task outcome, ",
                "no started_at -> 1, not 6, and fresh not stale; each alone -> 0; ",
                "runningKeys names the live one once, even when a worker and a gate "
                "are both live on it (two dispatches, one name); ",
                "45 min in flight, no commit -> stalledKeys ['demo/s'], 45 min, stale; ",
                "same with a commit after start -> fresh; 20 min in flight -> fresh; ",
                "phantom next to a live worker on the same key -> fresh, no stalled "
                "keys; nothing running + 700 s -> idle")))
