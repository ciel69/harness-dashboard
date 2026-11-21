"""Property checks for `summary.freshness`, one line per situation (group:

    py -3 serve.py --selftest-freshness

No fixture directory: the block only compares two mtimes and two counts, so each
case is two tiny files in a throwaway state dir. The cases are the ones the owner
hit - a rebuilt snapshot is fresh, one task more in Orca is already stale, and a
missing snapshot is `unknown` rather than a quiet `fresh`.
"""
import json
import os
import sys
import tempfile
import time

from harness.config import resolve_paths
from harness.selftest.fixtures import FRESHNESS_COMMAND
from harness.selftest.support import SourceCache
from harness.views.freshness import build_freshness


def freshness():
    """Property checks for `summary.freshness`, one line per situation."""
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-12s %-9s %s" % ("[ok]  " if ok else "[fail]", "freshness", name, text))

    row = ('{"key": "a", "repo": "r", "task": "t", "outcome": "merged", '
           '"createdAt": "2026-11-18T00:00:00Z"}')
    holders = []

    def state_dir(ledger_rows, orca_tasks, ledger_age=0.0, orca_age=0.0, ledger_text=None):
        holder = tempfile.TemporaryDirectory(prefix="freshness-")
        holders.append(holder)
        paths = resolve_paths(holder.name, os.path.join(holder.name, "evals.jsonl"))
        with open(paths["ledger"], "w", encoding="utf-8") as handle:
            if ledger_text is not None:
                handle.write(ledger_text)
            else:
                handle.write("".join("%s\n" % row for _ in range(ledger_rows)))
        with open(paths["orca"], "w", encoding="utf-8") as handle:
            json.dump({"tasks": {str(index): {"repo": "r"} for index in range(orca_tasks)}},
                      handle)
        now = time.time()
        os.utime(paths["ledger"], (now - ledger_age, now - ledger_age))
        os.utime(paths["orca"], (now - orca_age, now - orca_age))
        return paths

    fresh = build_freshness(SourceCache(), state_dir(2, 2, orca_age=60.0))
    report(fresh["status"] == "fresh" and fresh["stale"] is False
           and fresh["behind"] == 0 and fresh["command"] is None
           and fresh["ledgerRows"] == 2 and fresh["orcaTasks"] == 2
           and fresh["mode"] == "lifecycle" and fresh["usedFor"] == ["lifecycle"]
           and not fresh["warnings"],
           "fresh", "ledger newer than orca, 2 rows / 2 tasks -> fresh, behind 0, no command")

    behind = build_freshness(SourceCache(), state_dir(2, 5))
    report(behind["status"] == "stale" and behind["stale"] is True and behind["behind"] == 3
           and "ledger-stale:3" in behind["warnings"]
           and behind["command"] == FRESHNESS_COMMAND
           and behind["mode"] == "lifecycle",
           "behind", "5 tasks / 2 rows -> stale, behind 3, ledger-stale:3, command present")

    aged = build_freshness(SourceCache(), state_dir(2, 2, ledger_age=120.0))
    report(aged["status"] == "stale" and aged["stale"] is True and aged["behind"] == 0
           and not any(str(code).startswith("ledger-stale:") for code in aged["warnings"])
           and aged["command"] == FRESHNESS_COMMAND,
           "mtime", "ledger 2 min older, equal counts -> stale with behind 0 (no grace period)")

    missing_paths = state_dir(2, 2)
    os.remove(missing_paths["ledger"])
    missing = build_freshness(SourceCache(), missing_paths)
    report(missing["status"] == "unknown" and missing["stale"] is True
           and missing["behind"] is None and "ledger-missing" in missing["warnings"]
           and missing["command"] == FRESHNESS_COMMAND,
           "no-ledger", "no harness-ledger.jsonl -> unknown, stale, behind null, ledger-missing")

    broken = build_freshness(SourceCache(), state_dir(0, 2, ledger_text='{"task": \n'))
    report(broken["status"] == "unknown" and broken["stale"] is True
           and broken["behind"] is None and "ledger-unreadable" in broken["warnings"],
           "bad-ledger", "unparsable ledger line -> unknown, stale, ledger-unreadable")

    no_orca_paths = state_dir(2, 2)
    os.remove(no_orca_paths["orca"])
    no_orca = build_freshness(SourceCache(), no_orca_paths)
    report(no_orca["status"] == "unknown" and no_orca["stale"] is True
           and no_orca["ledgerRows"] == 2 and "orca-missing" in no_orca["warnings"],
           "no-orca", "ledger reads, orca state gone -> unknown, stale, orca-missing")

    # 7. `freshness db-history`: on a database-backed board the snapshot is the
    # money-and-history dump, never the lifecycle, so a lagging snapshot may not
    # claim the board is stale. The lag itself stays visible: `behind`, the
    # `ledger-stale:N` warning and the producer's command are all still there,
    # which is what makes "stale is false" a claim about the board and not a
    # cover-up. The files case on the same data is the control: it must still
    # say stale, so a mistake that always forces `stale` false fails here too.
    lagging_paths = state_dir(2, 5)
    db_fresh = build_freshness(SourceCache(), lagging_paths, source="db")
    files_same = build_freshness(SourceCache(), lagging_paths, source="files")
    report(db_fresh["stale"] is False and db_fresh["status"] == "fresh"
           and db_fresh["mode"] == "history"
           and db_fresh["usedFor"] == ["money", "history"]
           and db_fresh["behind"] == 3
           and "ledger-stale:3" in db_fresh["warnings"]
           and db_fresh["command"] == FRESHNESS_COMMAND
           and db_fresh["ledgerRows"] == 2 and db_fresh["orcaTasks"] == 5
           and files_same["stale"] is True and files_same["status"] == "stale"
           and files_same["mode"] == "lifecycle"
           and files_same["usedFor"] == ["lifecycle"],
           "db-history", "5 tasks / 2 rows: db -> stale false, status fresh, behind 3 "
           "still reported, command present; files on the same data -> stale")

    for holder in holders:
        holder.cleanup()
    if failures:
        print("SELFTEST-FRESHNESS failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures
