#!/usr/bin/env python3
"""Owner test for `summary.agents`: one row per agent, plus the owner (tp-10a).

    py -3 tests/test_agents.py

`.opencode/specs/telemetry-plane` task 10, requirement 5 and the design's agent
KPI contract: the owner declares agents in `harness-agents.jsonl`, and the block
turns recorded sessions into their KPIs under four rules, each of which this file
pins with one case:

* only `origin = dispatch` sessions with a strong join count, and the sessions
  the rule removes are **counted** (`excluded`), not silently dropped;
* a capability the runtime does not have is `"not-in-runtime"`, never `0`;
* a KPI over fewer than `MIN_SAMPLE` sessions is `"partial"` and says how many;
* a missing contract file is an empty block **with a warning**, never an error;
* the owner's sessions never enter an agent's totals.

Every case is hermetic: the contract is a temp file written here, the session
facts are dicts in the shape `read_session_facts` produces, and no store is
opened. Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources.agents_contract import AGENTS_FILE, load_agents  # noqa: E402
from harness.sources.cache import SourceCache  # noqa: E402
from harness.views.agents import MIN_SAMPLE, NOT_CAPTURED, NOT_IN_RUNTIME, OWNER, \
    PARTIAL, UNPRICED, build_agents_block  # noqa: E402

# The window every fact falls in unless a case says otherwise.
WINDOW = {"from": "2026-11-01", "to": "2026-11-30"}

# The sample contract from the design: backend on opencode and kiro, four KPIs,
# the fourth (`ttft`) only one of the two runtimes can answer.
BACKEND = {
    "agent": "backend", "class": "worker", "runtimes": ["opencode", "kiro"],
    "report": True,
    "kpis": [
        {"id": "cost_per_merged", "metric": "cost_per_dispatch", "agg": "sum/merged",
         "target": 40, "limit": 60, "unit": "RUB", "direction": "lower"},
        {"id": "tool_error", "metric": "tool_error_rate", "agg": "mean",
         "target": 0.02, "limit": 0.05, "unit": "ratio", "direction": "lower"},
        {"id": "turns", "metric": "turns_per_dispatch", "agg": "p90",
         "target": 60, "limit": 90, "unit": "turns", "direction": "lower"},
        {"id": "ttft", "metric": "ttft_p90", "agg": "p90",
         "target": 8000, "limit": 9000, "unit": "ms", "direction": "lower"},
    ],
}

# A runtime that publishes nothing at all: the `envelope` floor.
HERMES = {"agent": "hermes", "class": "worker", "runtimes": ["hermes"],
          "kpis": [{"id": "turns", "metric": "turns_per_dispatch", "agg": "p90",
                    "unit": "turns", "direction": "lower"}]}


def fact(session, origin="dispatch", agent="backend", join_kind="session-id",
         confidence=1.0, dispatch="d-1", outcome="merged", cost=10.0, turns=20,
         errors=0, calls=10, day="2026-11-10", runtime="opencode"):
    """One session fact in the shape `read_session_facts` produces (plus prices)."""
    return {
        "id": "%s:%s" % (runtime, session), "runtime": runtime,
        "session_id": session, "origin": origin, "agent": agent,
        "join_kind": join_kind, "join_confidence": confidence,
        "dispatch_id": dispatch, "task_key": "t" if dispatch else None,
        "outcome": outcome, "cost_rub": cost, "turn_count": turns,
        "tool_errors": errors, "tool_calls": calls,
        "liveness": "stale", "capability": "transcript",
        "started_at": "%sT10:00:00Z" % day,
    }


def block(facts, agents=(BACKEND,), window=WINDOW):
    """The block for one fact list and one contract."""
    return build_agents_block(list(agents), {"sessions": list(facts),
                                             "warnings": []}, window)


def agent_row(result, name="backend"):
    """One agent's row out of the block."""
    for row in result["agents"]:
        if row["agent"] == name:
            return row
    raise AssertionError("no row for %r in %r" % (name, [r["agent"] for r in result["agents"]]))


def kpi(row, name):
    """One KPI cell out of an agent's row."""
    for cell in row["kpis"]:
        if cell["id"] == name:
            return cell
    raise AssertionError("no KPI %r in %r" % (name, [c["id"] for c in row["kpis"]]))


def enough(n=MIN_SAMPLE, **overrides):
    """`n` dispatch facts, one per session, with `overrides` applied to each."""
    return [fact("s%02d" % index, **overrides) for index in range(n)]


class SampleTests(unittest.TestCase):
    """Requirement 5.1: dispatch + strong join count, everything else is excluded."""

    def test_a_strong_dispatch_session_counts(self):
        row = agent_row(block([fact("a")]))
        self.assertEqual(row["sessions"], 1)
        self.assertEqual(row["excluded"]["total"], 0)

    def test_an_interactive_session_does_not_count_and_is_reported(self):
        result = block([fact("a"), fact("b", origin="interactive", dispatch=None,
                                        join_kind=None, confidence=0.0)])
        row = agent_row(result)
        self.assertEqual(row["sessions"], 1, "the owner's session entered an agent's totals")
        self.assertEqual(row["excluded"]["interactive"], 1,
                         "the interactive session was dropped without being counted")

    def test_a_weak_join_is_excluded_and_the_exclusion_is_reported(self):
        result = block([fact("a"), fact("b", join_kind="dir", confidence=0.5)])
        row = agent_row(result)
        self.assertEqual(row["sessions"], 1)
        self.assertEqual(row["excluded"]["weak-join"], 1)
        # Proof it is *reported*: the block-level sample says one session was
        # removed, so a reader can see the count is 1 out of 2 recorded.
        self.assertEqual(result["samples"]["sessions"], 2)
        self.assertEqual(result["samples"]["counted"], 1)
        self.assertEqual(result["samples"]["excluded"], 1)

    def test_a_dispatch_without_a_dispatch_id_is_excluded(self):
        # A dispatch origin with a join kind but no id cannot be traced to a task.
        result = block([fact("a"), fact("b", dispatch=None, join_kind="dir-window",
                                        confidence=0.8)])
        row = agent_row(result)
        self.assertEqual(row["sessions"], 1)
        ex = row["excluded"]
        self.assertEqual(ex["no-dispatch"] + ex["weak-join"], 1,
                         "the untraceable dispatch was dropped without being counted")

    def test_a_hook_join_counts(self):
        row = agent_row(block([fact("a", join_kind="hook", confidence=0.9)]))
        self.assertEqual(row["sessions"], 1)

    def test_a_directory_join_at_the_strong_confidence_counts(self):
        row = agent_row(block([fact("a", join_kind="dir-window", confidence=0.95)]))
        self.assertEqual(row["sessions"], 1)

    def test_sessions_outside_the_window_are_not_in_the_sample(self):
        result = block([fact("a"), fact("b", day="2026-10-01")])
        self.assertEqual(agent_row(result)["sessions"], 1)
        self.assertEqual(result["samples"]["sessions"], 1,
                         "a fact outside the window was still sampled")


class CapabilityTests(unittest.TestCase):
    """Requirement 5.2 / P1: a missing capability is `not-in-runtime`, never 0."""

    def test_a_metric_no_runtime_records_is_not_in_runtime(self):
        # Both declared runtimes: opencode has `ttft: none`, kiro has `estimated`
        # - which is still a number. The case that must say so is the pair
        # without any TTFT at all.
        row = agent_row(block(enough(), agents=(HERMES,)), name="hermes")
        cell = kpi(row, "turns")
        self.assertEqual(cell["state"], NOT_IN_RUNTIME)
        self.assertIsNone(cell["value"], "a missing capability produced a value")
        self.assertNotEqual(cell["value"], 0, "a missing capability was printed as 0")

    def test_a_declared_runtime_with_an_estimate_is_not_a_runtime_gap(self):
        """Round three: "the runtime cannot" and "we did not build it" split.

        Kiro publishes TTFT as `estimated` and opencode holds `time.firstToken`,
        so both *can* answer - what is missing is the read that turns either
        into spans. The cell says `not-captured` (our gap, its own word) and
        never `not-runtime`, and it is not a sample defect either.
        """
        kiro_only = dict(BACKEND, kpis=[BACKEND["kpis"][3]], runtimes=["kiro"])
        cell = kpi(agent_row(block(enough(), agents=(kiro_only,))), "ttft")
        self.assertEqual(cell["state"], NOT_CAPTURED,
                         "an estimated capability was reported as a runtime gap")
        self.assertNotEqual(cell["state"], NOT_IN_RUNTIME)
        self.assertNotEqual(cell["state"], PARTIAL,
                            "a missing read was treated as a sample defect")
        self.assertNotEqual(cell["value"], 0, "a missing measurement was printed as 0")
        self.assertEqual(cell["word"], "not captured yet")

    def test_the_row_says_how_much_of_the_contract_the_runtimes_deliver(self):
        row = agent_row(block(enough(), agents=(HERMES,)), name="hermes")
        self.assertEqual(row["kpiPartial"]["configured"], 1)
        self.assertEqual(row["kpiPartial"]["computed"], 0)
        self.assertEqual(row["kpiPartial"]["label"], "KPI частичный: 0 из 1")


class PartialTests(unittest.TestCase):
    """Requirement 5.2: a KPI over too few sessions is `partial` with its count."""

    def test_a_row_under_the_sample_threshold_is_partial_with_its_count(self):
        row = agent_row(block(enough(MIN_SAMPLE - 3)))
        cell = kpi(row, "turns")
        self.assertEqual(cell["state"], PARTIAL)
        self.assertEqual(cell["n"], MIN_SAMPLE - 3)
        self.assertIsNone(cell["value"], "a partial KPI printed a number")

    def test_a_row_at_the_threshold_is_a_number(self):
        row = agent_row(block(enough(MIN_SAMPLE)))
        cell = kpi(row, "turns")
        self.assertEqual(cell["state"], "ok")
        self.assertEqual(cell["n"], MIN_SAMPLE)
        self.assertIsInstance(cell["value"], (int, float))

    def test_the_row_carries_the_partial_label(self):
        row = agent_row(block(enough(MIN_SAMPLE - 1)))
        self.assertTrue(str(row["kpiPartial"]["label"]).startswith("KPI частичный:"),
                        row["kpiPartial"])

    def test_a_full_sample_has_no_partial_label(self):
        # The three figures this block computes all have a full sample; `ttft` is
        # the fourth, unmeasured here, so the row labels itself against that.
        facts = [fact("s%02d" % index) for index in range(MIN_SAMPLE)]
        row = agent_row(block(facts))
        for name in ("cost_per_merged", "tool_error", "turns"):
            self.assertEqual(kpi(row, name)["state"], "ok", name)
        self.assertEqual(row["kpiPartial"]["label"],
                         "KPI частичный: 3 из 4", row["kpiPartial"])


class ContractTests(unittest.TestCase):
    """Requirement 5.3: the file is optional and the owner of who an agent is."""

    def test_a_missing_contract_gives_an_empty_block_and_a_warning(self):
        result = build_agents_block(None, {"sessions": [fact("a")], "warnings": []}, WINDOW)
        self.assertEqual(result["agents"], [], "a block appeared without a contract")
        self.assertEqual(result["count"], 0)
        self.assertIn("agents-contract-missing", result["warnings"])

    def test_a_missing_file_on_disk_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = load_agents(SourceCache(), str(Path(tmp) / AGENTS_FILE))
        self.assertEqual(result.data, [])
        self.assertFalse(result.present, "an absent contract was reported as present")
        self.assertEqual(result.problems, [], "an absent contract raised a problem")

    def test_a_contract_file_names_the_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / AGENTS_FILE
            path.write_text(json.dumps(BACKEND) + "\n" + json.dumps(HERMES) + "\n",
                            encoding="utf-8")
            result = load_agents(SourceCache(), str(path))
        self.assertEqual([row["agent"] for row in result.data], ["backend", "hermes"])
        self.assertEqual(result.data[0]["runtimes"], ["opencode", "kiro"])
        self.assertEqual(len(result.data[0]["kpis"]), 4)
        self.assertTrue(result.data[0]["report"])

    def test_an_agent_absent_from_the_contract_has_no_row(self):
        result = block(enough(), agents=(HERMES,))
        self.assertEqual([row["agent"] for row in result["agents"]], ["hermes"])
        self.assertNotIn("backend", [row["agent"] for row in result["agents"]])

    def test_a_row_without_a_name_is_reported_not_aggregated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / AGENTS_FILE
            path.write_text(json.dumps({"class": "worker"}) + "\n", encoding="utf-8")
            result = load_agents(SourceCache(), str(path))
        self.assertEqual(result.data, [], "a nameless row became an agent")
        self.assertTrue(any("missing agent" in p for p in result.problems), result.problems)

    def test_report_false_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / AGENTS_FILE
            path.write_text(json.dumps(dict(HERMES, report=False)) + "\n", encoding="utf-8")
            result = load_agents(SourceCache(), str(path))
        self.assertFalse(result.data[0]["report"])


class OwnerTests(unittest.TestCase):
    """Requirement 9.6: the owner's row is separate and never merges into an agent."""

    def test_the_owner_row_counts_interactive_sessions_only(self):
        result = block([fact("a"), fact("b", origin="interactive", dispatch=None,
                                        join_kind=None, confidence=0.0)])
        owner = result["owner"]
        self.assertEqual(owner["agent"], OWNER)
        self.assertEqual(owner["sessions"], 1)

    def test_the_owners_sessions_never_enter_an_agents_totals(self):
        interactive = [fact("o%d" % index, origin="interactive", dispatch=None,
                            join_kind=None, confidence=0.0, cost=1000.0, turns=99)
                       for index in range(5)]
        alone = agent_row(block(enough()))
        with_owner = agent_row(block(enough() + interactive))
        for field in ("sessions", "merged", "totalRub", "turns", "dispatches"):
            self.assertEqual(with_owner[field], alone[field],
                             "the owner's sessions moved an agent's %s" % field)

    def test_the_owner_row_is_never_one_of_the_agents(self):
        result = block(enough())
        self.assertNotIn(OWNER, [row["agent"] for row in result["agents"]])
        self.assertEqual(result["count"], len(result["agents"]),
                         "the owner was counted as an agent")


class FixtureTests(unittest.TestCase):
    """The committed sample contract, read through the real loader in a state dir."""

    def test_the_sample_contract_loads_and_renders_the_rules(self):
        path = ROOT / "tests" / "fixtures" / "agents" / AGENTS_FILE
        result = load_agents(SourceCache(), str(path))
        self.assertEqual([row["agent"] for row in result.data], ["backend", "reviewer"])
        self.assertEqual(result.problems, [], "the committed sample contradicts the contract")

        facts = [fact("s%02d" % index) for index in range(MIN_SAMPLE)] + [
            fact("rev", agent="reviewer"),
            fact("own", origin="interactive", dispatch=None, join_kind=None,
                 confidence=0.0, agent="build"),
            fact("weak", join_kind="dir", confidence=0.5)]
        built = build_agents_block(result.data, {"sessions": facts, "warnings": []}, WINDOW)
        backend = agent_row(built)
        self.assertEqual(backend["sessions"], MIN_SAMPLE)
        self.assertEqual(backend["excluded"]["weak-join"], 1)
        self.assertEqual(backend["excluded"]["interactive"], 0,
                         "another agent's interactive session was charged to backend")
        # `reviewer` has one session: its one declared computable KPI is partial.
        reviewer = agent_row(built, name="reviewer")
        self.assertEqual(kpi(reviewer, "turns")["state"], PARTIAL)
        self.assertEqual(kpi(reviewer, "turns")["n"], 1)
        # The owner row is the interactive one, and it is not one of the agents.
        self.assertEqual(built["owner"]["sessions"], 1)
        self.assertNotIn(OWNER, [row["agent"] for row in built["agents"]])


class FigureTests(unittest.TestCase):
    """The two figures the design names, on the journal's own numbers."""

    def test_cost_per_merged_is_the_priced_merged_dispatches(self):
        facts = [fact("a", cost=20.0), fact("b", cost=30.0), fact("c", cost=40.0),
                 fact("d", cost=50.0), fact("e", cost=60.0),
                 fact("f", outcome="closed", cost=99.0)]
        row = agent_row(block(facts))
        self.assertEqual(row["merged"], 5)
        # 40 RUB per merged task over five merged dispatches.
        self.assertAlmostEqual(kpi(row, "cost_per_merged")["value"], 40.0, places=2)

    def test_an_unpriced_dispatch_leaves_the_average_and_is_counted(self):
        """`sum/merged` over the priced dispatches only (tp-10a r3).

        An unpriced dispatch is not a free one: counting it as `0.0` would drag
        the average from 40 to 20 and report the agent at half its cost. It is
        out of the sum **and** out of `n`, and its count is printed beside the
        figure so the shortened sample is visible.
        """
        priced = [fact("s%02d" % index, cost=40.0) for index in range(MIN_SAMPLE)]
        unpriced = [fact("u%02d" % index, cost=None) for index in range(3)]
        row = agent_row(block(priced + unpriced))
        cell = kpi(row, "cost_per_merged")
        self.assertEqual(cell["state"], "ok")
        self.assertAlmostEqual(cell["value"], 40.0, places=2,
                               msg="an unpriced dispatch entered the average")
        self.assertEqual(cell["n"], MIN_SAMPLE)
        self.assertEqual(cell["unpriced"], 3, "the unpriced count is not beside the KPI")
        self.assertEqual(row["unpriced"], 3)
        self.assertEqual(row["merged"], MIN_SAMPLE + 3, "the unpriced are still dispatches")

    def test_the_row_reports_coverage_over_every_dispatch_not_only_merged(self):
        """A dispatch that has not merged yet still carries (or lacks) its price.

        Live reading (22 Nov): five dispatches, none merged and none priced. The
        KPI's own sample is merged dispatches (here zero), but a row that printed
        `unpriced: 0` while all five carried no price would hide the coverage
        gap the count exists to show.
        """
        facts = [fact("s%02d" % index, cost=None, outcome=None) for index in range(3)]
        row = agent_row(block(facts))
        self.assertEqual(row["merged"], 0)
        self.assertEqual(row["dispatches"], 3)
        self.assertEqual(row["unpriced"], 3)
        self.assertIsNone(row["totalRub"])

    def test_a_sample_with_no_price_at_all_is_unpriced_and_not_partial(self):
        """Too few priced is `partial`; none priced is `unpriced`, with the count.

        The count is `n` on the row and in the cell's reason: a cell that
        printed `n: 2` would claim an average over two prices it does not have.
        """
        facts = [fact("u%02d" % index, cost=None) for index in range(2)]
        row = agent_row(block(facts))
        cell = kpi(row, "cost_per_merged")
        self.assertEqual(cell["state"], "unpriced")
        self.assertIsNone(cell["value"])
        self.assertEqual(cell["n"], 0)
        self.assertIn("2 merged dispatch(es), none priced", cell["reason"])
        self.assertEqual(row["unpriced"], 2)
        self.assertEqual(cell["word"], "unpriced")

    def test_turns_per_dispatch_is_the_p90_of_counted_sessions(self):
        facts = [fact("s%02d" % index, turns=10 + index) for index in range(MIN_SAMPLE)]
        row = agent_row(block(facts))
        self.assertEqual(kpi(row, "turns")["n"], MIN_SAMPLE)
        self.assertGreaterEqual(kpi(row, "turns")["value"], 10)

    def test_a_runtime_without_spans_cannot_answer_tool_error_rate(self):
        # `tool_errors` is only set by an adapter that read the spans.
        facts = [dict(fact("s%02d" % index), tool_errors=None, calls=None,
                      runtime="kiro") for index in range(MIN_SAMPLE)]
        cell = kpi(agent_row(block(facts)), "tool_error")
        self.assertEqual(cell["state"], PARTIAL)
        self.assertEqual(cell["n"], 0, "a metric with no spans claimed a sample")


class StateWordTests(unittest.TestCase):
    """The screen-side contract (tp-10a r3): one word per state, never shared."""

    def test_the_runtimes_gap_and_our_gap_are_two_states_with_two_words(self):
        """`not-in-runtime` and `not-captured` must not share a word.

        OpenCode holds `time.firstToken`, so its TTFT is *our* missing read
        (`not-captured`). A runtime nobody publishes a capability for is the
        runtime's gap (`not-runtime`). One word for both made a KPI we have not
        built yet read as a capability the runtime lacks.
        """
        opencode_only = dict(BACKEND, runtimes=["opencode"])
        backend = agent_row(block(enough(), agents=(opencode_only,)), name="backend")
        self.assertEqual(kpi(backend, "ttft")["state"], NOT_CAPTURED)
        self.assertEqual(kpi(backend, "ttft")["word"], "not captured yet")
        only_hermes = agent_row(block(enough(), agents=(HERMES,)), name="hermes")
        cell = kpi(only_hermes, "turns")
        self.assertEqual(cell["state"], NOT_IN_RUNTIME)
        self.assertEqual(cell["word"], "not in runtime")
        self.assertNotEqual(kpi(backend, "ttft")["word"], cell["word"],
                            "two states on one screen print one word")
        # Neither of them is a number, and neither is a sample defect.
        for other in (kpi(backend, "ttft"), cell):
            self.assertIsNone(other["value"])
            self.assertNotEqual(other["state"], PARTIAL)

    def test_kiro_alone_estimates_its_ttft_rather_than_missing_it(self):
        """Kiro publishes TTFT as an estimate, so its gap is `not-captured` too.

        It is not `not-runtime`: the runtime approximates the stamp. And it is
        not `estimated` as a state: there is no number yet to label.
        """
        kiro_only = dict(BACKEND, kpis=[BACKEND["kpis"][3]], runtimes=["kiro"])
        cell = kpi(agent_row(block(enough(), agents=(kiro_only,))), "ttft")
        self.assertEqual(cell["state"], NOT_CAPTURED)
        self.assertIsNone(cell["value"])

    def test_every_cell_carries_its_word(self):
        """The screen prints `word`, so a state without one cannot reach it."""
        row = agent_row(block(enough(MIN_SAMPLE - 1)))
        for cell in row["kpis"]:
            self.assertIn("word", cell, cell)
            self.assertTrue(cell["word"], cell)


if __name__ == "__main__":
    unittest.main(verbosity=2)
