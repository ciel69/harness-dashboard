#!/usr/bin/env python3
"""Owner test for the reconcile of dispatch statuses in ingest.

`.opencode/specs/metrics-reconcile/tasks.md` tasks 1 and 2 / `requirements.md`
1.1-1.8, 2.3-2.4:

    py -3 tests/test_dispatch_reconcile.py

`backfill.reconcile` closes the `running` dispatches nobody owns any more: a task
that is `merged` or `closed`, a `running` row that already carries a
`finished_at` and a settled task (`tp-19`/`final-proof`/`ld-1` in the live
journal), or a dispatch older than `views.sync.SYNC_LIVE_DISPATCH_AGE_SECONDS`
whose id no live terminal claims. It never invents a `finished_at` before
`started_at`, never moves a stamp it found, never closes a row without
`started_at`, and a second pass changes nothing - which only holds because
`tables.upsert` no longer re-opens a settled row when the backfill writes the
ledger's `running` over it.

`SYNC_LIVE_DISPATCH_AGE_SECONDS` is written once, as `DISPATCH_AGE_SECONDS` in
`harness/util/dispatch_age.py`; `views/sync.py` re-exports that object under its
public name and the writer imports it: a repository search finds no second
definition (task 5, the `test_changing_the_number...` test below). The design's
table, one test per clause, then the boundary pair, then the id-token claim (each
change's own negative check), then the idempotence that needs *both* halves: a
settled row survives a second ingest that writes it again, and the reconcile after
that ingest finds nothing.

The journal is a throwaway SQLite file in a temp directory, built by the
writer's own `schema`; the live-terminal list is injected (a bare list), and the
`orca` call itself is exercised only through `live_terminal_titles` against a
broken PATH - never against the owner's Orca.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.journal_writer import backfill, schema, tables, terminals  # noqa: E402
from harness.journal_writer.backfill import DISPATCH_AGE_SECONDS  # noqa: E402
from harness.util import dispatch_age, timeutil  # noqa: E402
from harness.views import sync  # noqa: E402

# The pass's clock: every fixture stamp below is relative to this, so the 59- and
# 61-minute rows sit on either side of `SYNC_LIVE_DISPATCH_AGE_SECONDS` by a
# minute and nothing depends on the wall clock.
NOW = dt.datetime(2026, 11, 27, 12, 0, 0, tzinfo=dt.timezone.utc)


def _at(minutes_ago, seconds=0):
    """An ISO stamp `minutes_ago` minutes before `NOW`."""
    moment = NOW - dt.timedelta(minutes=minutes_ago, seconds=seconds)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _stamp(minutes_after_start, started):
    """`started` plus minutes, as a stamp - the fixtures' own arithmetic."""
    return (started + dt.timedelta(minutes=minutes_after_start)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ")


class _Target:
    """The `args`-shaped carrier the writer's `connect` reads one path from."""

    def __init__(self, path):
        self.db = path
        self._persisted_db = path
        self.outbox = None


class ReconcileCase(unittest.TestCase):
    """One temp journal per test, built by the shipped schema."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-reconcile-")
        self.path = os.path.join(self.tmp, "harness.db")
        self.conn = schema.connect(_Target(self.path))
        schema.ensure_schema(self.conn)

    def tearDown(self):
        schema.shutdown(self.conn)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def task(self, key, status, stamp=None):
        """A task row, upserted the way the hooks write one."""
        column = {"merged": "merged_at", "closed": "closed_at"}.get(status)
        tables.upsert(self.conn, "tasks", {"key": key, "status": status,
                                           column: stamp} if column else
                      {"key": key, "status": status})

    def dispatch(self, dispatch_id, task_key, started_at, **extra):
        """A dispatch row; `status` defaults to `running`."""
        tables.upsert(self.conn, "dispatches",
                      dict({"id": dispatch_id, "task_key": task_key,
                            "status": "running", "started_at": started_at}, **extra))

    def row(self, dispatch_id):
        """One dispatch row as a dict, read back from the journal."""
        self.conn.row_factory = sqlite3.Row
        return dict(self.conn.execute("SELECT * FROM dispatches WHERE id = ?",
                                      (dispatch_id,)).fetchone())

    def events(self):
        """Every `dispatch-reconciled` event, oldest first, payload parsed."""
        found = self.conn.execute(
            "SELECT task_key, payload FROM events WHERE kind = 'dispatch-reconciled' "
            "ORDER BY id").fetchall()
        return [(row[0], json.loads(row[1])) for row in found]

    def several(self):
        """The design table in one journal: four rows to change, three not.

        Returns the ids that must settle, in the order the events append them:
        the pass walks the rows by `started_at`.
        """
        self.task("demo/merged", "merged", _at(30))
        self.dispatch("d-20261127091916278-eeeeee", "demo/merged", _at(90))
        self.task("demo/closed", "closed", _at(45))
        self.dispatch("d-20261127091916279-ffffff", "demo/closed", _at(120))
        self.task("demo/live", "active")
        self.dispatch("d-live", "demo/live", _at(59))          # 59 min: still alive
        self.task("demo/dead", "active")
        self.dispatch("d-20261127091916281-222222", "demo/dead", _at(61))          # 61 min, no terminal
        self.task("demo/finished", "active")
        self.dispatch("d-finished", "demo/finished", _at(300),
                      finished_at=_at(295))                     # already finished
        self.task("demo/unstarted", "active")
        self.dispatch("d-unstarted", "demo/unstarted", None)    # no start at all
        self.task("demo/post-merge", "merged", _at(200))
        self.dispatch("d-20261127091916280-111111", "demo/post-merge", _at(150))  # started after merge
        # Ordered by `started_at`: post-merge 150, closed 120, merged 90, stale 61.
        return ["d-20261127091916280-111111", "d-20261127091916279-ffffff", "d-20261127091916278-eeeeee", "d-20261127091916281-222222"]

    def reconcile(self, titles, **kwargs):
        """One pass, with the live terminals given as a list of titles."""
        return backfill.reconcile(self.conn, now=NOW, titles=titles, **kwargs)


class TableTests(ReconcileCase):
    """One test per row of the design's table (with task 2's own two extra rules)."""

    def test_a_merged_task_settles_the_dispatch_at_the_merge_stamp(self):
        self.task("demo/t", "merged", _at(30))
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(90))

        counts = self.reconcile(["mr-1 :: backend d-d1"])

        row = self.row("d-20261127091916274-11b5ae")
        self.assertEqual(counts["settled"], 1)
        self.assertEqual(counts["byReason"], {"task-merged": 1})
        self.assertEqual(row["status"], "unknown", "a merged task never means a fast dispatch")
        self.assertEqual(sync.parse_ts(row["finished_at"]), timeutil.parse_ts(_at(30)),
                         "finished_at is the task's own merge clock")
        self.assertEqual(self.events(), [("demo/t", {
            "dispatch": "d-20261127091916274-11b5ae", "reason": "task-merged",
            "before": {"status": "running", "finished_at": None},
            "after": {"status": "unknown", "finished_at": row["finished_at"]},
        })])

    def test_a_closed_task_settles_at_the_close_stamp(self):
        self.task("demo/t", "closed", _at(20))
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(120))

        counts = self.reconcile([])

        self.assertEqual(counts["byReason"], {"task-closed": 1})
        self.assertEqual(self.row("d-20261127091916274-11b5ae")["status"], "unknown")
        # The close came 100 minutes after the start, so the 1-hour ceiling wins.
        self.assertEqual(
            timeutil.parse_ts(self.row("d-20261127091916274-11b5ae")["finished_at"]),
            timeutil.parse_ts(_at(120)) + dt.timedelta(seconds=DISPATCH_AGE_SECONDS))

    def test_a_task_stamp_missing_leaves_finished_at_empty(self):
        """Requirement 1.2: no task stamp -> the row settles, `finished_at` stays empty."""
        self.task("demo/t", "merged")
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(90))

        counts = self.reconcile([])

        row = self.row("d-20261127091916274-11b5ae")
        self.assertEqual(row["status"], "unknown")
        self.assertIsNone(row["finished_at"], "nothing invents a stamp for the row")
        self.assertEqual(counts["byReason"], {"task-merged": 1},
                         "the reason still names the task outcome")

    def test_the_ceiling_is_started_plus_one_hour(self):
        """A merge 90 minutes after the start cannot give the row 90 minutes."""
        self.task("demo/t", "merged", _at(5))
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(95))

        self.reconcile([])

        self.assertEqual(sync.parse_ts(self.row("d-20261127091916274-11b5ae")["finished_at"]),
                         sync.parse_ts(_at(95)) + dt.timedelta(
                             seconds=sync.SYNC_LIVE_DISPATCH_AGE_SECONDS))

    def test_a_dispatch_started_after_the_merge_finishes_at_its_own_start(self):
        """Requirement 1.2: `max(started_at, ...)` - never a negative duration."""
        self.task("demo/t", "merged", _at(200))
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(150))

        self.reconcile([])

        row = self.row("d-20261127091916274-11b5ae")
        self.assertEqual(row["status"], "unknown")
        self.assertEqual(row["finished_at"], _at(150),
                         "a post-merge start settles at the start, not before it")
        self.assertEqual(sync.parse_ts(row["finished_at"]) - sync.parse_ts(row["started_at"]),
                         dt.timedelta(0))

    def test_a_59_minute_row_is_left_running_with_or_without_a_terminal(self):
        """Requirement 2.3, first two rows of the boundary table."""
        self.task("demo/t", "active")
        self.dispatch("d-20261127091916277-dddddd", "demo/t", _at(59))
        self.dispatch("d-20261127091916276-cccccc", "demo/t", _at(59))

        counts = self.reconcile(["Terminal 1", "mr-1 :: backend d-d1"])

        self.assertEqual(counts["settled"], 0)
        self.assertEqual(counts["kept"], 2)
        self.assertEqual(self.row("d-20261127091916277-dddddd")["status"], "running")
        self.assertEqual(self.row("d-20261127091916276-cccccc")["status"], "running")
        self.assertEqual(self.events(), [])

    def test_a_61_minute_row_without_a_claiming_terminal_is_stale(self):
        """Requirement 1.4 / the brief: `started_at + 3600s`, reason `stale`."""
        self.task("demo/t", "active")
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(61))

        counts = self.reconcile(["mr-1 :: backend d-20261127091916275-bbbbbb", "Terminal 1"])

        self.assertEqual(counts["byReason"], {"stale": 1})
        row = self.row("d-20261127091916274-11b5ae")
        self.assertEqual(row["status"], "unknown")
        self.assertEqual(sync.parse_ts(row["finished_at"]),
                         sync.parse_ts(row["started_at"]) + dt.timedelta(
                             seconds=sync.SYNC_LIVE_DISPATCH_AGE_SECONDS))

    def test_a_61_minute_row_with_a_live_terminal_stays_running(self):
        """The fourth boundary row: the age rule never closes a worker that runs."""
        self.task("demo/t", "active")
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(61))

        counts = self.reconcile(["mr-1 :: backend d-20261127091916274-11b5ae"])

        self.assertEqual(counts["settled"], 0)
        self.assertEqual(self.row("d-20261127091916274-11b5ae")["status"], "running")

    def test_a_stamp_with_an_open_task_is_not_rewritten(self):
        """Requirement 1.3: a stamp on an open task proves nothing and is kept."""
        self.task("demo/t", "active")
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(400), finished_at=_at(395))
        before = self.row("d-20261127091916274-11b5ae")

        counts = self.reconcile([])

        self.assertEqual(counts["settled"], 0)
        after = self.row("d-20261127091916274-11b5ae")
        self.assertEqual((after["status"], after["finished_at"]), ("running", _at(395)))
        self.assertEqual(after, before, "not one column moved, updated_at included")
        self.assertEqual(self.events(), [])

    def test_a_finished_at_with_a_closed_task_settles_the_status_and_keeps_the_stamp(self):
        """Task 2's `tp-19`/`final-proof`/`ld-1`: the stamp alone hid the row."""
        for dispatch_id, outcome in (("d-tp19", "closed"), ("d-proof", "merged")):
            self.task("demo/" + dispatch_id, outcome, _at(30))
            self.dispatch(dispatch_id, "demo/" + dispatch_id, _at(90),
                          finished_at=_at(85))
        before = {dispatch_id: self.row(dispatch_id)["updated_at"]
                  for dispatch_id in ("d-tp19", "d-proof")}

        counts = self.reconcile(["mr-1 :: backend"])

        self.assertEqual(counts["settled"], 2)
        self.assertEqual(counts["byReason"], {"task-closed": 1, "task-merged": 1})
        for dispatch_id, expected in (("d-tp19", _at(85)), ("d-proof", _at(85))):
            row = self.row(dispatch_id)
            self.assertEqual(row["status"], "unknown", dispatch_id)
            self.assertEqual(row["finished_at"], expected,
                             "the stamp it already had, never a computed one")
            self.assertEqual(row["updated_at"], before[dispatch_id],
                             "reconcile never moves updated_at")
        self.assertEqual([p["reason"] for _key, p in self.events()],
                         ["task-merged", "task-closed"])
        self.assertEqual([p["before"]["finished_at"] for _key, p in self.events()],
                         [_at(85), _at(85)], "the event names the stamp it found")

    def test_a_row_without_started_at_is_not_closed_by_any_rule(self):
        """Requirement 1.5: an unknown start proves neither age nor duration."""
        self.task("demo/merged", "merged", _at(30))
        self.dispatch("d-20261127091916274-11b5ae", "demo/merged", None)
        self.task("demo/active", "active")
        self.dispatch("d2", "demo/active", None)

        counts = self.reconcile([])

        self.assertEqual(counts["settled"], 0)
        for dispatch_id in ("d-20261127091916274-11b5ae", "d2"):
            self.assertEqual(self.row(dispatch_id)["status"], "running")
            self.assertIsNone(self.row(dispatch_id)["finished_at"])

    def test_updated_at_never_moves(self):
        """The design's second prohibition: `updated_at` is the writer's, not ours."""
        self.task("demo/t", "merged", _at(30))
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(90))
        before = self.row("d-20261127091916274-11b5ae")["updated_at"]

        self.reconcile([])

        self.assertEqual(self.row("d-20261127091916274-11b5ae")["updated_at"], before)

    def test_the_whole_table_changes_exactly_four_rows(self):
        """The fixture the spec names, reconciled in one pass."""
        expected = self.several()

        counts = self.reconcile(["Terminal 1", "mr-1 :: backend d-20261127091916276-cccccc"])

        self.assertEqual([p["dispatch"] for _key, p in self.events()], expected)
        self.assertEqual([p["reason"] for _key, p in self.events()],
                         ["task-merged", "task-closed", "task-merged", "stale"])
        self.assertEqual([key for key, _payload in self.events()],
                         ["demo/post-merge", "demo/closed", "demo/merged", "demo/dead"])
        self.assertEqual(counts["settled"], 4)
        self.assertEqual(counts["byReason"],
                         {"task-merged": 2, "task-closed": 1, "stale": 1})
        for dispatch_id in ("d-live", "d-finished", "d-unstarted"):
            self.assertEqual(self.row(dispatch_id)["status"], "running", dispatch_id)
        self.assertEqual(self.row("d-finished")["finished_at"], _at(295))


class MarkerTests(ReconcileCase):
    """The second reading: an `unknown` row whose exit marker names a code.

    Every rule above reads `status = 'running'`, so a row the pass wrote as
    `unknown` was never revisited - measured 01.12.2026, 107 of 146 `unknown`
    rows had a marker on disk, the local coder's merged `perf-facts` among them.
    The launcher's marker (`<state>/dispatch/<repo>-<task>/exit-<id>.txt`) is the
    evidence the first pass was missing.
    """

    def marker(self, task_key, dispatch_id, code):
        """Write the launcher's marker exactly where the pass looks for it."""
        repo, _, task = task_key.partition("/")
        folder = os.path.join(self.tmp, "dispatch", "%s-%s" % (repo, task))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "exit-%s.txt" % dispatch_id), "w",
                  encoding="utf-8") as handle:
            handle.write("%s\n" % code)

    def unknown(self, dispatch_id, task_key, started_at):
        """A dispatch the first pass settled to `unknown`, as the live journal had it."""
        self.task(task_key, "active")
        self.dispatch(dispatch_id, task_key, started_at,
                      status="unknown", finished_at=_at(started_at and 90))

    def test_exit_zero_settles_the_row_as_exited(self):
        """A zero marker is a real completion, with the code and the marker's stamp."""
        self.unknown("d-a", "demo/perf-facts", 60)
        self.marker("demo/perf-facts", "d-a", 0)

        counts = self.reconcile([])

        row = self.row("d-a")
        self.assertEqual(row["status"], "exited")
        self.assertEqual(row["exit_code"], 0)
        self.assertIsNotNone(row["finished_at"])
        self.assertEqual(counts["byReason"], {"exit-marker": 1})
        events = self.events()
        self.assertEqual([p["reason"] for _key, p in events], ["exit-marker"])

    def test_a_non_zero_marker_settles_the_row_as_crashed(self):
        """The worker's failure stays visible as a failure, never as a clean exit."""
        self.unknown("d-b", "demo/broken", 60)
        self.marker("demo/broken", "d-b", 1)

        self.reconcile([])

        self.assertEqual(self.row("d-b")["status"], "crashed")
        self.assertEqual(self.row("d-b")["exit_code"], 1)

    def test_a_row_with_no_marker_is_left_unknown(self):
        """No evidence is no verdict: the row stays where a human can see it."""
        self.unknown("d-c", "demo/local-only", 60)

        counts = self.reconcile([])

        self.assertEqual(self.row("d-c")["status"], "unknown")
        self.assertIsNone(self.row("d-c")["exit_code"])
        self.assertEqual(counts["byReason"], {})

    def test_a_marker_without_a_code_proves_nothing(self):
        """A half-written file is not an exit code."""
        self.unknown("d-d", "demo/half", 60)
        self.marker("demo/half", "d-d", "not-a-number")

        self.reconcile([])

        self.assertEqual(self.row("d-d")["status"], "unknown")

    def test_the_second_pass_changes_nothing(self):
        """Idempotence: the row leaves `unknown`, so the next pass matches nothing."""
        self.unknown("d-e", "demo/once", 60)
        self.marker("demo/once", "d-e", 0)

        first = self.reconcile([])
        stamp = self.row("d-e")["finished_at"]
        second = self.reconcile([])

        self.assertEqual(first["byReason"], {"exit-marker": 1})
        self.assertEqual(second["byReason"], {})
        self.assertEqual(self.row("d-e")["finished_at"], stamp)
        self.assertEqual(len(self.events()), 1)

    def test_a_running_row_is_not_touched_by_the_marker_pass(self):
        """A live dispatch keeps its `running`: only `unknown` is re-read here."""
        self.task("demo/live", "active")
        self.dispatch("d-f", "demo/live", _at(10))
        self.marker("demo/live", "d-f", 0)

        self.reconcile([])

        self.assertEqual(self.row("d-f")["status"], "running")


class BoundaryTests(ReconcileCase):
    """Requirement 2.3: the four boundary cases, and the one number behind them.

    `reconcile` and `summary.sync` must read the same age. The design's table
    gives four rows of (age x terminal) and the last one is *expected* to
    disagree: `running_dispatch_keys` does not know about terminals, so a
    61-minute dispatch whose worker is still alive is `running` to reconcile and
    counted 0 by the block. Pinning it here keeps the divergence a contract
    instead of a bug report.
    """

    ROWS = (
        # age, terminal, reconcile, summary.sync count
        (59, True, "running", 1),
        (59, False, "running", 1),
        (61, False, "unknown", 0),
        (61, True, "running", 0),
    )

    def test_the_four_boundary_cases_of_the_shared_number(self):
        self.assertEqual(sync.SYNC_LIVE_DISPATCH_AGE_SECONDS, float(DISPATCH_AGE_SECONDS))
        for age, has_terminal, expected, counted in self.ROWS:
            with self.subTest(age=age, terminal=has_terminal):
                dispatch_id = "d-%d-%s" % (age, has_terminal)
                self.task(dispatch_id, "active")
                self.dispatch(dispatch_id, dispatch_id, _at(age))
                # A row that settles leaves one claim behind, so the second row
                # still gets a list with an id in it (`_blind`).
                titles = ["Terminal 1", "mr-1 :: backend " + dispatch_id]
                if not has_terminal:
                    titles.append("mr-1 :: backend d-20261127091916275-bbbbbb")

                self.reconcile(titles)

                row = self.row(dispatch_id)
                self.assertEqual(row["status"], expected)
                self.assertEqual(sync.count_running_dispatches([row], [], NOW), counted)

    def test_changing_the_number_moves_the_boundary_and_needs_no_edit_here(self):
        """Requirement 2.4: the reconcile reads the constant, it does not copy it."""
        package = Path(ROOT) / "harness"
        definitions = []
        for path in sorted(package.rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith("DISPATCH_AGE_SECONDS =") or (
                        stripped.startswith("SYNC_LIVE_DISPATCH_AGE_SECONDS")
                        and " = " in stripped):
                    definitions.append((path.relative_to(ROOT).as_posix(), stripped))
        self.assertEqual(definitions, [(
            "harness/util/dispatch_age.py",
            "DISPATCH_AGE_SECONDS = 3600",
        )], "the dispatch age must be defined once, in harness/util/dispatch_age.py")
        # One object, reached by both readers: `views/sync.py` re-exports it under
        # its public name and the writer imports it directly, so no copy can drift.
        self.assertEqual(sync.SYNC_LIVE_DISPATCH_AGE_SECONDS,
                         dispatch_age.DISPATCH_AGE_SECONDS)
        self.assertIs(backfill.DISPATCH_AGE_SECONDS, dispatch_age.DISPATCH_AGE_SECONDS,
                      "the writer and summary.sync must read the one dispatch age")
        util_source = (package / "util" / "dispatch_age.py").read_text(encoding="utf-8")
        self.assertIn("metrics-reconcile/design.md", util_source,
                      "the constant carries its unit and its reference")
    """Requirement 1.7: a second pass, and a second ingest, change nothing."""

    def test_a_second_reconcile_changes_nothing_and_writes_no_event(self):
        self.several()
        self.reconcile([])
        settled = [self.row(row_id) for row_id in ("d-20261127091916278-eeeeee", "d-20261127091916281-222222")]
        events = self.events()

        again = self.reconcile([])

        self.assertEqual(again["settled"], 0)
        self.assertEqual(self.events(), events, "no event on the second pass")
        self.assertEqual([self.row(row_id) for row_id in ("d-20261127091916278-eeeeee", "d-20261127091916281-222222")],
                         settled, "not one settled row moved")

    def test_the_upsert_never_reopens_a_settled_dispatch(self):
        """Requirement 1.7's mechanism: the ledger's `running` loses to `unknown`."""
        self.task("demo/t", "closed", _at(20))
        self.dispatch("ledger:demo/t", "demo/t", _at(120),
                      **{"role": "ledger", "status": "running"})
        self.reconcile([])
        settled = self.row("ledger:demo/t")

        tables.upsert(self.conn, "dispatches",
                      {"id": "ledger:demo/t", "task_key": "demo/t",
                       "role": "ledger", "started_at": _at(120), "status": "running"})

        row = self.row("ledger:demo/t")
        self.assertEqual(row["status"], "unknown", "the ledger row re-opened the dispatch")
        self.assertEqual(row["finished_at"], settled["finished_at"])

    def test_a_settled_row_survives_a_full_backfill_and_the_next_reconcile(self):
        """The cycle the guard exists for: ingest -> reconcile -> ingest -> reconcile."""
        ledger = os.path.join(self.tmp, "ledger.jsonl")
        with open(ledger, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"key": "demo/t", "repo": "demo", "task": "t",
                                     "outcome": "running", "createdAt": _at(120)}) + "\n")
        self.task("demo/t", "closed", _at(20))

        self.ingest(ledger)
        first = self.reconcile([])
        self.assertEqual(first["byReason"], {"task-closed": 1})
        settled = self.row("ledger:demo/t")

        self.ingest(ledger)          # the same ledger row, written again
        again = self.reconcile([])

        self.assertEqual(again["settled"], 0)
        self.assertEqual(self.row("ledger:demo/t")["status"], "unknown")
        self.assertEqual(self.row("ledger:demo/t")["finished_at"], settled["finished_at"])

    def ingest(self, ledger):
        """One backfill pass through the shipped command, as the ingest calls it."""
        args = _Target(self.path)
        args.ledger, args.overhead, args.state = ledger, None, None
        args.dry_run = False
        schema.ensure_schema(self.conn)
        return backfill.apply_plan(self.conn, backfill.plan_backfill(args),
                                   tables.insert_missing_task)


def _payload(terminals, truncated=False):
    """What `orca terminal list --json` prints, as the module parses it."""
    return {"result": {"terminals": terminals, "truncated": truncated}}


class TerminalPayloadTests(unittest.TestCase):
    """`terminals.titles_of`: the documented shape, and every way it can fail."""

    def test_titles_are_read_from_result_terminals(self):
        found = terminals.titles_of(_payload([{"title": "mr-1 :: backend"},
                                               {"title": "Terminal 1"}]))
        self.assertEqual(found, ["mr-1 :: backend", "Terminal 1"])

    def test_any_other_shape_is_unverifiable(self):
        """`None`, not `[]`: a failed read must never close a live worker."""
        for payload in (None, {}, {"result": None}, {"result": {"terminals": None}},
                        {"result": {"terminals": "two"}}, {"result": {"terminals": [{}]}},
                        {"result": {"terminals": [{"title": 7}]}},
                        _payload([{"title": "ok"}], truncated=True)):
            with self.subTest(payload=payload):
                self.assertIsNone(terminals.titles_of(payload))


class TerminalTests(ReconcileCase):
    """Requirement 1.8 / 3.4: an unverifiable list keeps every row `running`."""

    def test_an_unverifiable_list_keeps_aged_rows_running_and_is_counted(self):
        self.task("demo/merged", "merged", _at(30))
        self.dispatch("d-20261127091916278-eeeeee", "demo/merged", _at(90))
        self.task("demo/old", "active")
        self.dispatch("d-old", "demo/old", _at(90))

        counts = backfill.reconcile(self.conn, now=NOW, ask_titles=lambda: None)

        self.assertEqual(counts["settled"], 1, "the task rule still runs")
        self.assertEqual(counts["unverifiable"], 1, "and the age rule is named, not guessed")
        self.assertEqual(self.row("d-old")["status"], "running")
        self.assertIsNone(self.row("d-old")["finished_at"])

    def test_the_terminal_list_is_only_asked_when_a_row_is_old(self):
        """A pass with nothing aged never spends the subprocess."""
        self.task("demo/t", "active")
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(5))
        asked = []

        backfill.reconcile(self.conn, now=NOW, ask_titles=lambda: asked.append(1))

        self.assertEqual(asked, [])

    def test_a_list_that_claims_no_id_is_counted_instead_of_settling_blind(self):
        """Task 2, the measured payload: titles are labels, so the age rule stays off.

        The real `orca terminal list --json` answers «OC | …», «Terminal 1» and
        shell paths; none claims a `d-<utc>-<rand>` id. Reading that as "nobody
        is alive" would settle a live worker, so the aged row stays `running` and
        ``unverifiable`` names it - the number the report shows.
        """
        self.task("demo/old", "active")
        self.dispatch("d-20261127091916274-11b5ae", "demo/old", _at(90))

        counts = backfill.reconcile(
            self.conn, now=NOW,
            ask_titles=lambda: ["OC | Правки в дашборде", "Terminal 1",
                                r"C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe"])

        self.assertEqual(counts["unverifiable"], 1)
        self.assertEqual(counts["settled"], 0)
        self.assertEqual(self.row("d-20261127091916274-11b5ae")["status"], "running")

    def test_an_id_fragment_of_another_dispatch_claims_nothing(self):
        """Task 5: a claim is a whole token - an id-like run inside a word is not one.

        A label carrying `d-20261127091916274-11b5ae` folded into a longer word
        names no dispatch. With a real claim on some *other* dispatch in the list
        (so the answer is a real answer, not `unverifiable`), an aged row whose
        own id merely appears as a substring of that label is still `stale`: a
        substring test would have kept it alive.
        """
        self.task("demo/t", "active")
        # The row's id is a strict prefix of a longer token in the label.
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(61))

        counts = self.reconcile([
            "Terminal 1",
            "mr-1 :: backend d-20261127091916275-bbbbbb",
            "mr-1 :: backend xd-20261127091916274-11b5aeextra"])

        self.assertEqual(counts["byReason"], {"stale": 1})
        self.assertEqual(self.row("d-20261127091916274-11b5ae")["status"], "unknown")

    def test_a_title_naming_exactly_the_row_id_keeps_it_alive(self):
        """The positive half: the row's own id, as a whole token, keeps it."""
        self.task("demo/t", "active")
        self.dispatch("d-20261127091916274-11b5ae", "demo/t", _at(61))

        counts = self.reconcile(
            ["mr-1 :: backend d-20261127091916274-11b5ae"])

        self.assertEqual(counts["settled"], 0)
        self.assertEqual(self.row("d-20261127091916274-11b5ae")["status"], "running")

    def test_live_terminal_titles_is_unverifiable_without_orca(self):
        """`orca` off PATH is `None`, never an empty list: nothing is guessed."""
        saved = os.environ.get("PATH")
        os.environ["PATH"] = os.path.join(self.tmp, "no-bin-here")
        try:
            self.assertIsNone(terminals.live_terminal_titles())
        finally:
            os.environ["PATH"] = saved


if __name__ == "__main__":
    unittest.main(verbosity=2)
