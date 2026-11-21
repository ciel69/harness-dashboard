#!/usr/bin/env python3
"""Owner test for the price parts of a task (money-truth 2, M17).

`docs/money-rules.md` M17 and `.opencode/specs/money-truth/requirements.md`
3.5/3.6:

    py -3 tests/test_money_parts.py

The defect this file exists to keep out: the journal's `dispatches` table was
read as if its `cost_rub` told whether a part was measured. It never does -
measured 21.11.2026, **every** `work`, `gate:routine` and `gate:deep` dispatch
row carries `NULL` there (84, 62 and 36 rows) - so the naive reading marked
every task "gates: not measured" beside a priced total of 33.9361 RUB.

The three shapes M17 names, on a throwaway journal built by the real writer:

1. all dispatches unpriced, the money in `costs` -> the part stays `measured`,
   and the parts sum to the unchanged `costRub`;
2. a role with no dispatch -> no part at all (not a zero);
3. dispatches present, no money in `costs` -> `unknown`, `rub: null`, never `0`.

The last class is the one that fails if the parts ever start being derived from
the dispatches again: a dispatch row is given a price that the `costs` row does
not carry, and the part must still be `unknown`.

Stdlib only, a temporary directory, no network.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.journal_writer import schema  # noqa: E402
from harness.sources.journal import load_db_state  # noqa: E402

# One task, one `costs` row and any dispatches the case needs.
KEY = "demo-repo/task-1.1"


def make_journal(directory, dispatch_rows, cost_row):
    """A journal with one task, the dispatches given and one `costs` row."""
    path = os.path.join(directory, "harness.db")
    conn = sqlite3.connect(path)
    try:
        conn.executescript(schema.SCHEMA_SQL)
        conn.execute("INSERT INTO schema_meta (version) VALUES (?)",
                     (schema.SCHEMA_VERSION,))
        conn.execute(
            "INSERT INTO tasks (key, repo, task, spec, task_num, status, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (KEY, "demo-repo", "task-1.1", ".kiro/specs/demo/tasks.md", "1.1",
             "merged", "2026-11-19T10:00:00Z", "2026-11-19T10:00:00Z"))
        for index, row in enumerate(dispatch_rows):
            conn.execute(
                "INSERT INTO dispatches (id, task_key, role, agent, started_at, "
                "finished_at, exit_code, status, cost_rub, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("d%d" % index, KEY, row.get("role"), "backend",
                 "2026-11-19T10:00:00Z", "2026-11-19T10:20:00Z", 0, "done",
                 row.get("cost_rub"), "2026-11-19T10:20:00Z"))
        if cost_row is not None:
            columns = ["key"] + list(cost_row) + ["updated_at"]
            values = [KEY] + [cost_row[column] for column in cost_row] + [
                "2026-11-19T10:20:00Z"]
            conn.execute("INSERT INTO costs (%s) VALUES (%s)" % (
                ", ".join(columns), ", ".join("?" * len(columns))), values)
        conn.commit()
    finally:
        conn.close()
    return path


def read_row(path):
    """The one journal row `build_db_rows` produces for the task."""
    result = load_db_state(path)
    rows = [row for row in result.data["rows"] if row["key"] == KEY]
    assert len(rows) == 1, rows
    return rows[0]


# The three roles every task can carry, and the field each part reads.
WORK = {"role": "work", "cost_rub": None}
ROUTINE = {"role": "gate:routine", "cost_rub": None}
DEEP = {"role": "gate:deep", "cost_rub": None}
LEDGER = {"role": "ledger", "cost_rub": 33.9361}


class MeasuredPartTests(unittest.TestCase):
    """M17 case 1: the money is in `costs`, so the part is measured."""

    def test_a_costs_row_keeps_its_parts_measured_despite_unpriced_dispatches(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_journal(tmp, [WORK, ROUTINE, DEEP, LEDGER], {
                "cost_rub": 33.9361, "cost_work_rub": 30.0,
                "cost_gate_routine_rub": 2.5, "cost_gate_deep_rub": 1.4361})
            row = read_row(path)
        kinds = {part["role"]: part["kind"] for part in row["costParts"]}
        self.assertEqual(kinds, {"work": "measured", "gate:routine": "measured",
                                 "gate:deep": "measured"})
        self.assertAlmostEqual(row["costRub"], 33.9361)
        self.assertAlmostEqual(sum(part["rub"] for part in row["costParts"]), 33.9361,
                               msg="the parts no longer sum to the unchanged costRub")

    def test_the_ledger_dispatch_is_not_a_part(self):
        """The backfill's copy of the cost row is not a fourth part of the bill."""
        with tempfile.TemporaryDirectory() as tmp:
            path = make_journal(tmp, [WORK, LEDGER], {
                "cost_rub": 10.0, "cost_work_rub": 10.0})
            row = read_row(path)
        self.assertEqual([part["role"] for part in row["costParts"]], ["work"])


class MissingRoleTests(unittest.TestCase):
    """M17 case 2: no dispatch of a role means no part at all."""

    def test_a_role_without_dispatches_gives_no_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_journal(tmp, [WORK, LEDGER], {
                "cost_rub": 5.0, "cost_work_rub": 5.0})
            row = read_row(path)
        roles = [part["role"] for part in row["costParts"]]
        self.assertEqual(roles, ["work"])
        self.assertNotIn("gate:routine", roles, "a missing role became a part")
        self.assertNotIn("gate:deep", roles)

    def test_a_task_with_no_dispatch_at_all_has_no_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_journal(tmp, [], None)
            row = read_row(path)
        self.assertEqual(row["costParts"], [])


class UnknownPartTests(unittest.TestCase):
    """M17 case 3: dispatches but no money is `unknown`, never `0 RUB`."""

    def test_dispatches_without_costs_money_are_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_journal(tmp, [WORK, ROUTINE], None)
            row = read_row(path)
        parts = {part["role"]: part for part in row["costParts"]}
        self.assertEqual(parts["work"]["kind"], "unknown")
        self.assertIsNone(parts["work"]["rub"], "an unknown part printed 0")
        self.assertEqual(parts["gate:routine"]["kind"], "unknown")
        self.assertIsNone(row["costRub"])

    def test_a_part_with_no_money_in_a_present_costs_row_is_unknown(self):
        """The `costs` row exists but leaves this part empty."""
        with tempfile.TemporaryDirectory() as tmp:
            path = make_journal(tmp, [WORK, DEEP], {
                "cost_rub": 4.0, "cost_work_rub": 4.0})
            row = read_row(path)
        parts = {part["role"]: part for part in row["costParts"]}
        self.assertEqual(parts["work"]["kind"], "measured")
        self.assertEqual(parts["gate:deep"]["kind"], "unknown")
        self.assertIsNone(parts["gate:deep"]["rub"])


class DispatchIsNotTheMeasureTests(unittest.TestCase):
    """The regression: a priced dispatch must never make a part measured."""

    def test_a_priced_dispatch_does_not_price_the_part(self):
        priced_work = {"role": "work", "cost_rub": 99.0}
        with tempfile.TemporaryDirectory() as tmp:
            path = make_journal(tmp, [priced_work], None)
            row = read_row(path)
        part = row["costParts"][0]
        self.assertEqual(part["kind"], "unknown",
                         "the part was derived from the dispatch's cost_rub again")
        self.assertIsNone(part["rub"])

    def test_the_costs_row_beats_a_priced_dispatch(self):
        """Two sources, one answer: `costs` owns the money, whatever a row says."""
        with tempfile.TemporaryDirectory() as tmp:
            path = make_journal(tmp, [{"role": "work", "cost_rub": 99.0}], {
                # The bill and its per-part split agree with each other, so a
                # passed fixture argument cannot be the reason a part drifts.
                "cost_rub": 7.5, "cost_work_rub": 7.5})
            row = read_row(path)
        self.assertAlmostEqual(row["costParts"][0]["rub"], 7.5)
        self.assertEqual(row["costParts"][0]["kind"], "measured")

    def test_a_priced_dispatch_without_costs_money_still_row_sum_is_null(self):
        """The defect's exact shape: priced dispatches, no `costs` row at all.

        Reading `dispatches.cost_rub` would answer 99.0 RUB here and mark the
        part measured; M17 says the part is unknown, because the journal's own
        money lives in `costs` and nowhere else.
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = make_journal(tmp, [{"role": "work", "cost_rub": 99.0},
                                      {"role": "gate:routine", "cost_rub": 1.0}], None)
            row = read_row(path)
        self.assertIsNone(row["costRub"], "the task's cost came from a dispatch")
        self.assertEqual([part["rub"] for part in row["costParts"]], [None, None])
        self.assertEqual({part["kind"] for part in row["costParts"]}, {"unknown"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
