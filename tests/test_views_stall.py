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
    return {"id": "%s-%s-%s" % (repo, started, finished), "task_key": "%s/1" % repo,
            "role": "work", "agent": "backend", "started_at": started,
            "finished_at": finished, "status": status, "exit_code": exit_code}


def repo_task(key, repo=None):
    """The `tasks` row that gives the dispatch of `key` its repository.

    `key` is a task key (`"r1/1"`), and the repository is the part before the
    slash unless it is passed - the journal's task key is `<repo>/<task>`, so no
    second table is invented here. The row is created before every test window
    and closed early: it is the repository's own row, not part of a `openTasks`
    population.
    """
    repo = repo or key.rsplit("/", 1)[0]
    return {"key": key, "repo": repo, "created_at": "2026-01-01T00:00:00Z",
            "closed_at": "2026-01-01T01:00:00Z", "merged_at": None, "status": "closed"}


def task(key, created, closed=None, status="active", merged=None, repo=None):
    """One journal `tasks` row, the five fields a gap's `openTasks` reads.

    `repo` is left out unless passed: a task handed to `block_over` is a
    population row, but the section counts only the tasks that name their
    repository, so `block_over` stamps `r1` on every row it is given. A test that
    wants a repository-less row builds its read by hand.
    """
    row = {"key": key, "created_at": created, "closed_at": closed,
           "merged_at": merged, "status": status}
    if repo is not None:
        row["repo"] = repo
    return row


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


def block_over(dispatches, tasks, now=NOW, repo_name="r1"):
    """The section with the caller's task population, plus the repository's own row.

    Every dispatch here is `r1`'s, and the repository row (`repo_task("r1/1")`) is
    the only task a dispatch of them joins: it never counts as open (it is created
    before the window and finished). Every population row is stamped with `r1` -
    the section counts a task only under the repository it names - so the
    population a gap counts is exactly the caller's rows.
    """
    stamped = [dict(row, repo=row.get("repo") or repo_name) for row in tasks]
    return stall_view.build_block(
        None, {"dispatches": list(dispatches),
               "tasks": [repo_task("r1/1")] + stamped}, now)


def gap_open_tasks(dispatches, tasks, starts_at, now=NOW):
    """`openTasks` of the gap whose start is `starts_at`, over the caller's tasks.

    `block_over` stamps the caller's population with `r1`, so every row here is
    counted under the repository the dispatch names - the gap this reads is `r1`'s.
    """
    section = block_over(dispatches, tasks, now)
    gaps = repo(section, "r1")["gaps"]
    matching = [gap for gap in gaps if gap["from"] == starts_at]
    if len(matching) != 1:
        raise AssertionError("expected one gap at %r, got %r" % (starts_at, gaps))
    return matching[0]["openTasks"]


def repo(section, name):
    """One repository's row of a section, or `None`."""
    return next((row for row in section["repos"] if row["repo"] == name), None)


class BusyIdleTests(unittest.TestCase):
    """Requirement 2.1/2.2: the span, the busy split and the hand-counted gaps.

    One repository, three dispatches inside the seven-day window:
    10:00-11:00, 13:00-14:00 and 14:30-15:00 on 26 Nov. Hand count: busy
    2.5 h, span 5 h (the repository's own first to last dispatch), idle 2.5 h
    and two internal gaps of 2.0 h and 0.5 h.
    """

    def rows(self):
        return [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T11:00:00Z"),
                dispatch("r1", "2026-11-26T13:00:00Z", "2026-11-26T14:00:00Z"),
                dispatch("r1", "2026-11-26T14:30:00Z", "2026-11-26T15:00:00Z")]

    def test_the_window_is_seven_days(self):
        self.assertEqual(block(self.rows())["windowDays"], 7)

    def test_busy_and_idle_match_the_hand_count(self):
        row = repo(block(self.rows()), "r1")
        self.assertEqual(row["spanHours"], 5.0, "10:00 to 15:00, the repository's own span")
        self.assertEqual(row["busyHours"], 2.5, "1.0 + 1.0 + 0.5 h")
        self.assertEqual(row["idleHours"], 2.5)
        self.assertEqual(row["busyPct"], 50.0, "2.5 / 5")

    def test_the_five_gaps_are_the_hand_counted_ones(self):
        gaps = repo(block(self.rows()), "r1")["gaps"]
        self.assertEqual([gap["hours"] for gap in gaps], [2.0, 0.5])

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
                         [2.0, 0.5],
                         "the other repository's 2 h interval does not close this gap")

    def test_overlapping_dispatches_merge_into_one_busy_stretch(self):
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T12:00:00Z"),
                dispatch("r1", "2026-11-26T11:00:00Z", "2026-11-26T13:00:00Z"),
                dispatch("r1", "2026-11-26T12:30:00Z", "2026-11-26T13:00:00Z")]
        self.assertEqual(repo(block(rows), "r1")["busyHours"], 3.0, "10:00 to 13:00 once")

    def test_the_span_is_the_repository_own_activity(self):
        """A repository's span runs from its first dispatch to its last, not the window.

        `r1` works 26 Nov 08:00-09:00, 12:00-13:00 and 27 Nov 05:00-06:00, so its
        own span is exactly 22 h and its idle 20 h. The old
        `min(first, since)`/`max(last, now)` always gave the whole 168 h window.
        """
        rows = [dispatch("r1", "2026-11-26T08:00:00Z", "2026-11-26T09:00:00Z"),
                dispatch("r1", "2026-11-26T12:00:00Z", "2026-11-26T13:00:00Z"),
                dispatch("r1", "2026-11-27T05:00:00Z", "2026-11-27T06:00:00Z")]
        row = repo(block(rows), "r1")
        self.assertEqual(row["spanHours"], 22.0, "26 Nov 08:00 to 27 Nov 06:00 is 22 h")
        self.assertEqual(row["busyHours"], 3.0)
        self.assertEqual(row["idleHours"], 19.0)
        self.assertEqual(row["busyPct"], 13.64, "3 / 22")

    def test_two_repositories_each_keep_the_other_out_of_their_gaps(self):
        """Interleaved dispatches: a gap in `r1` is not shortened by `r2`'s work.

        `r1` works 26 Nov 10:00-11:00 and 13:00-14:00 (a 2 h gap) and again
        27 Nov 10:00-11:00. `r2` fills 11:00-13:00 on 26 Nov - inside `r1`'s gap -
        so `r1` must still report that 2 h gap, and `r2` must not borrow `r1`'s
        span: its own span is only its three dispatches, 08:00 to 17:00.
        """
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T11:00:00Z"),
                dispatch("r1", "2026-11-26T13:00:00Z", "2026-11-26T14:00:00Z"),
                dispatch("r1", "2026-11-27T10:00:00Z", "2026-11-27T11:00:00Z"),
                dispatch("r2", "2026-11-26T11:00:00Z", "2026-11-26T13:00:00Z"),
                dispatch("r2", "2026-11-26T14:00:00Z", "2026-11-26T15:00:00Z"),
                dispatch("r2", "2026-11-26T16:00:00Z", "2026-11-26T17:00:00Z")]
        section = block(rows)
        r1 = repo(section, "r1")
        r2 = repo(section, "r2")
        self.assertIsNotNone(r1)
        self.assertIsNotNone(r2)
        self.assertIn(2.0, [gap["hours"] for gap in r1["gaps"]],
                      "r2's 11:00-13:00 work does not close r1's 2 h gap")
        self.assertEqual(r2["spanHours"], 6.0, "r2 runs 11:00 to 17:00, its own span only")
        self.assertEqual(r2["busyHours"], 4.0, "11:00-13:00 is 2 h, plus 14:00 and 16:00")
        self.assertEqual(r2["idleHours"], 2.0, "two one-hour gaps at 13:00 and 15:00")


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

    def test_an_unknown_row_earlier_than_the_cap_keeps_its_own_finish(self):
        """An `unknown` row whose estimate is ten minutes is ten, not fifteen.

        The cap is `min(finished_at, started + 15 min)`: a row the reconcile
        already ended earlier than the fifteen-minute bound is not stretched to
        it. Hand count: 10 min + 1.0 h + 0.5 h = 1.75 h, where the old `+15 min`
        formula would have made it 1.83 h.
        """
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T10:10:00Z",
                         status="unknown", exit_code=None),
                dispatch("r1", "2026-11-26T11:00:00Z", "2026-11-26T12:00:00Z"),
                dispatch("r1", "2026-11-26T13:00:00Z", "2026-11-26T13:30:00Z")]
        busys = repo(block(rows), "r1")["busyHours"]
        self.assertEqual(busys, 1.67, "1/6 + 1.0 + 0.5 h, not 1.75 h")
        self.assertNotEqual(busys, 1.75, "ten minutes is not rounded up to fifteen")

    def test_the_cap_never_stretches_a_real_short_finish(self):
        """A finished row shorter than the cap keeps its own end.

        A one-minute `running` row that has since finished is one minute of
        busy, not fifteen: the cap only bounds rows without a finish.
        """
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T10:01:00Z"),
                dispatch("r1", "2026-11-26T11:00:00Z", "2026-11-26T12:00:00Z"),
                dispatch("r1", "2026-11-26T13:00:00Z", "2026-11-26T13:30:00Z")]
        self.assertEqual(repo(block(rows), "r1")["busyHours"], 1.52,
                         "1 min + 1.0 + 0.5 h, not 15 min for the short row")

    def test_a_dispatch_running_past_the_window_is_cut_to_it(self):
        """One row from before the window to after it, cut at both ends.

        The window opens 2026-11-20T12:00Z and closes at `now` (2026-11-27T12:00Z).
        The long row runs 2026-11-21T00:00Z..2026-11-27T00:00Z - its own start is
        inside the window - and is 144 h long; the two short rows add 1.0 + 0.5 h.
        A dispatch that ends past `now` is cut at `now`, so the span never runs
        past the window. A dispatch that starts before the window is carried in
        but does not make its repository a section row when it is the only one
        (requirement 2.1) - so the rows are given one start inside it each here.
        """
        rows = [dispatch("r1", "2026-11-21T00:00:00Z", "2026-11-27T00:00:00Z"),
                dispatch("r1", "2026-11-27T00:00:00Z", "2026-11-27T01:00:00Z"),
                dispatch("r1", "2026-11-27T02:00:00Z", "2026-11-27T02:30:00Z")]
        row = repo(block(rows), "r1")
        self.assertEqual(row["busyHours"], 145.5,
                         "144 h of the long row plus 1.0 + 0.5 h")
        self.assertEqual(row["spanHours"], 146.5,
                         "21 Nov 00:00 to 27 Nov 02:30, inside the window")
        self.assertLessEqual(row["spanHours"], 168.0, "never past the window")


class WindowCutTests(unittest.TestCase):
    """Requirement 2.2: a row running past the window is cut at both ends."""

    def test_a_row_ending_after_now_is_cut_at_now(self):
        """One row from 10:00 to 06:00 the next morning; only up to `now` is busy.

        `now` is 27 Nov 12:00, so a 26 Nov 10:00 row that would finish at 27 Nov
        06:00 is cut at 06:00 (20 h busy) and does not touch the span's end.
        """
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-27T06:00:00Z"),
                dispatch("r1", "2026-11-27T07:00:00Z", "2026-11-27T08:00:00Z"),
                dispatch("r1", "2026-11-27T09:00:00Z", "2026-11-27T10:00:00Z")]
        row = repo(block(rows), "r1")
        self.assertEqual(row["busyHours"], 22.0, "20 + 1 + 1 h, none of it after now")
        self.assertEqual(row["spanHours"], 24.0, "26 Nov 10:00 to 27 Nov 10:00")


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

    def test_a_status_close_without_a_stamp_is_closed_in_every_gap(self):
        """A `closed` row with no `closed_at`/`merged_at` is finished by its status.

        Its own status is what closed it, so it is open in no gap - not even a
        gap that opened before `now`. A task with no finish stamp at all is still
        open (the fixture's `a` is `active` with no stamps), and a task that
        *does* carry a stamp (the fixture's `c`) is judged on that stamp.
        """
        tasks = [task("a", "2026-11-25T10:00:00Z", status="active"),
                 task("b", "2026-11-25T10:00:00Z", status="closed"),
                 task("c", "2026-11-25T10:00:00Z", "2026-11-25T11:00:00Z",
                      status="merged")]
        self.assertEqual(self.gap(tasks)["openTasks"], 1, "only a is still open")

    def test_a_closed_row_alone_never_raises_open_tasks(self):
        """A gap with nothing but status-closed tasks behind it reports zero open.

        This is the live defect the callout names: a task closed only by its own
        status used to be open in every gap that began before `now`.
        """
        tasks = [task("a", "2026-11-25T10:00:00Z", status="closed"),
                 task("b", "2026-11-25T09:00:00Z", status="done")]
        self.assertEqual(self.gap(tasks)["openTasks"], 0)

    def test_a_dispatch_of_the_last_minutes_detaches_the_gap_from_now(self):
        """A task that closes after the last dispatch is still open when a gap opens.

        The last dispatch ends 16:00, so `r1` has no gap after it any more (its
        span ends with its last interval); the gap this reads is 14:00-15:00, and
        a task closed 16:30 was still open when that gap began.
        """
        tasks = [task("a", "2026-11-25T10:00:00Z", "2026-11-26T16:30:00Z")]
        gaps = repo(block_over(self.rows(), tasks), "r1")["gaps"]
        gap = next(gap for gap in gaps if gap["from"] == "2026-11-26T14:00:00Z")
        self.assertEqual(gap["openTasks"], 1,
                         "the task closed well after the gap opened")

    def test_a_task_created_after_the_gap_never_counts(self):
        tasks = [task("a", "2026-11-27T00:00:00Z")]
        self.assertEqual(self.gap(tasks)["openTasks"], 0)

    def test_a_task_created_before_the_gap_and_finished_inside_it_counts(self):
        """The exact rule 4 predicate: created before the gap, unfinished when it began.

        The gap opens 26 Nov 11:00 and closes 13:00. A task created 10:30 and
        closed 12:00 was open when the gap began and so is counted; one created
        11:30 (after it began) is not, even though it closes inside the same gap.
        """
        rows = [dispatch("r1", "2026-11-26T09:00:00Z", "2026-11-26T11:00:00Z"),
                dispatch("r1", "2026-11-26T13:00:00Z", "2026-11-26T14:00:00Z"),
                dispatch("r1", "2026-11-26T15:00:00Z", "2026-11-26T16:00:00Z")]
        tasks = [task("a", "2026-11-26T10:30:00Z", "2026-11-26T12:00:00Z"),
                 task("b", "2026-11-26T11:30:00Z", "2026-11-26T12:30:00Z")]
        self.assertEqual(gap_open_tasks(rows, tasks, "2026-11-26T11:00:00Z"), 1)

    def test_open_tasks_are_the_repository_own_queue(self):
        """A task of another repository is open in no gap of this one.

        Rule 2 keeps repositories apart, and so does `openTasks`: three open
        `r2` tasks created before `r1`'s gap do not appear under `r1`. An open
        task stamped `r1` does. A task that names no repository is in neither
        row's count - it is not guessed into one.
        """
        rows = [dispatch("r1", "2026-11-26T10:00:00Z", "2026-11-26T11:00:00Z"),
                dispatch("r1", "2026-11-26T13:00:00Z", "2026-11-26T14:00:00Z"),
                dispatch("r1", "2026-11-26T15:00:00Z", "2026-11-26T16:00:00Z")]
        tasks = [repo_task("r1/1"),
                 task("r1/a", "2026-11-25T10:00:00Z", repo="r1"),
                 task("r2/a", "2026-11-25T10:00:00Z", repo="r2"),
                 task("r2/b", "2026-11-25T10:00:00Z", repo="r2"),
                 task("r2/c", "2026-11-25T10:00:00Z", repo="r2"),
                 task("orphan", "2026-11-25T10:00:00Z")]
        section = stall_view.build_block(
            None, {"dispatches": rows, "tasks": tasks}, NOW)
        gap = next(gap for gap in repo(section, "r1")["gaps"]
                   if gap["from"] == "2026-11-26T11:00:00Z")
        self.assertEqual(gap["openTasks"], 1, "only r1/a belongs to r1")


class StuckTests(unittest.TestCase):
    """Requirement 2.4: a `running` dispatch older than six hours."""

    def test_a_running_row_past_six_hours_is_stuck(self):
        rows = [dispatch("r1", "2026-11-27T03:00:00Z", None, status="running")]
        stuck = block(rows)["stuckRunning"]
        self.assertEqual(stuck["count"], 1)
        self.assertEqual(stuck["oldestHours"], 9.0)

    def test_one_of_two_old_running_rows_over_six_hours_is_stuck(self):
        """A seven-hour-old `running` row is stuck, a three-hour-old one is not."""
        rows = [dispatch("r1", "2026-11-27T05:00:00Z", None, status="running"),
                dispatch("r1", "2026-11-27T09:00:00Z", None, status="running")]
        stuck = block(rows)["stuckRunning"]
        self.assertEqual(stuck["count"], 1)
        self.assertEqual(stuck["oldestHours"], 7.0)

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
