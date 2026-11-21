"""The claims of the journal, one line per situation.

A claim is what a `~` marker plus a dispatch say about one task: when it started,
how long ago, whether a commit followed, and whether that makes it stale. Three
cases, in the order the pinned output prints them: a stale claim, a claim with no
dispatch, and the source of the read (files or the journal).
"""
import os

from harness.selftest.support import load_db_state  # noqa: F401  (the one reader)


def check_claims(journal, report):
    """Cases 1-3: a stale claim, a claim with no dispatch, and the source."""
    # 1. `~` + > 40 min + no commit -> stale; each of the three alone is not.
    stale_db = journal.make_db(
        tasks=[journal.task("demo/a", last_commit_at=None),
               journal.task("demo/b", last_commit_at=None),
               journal.task("demo/c", last_commit_at=None)],
        dispatches=[{"id": "d-a", "task_key": "demo/a", "started_at": journal.ago(75)},
                    {"id": "d-b", "task_key": "demo/b", "started_at": journal.ago(10)},
                    {"id": "d-c", "task_key": "demo/c", "started_at": journal.ago(75)}],
        spec_items=[journal.marker("a"), journal.marker("b"), journal.marker("c")])
    # `demo/c` gets a commit *after* its dispatch: not stale.
    journal.execute(stale_db, "UPDATE tasks SET last_commit_at = ? WHERE key = 'demo/c'",
                    (journal.ago(5),))
    a = journal.claim_of(stale_db, "demo/a")
    b = journal.claim_of(stale_db, "demo/b")
    c = journal.claim_of(stale_db, "demo/c")
    report(a.get("stale") is True and b.get("stale") is False and c.get("stale") is False
           and c.get("hasCommit") is True,
           "claim-stale", "[~] 75 min no commit stale=True; 10 min False; commit after start False")

    # 2. A task with no dispatch has `minutesSinceStart = null`, not 0.
    no_start = journal.make_db(tasks=[journal.task("demo/n")],
                               spec_items=[journal.marker("n")])
    n = journal.claim_of(no_start, "demo/n")
    report(n.get("minutesSinceStart") is None and n.get("startedAt") is None
           and n.get("stale") is False,
           "no-dispatch", "no dispatch row -> startedAt null, minutes null, stale False")

    # 3. source: no DB -> files; a temp DB with one task -> db.
    empty_paths = journal.make_db()
    os.remove(empty_paths["db"])
    _, _, files_sync = journal.state_of(empty_paths)
    one = journal.make_db(tasks=[journal.task("demo/one")])
    _, _, db_sync = journal.state_of(one)
    report(files_sync["source"] == "files" and db_sync["source"] == "db"
           and db_sync["tasks"] == 1,
           "source", "no harness.db -> files; one row -> db with tasks=1")
