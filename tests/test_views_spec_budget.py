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
    """One priced ledger row: provider cost, the parallel estimate, its session.

    The merge stamp is present unless named blank: a `merged` row without one is
    the `merge-stamp-missing` defect, which a test asks for on purpose.
    """
    return {"repo": repo,
            "spec": "E:\\my-projects\\harness-dashboard\\.opencode\\specs\\%s\\tasks.md" % spec,
            "costRub": cost, "creditsEstimate": {"rub": credits_rub},
            "outcome": outcome, "sessionId": session_id,
            "mergedAt": "2026-11-27T21:00:00.0000000Z" if outcome == "merged" else None,
            "mergeHead": "abc1234" if outcome == "merged" else ""}


def kiro_row(spec, credits_rub, outcome="merged", repo="harness-dashboard",
             stamp=True):
    """One Kiro-billed row: no measured `costRub`, only the credits estimate."""
    row = ledger_row(spec, None, credits_rub, outcome=outcome, repo=repo,
                     session_id="ses_kiro")
    if not stamp:
        row["mergedAt"] = None
        row["mergeHead"] = ""
    return row


def run_record(spec, conductor_rub, status="ok", finished="2026-11-27T23:00:00.0000000Z",
               gates=2, sessions=("ses_conductor",), started="2026-11-27T20:00:00.0000000Z"):
    stamp = started if isinstance(started, str) else "2026-11-27T20:00:00.0000000Z"
    return {"key": "harness-dashboard\\%s\\%s" % (spec, stamp),
            "repo": "harness-dashboard", "spec": spec,
            "startedAt": started, "finishedAt": finished,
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
        rows = [ledger_row("v3-x", 10.0, 2.0),
                kiro_row("v3-x", 1.0, outcome="open")]
        return budget_view.build_spec_budget(rows, {"runs": [run_record("v3-x", 5.0)]})

    def test_the_three_parts_add_up_and_the_provenance_names_them(self):
        row = item_of(self.build(), "v3-x")

        self.assertEqual((row["tasksRub"], row["tasksCreditsRub"], row["conductorRub"]),
                         (10.0, 1.0, 5.0))
        self.assertEqual(row["totalRub"], 16.0, "the three parts are disjoint and add up")
        self.assertTrue(row["totalComplete"])
        self.assertEqual(row["conductorStatus"], "ok")
        self.assertEqual(row["provenance"],
                         {"tasks": "ledger", "credits": "estimate", "conductor": "spec-run"})

    def test_per_merge_is_the_total_over_the_merged_rows(self):
        row = item_of(self.build(), "v3-x")

        self.assertEqual(row["merged"], 1, "one merged row of the two")
        self.assertEqual(row["perMergeRub"], 16.0)
        self.assertIs(row["perMergeApprox"], True,
                      "the quotient is an estimate and says so")

    def test_gates_come_from_the_marker_window(self):
        self.assertEqual(item_of(self.build(), "v3-x")["gates"], 2)

    def test_a_provider_bill_and_a_kiro_estimate_do_not_double_count(self):
        """A row is provider-billed or Kiro-credited; both parts of the build are split."""
        row = item_of(self.build(), "v3-x")

        self.assertEqual(row["tasksRub"], 10.0, "the provider bill is the ledger's costRub")
        self.assertEqual(row["tasksCreditsRub"], 1.0,
                         "only the row without costRub contributes credits")
        self.assertEqual(row["totalRub"], 10.0 + 1.0 + 5.0)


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
        self.assertEqual(row["totalRub"], 4.0, "only the provider-billed row is summed")
        self.assertIsNone(row["perMergeRub"],
                          "an unmeasurable total prints no quotient, null not a partial")
        self.assertIs(row["perMergeApprox"], False)

    def test_an_explicitly_unmarked_marker_answers_the_same_way(self):
        rows = [ledger_row("plain", 4.0, 1.0)]
        record = run_record("plain", None, status="unmarked", gates=None, sessions=())
        row = item_of(budget_view.build_spec_budget(rows, {"runs": [record]}), "plain")

        self.assertEqual(row["conductorStatus"], "unmarked")
        self.assertIsNone(row["conductorRub"])


class PartialConductorTests(unittest.TestCase):
    """Blocker B: one unmeasured closed run beside a measured one is `partial`."""

    def build(self, spec="mixed-runs"):
        rows = [ledger_row(spec, 10.0, 1.0)]
        measured = run_record(spec, 3.0, started="2026-11-26T10:00:00.0000000Z",
                              finished="2026-11-26T12:00:00.0000000Z")
        unknown = run_record(spec, None, status="unknown", sessions=(),
                             started="2026-11-27T10:00:00.0000000Z",
                             finished="2026-11-27T12:00:00.0000000Z")
        return budget_view.build_spec_budget(rows, {"runs": [measured, unknown]})

    def test_a_mixed_spec_is_partial_with_the_measured_sum(self):
        row = item_of(self.build(), "mixed-runs")

        self.assertEqual(row["conductorStatus"], "partial")
        self.assertEqual(row["conductorRub"], 3.0, "the measured run's sum")
        self.assertFalse(row["totalComplete"], "a run silently dropped is no total")
        self.assertIsNone(row["perMergeRub"])
        self.assertIs(row["perMergeApprox"], False)

    def test_a_mixed_spec_warns_conductor_partial(self):
        budget = self.build()

        self.assertIn("conductor-partial", budget["warnings"])
        self.assertNotIn("conductor-unknown", budget["warnings"],
                         "`unknown` stays for `no run measured at all`")


class ProviderOnlySpecTests(unittest.TestCase):
    """Requirement 3.4: no Kiro work is a known absence, not an incomplete total."""

    def test_a_provider_only_spec_prints_a_real_per_merge_figure(self):
        rows = [ledger_row("provider-only", 10.0, None),
                ledger_row("provider-only", 6.0, None, outcome="open")]
        for row in rows:
            # Provider billing only: no Kiro estimate on the row at all, so the
            # credit part is a genuine absence and not the both-prices defect.
            row.pop("creditsEstimate")
        row = item_of(budget_view.build_spec_budget(
            rows, {"runs": [run_record("provider-only", 4.0)]}), "provider-only")

        self.assertIsNone(row["tasksCreditsRub"],
                          "requirement 3.5: no credit row, null not 0")
        self.assertTrue(row["totalComplete"], "a known absence completes the total")
        self.assertEqual(row["totalRub"], 20.0, "10 + 6 + 4, the null credit sums as zero")
        self.assertEqual(row["perMergeRub"], 20.0)
        self.assertIs(row["perMergeApprox"], True)


class StatusWithoutFinishTests(unittest.TestCase):
    """A closed status without `finishedAt` is a warning, never `running` forever."""

    def test_a_failed_record_without_finish_is_closed_and_warns(self):
        rows = [ledger_row("failed-open", 2.0, 0.5)]
        record = run_record("failed-open", 1.0, status="ok", finished=None, gates=3)
        record["status"] = "failed"
        budget = budget_view.build_spec_budget(rows, {"runs": [record]})
        row = item_of(budget, "failed-open")

        self.assertEqual(row["conductorStatus"], "ok", "it closes and is summed")
        self.assertIsNone(row["runningSince"], "a record that forgot its end is not open")
        self.assertIn("status-without-finish", budget["warnings"])


class GateCountTests(unittest.TestCase):
    """`gates` sums over exactly the runs whose money is summed."""

    def test_gates_add_up_over_two_closed_runs(self):
        rows = [ledger_row("two-gates", 10.0, 1.0)]
        first = run_record("two-gates", 3.0, gates=2,
                           started="2026-11-26T10:00:00.0000000Z",
                           finished="2026-11-26T12:00:00.0000000Z")
        second = run_record("two-gates", 4.0, gates=3,
                            started="2026-11-27T10:00:00.0000000Z",
                            finished="2026-11-27T12:00:00.0000000Z")
        row = item_of(budget_view.build_spec_budget(rows, {"runs": [first, second]}),
                      "two-gates")

        self.assertEqual(row["gates"], 5, "2 + 3 over the runs the conductor sums")
        self.assertEqual(row["conductorRub"], 7.0)


class RowExclusivityTests(unittest.TestCase):
    """A ledger row is provider-billed **or** Kiro-credited, never both.

    Requirement 3.6 and the design read together: `costRub` is provider billing,
    Kiro never passes through the provider, so a row's `creditsEstimate.rub` is a
    comparison figure on a billed row and the only bill on an unbilled one.
    """

    def test_a_row_with_both_bills_does_not_add_its_credits(self):
        rows = [ledger_row("both", 10.0, 4.0)]
        budget = budget_view.build_spec_budget(rows, {"runs": [run_record("both", 2.0)]})
        row = item_of(budget, "both")

        self.assertEqual(row["tasksRub"], 10.0)
        self.assertIsNone(row["tasksCreditsRub"], "the estimate is not a second bill")
        self.assertEqual(row["totalRub"], 12.0, "10 + 2, the credits are not added")
        self.assertIn("credits-also-measured", budget["warnings"])

    def test_a_kiro_only_row_adds_its_credits_and_leaves_the_bill(self):
        rows = [ledger_row("mixed", 10.0, 4.0), kiro_row("mixed", 3.0)]
        row = item_of(budget_view.build_spec_budget(rows, {"runs": []}), "mixed")

        self.assertEqual(row["tasksRub"], 10.0, "the Kiro row carries no costRub")
        self.assertEqual(row["tasksCreditsRub"], 3.0, "the Kiro row's estimate is the credit part")

    def test_totals_are_the_sum_of_the_rows(self):
        rows = [ledger_row("a", 10.0, 2.0), ledger_row("b", 4.0, 1.0)]
        budget = budget_view.build_spec_budget(
            rows, {"runs": [run_record("a", 5.0)]})

        self.assertAlmostEqual(budget["totals"]["tasksRub"], 14.0)
        self.assertIsNone(budget["totals"]["tasksCreditsRub"],
                          "no credit-only row: requirement 3.5, null not 0")
        self.assertAlmostEqual(budget["totals"]["conductorRub"], 5.0)
        self.assertAlmostEqual(budget["totals"]["totalRub"],
                               sum(item["totalRub"] for item in budget["items"]))


class PerMergeTests(unittest.TestCase):
    """`perMergeRub` is `null` unless the total is complete **and** something merged."""

    def test_no_merged_task_prints_no_figure(self):
        rows = [ledger_row("nothing-merged", 10.0, 1.0, outcome="open")]
        row = item_of(budget_view.build_spec_budget(rows, {"runs": [run_record("x", 2.0)]}),
                      "nothing-merged")
        self.assertEqual(row["merged"], 0)
        self.assertIsNone(row["perMergeRub"], "nothing merged, no denominator")
        self.assertIs(row["perMergeApprox"], False)

    def test_an_unmarked_spec_prints_no_quotient(self):
        rows = [ledger_row("unmarked-q", 10.0, 1.0)]
        row = item_of(budget_view.build_spec_budget(rows, {"runs": []}), "unmarked-q")

        self.assertIsNone(row["perMergeRub"], "the total is incomplete: no partial quotient")
        self.assertIs(row["perMergeApprox"], False, "no number, no approximate flag")

    def test_a_complete_total_prints_the_number_with_the_approx_flag(self):
        rows = [ledger_row("exact", 10.0, 2.0), kiro_row("exact", 2.0, outcome="open")]
        row = item_of(budget_view.build_spec_budget(rows, {"runs": [run_record("exact", 2.0)]}),
                      "exact")

        self.assertEqual(row["perMergeRub"], 14.0)  # (10 + 2 + 2) / 1 merged row
        self.assertIs(row["perMergeApprox"], True,
                      "an estimate is never printed as an exact value")

    def test_an_incomplete_total_prints_no_quotient_even_when_tasks_merged(self):
        row = item_of(budget_view.build_spec_budget(
            [ledger_row("half", 6.0, 1.0)], {"runs": []}), "half")

        self.assertEqual(row["merged"], 1)
        self.assertIsNone(row["perMergeRub"])


class MergeStampTests(unittest.TestCase):
    """A `merged` outcome without a merge stamp is not a merge the board can price."""

    def test_an_unstamped_merge_is_not_counted_and_warns(self):
        rows = [ledger_row("nostamp", 10.0, 1.0)]
        rows[0]["mergedAt"] = None
        rows[0]["mergeHead"] = ""
        budget = budget_view.build_spec_budget(rows, {"runs": [run_record("nostamp", 1.0)]})

        self.assertEqual(item_of(budget, "nostamp")["merged"], 0)
        self.assertIn("merge-stamp-missing", budget["warnings"])


class ConductorAcrossRunsTests(unittest.TestCase):
    """Several runs of one spec: their rubles add up, an open one keeps the money."""

    def test_two_done_runs_sum_their_rubles(self):
        rows = [ledger_row("twice", 10.0, 1.0)]
        first = run_record("twice", 3.0, started="2026-11-26T10:00:00.0000000Z",
                           finished="2026-11-26T12:00:00.0000000Z")
        second = run_record("twice", 4.0, started="2026-11-27T10:00:00.0000000Z",
                            finished="2026-11-27T12:00:00.0000000Z")
        row = item_of(budget_view.build_spec_budget(rows, {"runs": [first, second]}), "twice")

        self.assertEqual(row["conductorRub"], 7.0, "every done run paid")
        self.assertEqual(row["conductorStatus"], "ok")

    def test_runs_are_ordered_by_parsed_time_not_the_raw_string(self):
        rows = [ledger_row("mixed", 10.0, 1.0)]
        # Seven fractional digits vs six, written so the raw strings sort the
        # opposite way: `...00.9Z` > `...00.10Z` as text, but 23:59 is the later
        # run once parsed. A raw-string sort would read `early` as the last run.
        early = run_record("mixed", 1.0, started="2026-11-27T20:00:00.9000000Z",
                           finished="2026-11-27T21:00:00.0000000Z")
        late = run_record("mixed", 2.0, started="2026-11-27T23:59:00.100000Z",
                          finished="2026-11-28T00:30:00.000000Z")
        row = item_of(budget_view.build_spec_budget(rows, {"runs": [late, early]}), "mixed")

        self.assertEqual(row["conductorRub"], 3.0)
        # The grouping sorts by `parse_ts(startedAt)`, so `early` comes first;
        # a raw-string sort would put `...00.9Z` after `...00.100000Z`.
        groups = budget_view._run_groups([late, early])
        ordered = groups[("harness-dashboard", "mixed")]
        self.assertEqual([r["conductorRub"] for r in ordered], [1.0, 2.0])

    def test_a_running_record_keeps_the_closed_runs_money(self):
        rows = [ledger_row("live-again", 10.0, 1.0)]
        done = run_record("live-again", 5.0, started="2026-11-26T10:00:00.0000000Z",
                          finished="2026-11-26T12:00:00.0000000Z")
        running = run_record("live-again", None, status="ok", gates=None, finished=None,
                             started="2026-11-27T20:00:00.0000000Z")
        budget = budget_view.build_spec_budget(rows, {"runs": [running, done]})
        row = item_of(budget, "live-again")

        self.assertEqual(row["conductorStatus"], "running")
        self.assertEqual(row["runningSince"], "2026-11-27T20:00:00Z")
        self.assertEqual(row["conductorRub"], 5.0, "the running marker erases no money")
        # The open run is not paid yet, so the total cannot be complete and no
        # per-merge quotient may be printed from it (round-3 blocker: the old
        # test stayed green when the `running` branch of `complete` was cut).
        self.assertFalse(row["totalComplete"], "an open run is not a paid one")
        self.assertIsNone(row["perMergeRub"], "no quotient from a partial total")
        self.assertFalse(row["perMergeApprox"])
        self.assertEqual(row["gates"], 2, "only the closed run's gates are counted")

    def test_an_unknown_record_is_null_never_zero(self):
        rows = [ledger_row("unknown", 10.0, 1.0)]
        record = run_record("unknown", None, status="unknown", sessions=())
        budget = budget_view.build_spec_budget(rows, {"runs": [record]})
        row = item_of(budget, "unknown")

        self.assertEqual(row["conductorStatus"], "unknown")
        self.assertIsNone(row["conductorRub"], "an unmeasured conductor is null, not 0")
        self.assertIn("conductor-unknown", budget["warnings"])

    def test_an_unknown_run_is_unmeasured_even_when_it_carries_zero(self):
        """A producer that writes `0` with `unknown` must not become a measurement.

        The status is what decides, not the value: a zero with `unknown` is still
        a run nobody priced, so the total stays incomplete.
        """
        rows = [ledger_row("unknown-zero", 10.0, 1.0)]
        done = run_record("unknown-zero", 5.0, started="2026-11-26T10:00:00.0000000Z",
                          finished="2026-11-26T12:00:00.0000000Z")
        zero = run_record("unknown-zero", 0.0, status="unknown", sessions=(),
                          started="2026-11-26T13:00:00.0000000Z",
                          finished="2026-11-26T14:00:00.0000000Z")
        row = item_of(budget_view.build_spec_budget(
            rows, {"runs": [zero, done]}), "unknown-zero")

        self.assertEqual(row["conductorStatus"], "partial", "one priced run, one not")
        self.assertEqual(row["conductorRub"], 5.0, "the zero adds nothing, and is not money")
        self.assertFalse(row["totalComplete"])
        self.assertIsNone(row["perMergeRub"])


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

    def test_rewriting_the_file_between_two_reads_changes_the_fingerprint(self):
        """The block-invalidation check: a moved runs file invalidates `specRuns`.

        `Reads` keys this label on `sources/spec_runs.fingerprint` (the file's
        `(mtime_ns, size)`), exactly as it keys the ledger, so rewriting the
        file must move the key and force a re-read; an unchanged one must not.
        """
        from harness.app.blocks.reads import Reads

        path = os.path.join(self.tmp, "harness-spec-runs.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"spec": "one", "repo": "r", "status": "done"}) + "\n")
        paths = {"state_dir": self.tmp, "specRuns": path}
        reads = Reads(paths)
        first = reads.stamped("specRuns")[0]
        self.assertEqual([row["spec"] for row in reads.read("specRuns").data["runs"]], ["one"])

        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"spec": "one", "repo": "r", "status": "done"}) + "\n")
            handle.write(json.dumps({"spec": "two-much-longer-name", "repo": "r",
                                     "status": "done"}) + "\n")
        second = reads.stamped("specRuns")[0]

        self.assertNotEqual(first, second, "the fingerprint must move with the file")
        self.assertEqual([row["spec"] for row in reads.read("specRuns").data["runs"]],
                         ["one", "two-much-longer-name"], "the moved file is read again")

    def test_rewriting_the_runs_file_moves_the_budget_revision(self):
        """The same rule at the block: an unchanged file keeps `budget.summary`'s
        revision, a rewritten one moves it - the frame the socket sends."""
        from harness.app.blocks import registry
        from harness.app.blocks.descriptor import BlockContext
        from harness.app.blocks.guarded import GuardedReads
        from harness.app.blocks.reads import Reads
        from harness.app.blocks.revision import block_revision
        from harness.config import resolve_paths

        path = os.path.join(self.tmp, "harness-spec-runs.jsonl")
        ledger = os.path.join(self.tmp, "harness-ledger.jsonl")

        def record(spec):
            return {"repo": "r", "spec": spec, "startedAt": "2026-11-27T20:00:00.0000000Z",
                    "finishedAt": "2026-11-27T22:00:00.0000000Z", "status": "done",
                    "sessionIds": ["ses_conductor"], "conductorRub": 5.0,
                    "conductorStatus": "ok", "gates": 2}

        def build():
            paths = resolve_paths(self.tmp, path, None)
            block = registry.get("budget.summary")
            context = BlockContext(reads=GuardedReads(Reads(paths), block.needs),
                                   now=None, paths=paths, allow_run=False)
            return block_revision(block.collector(context).data)

        def write(*specs):
            with open(path, "w", encoding="utf-8") as handle:
                for spec in specs:
                    handle.write(json.dumps(record(spec), separators=(",", ":")) + "\n")

        with open(ledger, "w", encoding="utf-8") as handle:
            handle.write("\n")
        write("one")
        before = build()
        self.assertEqual(build(), before, "an unchanged file keeps the revision")

        write("one", "two-another-spec")
        self.assertNotEqual(before, build(),
                            "a rewritten runs file kept the revision, so no frame would go out")


class MergedCountTests(unittest.TestCase):
    """`merged` in `spec_budget` agrees with `summary.specs` for the same rows."""

    def test_both_views_count_the_same_merged_rows(self):
        from harness.views import projects

        rows = [ledger_row("agree", 10.0, 1.0),
                ledger_row("agree", 2.0, 0.5, outcome="open")]
        budget = budget_view.build_spec_budget(rows, {"runs": [run_record("agree", 1.0)]})
        specs = projects.build_specs(rows)

        self.assertEqual(item_of(budget, "agree")["merged"],
                         specs[0]["merged"],
                         "one merge counted twice differently")
        self.assertEqual(specs[0]["merged"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
