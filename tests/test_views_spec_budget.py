#!/usr/bin/env python3
"""Owner test for `summary.specBudget` (`.opencode/specs/spec-budget` task 2).

    py -3 tests/test_views_spec_budget.py

The section is the full price of a spec, cut into three parts that split disjoint
session sets: the ledger's provider billing (`tasksRub`), the parallel Kiro
estimate of the same rows (`tasksCreditsRub`) and the conductor's own runs
(`conductorRub`, from the `spec-run` marker). The contract is `design.md`
(«Сервер», «Правила»); the fixtures below are the rows those rules name.

Stdlib only, no network, writes only under a temp directory.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.sources import spec_runs as spec_runs_source  # noqa: E402
from harness.sources.cache import SourceCache  # noqa: E402
from harness.views import spec_budget as budget_view  # noqa: E402

SAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "fixtures", "spec-runs", "spec-runs.sample.jsonl")
BROKEN = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "fixtures", "spec-runs", "spec-runs.broken.jsonl")


def ledger_row(spec, cost, credits_rub, outcome="merged", repo="harness-dashboard",
               session_id="ses_task"):
    """One priced ledger row: provider cost, the parallel estimate, its session."""
    return {"repo": repo,
            "spec": "E:\\my-projects\\harness-dashboard\\.opencode\\specs\\%s\\tasks.md" % spec,
            "costRub": cost, "creditsEstimate": {"rub": credits_rub},
            "outcome": outcome, "sessionId": session_id}


def run_record(spec, conductor_rub, status="ok", finished="2026-11-27T23:00:00.0000000Z",
               gates=2, sessions=("ses_conductor",)):
    return {"key": "harness-dashboard\\%s\\2026-11-27T20:00:00.0000000Z" % spec,
            "repo": "harness-dashboard", "spec": spec,
            "startedAt": "2026-11-27T20:00:00.0000000Z", "finishedAt": finished,
            "status": "running" if finished is None else "done",
            "sessionIds": list(sessions), "conductorRub": conductor_rub,
            "conductorStatus": status, "gates": gates}


def item_of(budget, spec):
    for row in budget["items"]:
        if row["spec"] == spec:
            return row
    raise AssertionError("no row for %s: %s" % (spec, [r["spec"] for r in budget["items"]]))


class MarkedSpecTests(unittest.TestCase):
    """A closed marker: the conductor's rubles are part of the total."""

    def build(self):
        rows = [ledger_row("v3-x", 10.0, 2.0), ledger_row("v3-x", 5.0, 1.0, outcome="open")]
        return budget_view.build_spec_budget(rows, {"runs": [run_record("v3-x", 5.0)]})

    def test_the_three_parts_add_up_and_the_provenance_names_them(self):
        row = item_of(self.build(), "v3-x")

        self.assertEqual((row["tasksRub"], row["tasksCreditsRub"], row["conductorRub"]),
                         (15.0, 3.0, 5.0))
        self.assertEqual(row["totalRub"], 23.0, "the three parts are disjoint and add up")
        self.assertTrue(row["totalComplete"])
        self.assertEqual(row["conductorStatus"], "ok")
        self.assertEqual(row["provenance"],
                         {"tasks": "ledger", "credits": "estimate", "conductor": "spec-run"})

    def test_per_merge_is_the_total_over_the_merged_rows(self):
        row = item_of(self.build(), "v3-x")

        self.assertEqual(row["merged"], 1, "one merged row of the two")
        self.assertEqual(row["perMergeRub"], 23.0)

    def test_gates_come_from_the_marker_window(self):
        self.assertEqual(item_of(self.build(), "v3-x")["gates"], 2)

    def test_a_task_credit_estimate_is_never_added_to_the_provider_bill(self):
        """`tasksCreditsRub` is a parallel estimate, not an addition to `tasksRub`."""
        row = item_of(self.build(), "v3-x")

        self.assertNotEqual(row["tasksRub"], row["tasksRub"] + row["tasksCreditsRub"])
        self.assertEqual(row["tasksRub"], 15.0, "the provider bill is the ledger's costRub")


class UnmarkedSpecTests(unittest.TestCase):
    """No marker: the conductor is `unmarked`, never zero."""

    def test_an_unmarked_spec_has_no_conductor_figure(self):
        rows = [ledger_row("plain", 4.0, 1.0)]
        row = item_of(budget_view.build_spec_budget(rows, {"runs": []}), "plain")

        self.assertEqual(row["conductorStatus"], "unmarked")
        self.assertIsNone(row["conductorRub"], "an unmeasured conductor is null, not 0")
        self.assertIsNone(row["gates"], "no window, no gate count")
        self.assertEqual(row["provenance"]["conductor"], "unmarked")
        self.assertFalse(row["totalComplete"], "the total is missing a piece")
        self.assertEqual(row["totalRub"], 5.0, "the known parts are still summed")

    def test_an_explicitly_unmarked_marker_answers_the_same_way(self):
        rows = [ledger_row("plain", 4.0, 1.0)]
        record = run_record("plain", None, status="unmarked", gates=None, sessions=())
        row = item_of(budget_view.build_spec_budget(rows, {"runs": [record]}), "plain")

        self.assertEqual(row["conductorStatus"], "unmarked")
        self.assertIsNone(row["conductorRub"])


class RunningMarkerTests(unittest.TestCase):
    """An open marker: the run has no measured total yet."""

    def test_a_running_marker_answers_running_since_and_no_figure(self):
        rows = [ledger_row("live", 2.0, 0.5)]
        record = run_record("live", None, status="ok", finished=None, gates=None)
        row = item_of(budget_view.build_spec_budget(rows, {"runs": [record]}), "live")

        self.assertEqual(row["conductorStatus"], "running")
        self.assertEqual(row["runningSince"], "2026-11-27T20:00:00Z")
        self.assertIsNone(row["conductorRub"])


class DisjointnessTests(unittest.TestCase):
    """The parts split disjoint session sets: a shared id is never counted twice."""

    def test_a_session_on_both_sides_does_not_double_the_total(self):
        rows = [ledger_row("shared", 10.0, 1.0, session_id="ses_both")]
        record = run_record("shared", 2.0, sessions=("ses_both",))
        row = item_of(budget_view.build_spec_budget(rows, {"runs": [record]}), "shared")

        self.assertEqual(row["totalRub"], row["tasksRub"] + row["tasksCreditsRub"]
                         + row["conductorRub"])
        self.assertEqual(row["totalRub"], 13.0, "the shared session is priced once")

    def test_totals_are_the_sum_of_the_rows(self):
        rows = [ledger_row("a", 10.0, 2.0), ledger_row("b", 4.0, 1.0)]
        budget = budget_view.build_spec_budget(
            rows, {"runs": [run_record("a", 5.0)]})

        self.assertAlmostEqual(budget["totals"]["tasksRub"], 14.0)
        self.assertAlmostEqual(budget["totals"]["tasksCreditsRub"], 3.0)
        self.assertAlmostEqual(budget["totals"]["conductorRub"], 5.0)
        self.assertAlmostEqual(budget["totals"]["totalRub"],
                               sum(item["totalRub"] for item in budget["items"]))


class SpecRunsFileTests(unittest.TestCase):
    """`sources/spec_runs`: the file the `spec-run` command writes."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="spec-runs-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, True))

    def test_a_bad_line_is_a_problem_and_the_rest_still_counts(self):
        path = os.path.join(self.tmp, "harness-spec-runs.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"spec": "a", "repo": "r"}) + "\n")
            handle.write("{ not json\n")
            handle.write(json.dumps({"spec": "b", "repo": "r"}) + "\n")

        rows, problems = spec_runs_source.load_spec_runs(SourceCache(), path)

        self.assertEqual([row["spec"] for row in rows], ["a", "b"])
        self.assertEqual(len(problems), 1, "one unreadable line, one problem")

    def test_a_missing_file_is_the_empty_state(self):
        rows, problems = spec_runs_source.load_spec_runs(
            SourceCache(), os.path.join(self.tmp, "none.jsonl"))
        self.assertEqual((rows, problems), ([], []))

    def test_the_sample_fixture_reads_three_records(self):
        rows, problems = spec_runs_source.load_spec_runs(SourceCache(), SAMPLE)
        self.assertEqual(problems, [])
        self.assertEqual(len(rows), 3)
        budget = budget_view.build_spec_budget([], {"runs": rows})
        self.assertEqual([row["spec"] for row in budget["items"]],
                         ["metrics-sections", "spec-budget", "spec-budget-unmarkable"])

    def test_the_bit_rotted_fixture_keeps_the_good_rows_around_the_bad_line(self):
        """One unreadable line is a problem; the rows on either side still answer."""
        rows, problems = spec_runs_source.load_spec_runs(SourceCache(), BROKEN)

        self.assertEqual([row["spec"] for row in rows],
                         ["bit-rotted", "bit-rotted-after"], "both good lines survive")
        self.assertEqual(len(problems), 1, "exactly the broken line is reported")


if __name__ == "__main__":
    unittest.main(verbosity=2)
