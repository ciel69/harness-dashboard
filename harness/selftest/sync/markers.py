"""Spec markers, task outcomes and the history borrow (one line each).

A marker row is keyed by (repo, spec name, number); the task rows of the journal
carry a spec path and a sub-task number. These cases pin how the two sides meet,
what an empty or unknown `status` becomes, and which friction fields a journal
row borrows from its ledger row.
"""
from harness.selftest.support import load_db_state

# The spec name the path-shaped cases meet: one bare name, three task shapes.
NAMED = "v3-strip-render-perf"


def check_markers(journal, report):
    """Cases 8, 8b, 9 and 10: markers by name, the outcome, the history borrow."""
    # 8. `tasks.spec` is a path while `spec_items.spec` is the spec name: the two
    # sides are normalised to the spec's own name before the join, so a task
    # whose spec is `.kiro/specs/<name>/tasks.md` still reads its marker. The
    # absolute `...\specs\<name>\tasks.md` shape and an already-bare name have to
    # meet the same row too.
    path_db = journal.make_db(
        tasks=[journal.task("demo/p", spec=".kiro/specs/%s/tasks.md" % NAMED),
               journal.task("demo/abs", spec="E:\\proj\\.kiro\\specs\\%s\\tasks.md" % NAMED),
               journal.task("demo/bare", spec=NAMED)],
        spec_items=[dict(repo="demo", spec=NAMED, num="p", marker="x"),
                    dict(repo="demo", spec=NAMED, num="abs", marker="x"),
                    dict(repo="demo", spec=NAMED, num="bare", marker="x")])
    path_claims = journal.read(path_db)["claims"]
    report(all((path_claims.get(key) or {}).get("specMarker") == "x"
               for key in ("demo/p", "demo/abs", "demo/bare")),
           "marker-by-name", "spec path + spec name -> x for .kiro/, absolute and bare")

    # 8b. The live cinderhold shape, pinned: the marker rows are keyed by the
    # PARENT number (`1`) while the tasks carry the sub-task number (`1.1`), so
    # an exact `(repo, name, num)` join still finds nothing. This is not the
    # spec-path problem case 8 fixes - the path normalises correctly and only
    # the number disagrees - so the marker stays None here until the number
    # fallback is decided. Pinned as a known gap, not as desired behaviour.
    sub = journal.make_db(
        tasks=[journal.task("demo/sub", spec=".kiro/specs/%s/tasks.md" % NAMED,
                            task_num="1.1")],
        spec_items=[dict(repo="demo", spec=NAMED, num="1", marker="x")])
    sub_claim = journal.read(sub)["claims"].get("demo/sub") or {}
    report(sub_claim.get("specMarker") is None,
           "marker-sub-num", "task 1.1 vs marker row 1 -> None (known gap: num shape, "
           "the path half of the join is correct)")

    # 9. `status` is the lifecycle: `merged` with an empty `merged_at` is merged,
    # `closed` is closed, `running` is active, and an empty status falls back to
    # the timestamps.
    status_paths = journal.make_db(tasks=[
        journal.task("demo/m", status="merged"),
        journal.task("demo/c", status="closed"),
        journal.task("demo/r", status="running"),
        journal.task("demo/o", status="something-else"),
        journal.task("demo/t", status="", merged_at=journal.ago(5))])
    by_key = {row["key"]: row for row in journal.read(status_paths)["rows"]}
    report(by_key["demo/m"]["outcome"] == "merged"
           and by_key["demo/c"]["outcome"] == "closed"
           and by_key["demo/r"]["outcome"] == "active"
           and by_key["demo/o"]["outcome"] == "open"
           and by_key["demo/t"]["outcome"] == "merged",
           "outcome-status", "merged -> merged (no merged_at); closed -> closed; "
           "running -> active; other -> open; empty status -> merged_at fallback")

    # 10. The journal has no friction of its own, so a journal row borrows
    # `fixRounds`, `continuations`, the minutes and `tzUnknown` from its ledger
    # row - and only where it has nothing: a measured `0` is a value, not
    # absence, and the borrowed `continuations` must show up as the violation it
    # is (`violationKinds` is derived, so it has to be recomputed after the
    # borrow). `costReported` is set on both file rows: that is the condition the
    # money borrow used to skip, and friction must be borrowed regardless.
    # `historyFromFiles` counts rows, not values: `demo/a` borrows every
    # friction field and `demo/b` takes the minutes (its journal row has no
    # friction of its own), so both count once - 2 rows, not 11 values. The
    # measured `0` on `demo/b` is still proof that a zero is never borrowed over.
    history_db = journal.make_db(tasks=[journal.task("demo/a"), journal.task("demo/b")])
    history_files = {
        "demo/a": dict(journal.task("demo/a"), fixRounds=2, continuations=1,
                       workMinutesMax=45.0, minutesToFirstGate=12.0,
                       minutesTotal=70.0, tzUnknown=True, costReported=1),
        "demo/b": dict(journal.task("demo/b"), fixRounds=0, continuations=None,
                       workMinutesMax=20.0, minutesToFirstGate=5.0,
                       minutesTotal=30.0, tzUnknown=False, costReported=1),
    }
    history_state = load_db_state(history_db["db"], set(), file_rows=history_files)
    history_rows = {row["key"]: row for row in history_state["rows"]}
    a_row = history_rows["demo/a"]
    b_row = history_rows["demo/b"]
    report(a_row["fixRounds"] == 2 and a_row["continuations"] == 1
           and "continue-after-gate" in (a_row.get("violationKinds") or [])
           and b_row["fixRounds"] == 0 and b_row["workMinutesMax"] == 20.0
           and b_row["continuations"] is None
           and not (b_row.get("violationKinds") or [])
           and history_state["historyFromFiles"] == 2,
           "history-borrow", "None fixRounds borrows 2, continuation 1 -> "
           "continue-after-gate; measured 0 stays 0; 2 rows borrowed")
    _, _, history_sync = journal.state_of(history_db, file_rows=history_files)
    _, _, no_files_sync = journal.state_of(history_db)
    report(history_sync["historyFromFiles"] == 2
           and no_files_sync["historyFromFiles"] == 0,
           "history-sync", "borrowed rows -> sync.historyFromFiles=2; no snapshot -> 0")
