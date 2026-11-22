#!/usr/bin/env python3
"""Owner test for `summary.efficiency`: one row per `(project, agent)` (tp-11).

    py -3 tests/test_efficiency_group.py

`.opencode/specs/telemetry-plane` task 11. The day buckets already score a day in
`views/activity_buckets.py`; this block asks the same question with the group
key `(project, agent)` and **must reuse** `bucket_efficiency`, not restate the
five frictions - two definitions of "efficiency" would drift within a month.

What each case pins:

* five tasks get a score; four get `effScore: null` with their own count;
* one agent in two projects has one pooled row: the pooled rate, not the mean
  of the two project rates (requirement 9.4), and the floor is read off the pool;
* a group that merged nothing gets `rubPerMerge: null`, never zero;
* the two sums in the brief are equal on a fixture with several projects and
  agents - `sum(agents) == the project` and `sum(projects) == the harness`;
* `efficiencyRatio` is `null` when either share is zero, never a division error;
* the owner never appears in an agent group.

Every case is hermetic: the facts and journal rows are dicts written here, and
no store, ledger or network is touched. Stdlib only.
"""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.views.activity_buckets import MIN_WORK_SAMPLE, bucket_efficiency  # noqa: E402
from harness.views.agents_vocab import OWNER  # noqa: E402
from harness.views.efficiency import VERSION, build_efficiency_block  # noqa: E402
from harness.util.numbers import round4  # noqa: E402

WINDOW = {"from": "2026-11-01", "to": "2026-11-30"}


def fact(session, project="alpha", agent="backend", origin="dispatch", dispatch="d-1",
         join_kind="session-id", confidence=1.0, outcome="merged", cost=10.0,
         cost_kind=None, fixed=0, continuations=0, violations=(),
         work_minutes=10.0, gate_minutes=10.0, day="2026-11-10"):
    """One session fact plus the frictions `bucket_efficiency` reads.

    The shape is `read_session_facts`'s own, with the journal's friction fields
    added where a case wants them (`fixRounds`, `continuations`, `violationKinds`,
    `workMinutesMax`, `minutesToFirstGate`), so a row is built the way the real
    snapshot builds it instead of one shape per test.

    The money is the producer's own two keys and nothing else: `cost_rub` and
    `cost_kind` (`sources/sessions.py`, telemetry-plane 3.1). `cost=None` is an
    unpriced fact - both keys `None`, as `priced_only` writes it - and never an
    invented `costReported`/`costRub` pair, which no producer emits.
    """
    if cost_kind is None:
        cost_kind = "measured" if cost is not None else None
    return {
        "id": "opencode:%s" % session, "session_id": session, "runtime": "opencode",
        "repo": project, "agent": agent, "origin": origin,
        "dispatch_id": dispatch if origin == "dispatch" else None,
        "join_kind": join_kind, "join_confidence": confidence,
        "outcome": outcome, "cost_rub": cost, "cost_kind": cost_kind,
        "fixRounds": fixed, "continuations": continuations,
        "violationKinds": list(violations), "workMinutesMax": work_minutes,
        "minutesToFirstGate": gate_minutes,
        "started_at": "%sT10:00:00Z" % day,
    }


def block(facts, rows=()):
    """The block for one fact list and one journal-row list."""
    return build_efficiency_block({"sessions": list(facts), "warnings": []},
                                  rows, WINDOW)


def group(result, agent, project=None):
    """One agent row out of the block, by agent and (optionally) project."""
    for row in result["agents"]:
        if row["agent"] == agent and (project is None or row["project"] == project):
            return row
    raise AssertionError("no row %r/%r in %r"
                         % (agent, project, [(r["project"], r["agent"])
                                             for r in result["agents"]]))


def enough(n=MIN_WORK_SAMPLE, **overrides):
    """`n` dispatch facts in one group, with `overrides` applied to each."""
    return [fact("s%03d" % index, **overrides) for index in range(n)]


class ScoreTests(unittest.TestCase):
    """The floor of the sample: five scores, four says so and prints its count."""

    def test_five_tasks_get_a_score(self):
        row = group(block(enough(MIN_WORK_SAMPLE)), "backend")
        self.assertIsInstance(row["effScore"], (int, float))
        self.assertEqual(row["tasks"], MIN_WORK_SAMPLE)
        self.assertTrue(row["effFactors"], "a score with no factor list cannot be read")

    def test_four_tasks_get_null_and_their_count(self):
        row = group(block(enough(MIN_WORK_SAMPLE - 1)), "backend")
        self.assertIsNone(row["effScore"], "a score was computed off four tasks")
        self.assertEqual(row["tasks"], MIN_WORK_SAMPLE - 1)
        self.assertEqual(row["effSample"]["tasks"], MIN_WORK_SAMPLE - 1)
        self.assertEqual(row["effSample"]["needed"], MIN_WORK_SAMPLE)

    def test_the_score_is_the_reused_bucket_efficiency(self):
        """The one definition test: the row's score equals `bucket_efficiency`'s.

        The block must not own a second implementation of the five frictions.
        Rebuilding the bucket here by hand and asking the same function must give
        the same number and the same factors; a drifted copy fails.
        """
        from harness.views.efficiency import _fill, _fresh_bucket
        facts = enough(MIN_WORK_SAMPLE, fixed=1, work_minutes=45.0)
        bucket = _fresh_bucket()
        for row in facts:
            _fill(bucket, row)
        score, factors = bucket_efficiency(bucket)
        row = group(block(facts), "backend")
        self.assertEqual(row["effScore"], score)
        self.assertEqual(row["effFactors"], factors)

    def test_a_facts_cost_reaches_the_bucket_not_only_the_group(self):
        """The seam: one fact's `cost_rub` is a price for the bucket too.

        A fact speaks `cost_rub` + `cost_kind`; `add_bucket_cost` reads
        `costRub` + `costReported`. Before the normalisation the bucket's
        counters stayed at zero while the group total priced the same row -
        the drift the module docstring says it exists to prevent. Priced and
        unpriced rows are both checked, because a mapping that priced
        everything would hide the same bug from the other side.
        """
        from harness.views.efficiency import _fill, _fresh_bucket
        priced = _fresh_bucket()
        _fill(priced, fact("p", cost=2.5))
        self.assertEqual(priced["priced"], 1, "a priced fact never reached the bucket")
        self.assertAlmostEqual(priced["cost"], 2.5, places=4)
        covered = _fresh_bucket()
        _fill(covered, fact("c", cost=2.5, cost_kind="covered-by-residual"))
        self.assertEqual(covered["priced"], 0,
                         "a fact inside the provider invoice was counted as a price")
        self.assertEqual(covered["total"], 1, "the unpriced fact was dropped, not priced")


class RubPerMergeTests(unittest.TestCase):
    """A group that merged nothing is `null`, not zero; unpriced is labelled."""

    def test_a_group_with_no_merges_gets_null(self):
        facts = [fact("c%d" % index, outcome="closed") for index in range(MIN_WORK_SAMPLE)]
        row = group(block(facts), "backend")
        self.assertIsNone(row["rubPerMerge"], "a merge-less group printed a price")
        self.assertEqual(row["merged"], 0)

    def test_an_unpriced_group_keeps_null_with_its_label(self):
        facts = enough(MIN_WORK_SAMPLE, cost=None)
        row = group(block(facts), "backend")
        self.assertIsNone(row["rubPerMerge"])
        self.assertEqual(row["rubPerMergeKind"], "unpriced")
        self.assertIsNone(row["spendRub"])

    def test_a_measured_group_divides_by_its_merges(self):
        facts = [fact("a", cost=40.0), fact("b", cost=60.0), fact("c", cost=20.0),
                 fact("d", cost=0.0, outcome="closed", cost_kind="unknown")]
        row = group(block(facts), "backend")
        self.assertEqual(row["merged"], 3)
        self.assertAlmostEqual(row["rubPerMerge"], 40.0, places=4)
        # 120.0 over three merges. The fourth row is a rubric zero the money
        # read left unpriced (`cost_kind = unknown`, as `priced_only` writes a
        # dispatch it cannot price). `kind_of` asks `costReported > 0` of every
        # row, and this one now maps to `costReported = 0` instead of the old
        # fixture's invented `costReported = 60`, so the group is honestly
        # `estimate`, not `measured`.
        self.assertEqual(row["rubPerMergeKind"], "estimate")


class PooledAgentTests(unittest.TestCase):
    """Requirement 9.4: an agent in several projects is one pooled row, not a mean."""

    def pooled(self):
        """`backend` in alpha and beta, built so pooled and mean-of-rates differ.

        alpha: three merges at 60.0 each -> its rate is 60.0.
        beta:  one merge at 9.0            -> its rate is 9.0.
        The mean of the two rates is 34.5; the pooled rate is 189.0 / 4 = 47.25.
        A mean-of-rates implementation prints 34.5 and fails.
        """
        facts = ([fact("a%d" % i, project="alpha", agent="backend", cost=60.0)
                  for i in range(3)]
                 + [fact("b%d" % i, project="beta", agent="backend", cost=9.0)
                    for i in range(1)])
        return block(facts)

    def test_one_agent_has_one_pooled_row(self):
        result = self.pooled()
        backend = [row for row in result["agents"] if row["agent"] == "backend"]
        self.assertEqual(len(backend), 1, "an agent in two projects printed two rows")
        self.assertIsNone(backend[0]["project"], "a pooled row carries no single project")
        self.assertEqual(backend[0]["tasks"], 4)

    def test_the_rate_is_pooled_not_the_mean_of_project_rates(self):
        facts = self.pooled()
        pooled = group(facts, "backend")["rubPerMerge"]
        alpha = next(entry for entry in facts["projects"]
                     if entry["project"] == "alpha")
        beta = next(entry for entry in facts["projects"]
                    if entry["project"] == "beta")
        alpha_rate = alpha["spendRub"] / alpha["merged"]
        beta_rate = beta["spendRub"] / beta["merged"]
        mean_of_rates = round4((alpha_rate + beta_rate) / 2.0)
        self.assertAlmostEqual(alpha_rate, 60.0, places=4)
        self.assertAlmostEqual(beta_rate, 9.0, places=4)
        self.assertAlmostEqual(pooled, 47.25, places=4,
                               msg="the pooled rate is 189.0 rub over 4 merges")
        self.assertNotAlmostEqual(pooled, mean_of_rates, places=4,
                                  msg="the pooled rate equalled the mean of the "
                                      "two rates (%.4f) - the fixture cannot tell "
                                      "pooling from averaging" % mean_of_rates)
        self.assertEqual(mean_of_rates, 34.5)

    def test_the_floor_is_read_off_the_pool_and_can_be_already_met(self):
        """Projects under the floor pool into a sample that scores.

        alpha has three rows, beta one - neither project reaches
        `MIN_WORK_SAMPLE` on its own, but the agent's pool of four is scored by
        `bucket_efficiency` all the same and only the four-row floor decides.
        The next case pins the four-row side: the pool of four is `null`.
        """
        under = ([fact("a%d" % i, project="alpha", agent="backend", cost=10.0)
                  for i in range(MIN_WORK_SAMPLE - 2)]
                 + [fact("b%d" % i, project="beta", agent="backend", cost=10.0)
                    for i in range(1)])
        row = group(block(under), "backend")
        self.assertIsNone(row["effScore"], "a score was computed off a thin pool")
        self.assertEqual(row["tasks"], MIN_WORK_SAMPLE - 1)
        self.assertEqual(row["effSample"], {"tasks": MIN_WORK_SAMPLE - 1,
                                            "needed": MIN_WORK_SAMPLE})
        at_floor = under + [fact("c0", project="gamma", agent="backend", cost=10.0)]
        qualifying = group(block(at_floor), "backend")
        self.assertIsInstance(qualifying["effScore"], (int, float),
                              "a pool of five must score across three projects")
        self.assertEqual(qualifying["effSample"], {"tasks": MIN_WORK_SAMPLE,
                                                   "needed": MIN_WORK_SAMPLE})

    def test_the_project_agents_split_sums_to_the_project(self):
        result = self.pooled()
        placed = sum(member["spendRub"] or 0.0
                     for entry in result["projects"]
                     for member in entry["agents"])
        self.assertAlmostEqual(placed, result["total"]["spendRub"], places=4,
                               msg="Σ over projects[].agents != the harness total")


class InvariantTests(unittest.TestCase):
    """The two sums of the brief, on a fixture with several projects and agents."""

    def fixture(self):
        facts = (enough(MIN_WORK_SAMPLE, project="alpha", agent="backend", cost=10.0)
                 + [fact("a-r%d" % i, project="alpha", agent="reviewer", cost=4.0)
                    for i in range(MIN_WORK_SAMPLE)]
                 + [fact("b-b%d" % i, project="beta", agent="backend", cost=7.0)
                    for i in range(MIN_WORK_SAMPLE)]
                 + [fact("b-u%d" % i, project="beta", agent="ui-polisher", cost=3.0)
                    for i in range(MIN_WORK_SAMPLE - 2)]
                 + [fact("o-%d" % i, origin="interactive", project="alpha",
                         agent="build", cost=2.0) for i in range(3)])
        return block(facts)

    def test_the_projects_sum_to_the_harness_total(self):
        result = self.fixture()
        placed = sum(entry["spendRub"] or 0.0 for entry in result["projects"])
        self.assertAlmostEqual(placed, result["total"]["spendRub"], places=4,
                              msg="Σ over projects != the harness total")
        self.assertEqual(result["residual"], 0.0)

    def test_the_agents_and_the_other_row_sum_to_the_harness_total(self):
        result = self.fixture()
        placed = sum(row["spendRub"] or 0.0 for row in result["agents"])
        placed += result["other"]["spendRub"] or 0.0
        self.assertAlmostEqual(placed, result["total"]["spendRub"], places=4,
                              msg="Σ over agents + other != the harness total")

    def test_the_agents_of_one_project_sum_to_it(self):
        result = self.fixture()
        alpha = next(entry for entry in result["projects"]
                     if entry["project"] == "alpha")
        # The `(project, agent)` split is `projects[].agents` - the pooled
        # `agents` axis cannot carry a single project. The owner is not an agent
        # group, so alpha's own row is the agents' sum plus the remainder the
        # block names in `other`. Both are derived from the grouping, never from
        # a literal: retuning the owner's cost moves `other` and the assertion
        # follows it.
        facts_spend = sum(member["spendRub"] or 0.0 for member in alpha["agents"])
        self.assertEqual({member["agent"] for member in alpha["agents"]},
                         {"backend", "reviewer"},
                         "the fixture's agent grouping changed")
        remainder = result["other"]["spendRub"]
        self.assertEqual(remainder, 6.0,
                         "three owner sessions at 2.0 each: 3 x 2.0 = 6.0")
        self.assertAlmostEqual(facts_spend + remainder, alpha["spendRub"],
                               places=4,
                               msg="Σ over alpha's agents + its owner != alpha")

    def test_a_penny_that_cannot_be_placed_is_named(self):
        """A real sub-kopeck: the residual carries what the rounded rows cannot place.

        `_residual` is *defined* as `grand - sum(projects)`, so asserting only
        `placed + residual == total` restates the definition and cannot fail,
        and `residual is not None` is always true (`0.0` is a number). This
        case pins a residual that is neither.

        One project, two agents, five rows each at `0.0000105` and `0.0000175`.
        Each agent's five rows `round4` to `0.0001`, so two agents place
        `0.0002`. The project row is the same ten rows in one bucket; their
        float sum lands just under `0.00015`, so `round4` gives it `0.0001`.
        The grand total is the sum of the two agent groups, `0.0002`. The
        project axis therefore places `0.0001` against a `0.0002` total and
        names the missing penny: `0.0002 - 0.0001 = 0.0001`.
        """
        facts = ([fact("x%d" % i, project="p", agent="alpha", cost=0.0000105)
                  for i in range(MIN_WORK_SAMPLE)]
                 + [fact("y%d" % i, project="p", agent="beta", cost=0.0000175)
                    for i in range(MIN_WORK_SAMPLE)])
        result = block(facts)
        per_project = [entry["spendRub"] for entry in result["projects"]]
        self.assertEqual(per_project, [0.0001],
                         "the ten rows in one project bucket round4 to 0.0001")
        placed = sum(per_project)
        self.assertEqual(result["total"]["spendRub"], 0.0002,
                         "0.0001 + 0.0001, the two agent groups")
        self.assertEqual(result["residual"], round4(result["total"]["spendRub"] - placed),
                         "the residual must be the total minus the placed rows")
        self.assertEqual(result["residual"], 0.0001,
                         "0.0002 total against 0.0001 in projects")
        self.assertEqual(result["shares"]["sumRub"], round4(placed),
                         "`shares.sumRub` is the placed sum, not the grand total")


class RatioTests(unittest.TestCase):
    """`efficiencyRatio` is null on a zero denominator, never infinity or `ZeroDivisionError`."""

    def test_a_zero_spend_share_gives_null(self):
        # One agent, wholly unpriced: its pooled row spent nothing it can name,
        # so the spend share is `null` and the ratio with it. Its five rows still
        # count, so the tasks are the pool's own and none are lost.
        row = group(block(enough(MIN_WORK_SAMPLE, cost=None)), "backend")
        self.assertEqual(row["rubKind"], "unpriced")
        self.assertEqual(row["tasks"], MIN_WORK_SAMPLE)
        self.assertIsNone(row["spendShare"])
        self.assertIsNone(row["efficiencyRatio"])

    def test_a_project_split_carries_the_unpriced_project(self):
        """The pooled row prices what it can; the per-project split names the rest.

        `backend` in alpha is unpriced and in beta is measured. The pooled row
        sums both and labels itself `estimate` (one unpriced group inside it);
        alpha's own entry in `projects[].agents` stays `unpriced`, so the split
        never launders an unpriced project into money.
        """
        facts = (enough(MIN_WORK_SAMPLE, project="alpha", agent="backend", cost=None)
                 + [fact("z%d" % i, project="beta", agent="backend", cost=9.0)
                    for i in range(MIN_WORK_SAMPLE)])
        result = block(facts)
        alpha = next(member for member in
                     next(entry for entry in result["projects"]
                          if entry["project"] == "alpha")["agents"]
                     if member["agent"] == "backend")
        self.assertEqual(alpha["rubKind"], "unpriced")
        self.assertIsNone(alpha["spendRub"])
        self.assertEqual(group(result, "backend")["rubKind"], "estimate")

    def test_a_zero_merge_share_gives_null_not_infinity(self):
        # Two agents, one of whom never merges: its *pooled* row has no merge to
        # speak of, so its share is 0.0 and the ratio is `null`. A single agent
        # cannot show this - pooling it with its own second project would give it
        # merges again - so the two agents are the fixture.
        facts = [fact("c%d" % i, agent="reviewer", outcome="closed")
                 for i in range(MIN_WORK_SAMPLE)]
        facts += enough(MIN_WORK_SAMPLE, project="beta", agent="backend")
        row = group(block(facts), "reviewer")
        self.assertEqual(row["mergeShare"], 0.0)
        self.assertIsNone(row.get("efficiencyRatio"),
                          "a ratio over a zero share was printed")
        self.assertFalse(any(isinstance(value, float) and math.isinf(value)
                             for value in row.values()))

    def test_an_empty_block_has_no_ratio_at_all(self):
        result = block([])
        self.assertIsNone(result["other"]["efficiencyRatio"])
        self.assertEqual(result["agents"], [])

    def test_a_real_ratio_is_the_quotient_of_the_shares(self):
        facts = enough(MIN_WORK_SAMPLE, outcome="merged")
        result = block(facts)
        row = group(result, "backend")
        self.assertAlmostEqual(row["efficiencyRatio"],
                               round(row["mergeShare"] / row["spendShare"], 4), places=4)


class OwnerTests(unittest.TestCase):
    """The owner is its own row and never inside an agent group."""

    def test_the_owner_never_appears_in_an_agent_group(self):
        facts = (enough(MIN_WORK_SAMPLE)
                 + [fact("o%d" % i, origin="interactive", dispatch=None,
                         join_kind=None, confidence=0.0, cost=500.0)
                    for i in range(5)])
        result = block(facts)
        self.assertNotIn(OWNER, [row["agent"] for row in result["agents"]])
        self.assertEqual(result["other"]["agent"], OWNER)
        self.assertEqual(result["other"]["tasks"], 5)

    def test_the_owner_does_not_move_an_agents_rubles(self):
        alone = group(block(enough(MIN_WORK_SAMPLE)), "backend")
        with_owner = group(block(enough(MIN_WORK_SAMPLE)
                                 + [fact("o%d" % i, origin="interactive", dispatch=None,
                                         join_kind=None, confidence=0.0, cost=900.0)
                                    for i in range(5)]), "backend")
        for field in ("tasks", "merged", "spendRub", "effScore"):
            self.assertEqual(with_owner[field], alone[field],
                             "the owner's sessions moved an agent's %s" % field)

    def test_a_weak_join_is_not_an_agent(self):
        facts = enough(MIN_WORK_SAMPLE) + [
            fact("w", agent="backend", join_kind="dir", confidence=0.5)]
        result = block(facts)
        self.assertEqual(group(result, "backend")["tasks"], MIN_WORK_SAMPLE)
        self.assertEqual(result["other"]["tasks"], 1)


class VersionTests(unittest.TestCase):
    """`v1` rides on the block itself and on every sub-block a reader caches."""

    def test_the_block_carries_the_version(self):
        result = block(enough(MIN_WORK_SAMPLE))
        self.assertEqual(result["version"], VERSION)
        self.assertEqual(result["samples"]["version"], VERSION)

    def test_the_version_is_v1(self):
        self.assertEqual(VERSION, "v1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
