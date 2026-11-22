#!/usr/bin/env python3
"""Owner test for the agent x project matrix of `summary.efficiency` (tp-12).

    py -3 tests/test_efficiency_matrix.py

`views/efficiency_matrix.py` adds a cell per (agent, project) to the merged block
without a second implementation of the arithmetic. What each case pins is the
contract `tests/efficiency-matrix.test.mjs` renders:

* a pair the agent never worked in has **no key** - the screen's dash;
* a cell is scored by the block's own definition: with one project the cell and
  the pooled agent row are the same number, and four tasks are `null` with a count;
* a cell's sessions are exactly that pair's, newest first and capped, with the
  true count beside the list;
* a total says whether it closes: `residual` is `0.0` when the cells sum to it
  and names the penny when rounding the parts and the whole disagree;
* the owner never enters a cell or a total, and has a row of its own.

Hermetic: facts are dicts built by `test_efficiency_group.fact`; nothing opens a
store or the network. Stdlib only.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from test_efficiency_group import WINDOW, enough, fact  # noqa: E402
from harness.views.activity_buckets import MIN_WORK_SAMPLE  # noqa: E402
from harness.views.efficiency_matrix import SESSION_CAP, build_efficiency_view  # noqa: E402


def view(facts, rows=()):
    return build_efficiency_view({"sessions": list(facts), "warnings": []}, rows, WINDOW)


def owner_fact(session, project="alpha", cost=900.0):
    return fact(session, project=project, origin="interactive", dispatch=None,
                join_kind=None, confidence=0.0, cost=cost)


class CellTests(unittest.TestCase):
    def test_a_pair_never_worked_has_no_key(self):
        facts = enough(5, project="alpha") + enough(5, project="beta", agent="reviewer")
        matrix = view(facts)["matrix"]
        self.assertEqual(matrix["projects"], ["alpha", "beta"])
        self.assertEqual(list(matrix["cells"]["backend"]), ["alpha"])
        self.assertEqual(list(matrix["cells"]["reviewer"]), ["beta"])

    def test_four_tasks_are_null_with_their_count_and_five_are_scored(self):
        matrix = view(enough(MIN_WORK_SAMPLE - 1, project="alpha")
                      + enough(MIN_WORK_SAMPLE, project="beta"))["matrix"]
        few, scored = matrix["cells"]["backend"]["alpha"], matrix["cells"]["backend"]["beta"]
        self.assertIsNone(few["effScore"])
        self.assertEqual(few["effSample"], {"tasks": MIN_WORK_SAMPLE - 1, "needed": MIN_WORK_SAMPLE})
        self.assertIsInstance(scored["effScore"], (int, float))

    def test_one_project_cell_is_the_pooled_row(self):
        result = view(enough(MIN_WORK_SAMPLE, fixed=1, work_minutes=45.0))
        cell = result["matrix"]["cells"]["backend"]["alpha"]
        pooled = result["agents"][0]
        for key in ("effScore", "rubPerMerge", "rubPerMergeKind", "spendRub", "tasks", "merged"):
            self.assertEqual(cell[key], pooled[key], "the cell and the pooled row disagree on %s" % key)

    def test_a_cells_sessions_are_exactly_its_pair_and_capped(self):
        facts = ([fact("a%02d" % index, project="alpha", day="2026-11-%02d" % (index % 28 + 1))
                  for index in range(SESSION_CAP + 5)]
                 + [fact("b01", project="beta")] + [fact("r1", project="alpha", agent="reviewer")])
        cell = view(facts)["matrix"]["cells"]["backend"]["alpha"]
        ids = [row["id"] for row in cell["sessions"]]
        self.assertEqual(len(ids), SESSION_CAP)
        self.assertEqual(cell["sessionsTotal"], SESSION_CAP + 5)
        self.assertTrue(all(name.startswith("opencode:a") for name in ids), ids)
        stamps = [row["at"] for row in cell["sessions"]]
        self.assertEqual(stamps, sorted(stamps, reverse=True), "newest first")


class TotalTests(unittest.TestCase):
    def test_totals_equal_their_cells_and_close(self):
        facts = (enough(5, project="alpha", cost=10.0) + enough(5, project="beta", cost=7.5)
                 + enough(5, project="beta", agent="reviewer", cost=2.5))
        matrix = view(facts)["matrix"]
        for project, total in matrix["totalRow"].items():
            parts = [cells[project]["spendRub"] for cells in matrix["cells"].values() if project in cells]
            self.assertAlmostEqual(total["spendRub"], sum(parts), places=4)
            self.assertEqual(total["residual"], 0.0)
        self.assertAlmostEqual(matrix["grand"]["spendRub"],
                               sum(total["spendRub"] for total in matrix["totalRow"].values()), places=4)
        self.assertEqual(matrix["grand"]["residual"], 0.0)
        self.assertEqual(matrix["totalCol"]["backend"]["tasks"], 10)

    def test_an_open_total_names_its_penny(self):
        facts = (enough(1, project="alpha", cost=0.00004)
                 + enough(1, project="alpha", agent="reviewer", cost=0.00004))
        total = view(facts)["matrix"]["totalRow"]["alpha"]
        self.assertEqual(total["residual"], 0.0001, "rounding the parts hid a penny")


class OwnerTests(unittest.TestCase):
    def test_the_owner_never_enters_a_cell_or_a_total(self):
        alone = view(enough(5, project="alpha"))["matrix"]
        mixed = view(enough(5, project="alpha") + [owner_fact("o%d" % i) for i in range(3)]
                     + [owner_fact("p1", project="gamma")])["matrix"]
        self.assertEqual(mixed["cells"], alone["cells"])
        self.assertEqual(mixed["totalRow"], alone["totalRow"])
        self.assertEqual(mixed["grand"], alone["grand"])
        self.assertEqual(sorted(mixed["owner"]["cells"]), ["alpha", "gamma"])
        self.assertEqual(mixed["owner"]["cells"]["alpha"]["tasks"], 3)
        self.assertNotIn("effScore", mixed["owner"]["cells"]["alpha"], "the owner was scored")
        self.assertIn("gamma", mixed["projects"], "an owner-only project has no column")


if __name__ == "__main__":
    unittest.main(verbosity=2)
