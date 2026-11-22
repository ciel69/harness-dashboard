#!/usr/bin/env python3
"""Owner test for the judge's triggers, budget, calibration and refusals.

`.opencode/specs/telemetry-plane/tasks.md` task 14 (requirements 6.1-6.5,
design section 9):

    py -3 tests/test_judge.py

Seven cases, and each one is a rule the machinery can get wrong:

* every one of the six triggers fires on a fixture built to fire it, and stays
  quiet on a session built to fire nothing;
* a session fires several names at once, and a gap is not a zero - an unpriced
  session has no cost anomaly, a session with no tool calls has no error rate;
* the sample is reproducible for a seed, its size is exactly a tenth (rounded
  down), the input's order does not change the draw, and the quiet sessions are
  counted instead of dropped;
* spend over the budget disables the judge with a message naming the figure;
* 29 judgements leave the rubric uncalibrated and the verdict labelled; 30 do not;
* a self-assessment is refused, and the reason names which equality held;
* two verdicts under different `rubric_version` are two distinguishable rows;
* no module of `telemetry/` imports a transport - proven with `ast`, because a
  test that asserts a promise instead of the source is a wish.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import ast
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "harness" / "telemetry"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.telemetry import judge, triggers  # noqa: E402

# A session that fires every trigger, and one that fires none of them. The
# quiet fixture is not empty: it has a tool call, a price and a passed gate, so
# "quiet" is a measurement and not an absence the rules happen to skip.
LOUD = {
    "id": "opencode:loud", "runtime": "opencode", "origin": "dispatch", "role": "work",
    "model": "plusvibe/deepseek-v4.1-flash-1017", "agent": "backend",
    "gate_verdict": "CHANGES REQUESTED", "tool_calls": 10, "tool_errors": 3,
    "tool_repeat_max": 12, "interventions": 2, "error_class": "usage-limit",
}
QUIET = {
    "id": "opencode:quiet", "runtime": "opencode", "origin": "dispatch", "role": "work",
    "model": "plusvibe/deepseek-v4.1-flash-1017", "agent": "backend",
    "gate_verdict": "APPROVED", "tool_calls": 100, "tool_errors": 1,
    "tool_repeat_max": 3, "interventions": 0, "error_class": None, "cost_rub": 1.0,
}
# The cost anomaly is a *relative* rule: it needs a stratum with a p90, so it is
# tested over twenty priced dispatch sessions of one role, whose p90 is the 18th
# of their twenty prices, and one expensive session above it.
STRATUM = [dict(QUIET, id="opencode:s%02d" % i, cost_rub=float(i + 1))
           for i in range(20)]
EXPENSIVE = dict(QUIET, id="opencode:expensive", cost_rub=500.0)

    # A journal half with one `telemetry_meta` row, standing in for the writer.
class FakeJournal:
    def __init__(self, rows=None):
        self.rows = dict(rows or {})

    def read_cursor(self, conn, key):
        return self.rows.get(key)


class TriggerTests(unittest.TestCase):
    """Each of the six conditions, one fixture built to fire it."""

    def fired(self, fact, context=None):
        return triggers.evaluate(fact, context)

    def test_every_trigger_fires_on_its_own_fixture(self):
        """Requirement 6.1: six conditions, six names, each on its own row."""
        p90 = triggers.cost_thresholds(STRATUM + [EXPENSIVE])
        cases = {
            triggers.TRIGGER_GATE_FAILED: dict(QUIET, gate_verdict="CHANGES REQUESTED"),
            triggers.TRIGGER_TOOL_ERRORS: dict(QUIET, tool_calls=100, tool_errors=6),
            triggers.TRIGGER_TOOL_REPEAT: dict(QUIET, tool_repeat_max=11),
            triggers.TRIGGER_COST_ANOMALY: EXPENSIVE,
            triggers.TRIGGER_INTERVENTIONS: dict(QUIET, interventions=1),
            triggers.TRIGGER_USAGE_LIMIT: dict(QUIET, error_class="usage-limit"),
        }
        self.assertEqual(sorted(cases), sorted(triggers.TRIGGER_NAMES))
        for name, fact in cases.items():
            with self.subTest(name=name):
                self.assertEqual(sorted(self.fired(fact, {"p90": p90})), [name])

    def test_the_quiet_fixture_fires_nothing(self):
        """A session inside every limit is not sent to the judge."""
        self.assertEqual(self.fired(QUIET, {"p90": {}}), {})

    def test_the_loud_fixture_fires_every_name_at_once(self):
        """Requirement 6.1: the result is a set - a session may fire several."""
        p90 = triggers.cost_thresholds(STRATUM + [EXPENSIVE])
        loud = dict(LOUD, cost_rub=500.0)
        fired = self.fired(loud, {"p90": p90})
        self.assertEqual(sorted(fired), sorted(triggers.TRIGGER_NAMES))
        self.assertTrue(all(reason for reason in fired.values()), fired)

    def test_a_gap_is_not_a_zero(self):
        """M4: no tool calls, no price, no repeat count - nothing fires on nothing."""
        bare = {"id": "opencode:bare"}
        self.assertEqual(self.fired(bare, {"p90": {}}), {})
        # A rate exactly at the limit is not above it, and neither is a repeat of 10.
        edge = dict(QUIET, tool_calls=100, tool_errors=5, tool_repeat_max=10)
        self.assertEqual(self.fired(edge, {"p90": {}}), {})

    def test_cost_anomaly_needs_a_stratum_worth_a_p90(self):
        """Fewer than five priced sessions have no p90; a real one names its rank."""
        four = STRATUM[:4]
        self.assertEqual(triggers.cost_thresholds(four + [EXPENSIVE]), {})
        self.assertNotIn(triggers.TRIGGER_COST_ANOMALY,
                         self.fired(EXPENSIVE, {"p90": triggers.cost_thresholds(four)}))
        p90 = triggers.cost_thresholds(STRATUM + [EXPENSIVE])
        # Twenty-one prices 1..20 and 500: nearest rank 19 of 21 is 19.0, never
        # the max - a p90 that equals the maximum fires on nothing but itself.
        self.assertEqual(p90["role:work"], 19.0)
        self.assertIn(triggers.TRIGGER_COST_ANOMALY, self.fired(EXPENSIVE, {"p90": p90}))
        # The 20th of twenty is above 19.0, the 18th is not: the p90 is a rank,
        # not a synonym for "the expensive ones".
        self.assertIn(triggers.TRIGGER_COST_ANOMALY,
                      self.fired(STRATUM[-1], {"p90": p90}))
        self.assertNotIn(triggers.TRIGGER_COST_ANOMALY,
                         self.fired(STRATUM[16], {"p90": p90}))

    def test_an_interactive_session_is_priced_against_its_origin(self):
        """A dispatch uses its role, everything else its origin (design 9)."""
        rows = [dict(QUIET, id="i%02d" % i, origin="interactive", role=None,
                     cost_rub=float(i + 1)) for i in range(20)]
        expensive = dict(rows[0], id="i-large", cost_rub=90.0)
        p90 = triggers.cost_thresholds(rows + [expensive])
        self.assertIn("origin:interactive", p90)
        self.assertNotIn("role:work", p90)
        self.assertIn(triggers.TRIGGER_COST_ANOMALY,
                      self.fired(expensive, {"p90": p90}))


class SampleTests(unittest.TestCase):
    """The 10 % draw: reproducible, exact, order-free, and counted."""

    def quiet(self, count):
        return [dict(QUIET, id="opencode:q%02d" % i) for i in range(count)]

    def test_the_sample_is_reproducible_for_a_seed(self):
        """The same seed over the same rows is the same draw, twice."""
        first = triggers.select(self.quiet(40), seed=17)
        second = triggers.select(self.quiet(40), seed=17)
        self.assertEqual(first["sampled"], second["sampled"])
        self.assertEqual(first["sample_size"], 4)
        other = triggers.select(self.quiet(40), seed=18)
        self.assertEqual(other["sample_size"], 4)
        # Not an assertion on a specific name - that would pin the implementation,
        # not the rule - but different seeds must be able to differ.
        draws = {tuple(triggers.select(self.quiet(40), seed=s)["sampled"])
                 for s in range(20)}
        self.assertGreater(len(draws), 1)

    def test_the_sample_size_is_a_tenth_rounded_down(self):
        """Nine quiet sessions is zero, ten is one: a rouble is never rounded up."""
        self.assertEqual(triggers.select(self.quiet(9), seed=1)["sample_size"], 0)
        self.assertEqual(triggers.select(self.quiet(10), seed=1)["sample_size"], 1)
        self.assertEqual(triggers.select(self.quiet(100), seed=1)["sample_size"], 10)

    def test_the_input_order_does_not_change_the_draw(self):
        """The draw is over sorted ids, so a shuffled input lands on the same rows."""
        rows = self.quiet(30)
        straight = sorted(triggers.select(rows, seed=5)["sampled"])
        shuffled = list(rows)
        random.Random(99).shuffle(shuffled)
        self.assertEqual(triggers.select(shuffled, seed=5)["sampled"], straight)

    def test_untriggered_sessions_are_counted_not_dropped(self):
        """Every quiet session is in ``untriggered``; only the draw is in ``sampled``."""
        rows = [LOUD] + self.quiet(40)
        selected = triggers.select(rows, seed=3)
        self.assertEqual(selected["untriggered"], 40)
        self.assertEqual(selected["sample_size"], 4)
        self.assertEqual(len(selected["sampled"]), 4)
        self.assertEqual([item["session"] for item in selected["triggered"]],
                         ["opencode:loud"])
        # The sample never re-draws a session a trigger already named.
        self.assertNotIn("opencode:loud", selected["sampled"])

    def test_the_sample_covers_what_it_claims(self):
        """Every sampled id is a real quiet session, and the names are the fired ones."""
        rows = [LOUD] + self.quiet(40)
        selected = triggers.select(rows, seed=3)
        quiet_ids = {row["id"] for row in self.quiet(40)}
        self.assertTrue(set(selected["sampled"]) <= quiet_ids, selected["sampled"])
        # LOUD carries no price, so the stratum it is in has no p90 to cross and
        # the cost rule is the one trigger it cannot fire: a gap is not a zero.
        self.assertEqual(selected["names"],
                         sorted(set(triggers.TRIGGER_NAMES) - {triggers.TRIGGER_COST_ANOMALY}))


class BudgetTests(unittest.TestCase):
    """The 100 RUB monthly ceiling, and the loud stop when it is reached."""

    def test_over_budget_disables_with_the_figure(self):
        """Requirement 6.3: 100.01 RUB spent stops the judge and says so."""
        journal = FakeJournal({judge.spend_key("2026-11"): "100.01"})
        state = judge.gate("2026-11", {"journal": journal, "conn": object()})
        self.assertTrue(state["disabled"])
        self.assertIn("100.01", state["reason"])
        self.assertIn("100", state["reason"])
        self.assertEqual(state["remaining"], 0.0)
        # The fixed message is the one a screen prints, with the same figure.
        self.assertEqual(
            state["message"],
            "judge disabled: 100.01 RUB spent in 2026-11, monthly budget 100 RUB")

    def test_exactly_at_the_budget_is_disabled_too(self):
        """The ceiling is a ceiling: the run that would pass it never starts."""
        journal = FakeJournal({judge.spend_key("2026-11"): "100"})
        state = judge.gate("2026-11", {"journal": journal, "conn": object()})
        self.assertTrue(state["disabled"])
        self.assertIn("100.00 RUB spent", state["reason"])

    def test_under_budget_stays_enabled(self):
        """99.99 RUB is under the ceiling, and the message still names the figure."""
        journal = FakeJournal({judge.spend_key("2026-11"): "99.99"})
        state = judge.gate("2026-11", {"journal": journal, "conn": object()})
        self.assertFalse(state["disabled"])
        self.assertIsNone(state["reason"])
        self.assertAlmostEqual(state["remaining"], 0.01)

    def test_the_budget_is_per_month(self):
        """A full October does not disable November."""
        journal = FakeJournal({judge.spend_key("2026-10"): "100"})
        self.assertFalse(judge.gate("2026-11", {"journal": journal, "conn": object()})
                         ["disabled"])
        self.assertEqual(judge.month_of("2026-11-22T10:00:00Z"), "2026-11")


class CalibrationTests(unittest.TestCase):
    """29 judgements is uncalibrated, 30 is calibrated."""

    def verdict(self, count):
        return judge.prepare(QUIET, "ok", 4, "quote", judge_model="judge-model",
                             judge_agent="judge", calibrated_count=count)

    def test_twenty_nine_marks_the_verdict_uncalibrated(self):
        """Requirement 6.4: below 30 the verdict is stored, and labelled."""
        made = self.verdict(29)
        self.assertTrue(made["ok"])
        self.assertTrue(made["uncalibrated"])
        self.assertFalse(made["calibrated"])

    def test_thirty_is_calibrated(self):
        """At 30 the rubric counts in a KPI, so the verdict carries no label."""
        made = self.verdict(30)
        self.assertFalse(made["uncalibrated"])
        self.assertTrue(made["calibrated"])

    def test_calibration_is_a_named_threshold(self):
        """The number is the design's, exposed where a screen can quote it."""
        self.assertEqual(judge.CALIBRATION_SESSIONS, 30)
        self.assertEqual(judge.calibration(29), {"calibrated": False, "count": 29,
                                                 "threshold": 30})
        self.assertEqual(judge.calibration(0)["threshold"], 30)


class RefusalTests(unittest.TestCase):
    """P7: an agent never judges its own work, and the reason names why."""

    def test_the_same_model_is_refused(self):
        """The judge's own model is refused, and the reason says so."""
        made = judge.prepare(LOUD, "ok", 4, "quote",
                             judge_model=LOUD["model"], judge_agent="judge")
        self.assertFalse(made["ok"])
        self.assertIn("own model", made["refused"])
        self.assertIn(LOUD["model"], made["refused"])
        self.assertNotIn("id", made)  # a refusal is not a row

    def test_the_same_agent_is_refused(self):
        """The judge's own agent is refused even under another model."""
        made = judge.prepare(LOUD, "ok", 4, "quote",
                             judge_model="another-model", judge_agent=LOUD["agent"])
        self.assertFalse(made["ok"])
        self.assertIn("own agent", made["refused"])
        self.assertIn(LOUD["agent"], made["refused"])

    def test_the_comparison_is_normalised(self):
        """A provider prefix is not a different model: `x/m` is still `m`."""
        session = dict(QUIET, model="plusvibe/deepseek-flash")
        made = judge.prepare(session, "ok", 4, "quote",
                             judge_model="deepseek-flash", judge_agent="judge")
        # The last path segment is the model; a provider prefix is not a different one.
        self.assertFalse(made["ok"])
        self.assertIn("own model", made["refused"])

    def test_an_unknown_judge_identity_is_refused(self):
        """"I cannot tell" is not "it is safe": no model or agent, no judgement."""
        made = judge.prepare(QUIET, "ok", 4, "quote", judge_model=None,
                             judge_agent="judge")
        self.assertFalse(made["ok"])
        self.assertIn("unknown", made["refused"])

    def test_a_different_model_and_agent_is_allowed(self):
        """The common case: another model, another agent, a real verdict."""
        made = judge.prepare(QUIET, "ok", 4, "quote", judge_model="judge-model",
                             judge_agent="judge", calibrated_count=30)
        self.assertTrue(made["ok"])
        self.assertIsNone(judge.refusal(QUIET, "judge-model", "judge"))


class RubricVersionTests(unittest.TestCase):
    """Two rubrics are two rows, never one overwriting the other."""

    def test_different_versions_are_distinguishable(self):
        """Requirement 6.2: the stored shape carries `rubric` and `rubric_version`."""
        one = judge.prepare(QUIET, "ok", 4, "q1", rubric="session-1-5", version="v1",
                            judge_model="judge-model", judge_agent="judge")
        two = judge.prepare(QUIET, "ok", 4.5, "q2", rubric="session-1-5", version="v2",
                            judge_model="judge-model", judge_agent="judge")
        self.assertEqual(one["session_id"], two["session_id"])
        self.assertNotEqual(one["id"], two["id"])
        self.assertEqual((one["rubric_version"], two["rubric_version"]), ("v1", "v2"))
        self.assertIn("@v1", one["id"])
        self.assertIn("@v2", two["id"])

    def test_the_cost_is_not_predicted(self):
        """`cost_rub` is the run's own answer, so a prepared verdict carries null."""
        made = judge.prepare(QUIET, "ok", 4, "quote", judge_model="judge-model",
                             judge_agent="judge")
        self.assertIsNone(made["cost_rub"])


class NoTransportTests(unittest.TestCase):
    """No module of `telemetry/` may import a transport: a test spends nothing."""

    TRANSPORTS = frozenset({"http", "urllib", "socket", "ssl", "requests", "httpx",
                            "aiohttp", "subprocess", "urllib3"})

    def imports_of(self, path):
        """Every imported top-level module name in one source file."""
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names.add(node.module.split(".")[0])
        return names

    def test_the_two_new_modules_import_no_transport(self):
        """The judge and the triggers are pure: a unit test cannot reach the net."""
        for name in ("triggers.py", "judge.py"):
            with self.subTest(module=name):
                found = self.imports_of(PACKAGE / name)
                self.assertEqual(found & self.TRANSPORTS, set(), found)

    def test_no_module_of_the_layer_imports_a_transport(self):
        """The whole layer, not only the two files this task added."""
        offenders = {}
        for path in sorted(PACKAGE.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            hit = self.imports_of(path) & self.TRANSPORTS
            if hit:
                offenders[path.name] = sorted(hit)
        self.assertEqual(offenders, {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
