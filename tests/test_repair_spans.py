#!/usr/bin/env python3
"""Owner test for `scripts/repair-span-session.py`.

The script repairs spans the adapters wrote under the store's raw session id:
`spans.session_id` must be the record id (`runtime:session_id`), and a `tool`
row's `parent_span_id` must name its turn's *record* span id, or the drill-down
tree is flat.

    py -3 tests/test_repair_spans.py

Twelve cases on a throwaway `harness.db` built by the writer itself: the plan
moves only rows whose session exists, the join count goes 0 -> all, the tree
nests, a second run moves nothing, and a row with no session record is left
alone. Round two added the cases the live file needs: a namespaced row is
skipped, a raw id with a colon in its hash is not mangled, `parent_span_id` is
rewritten only when its target moves, a raw duplicate of a namespaced row is
deleted and counted, and a busy file refuses cleanly with every row intact.
Round three closes the gap between the plan and the apply: a writer that tries
to insert at that seam is refused by the lock the plan now holds (the repair
never silently misses a row), and an apply whose candidate count has drifted
refuses before it rewrites anything. Stdlib only, nothing outside a temp dir.
"""

from __future__ import annotations

import importlib.util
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

from harness.journal_writer import ingest_target  # noqa: E402

SCRIPT = ROOT / "scripts" / "repair-span-session.py"


def repair_module():
    """The repair script as a module object, so its plan and report are testable."""
    spec = importlib.util.spec_from_file_location("repair_span_session", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def journal(directory, sessions=("opencode:ses_a",), spans=()):
    """A real `harness.db` holding `sessions` and `spans`.

    `spans` are `(span_id, session_id, parent_span_id)`; nothing else is needed
    for the join or the tree.
    """
    path = os.path.join(directory, "harness.db")
    problems = []
    conn = ingest_target.connect(path, problems)
    assert conn is not None and not problems, problems
    for record in sessions:
        runtime, _, raw = record.partition(":")
        conn.execute("INSERT INTO sessions (id, runtime, session_id, origin, capability,"
                     " updated_at) VALUES (?,?,?,?,?,?)",
                     (record, runtime, raw, "dispatch", "transcript", "2026-11-22T00:00:00Z"))
    for span_id, session_id, parent in spans:
        conn.execute("INSERT INTO spans (span_id, session_id, kind, parent_span_id,"
                     " capability, updated_at) VALUES (?,?,?,?,?,?)",
                     (span_id, session_id, "tool" if parent else "turn", parent,
                      "transcript", "2026-11-22T00:00:00Z"))
    ingest_target.close(conn)
    return path


def interpose(path, span_id, parent=None, session_id="ses_a"):
    """Try to insert a raw span from a *second* connection; what happened, as text.

    This is the timer, as it really is: its own connection, asking for the write
    lock with `BEGIN IMMEDIATE` and the repair's busy timeout. Returns
    `inserted` when it got the lock and `busy` when it was refused. Called while
    the repair holds the lock it is refused - the fix - and called while nothing
    holds it the insert lands, which is the row an outside-the-lock plan would
    silently miss. A failure that is not a lock conflict is raised: the row is
    meant to be legal, so `UNIQUE` or a bad column would be a test bug, not an
    outcome.
    """
    conn = sqlite3.connect(str(path), timeout=0.1, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO spans (span_id, session_id, kind, parent_span_id,"
                     " capability, updated_at) VALUES (?,?,?,?,?,?)",
                     (span_id, session_id, "tool" if parent else "turn", parent,
                      "transcript", "2026-11-22T00:00:00Z"))
        conn.execute("COMMIT")
        return "inserted"
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            return "busy"
        raise
    finally:
        conn.close()


class RepairTests(unittest.TestCase):
    """One temp journal per test."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-repair-")
        self.repair = repair_module()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def spans(self, path):
        conn = sqlite3.connect(path)
        try:
            return {row[0]: row[1:] for row in conn.execute(
                "SELECT span_id, session_id, parent_span_id FROM spans")}
        finally:
            conn.close()

    def test_a_raw_session_id_moves_to_the_record_id(self):
        """Acceptance: before 0 join, after every span joins its session."""
        path = journal(self.tmp, spans=[
            ("opencode:ses_a:turn:1111", "ses_a", None),
            ("opencode:ses_a:tool:2222", "ses_a", "opencode:ses_a:turn:1111")])

        result = self.repair.repair(path)

        self.assertEqual((result["before"], result["after"], result["before_total"]),
                         (0, 2, 2))
        self.assertEqual((result["moved"], result["left"]), (2, 0))
        rows = self.spans(path)
        self.assertEqual({row[0] for row in rows.values()}, {"opencode:ses_a"})

    def test_the_drill_down_tree_nests_again(self):
        """A tool's parent names its turn's record id, so the tree is not flat."""
        path = journal(self.tmp, spans=[
            ("opencode:ses_a:turn:1111", "ses_a", None),
            ("opencode:ses_a:tool:2222", "ses_a", "opencode:ses_a:turn:1111")])

        self.repair.repair(path)

        rows = self.spans(path)
        tool = [row for row in rows.items() if ":tool:" in row[0]][0]
        self.assertEqual(tool[1][0], "opencode:ses_a")
        self.assertIn(tool[1][1], rows, "the parent names a row that exists")

    def test_a_second_run_moves_nothing(self):
        """The rewrite is idempotent: a repaired journal is a no-op."""
        path = journal(self.tmp, spans=[("opencode:ses_a:turn:1111", "ses_a", None)])
        self.repair.repair(path)

        again = self.repair.repair(path)

        self.assertEqual((again["before"], again["after"]), (1, 1))
        self.assertEqual((again["moved"], again["duplicates"], again["left"]), (0, 0, 1))

    def test_a_span_without_its_session_record_is_left_alone(self):
        """The repair never invents a session; such a row keeps its raw id."""
        path = journal(self.tmp, sessions=("opencode:ses_a",), spans=[
            ("opencode:ses_a:turn:1111", "ses_a", None),
            ("opencode:ses_orphan:turn:3333", "ses_orphan", None)])

        result = self.repair.repair(path)

        self.assertEqual((result["moved"], result["left"]), (1, 1))
        self.assertIn("opencode:ses_orphan:turn:3333", self.spans(path))

    def test_an_already_correct_row_is_not_touched(self):
        """A row written by the fixed adapter stays byte-identical."""
        path = journal(self.tmp, spans=[
            ("opencode:opencode:ses_a:turn:1111", "opencode:ses_a", None)])

        result = self.repair.repair(path)

        self.assertEqual((result["before"], result["after"]), (1, 1))
        self.assertEqual(result["moved"], 0)

    def test_an_already_namespaced_row_with_a_stale_session_is_skipped(self):
        """The docstring is true for `session_id` too: a namespaced span is skipped.

        The adapter fix means a new span can arrive with a namespaced `span_id`
        while its `session_id` is still raw (a live row written between the two
        commits). Such a row must not be prefixed a second time: its `span_id`
        is already the record form, so the join is what needs the fix, and the
        row is a plain move that does not touch the id.
        """
        path = journal(self.tmp, spans=[
            ("opencode:opencode:ses_a:turn:1111", "ses_a", None)])

        result = self.repair.repair(path)

        rows = self.spans(path)
        self.assertEqual(list(rows), ["opencode:opencode:ses_a:turn:1111"])
        self.assertEqual(rows["opencode:opencode:ses_a:turn:1111"][0], "opencode:ses_a")
        self.assertEqual((result["moved"], result["skipped"], result["duplicates"]),
                         (1, 1, 0))
        self.assertEqual((result["before"], result["after"]), (0, 1))
    def test_a_namespaced_row_with_a_namespaced_session_is_a_no_op(self):
        """Both halves are record form: nothing moves, on the first run or the second."""
        path = journal(self.tmp, spans=[
            ("opencode:opencode:ses_a:turn:1111", "opencode:ses_a", None)])

        result = self.repair.repair(path)
        again = self.repair.repair(path)

        self.assertEqual((result["moved"], result["duplicates"], result["left"]), (0, 0, 1))
        self.assertEqual((again["moved"], again["duplicates"]), (0, 0))
        self.assertIn("opencode:opencode:ses_a:turn:1111", self.spans(path))

    def test_a_raw_id_with_a_colon_in_its_hash_is_not_mangled(self):
        """The session segment is found by position, not by `in`: a tool's call id may echo it."""
        path = journal(self.tmp, spans=[
            ("opencode:ses_a:tool:call_ses_a_xyz", "ses_a",
             "opencode:ses_a:turn:1111")],)

        self.repair.repair(path)

        self.assertIn("opencode:opencode:ses_a:tool:call_ses_a_xyz", self.spans(path))

    def test_a_parent_is_rewritten_only_when_its_target_moves(self):
        """A moved parent is renamed in the child; a parent outside the plan is kept."""
        path = journal(self.tmp, sessions=("opencode:ses_a", "opencode:ses_b"), spans=[
            ("opencode:ses_a:turn:1111", "ses_a", None),
            ("opencode:ses_a:tool:2222", "ses_a", "opencode:ses_a:turn:1111"),
            # The parent is a row that will not move (its session is absent).
            ("opencode:ses_b:tool:4444", "ses_b", "opencode:ses_c:turn:5555")])

        self.repair.repair(path)

        rows = self.spans(path)
        self.assertEqual(rows["opencode:opencode:ses_a:tool:2222"][1],
                         "opencode:opencode:ses_a:turn:1111")
        self.assertEqual(rows["opencode:opencode:ses_b:tool:4444"][1],
                         "opencode:ses_c:turn:5555")

    def test_a_raw_duplicate_of_a_namespaced_row_is_deleted_and_counted(self):
        """The raw twin goes, the namespaced row stays, and the report says so."""
        path = journal(self.tmp, spans=[
            ("opencode:opencode:ses_a:turn:1111", "opencode:ses_a", None),
            ("opencode:ses_a:turn:1111", "ses_a", None)])

        result = self.repair.repair(path)

        rows = self.spans(path)
        self.assertEqual(list(rows), ["opencode:opencode:ses_a:turn:1111"])
        self.assertEqual(rows["opencode:opencode:ses_a:turn:1111"][0], "opencode:ses_a")
        self.assertEqual((result["moved"], result["duplicates"]), (0, 1))
        self.assertEqual((result["after"], result["before_total"]), (1, 2))
        self.assertEqual(result["left"], 1)

    def test_a_busy_database_is_a_clean_refusal_without_a_write(self):
        """The timer holds the write lock: exit 4, not a row changed, not a spin."""
        path = journal(self.tmp, spans=[("opencode:ses_a:turn:1111", "ses_a", None)])
        blocker = sqlite3.connect(path, timeout=0.2, isolation_level=None)
        # `BEGIN IMMEDIATE` from the timer side takes the write lock, the same
        # lock the repair asks for. `busy_timeout` is cut to 100 ms so the test
        # does not wait the production five seconds.
        self.repair.BUSY_TIMEOUT_MS = 100
        try:
            blocker.execute("BEGIN IMMEDIATE")
            blocker.execute("INSERT INTO telemetry_meta (key, value, updated_at)"
                            " VALUES ('timer', 'held', '2026-11-22T00:00:00Z')")
            self.assertEqual(self.repair.main(["--db", path]), 4)
        finally:
            blocker.execute("ROLLBACK")
            blocker.close()

        rows = self.spans(path)
        self.assertEqual(rows["opencode:ses_a:turn:1111"][0], "ses_a")
        self.assertNotIn("opencode:opencode:ses_a:turn:1111", rows)

    def test_a_row_inserted_while_the_plan_is_computed_is_not_missed(self):
        """The seam between plan and apply, with the timer's row landing in it.

        The gap this closes: computing the plan and applying it were two moments,
        and a row the timer inserted between them was neither repaired nor
        reported - a later run would see it, but the run that reported "done"
        did not. `repair` now plans and applies under one `BEGIN IMMEDIATE`, so a
        second connection that asks for the write lock at that seam - the timer,
        with its own connection - is refused until the commit.

        The test builds the seam on purpose instead of racing it: the plan and
        the apply are public, so it calls them as separate halves. First the
        interposed row lands while *nothing* holds the lock (the plan of a repair
        that had not taken it yet would miss it: that is the bug, and the insert
        is asserted to succeed so the case cannot pass by accident). Then the
        fixed shape runs around both halves - one `BEGIN IMMEDIATE`, plan,
        apply - and the same interposed insert is refused: **the repair refuses**
        the concurrent write, which is one of the two outcomes the brief accepts,
        and because the row it protects is a raw span of an existing session it
        would have been a candidate. A table the repair owns yields a repaired
        row either way, so the plan cannot fall behind the insert.
        """
        path = journal(self.tmp, spans=[
            ("opencode:ses_a:turn:1111", "ses_a", None),
            ("opencode:ses_a:tool:2222", "ses_a", "opencode:ses_a:turn:1111")])
        late = "opencode:ses_a:tool:3333"
        self.repair.BUSY_TIMEOUT_MS = 100
        conn = sqlite3.connect(str(path), isolation_level=None)
        conn.execute("PRAGMA busy_timeout=100")
        try:
            # 1. The bug, made visible. A plan with no lock held does not see a
            #    row that lands after it: the timer's insert succeeds here, and
            #    the plan lists the two rows it read and not the third.
            before_plan = self.repair.candidates(conn)
            moves, _duplicates, _skipped = self.repair.plan(conn)
            self.assertEqual(interpose(
                path, late, parent="opencode:ses_a:turn:1111"), "inserted")
            self.assertEqual(len(moves), 2, "a plan without the lock cannot list it")

            # 2. The fix. One `BEGIN IMMEDIATE` around plan and apply: the same
            #    insert is now refused, so the plan cannot fall behind the table,
            #    and the guard sees the row added since the count it was given.
            conn.execute("BEGIN IMMEDIATE")
            try:
                self.assertEqual(self.repair.candidates(conn), before_plan + 1,
                                 "the interposed row is in the table the plan reads")
                self.assertEqual(interpose(
                    path, late + "b", parent="opencode:ses_a:turn:1111"), "busy")
                with self.assertRaises(self.repair.PlanDrift):
                    self.repair.apply(conn, moves, [], planned_candidates=before_plan)
            finally:
                conn.execute("ROLLBACK")
        finally:
            conn.close()

        # 3. What `repair` itself does: one lock over both halves, so every row
        #    in the table when the plan runs - including the interposed one - is
        #    repaired, and a second run has nothing left to do.
        result = self.repair.repair(path)
        self.assertEqual((result["before"], result["after"], result["moved"]), (0, 3, 3))
        rows = self.spans(path)
        self.assertEqual({row[0] for row in rows.values()}, {"opencode:ses_a"})
        self.assertNotIn(late, rows)
        self.assertEqual(self.repair.repair(path)["moved"], 0)

    def test_an_apply_refuses_a_plan_that_no_longer_owns_its_rows(self):
        """The second, independent guard: a drifted candidate count takes no write.

        `plan` and `apply` are public, so a caller can split them; the guard
        recounts the candidates inside the transaction and raises `PlanDrift`
        before a single row moves, so a plan built from a table that has changed
        since is never written. (Inside `repair` the count cannot differ - the
        lock is held across both - which is why the split call is what exercises
        it.)
        """
        path = journal(self.tmp, spans=[("opencode:ses_a:turn:1111", "ses_a", None)])
        conn = sqlite3.connect(str(path), isolation_level=None)
        try:
            planned = self.repair.candidates(conn)
            moves, duplicates, _skipped = self.repair.plan(conn)
            self.assertEqual(len(moves), 1)
            interpose(path, "opencode:ses_a:tool:2222")
            conn.execute("BEGIN IMMEDIATE")
            with self.assertRaises(self.repair.PlanDrift):
                self.repair.apply(conn, moves, duplicates, planned_candidates=planned)
            conn.execute("ROLLBACK")
        finally:
            conn.close()

        rows = self.spans(path)
        self.assertEqual(rows["opencode:ses_a:turn:1111"][0], "ses_a",
                         "nothing moved: the guard runs before the first rewrite")
        self.assertIn("opencode:ses_a:tool:2222", rows)

    def test_a_missing_db_exits_three_and_dry_run_writes_nothing(self):
        """The CLI contract: 2 without `--db`, 3 without a file, a dry run is read-only."""
        self.assertEqual(self.repair.main([]), 2)
        self.assertEqual(self.repair.main(["--db", os.path.join(self.tmp, "no.db")]), 3)
        path = journal(self.tmp, spans=[("opencode:ses_a:turn:1111", "ses_a", None)])
        self.assertEqual(self.repair.main(["--db", path, "--dry-run"]), 0)
        self.assertEqual(self.spans(path)["opencode:ses_a:turn:1111"][0], "ses_a")


if __name__ == "__main__":
    unittest.main(verbosity=2)
