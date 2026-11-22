#!/usr/bin/env python3
"""Owner test for `scripts/repair-span-session.py`.

The script repairs spans the adapters wrote under the store's raw session id:
`spans.session_id` must be the record id (`runtime:session_id`), and a `tool`
row's `parent_span_id` must name its turn's *record* span id, or the drill-down
tree is flat.

    py -3 tests/test_repair_spans.py

Five cases on a throwaway `harness.db` built by the writer itself: the plan
moves only rows whose session exists, the join count goes 0 -> all, the tree
nests, a second run moves nothing, and a row with no session record is left
alone. Stdlib only, nothing outside a temp dir.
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
        self.assertEqual((again["moved"], again["left"]), (0, 1))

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

    def test_a_missing_db_exits_three_and_dry_run_writes_nothing(self):
        """The CLI contract: 2 without `--db`, 3 without a file, a dry run is read-only."""
        self.assertEqual(self.repair.main([]), 2)
        self.assertEqual(self.repair.main(["--db", os.path.join(self.tmp, "no.db")]), 3)
        path = journal(self.tmp, spans=[("opencode:ses_a:turn:1111", "ses_a", None)])
        self.assertEqual(self.repair.main(["--db", path, "--dry-run"]), 0)
        self.assertEqual(self.spans(path)["opencode:ses_a:turn:1111"][0], "ses_a")



if __name__ == "__main__":
    unittest.main(verbosity=2)
