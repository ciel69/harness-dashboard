"""Fixture checks for the disk source, one line per correctness property (group:

    py -3 serve.py --selftest-specs

The fixtures are the owner test of this contract: `with-tasks` exercises the
counting rules (three closed, one in progress, three open with two optional, a
nested bullet, an upper-case marker and a plain bullet that are not tasks),
`empty` must give zeros without a warning, `broken` must give zeros WITH a
warning instead of an exception. No fixture carries `Mode:` on purpose, so the
mode of every entry must be null.
"""
import os
import sys

from harness.selftest.fixtures import SPEC_FIXTURES
from harness.selftest.support import SourceCache, scan_specs
from harness.sources.specs_on_disk import apply_journal_markers
from harness.views.specs import build_specs_on_disk


def specs():
    """Fixture checks for the disk source, one line per correctness property."""
    cache = SourceCache()
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-13s %-9s %s" % ("[ok]  " if ok else "[fail]", "specs-on-disk", name, text))

    fixture_root = os.path.dirname(SPEC_FIXTURES)
    fixture_dir = os.path.basename(SPEC_FIXTURES)
    fixture_repos = [("fixture", fixture_root)]
    items, warnings = scan_specs(fixture_repos, spec_dirs=(fixture_dir,), cache=cache)
    block = build_specs_on_disk(items, [], warnings)

    expected_dirs = len([
        name for name in os.listdir(SPEC_FIXTURES)
        if os.path.isfile(os.path.join(SPEC_FIXTURES, name, "tasks.md"))
    ]) if os.path.isdir(SPEC_FIXTURES) else 0
    unreadable = [code for code in block["warnings"] if str(code).startswith("spec-unreadable:")]
    report(expected_dirs > 0 and len(block["items"]) == expected_dirs and len(unreadable) == 1,
           "fixture", "%d entr(ies) from %d dir(s), %d undispatched; warning: %s" % (
               block["count"], expected_dirs, block["undispatched"],
               unreadable[0] if unreadable else "none"))

    # Property 2: the counters close. The closing total is what the UI prints as
    # `done/total`, so a broken sum is a lie on the board, not a cosmetic bug.
    by_name = {item["spec"]: item for item in block["items"]}
    summed = all(
        item["open"] + item["inProgress"] + item["done"] == item["total"]
        and item["optional"] <= item["total"] for item in block["items"])
    with_tasks = by_name.get("with-tasks") or {}
    empty = by_name.get("empty") or {}
    report(summed and with_tasks.get("total") == 7 and with_tasks.get("open") == 3
           and with_tasks.get("inProgress") == 1 and with_tasks.get("done") == 3
           and with_tasks.get("optional") == 2
           and all(empty.get(key) == 0 for key in
                   ("total", "open", "inProgress", "done", "optional"))
           and all(item["mode"] is None for item in block["items"]),
           "counters", "with-tasks %d/%d done (%d open, %d in progress, %d optional); "
           "empty all zeros; open+inProgress+done == total everywhere; mode null" % (
               with_tasks.get("done", -1), with_tasks.get("total", -1),
               with_tasks.get("open", -1), with_tasks.get("inProgress", -1),
               with_tasks.get("optional", -1)))

    # Property 3: undispatched is exactly "the ledger has no row for this spec in
    # this repository". The ledger stores a path, the scan a bare name: the pair
    # goes through `spec_join_name` and the repository is part of the key.
    ledger = [{"spec": "E:\\fixtures\\specs\\with-tasks\\tasks.md", "repo": " Fixture "}]
    joined = build_specs_on_disk(items, ledger, warnings)
    joined_by_name = {item["spec"]: item for item in joined["items"]}
    mismatched = [item["spec"] for item in joined["items"]
                  if item["dispatched"] != (item["ledgerRows"] > 0)]
    report(block["undispatched"] == len(block["items"])
           and joined_by_name["with-tasks"]["dispatched"] is True
           and joined_by_name["with-tasks"]["ledgerRows"] == 1
           and joined["undispatched"] == block["undispatched"] - 1
           and not mismatched,
           "dispatched", "%d of %d undispatched without a ledger; one ledger row "
           "flips with-tasks to dispatched (%d left)" % (
               block["undispatched"], block["count"], joined["undispatched"]))

    # The join is repo-scoped: two disks items with the same name in different
    # repositories, one ledger row for one of them. The other keeps
    # `dispatched: false` and `ledgerRows: 0` - its counters, not its twin's.
    same_name = [dict(with_tasks, repo="repo-a"), dict(with_tasks, repo="repo-b")]
    scoped = build_specs_on_disk(
        same_name, [{"spec": ".opencode/specs/with-tasks/tasks.md", "repo": "REPO-A"}])
    by_repo = {item["repo"]: item for item in scoped["items"]}
    report(by_repo["repo-a"]["dispatched"] is True
           and by_repo["repo-a"]["ledgerRows"] == 1
           and by_repo["repo-b"]["dispatched"] is False
           and by_repo["repo-b"]["ledgerRows"] == 0
           and scoped["undispatched"] == 1,
           "repo-scoped", "one ledger row for repo-a -> repo-a dispatched (%d row), "
           "repo-b %s with %d row(s)" % (
               by_repo["repo-a"]["ledgerRows"],
               by_repo["repo-b"]["dispatched"], by_repo["repo-b"]["ledgerRows"]))

    # A shared spec name is not a warning: two repositories may name their specs
    # alike, and every join is repo-scoped, so both entries stay on the board
    # with no `spec-name-collision` noise.
    twin_items, twin_warnings = scan_specs(
        [("fixture", fixture_root), ("fixture-twin", fixture_root)],
        spec_dirs=(fixture_dir,), cache=cache)
    collisions = [code for code in twin_warnings if str(code).startswith("spec-name-collision:")]
    twin_repos = {item["repo"] for item in twin_items}
    report(len(twin_items) == 2 * block["count"] and len(twin_repos) == 2 and not collisions,
           "no-collision", "%d entr(ies) for %d repos, no name-collision warning: %s" % (
               len(twin_items), len(twin_repos), ", ".join(twin_warnings) or "none"))

    # Fold-in units: the journal holds top-level rows AND sub-item rows for one
    # spec. The scan counts top-level checkboxes only (`total` 7, 3 done), and
    # the sub-items must not raise `done` past it - `done <= total` is the whole
    # point. A sub-item-only spec leaves the entry untouched, and a journal row
    # of one repository never marks the same-named spec of another.
    journal_rows = [{"repo": "fixture", "spec": "with-tasks", "num": num, "marker": mark}
                    for num, mark in (("1", "x"), ("2", "x"), ("3", "x"), ("4", "~"),
                                      ("5", " "), ("6", " "), ("7", " "),
                                      ("1.1", "x"), ("2.3", "x"), ("2.4", "x"))]
    marked = {item["spec"]: item for item in apply_journal_markers(items, journal_rows)}
    subs_only = [dict(empty, repo="fixture", spec="empty", done=0, inProgress=0, total=0)]
    subs_marked = apply_journal_markers(
        subs_only, [{"repo": "fixture", "spec": "empty", "num": "1.1", "marker": "x"}])
    # The same fold-in on two repos: the file has no markers at all, so the one
    # journal row must raise `done` in its own repo and leave the twin at zero.
    twins = apply_journal_markers(
        [dict(empty, repo="twin-a", spec="with-tasks", total=7),
         dict(empty, repo="twin-b", spec="with-tasks", total=7)],
        [{"repo": " TWIN-A ", "spec": "with-tasks", "num": "1", "marker": "x"}])
    twin_done = {item["repo"]: item["done"] for item in twins}
    report(marked["with-tasks"]["done"] == 3
           and marked["with-tasks"]["total"] == 7
           and marked["with-tasks"]["inProgress"] == 1
           and marked["with-tasks"]["done"] <= marked["with-tasks"]["total"]
           and subs_marked[0]["done"] == 0 and subs_marked[0]["inProgress"] == 0
           and twin_done == {"twin-a": 1, "twin-b": 0},
           "sub-items", "7 top-level rows (3 x, 1 ~) + 3 sub-item x rows -> %d of %d "
           "(total unchanged); a sub-item-only spec stays done 0; a repo's marker "
           "moves its own twin only (%s)" % (
               marked["with-tasks"]["done"], marked["with-tasks"]["total"],
               ", ".join("%s=%d" % pair for pair in sorted(twin_done.items()))))

    # Property 4: a broken plan is data about a plan, never an exception, and the
    # scanner is read-only: the bytes below are not UTF-8 at all.
    broken = by_name.get("broken") or {}
    broken_path = os.path.join(SPEC_FIXTURES, "broken", "tasks.md")
    report(broken.get("total") == 0 and broken.get("done") == 0
           and ("spec-unreadable:%s" % broken_path) in block["warnings"],
           "read-only", "broken tasks.md -> entry with zeros + %s, no exception" % (
               unreadable[0] if unreadable else "no warning"))

    # Error handling: 30 days without a dispatch is stale, and a dispatch clears it.
    aged = build_specs_on_disk([dict(empty, mtime="2020-01-01T00:00:00Z")], [])
    aged_dispatched = build_specs_on_disk([dict(with_tasks, mtime="2020-01-01T00:00:00Z")], ledger)
    report(aged["stale"] == 1 and aged["items"][0]["stale"] is True
           and aged_dispatched["stale"] == 0,
           "stale", "mtime 2020-01-01 without a dispatch -> stale; with one -> not stale")

    if failures:
        print("SELFTEST-SPECS-ON-DISK failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures
