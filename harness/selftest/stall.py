"""The stall section's own numbers, printed (group: `py -3 serve.py --selftest-stall`).

`.opencode/specs/metrics-sections/tasks.md` task 3: `summary.stall` is the
idle-time slice of the metrics, and this group prints what it says about the live
journal instead of leaving the reader to open `--dump-state` and count:

* the window, and every repository the section reports: its span, the busy and
  idle hours, the busy share, the number of gaps and the longest one;
* `openTasks` of the largest gaps, so a gap that swallowed a queue is visible;
* `stuckRunning` - the count and the oldest age, the one number a `running` row
  older than six hours raises.

The group **reports, it does not judge**: a repository that stood still for two
days is a fact about the owner's journal, not a defect, so no line has a ceiling
to fail against. The one line that can fail is "the journal could not be read" -
an unreadable journal is not an empty one, and printing `0` for it would be a guess.

The read is the section's own: `Reads.read("journal")` for the dispatches and the
tasks, exactly as `collectors/stall.collect` takes them - the group runs the
section's builder, not a copy of it.
"""
from __future__ import annotations

from harness.app.blocks.reads import Reads
from harness.views import stall as stall_view


def _hours(value):
    """A float as `%.1f h`, or `n/a` when the section could not measure it."""
    return "n/a" if value is None else "%.1f h" % value


def stall(paths):
    """The section's numbers, one line per repository; `1` only an unreadable journal."""
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-9s %-10s %s" % ("[ok]  " if ok else "[fail]", "stall", name, text))

    reads = Reads(dict(paths or {}))
    journal = reads.read("journal")
    if journal.problems:
        report(False, "journal", "; ".join(journal.problems))
        return failures
    state = journal.data or {}
    snapshot = reads.snapshot(["journal"])
    block = stall_view.build_block(snapshot, state, reads.now())
    stuck = block["stuckRunning"]
    report(True, "window", "windowDays=%d over %d repo(s)" % (block["windowDays"],
                                                              len(block["repos"])))
    report(True, "stuck",
           "%d running older than %d h, oldest %s" % (
               stuck["count"], stall_view.STUCK_HOURS, _hours(stuck["oldestHours"])))
    if not block["repos"]:
        report(True, "repos", "none - the journal names no repository with "
                              "%d dispatch(es) in the window" % stall_view.MIN_DISPATCHES)
        return failures
    for repo in block["repos"]:
        gaps = repo["gaps"]
        longest = gaps[0] if gaps else None
        report(True, repo["repo"],
               "span %s, busy %s (%s), idle %s; %d gap(s)%s" % (
                   _hours(repo["spanHours"]), _hours(repo["busyHours"]),
                   "n/a" if repo["busyPct"] is None else "%.1f%%" % repo["busyPct"],
                   _hours(repo["idleHours"]), len(gaps),
                   "" if longest is None else
                   ", longest %s from %s with %d task(s) open" % (
                       _hours(longest["hours"]), longest["from"],
                       longest["openTasks"])))
    return failures
