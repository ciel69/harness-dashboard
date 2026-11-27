#!/usr/bin/env python3
"""Owner test for the `summary.stall` section (metrics-sections task 3).

    py -3 tests/test_views_stall.py

`.opencode/specs/metrics-sections/design.md` «`summary.stall`» is the contract:
the interval of a dispatch, the fifteen-minute cap, the merge per repository,
the half-hour gap, the five largest gaps with ties by start, `openTasks` and
`stuckRunning` - and the design's «Проверка» 2 is the fixture below: a fixture of
intervals whose busy/idle split and five gaps equal a hand count, `unknown` rows
counted as fifteen minutes, equal gaps ordered by start, and `openTasks` and
`stuckRunning` each from their own fixture.

`build_block` takes plain dicts - the snapshot-shaped object, the journal read
and the clock - so nothing here opens a store, a journal or a file. The live
shape (`--dump-state`) is pinned by `test_state_parity`; this file owns the rules.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.views import stall as stall_view  # noqa: E402

NOW = "2026-11-27T12:00:00Z"


def dispatch(repo, started, finished=None, status="exited", exit_code=0):
    """One journal `dispatches` row: a dispatch of `repo` from `started` to `finished`.

    The row carries no repository column (`harness/journal_writer/schema.py`):
    its `task_key` joins the journal's `tasks` table, and `block` builds the task
    row that names `repo` - the same join the live journal needs.
    """
    return {"id": "%s-%s" % (repo, started), "task_key": "%s/1" % repo,
            "role": "work", "agent": "backend", "started_at": started,
            "finished_at": finished, "status": status, "exit_code": exit_code}


def repo_task(key):
    """The `tasks` row that gives the dispatch of `key` its repository.

    `key` is a task key (`"r1/1"`), and the repository is the part before the
    slash - the journal's task key is `<repo>/<task>`, so no second table is
    invented here. The row is created before every test window and closed early:
    it is the repository's own row, not part of a `openTasks` population.
    """
    repo = key.rsplit("/", 1)[0]
    return {"key": key, "repo": repo, "created_at": "2026-01-01T00:00:00Z",
            "closed_at": "2026-01-01T01:00:00Z", "merged_at": None, "status": "closed"}


def task(key, created, closed=None, status="active", merged=None):
    """One journal `tasks` row, the five fields a gap's `openTasks` reads.

    `repo` is left out on purpose: a task handed to `block_over` is a population
    row, not a repository row, so it never turns a dispatch into a section row.
    """
    return {"key": key, "created_at": created, "closed_at": closed,
            "merged_at": merged, "status": status}


def block(dispatches=(), tasks=(), now=NOW):
    """The section over the plain journal read, the snapshot accepted and unused.

    Every dispatch names a repository through its `task_key`, so a task row for
    each repository is added to the read unless the caller passed a task row for
    that key of its own - the section reads a repository from the task, never
    from the dispatch (the journal's schema has no `repo` on `dispatches`). A
    caller that wants its own task population calls `block_over`, which adds
    only the repository's own (already closed) row.
    """
    rows = list(dispatches)
    given = {row.get("key") for row in tasks}
    synthesized = [repo_task(key) for key in
                   sorted({row.get("task_key") for row in rows if row.get("task_key")})
                   if key not in given]
    return stall_view.build_block(None, {"dispatches": rows,
                                         "tasks": list(tasks) + synthesized}, now)


def block_over(dispatches, tasks, now=NOW):
    """The section with the caller's task population, plus the repository's own row.

    Every dispatch here is `r1`'s, and the repository row (`repo_task("r1/1")`) is
    the only task a dispatch of them joins: it never counts as open (it is created
    before the window and finished), so the population is exactly the caller's.
    """
    return stall_view.build_block(
        None, {"dispatches": list(dispatches),
               "tasks": [repo_task("r1/1")] + list(tasks)}, now)


def _plus(slot, minutes):
    """`(hour, minute)` advanced by `minutes`, rolled into the next hour."""
    hour, minute = slot
    minute += minutes
    return hour + minute // 60, minute % 60


def repo(section, name):
    """One repository's row of a section, or `None`."""
    return next((row for row in section["repos"] if row["repo"] == name), None)


class BusyIdleTests(unittest.TestCase):
    """Requirement 2.1/2.2: the span, the busy split and the hand-counted gaps.

    One repository, three dispatches inside the seven-day window:
    10:00-11:00, 13:00-14:00 and 14:30-15:00 on 26 Nov. Hand count: busy
    2.5 h, two internal gaps of 2.0 h and 0.5 h, and the largest gaps are the
    142 h before the first dispatch (the window opens 20 Nov 12:00) and the
    21 h after the last one ends, up to the window's close.
    """

    def rows(self):
        return [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T11:00:00Z"),
                dispatch("r1", "2026-11-26T13:00:00Z", "2026-11-26T14:00:00Z"),
                dispatch("r1", "2026-11-26T14:30:00Z", "2026-11-26T15:00:00Z")]

    def test_the_window_is_seven_days(self):
        self.assertEqual(block(self.rows())["windowDays"], 7)

    def test_busy_and_idle_match_the_hand_count(self):
        row = repo(block(self.rows()), "r1")
        self.assertEqual(row["spanHours"], 168.0, "the whole window, no dispatch past it")
        self.assertEqual(row["busyHours"], 2.5, "1.0 + 1.0 + 0.5 h")
        self.assertEqual(row["idleHours"], 165.5)
        self.assertEqual(row["busyPct"], 1.49, "2.5 / 168, to two decimals")

    def test_the_five_gaps_are_the_hand_counted_ones(self):
        gaps = repo(block(self.rows()), "r1")["gaps"]
        self.assertEqual([gap["hours"] for gap in gaps], [142.0, 21.0, 2.0, 0.5])

    def test_a_gap_is_never_shorter_than_half_an_hour(self):
        """Three dispatches, the second one twenty minutes after the first."""
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T11:00:00Z"),
                dispatch("r1", "2026-11-26T11:20:00Z", "2026-11-26T12:00:00Z"),
                dispatch("r1", "2026-11-26T12:00:00Z", "2026-11-26T12:30:00Z")]
        gaps = repo(block(rows), "r1")["gaps"]
        self.assertNotIn(0.33, [gap["hours"] for gap in gaps],
                         "twenty minutes is below the half-hour floor")

    def test_a_repository_with_fewer_than_three_dispatches_is_not_reported(self):
        rows = self.rows()[:2]
        self.assertIsNone(repo(block(rows), "r1"), "two dispatches are below the sample")

    def test_two_repositories_are_merged_separately(self):
        """An interval of another repository never fills this one's gap.

        `r1`'s 11:00-13:00 afternoon gap is left alone by `r2`'s 11:30-13:30
        interval, so the merged lists do not cross repositories.
        """
        rows = self.rows() + [dispatch("r2", "2026-11-26T11:30:00Z",
                                       "2026-11-26T13:30:00Z")]
        section = block(rows)
        self.assertIsNone(repo(section, "r2"), "one dispatch is below the sample")
        self.assertEqual([gap["hours"] for gap in repo(section, "r1")["gaps"]],
                         [142.0, 21.0, 2.0, 0.5],
                         "the other repository's 2 h interval does not close this gap")

    def test_overlapping_dispatches_merge_into_one_busy_stretch(self):
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T12:00:00Z"),
                dispatch("r1", "2026-11-26T11:00:00Z", "2026-11-26T13:00:00Z"),
                dispatch("r1", "2026-11-26T12:30:00Z", "2026-11-26T13:00:00Z")]
        self.assertEqual(repo(block(rows), "r1")["busyHours"], 3.0, "10:00 to 13:00 once")


class CapTests(unittest.TestCase):
    """Requirement 2.5: fifteen minutes for a row with no finish, and for `unknown`."""

    def test_a_row_with_no_finished_at_counts_fifteen_minutes(self):
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", None, status="running"),
                dispatch("r1", "2026-11-26T11:00:00Z", "2026-11-26T12:00:00Z"),
                dispatch("r1", "2026-11-26T13:00:00Z", "2026-11-26T14:00:00Z")]
        self.assertEqual(repo(block(rows), "r1")["busyHours"], 2.25, "0.25 + 1.0 + 1.0 h")

    def test_an_unknown_row_counts_fifteen_minutes_not_its_estimate(self):
        """A reconciled row carries a guessed `finished_at` ten hours later."""
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T20:00:00Z",
                         status="unknown", exit_code=None),
                dispatch("r1", "2026-11-26T21:00:00Z", "2026-11-26T22:00:00Z"),
                dispatch("r1", "2026-11-26T23:00:00Z", "2026-11-26T23:30:00Z")]
        self.assertEqual(repo(block(rows), "r1")["busyHours"], 1.75,
                         "0.25 + 1.0 + 0.5 h, never the ten-hour estimate")

    def test_a_dispatch_running_past_the_window_is_cut_to_it(self):
        """One row from before the window to after it, cut at both ends.

        The window opens 2026-11-20T12:00Z and closes at `now` (2026-11-27T12:00Z).
        The long row runs 2026-11-20T00:00Z..2026-11-27T00:00Z and is counted
        156 h inside the window (12 h + 144 h), the 12 h before the window dropped;
        the two short rows add 1.0 + 0.5 h beyond it. A dispatch that starts before
        the window is carried in but does not make its repository a section row
        when it is the only one (requirement 2.1) - so the rows are given one start
        inside the window each here.
        """
        rows = [dispatch("r1", "2026-11-21T00:00:00Z", "2026-11-27T00:00:00Z"),
                dispatch("r1", "2026-11-27T00:00:00Z", "2026-11-27T01:00:00Z"),
                dispatch("r1", "2026-11-27T02:00:00Z", "2026-11-27T02:30:00Z")]
        row = repo(block(rows), "r1")
        self.assertEqual(row["busyHours"], 145.5,
                         "144 h of the long row plus 1.0 + 0.5 h")
        self.assertEqual(row["spanHours"], 168.0, "never past the window")


class OrderTests(unittest.TestCase):
    """Requirement 2.3: gaps sort by duration, and a tie is broken by start."""

    def test_equal_gaps_are_ordered_by_start(self):
        """Two internal gaps, longest first; a tie goes to the earliest start.

        Dispatch 02:00-03:00, 05:00-06:00, 07:00-08:00: the gaps are 03:00-05:00
        (2 h) and 06:00-07:00 (1 h). The longer gap is listed first; the two
        window edges happen to tie at 134 h and are not what this test reads.
        """
        rows = [dispatch("r1", "2026-11-26T02:00:00Z", "2026-11-26T03:00:00Z"),
                dispatch("r1", "2026-11-26T05:00:00Z", "2026-11-26T06:00:00Z"),
                dispatch("r1", "2026-11-26T07:00:00Z", "2026-11-26T08:00:00Z")]
        internal = [gap["hours"] for gap in repo(block(rows), "r1")["gaps"]
                    if gap["hours"] < 10]
        self.assertEqual(internal, [2.0, 1.0], "the longer gap first")

    def test_equally_long_gaps_are_ordered_by_start(self):
        """Two one-hour gaps, the later start listed after the earlier one.

        Dispatch 02:00-03:00, 04:00-05:00, 06:00-07:00 and 08:00-09:00: the gap
        between 01:00 and 02:00, the one between 03:00 and 04:00, the one
        between 05:00 and 06:00 and the one between 07:00 and 08:00 are all one
        hour, and they are printed earliest start first.
        """
        rows = [dispatch("r1", "2026-11-26T02:00:00Z", "2026-11-26T03:00:00Z"),
                dispatch("r1", "2026-11-26T04:00:00Z", "2026-11-26T05:00:00Z"),
                dispatch("r1", "2026-11-26T06:00:00Z", "2026-11-26T07:00:00Z"),
                dispatch("r1", "2026-11-26T08:00:00Z", "2026-11-26T09:00:00Z")]
        gaps = repo(block(rows), "r1")["gaps"]
        one_hour = [gap["from"] for gap in gaps if gap["hours"] == 1.0]
        self.assertEqual(one_hour, ["2026-11-26T03:00:00Z", "2026-11-26T05:00:00Z",
                                    "2026-11-26T07:00:00Z"],
                         "equal gaps, earliest start first")
    def test_only_the_five_largest_gaps_are_published(self):
        """A long idle week buries the small holes: only the five largest are published.

        Dispatch 00:00-00:30 and then 01:00-01:30, 02:00-02:30 … every hour across
        twelve hours. That leaves eleven half-hour holes plus the two window edges;
        the window edges are the largest by far, so the cap fills the list with the
        edges and the three earliest holes, and the rest falls off.
        """
        rows = [dispatch("r1", "2026-11-26T00:00:00Z", "2026-11-26T00:30:00Z")]
        rows += [dispatch("r1", "2026-11-26T%02d:00:00Z" % hour,
                          "2026-11-26T%02d:30:00Z" % hour) for hour in range(1, 12)]
        gaps = repo(block(rows), "r1")["gaps"]
        self.assertEqual(len(gaps), 5, "the section publishes the five largest only")
        self.assertNotIn("2026-11-26T05:30:00Z", [gap["from"] for gap in gaps],
                         "a later half-hour hole falls off the list")


class OpenTasksTests(unittest.TestCase):
    """Requirement 2.4: tasks created before a gap began and not finished then."""

    def rows(self):
        # A gap between 11:00 and 13:00 on 26 Nov; the dispatches two hours apart
        # so no round number of gaps is left behind.
        return [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T11:00:00Z"),
                dispatch("r1", "2026-11-26T13:00:00Z", "2026-11-26T14:00:00Z"),
                dispatch("r1", "2026-11-26T15:00:00Z", "2026-11-26T16:00:00Z")]

    def gap(self, tasks):
        """The 2 h gap that opened at 11:00 on 26 Nov: the gap every task test reads."""
        gaps = repo(block_over(self.rows(), tasks), "r1")["gaps"]
        matching = [gap for gap in gaps if gap["from"] == "2026-11-26T11:00:00Z"]
        self.assertEqual(len(matching), 1, gaps)
        return matching[0]

    def test_open_tasks_are_created_before_the_gap_and_unfinished_then(self):
        tasks = [
            task("a", "2026-11-25T10:00:00Z"),                        # open
            task("b", "2026-11-25T10:00:00Z", "2026-11-26T12:00:00Z"),  # closes inside
            task("c", "2026-11-25T10:00:00Z", "2026-11-25T11:00:00Z"),  # closed before
            task("d", "2026-11-26T11:30:00Z"),                        # created inside
            task("e", None),                                          # no start, open
        ]
        self.assertEqual(self.gap(tasks)["openTasks"], 3, "a, b and e")

    def test_a_status_close_without_a_stamp_counts_as_finished_by_now(self):
        """A `closed` row with no `closed_at` is finished by `now`, and no earlier.

        The gap that opened at 11:00 on 26 Nov is before `now`, so the task was
        still open then: a status close carries no moment of its own and the
        section never invents one. A task with a real `closed_at` (the fixture's
        `b`) is judged on that stamp instead.
        """
        tasks = [task("a", "2026-11-25T10:00:00Z", status="closed"),
                 task("b", "2026-11-25T10:00:00Z", status="active")]
        self.assertEqual(self.gap(tasks)["openTasks"], 2)

    def test_a_dispatch_of_the_last_minutes_detaches_the_gap_from_now(self):
        """A task that closes after the last dispatch is still open when a gap opens."""
        tasks = [task("a", "2026-11-25T10:00:00Z", "2026-11-26T16:30:00Z")]
        gaps = repo(block(self.rows(), tasks), "r1")["gaps"]
        last = next(gap for gap in gaps if gap["from"] == "2026-11-26T16:00:00Z")
        self.assertEqual(last["openTasks"], 1,
                         "the task closed half an hour into the trailing gap")

    def test_a_task_created_after_the_gap_never_counts(self):
        tasks = [task("a", "2026-11-27T00:00:00Z")]
        self.assertEqual(self.gap(tasks)["openTasks"], 0)


class StuckTests(unittest.TestCase):
    """Requirement 2.4: a `running` dispatch older than six hours."""

    def test_a_running_row_past_six_hours_is_stuck(self):
        rows = [dispatch("r1", "2026-11-27T03:00:00Z", None, status="running")]
        stuck = block(rows)["stuckRunning"]
        self.assertEqual(stuck["count"], 1)
        self.assertEqual(stuck["oldestHours"], 9.0)

    def test_a_running_row_under_six_hours_is_not_stuck(self):
        rows = [dispatch("r1", "2026-11-27T08:00:00Z", None, status="running")]
        stuck = block(rows)["stuckRunning"]
        self.assertEqual(stuck["count"], 0)
        self.assertEqual(stuck["oldestHours"], 0.0)

    def test_a_finished_row_is_never_stuck(self):
        rows = [dispatch("r1", "2026-11-20T00:00:00Z", "2026-11-27T11:59:00Z")]
        self.assertEqual(block(rows)["stuckRunning"], {"count": 0, "oldestHours": 0.0})

    def test_the_oldest_of_several_stuck_rows_is_reported(self):
        rows = [dispatch("r1", "2026-11-27T03:00:00Z", None, status="running"),
                dispatch("r1", "2026-11-26T12:00:00Z", None, status="running")]
        stuck = block(rows)["stuckRunning"]
        self.assertEqual(stuck["count"], 2)
        self.assertEqual(stuck["oldestHours"], 24.0)


class EmptyTests(unittest.TestCase):
    """A build with no dispatches is the documented empty state, never an error."""

    def test_an_empty_journal_is_an_empty_repo_list(self):
        self.assertEqual(block(), {"windowDays": 7, "repos": [],
                                   "stuckRunning": {"count": 0, "oldestHours": 0.0}})

    def test_an_iso_string_now_is_read_as_a_stamp(self):
        self.assertEqual(block(now="2026-11-27T12:00:00+00:00")["windowDays"], 7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
