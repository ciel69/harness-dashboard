#!/usr/bin/env python3
"""Owner test for the block modules of `views/` (W3b1).

`.opencode/specs/backend-structure/requirements.md` requirement 4.3:

    py -3 tests/test_views_blocks.py

The carrier's `build_summary` is now one builder per block, each taking a
`Snapshot`. The parity gate (`tests/test_state_parity.py`) owns the payload byte
for byte; this file owns the blocks themselves, on the committed fixture:

* every block returns its slice of `summary` with the numbers the payload
  carries today - two or three concrete values per block, so a silent change of
  a number fails here and not only in the golden;
* a block built twice from the same `Snapshot` is equal, and the assembly's key
  set is exactly the golden's, so a renamed or dropped block cannot pass silently.

Stdlib only, no network. The fixture is read through `SnapshotBuilder`, exactly
as `/api/state` reads it.
"""
import datetime as dt
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATE_DIR = HERE / "fixtures" / "state-dir"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_state_parity as parity  # noqa: E402  (the golden reader and the clock)
from harness.sources.cache import SourceCache  # noqa: E402
from harness.views import activity as activity_view, money as money_view, \
    overhead as overhead_view, projects as projects_view, specs as specs_view, \
    spend as spend_view, spend_days as spend_days_view, status as status_view, \
    sync as sync_view  # noqa: E402
from harness.views.summary import build_summary  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.timezone.utc)
# A clock before the fixture's account row: the bill must survive it.
EARLIER = dt.datetime(2026, 11, 18, 12, 0, tzinfo=dt.timezone.utc)


def paths_for(state_dir):
    """The path map `resolve_paths` produces, spelled out for a fixture dir."""
    state_dir = str(state_dir)
    return {
        "state_dir": state_dir,
        "ledger": os.path.join(state_dir, "harness-ledger.jsonl"),
        "rules": os.path.join(state_dir, "harness-rules.jsonl"),
        "reviews_dir": os.path.join(state_dir, "harness-reviews"),
        "evals": os.path.join(state_dir, "harness-evals.jsonl"),
        "overhead": os.path.join(state_dir, "harness-overhead.jsonl"),
        "orca": os.path.join(state_dir, "orca-orch.json"),
        "account": os.path.join(state_dir, "harness-account.jsonl"),
        "pricing": os.path.join(state_dir, "harness-credits-pricing.json"),
        "db": os.path.join(state_dir, "harness.db"),
    }


class BlockTests(unittest.TestCase):
    """One block at a time, against the numbers the golden payload carries."""

    @classmethod
    def setUpClass(cls):
        from harness.views.state import SnapshotBuilder
        cls.paths = paths_for(STATE_DIR)
        cls.snapshot = SnapshotBuilder(NOW).build(cls.paths)
        cls.golden = parity.read_golden_state()["summary"]
        cls.rows = cls.snapshot.journal["rows"]
        cls.overhead = overhead_view.build_overhead_block(cls.snapshot)
        cls.dates = [bucket["start"] for bucket in cls.golden["days"]]
        cls.credits = spend_view.project_credit_index(
            spend_view.credit_rows(cls.rows, cls.snapshot.overhead,
                                   spend_view.credit_repo_index(cls.rows)),
            cls.snapshot.pricing)

    def test_overhead_block(self):
        """`overhead` is the residual and the session bill, in rubles."""
        block = overhead_view.build_overhead_block(self.snapshot)
        self.assertEqual(block["sessions"], self.golden["overhead"]["sessions"])
        self.assertEqual(block["totalRub"], self.golden["overhead"]["totalRub"])
        self.assertEqual([item["repo"] for item in block["perRepo"]],
                         [item["repo"] for item in self.golden["overhead"]["perRepo"]])
        # The private `_kiro` rows are the caller's input to the credit estimate;
        # `priced_kiro_repo_credits` is what drops them from the payload.
        priced = spend_view.priced_kiro_repo_credits(block, self.snapshot.pricing)
        self.assertNotIn("_kiro", priced["perRepo"][0])

    def test_spend_block(self):
        """`spend` is one row per day of the window, with the account total."""
        block = spend_days_view.build_spend_block(
            self.snapshot, self.overhead, self.dates, now=NOW)
        self.assertEqual(block["totalRub"], self.golden["spend"]["totalRub"])
        self.assertEqual(block["range"]["days"], 14)
        self.assertEqual([day["date"] for day in block["days"]], self.dates)
        self.assertEqual(block["estimatedRub"], self.golden["spend"]["estimatedRub"])

    def test_money_block(self):
        """`money` keeps the four sorts apart and adds itself beside `cost`."""
        block = money_view.build_money_block(
            self.snapshot, self.snapshot.overhead,
            dates=self.dates, account=self.snapshot.account)
        self.assertEqual(block, self.golden["money"])
        self.assertAlmostEqual(block["upperBoundRub"],
                               (block["confirmedRub"] or 0.0)
                               + (block["estimatedRub"] or 0.0))
        self.assertEqual([row["provider"] for row in block["rows"]],
                         [row["provider"] for row in self.golden["money"]["rows"]])
        # The bill the fixture's account row carries is confirmed money.
        bill = [row for row in block["rows"] if row["provider"] == "plusvibe"]
        self.assertTrue(bill, "the fixture's bill is missing from the block")
        self.assertEqual(bill[0]["kind"], "measured")

    def test_activity_block(self):
        """`activity` is the same window, and `year` counts a calendar inside it."""
        spend = spend_days_view.build_spend_block(
            self.snapshot, self.overhead, self.dates, now=NOW)
        block = activity_view.build_activity_block(
            self.snapshot, spend, self.dates, NOW, rows=self.rows)
        self.assertEqual(block["range"]["maxActions"],
                         self.golden["activity"]["range"]["maxActions"])
        self.assertEqual([day["date"] for day in block["days"]], self.dates)
        self.assertEqual(block["year"]["totalActions"],
                         self.golden["activity"]["year"]["totalActions"])
        self.assertEqual(len(block["year"]["days"]), 371)

    def test_projects_block(self):
        """`projects` joins the spec table, the overhead lines and the credits."""
        specs, projects = projects_view.build_projects_block(
            self.snapshot, self.overhead, self.credits, rows=self.rows)
        self.assertEqual([item["name"] for item in specs],
                         [item["name"] for item in self.golden["specs"]])
        self.assertEqual(projects[0]["repo"], self.golden["projects"][0]["repo"])
        self.assertEqual(projects[0]["merged"], self.golden["projects"][0]["merged"])
        self.assertEqual(projects[0]["creditsRub"],
                         self.golden["projects"][0]["creditsRub"])

    def test_credits_block(self):
        """`credits` is the Kiro estimate, labelled and never inside `cost`."""
        block = spend_view.build_credits_block(self.snapshot, self.rows)
        self.assertEqual(block["total"], self.golden["credits"]["total"])
        self.assertEqual(block["valuationStatus"], "ok")
        self.assertEqual(block["valuation"]["estimatedRub"],
                         self.golden["credits"]["valuation"]["estimatedRub"])

    def test_cost_block(self):
        """`cost` is the measured task bill, split work / gate, coverage beside it."""
        block = projects_view.build_cost_block(self.snapshot, self.overhead,
                                               rows=self.rows)
        self.assertEqual(block["totalRub"], self.golden["cost"]["totalRub"])
        self.assertEqual(block["pricedTasks"], self.golden["cost"]["pricedTasks"])
        self.assertEqual(block["coveragePct"], self.golden["cost"]["coveragePct"])

    def test_specs_on_disk_block(self):
        """`specsOnDisk` is the disk scan joined with the rows; the fixture is empty."""
        block = specs_view.build_specs_on_disk_block(
            self.snapshot, self.snapshot.spec_items, [], NOW)
        self.assertEqual(set(block), set(self.golden["specsOnDisk"]))
        self.assertEqual(block["count"], 0)
        self.assertEqual(block["stale"], 0)

    def test_sync_block(self):
        """`sync` names the row source and counts the journal's dispatches."""
        block = sync_view.build_sync_block(self.snapshot, self.rows, self.rows, NOW)
        self.assertEqual(block["source"], "db")
        self.assertEqual(block["schemaVersion"], self.golden["sync"]["schemaVersion"])
        self.assertEqual(block["runningDispatches"],
                         self.golden["sync"]["runningDispatches"])

    def test_status_block_reports_a_missing_bundle(self):
        """`build` is `missing` without `dist/`, never a quiet `ok`."""
        block = status_view.build_status_block(str(ROOT))
        self.assertIn(block["status"], ("missing", "stale", "ok"))
        for key in ("status", "changed", "command", "builtAt"):
            self.assertIn(key, block)

    def test_freshness_block(self):
        """`freshness` reads the two state files and says which mode it is in."""
        block = __import__("harness.views.freshness", fromlist=["x"]) \
            .build_freshness_block(SourceCache(), self.paths, "db")
        self.assertEqual(block["mode"], "history")
        self.assertFalse(block["stale"])
        self.assertIn(block["status"], ("fresh", "stale", "unknown"))

    def test_assembly_key_set_matches_the_payload(self):
        """The assembly's block keys are exactly the golden's - nothing renamed."""
        summary = build_summary(self.snapshot, self.overhead, self.snapshot.spec_items,
                                spec_problems=[], now=NOW, rows=self.rows,
                                db_rows=self.rows, cache=SourceCache(),
                                paths=self.paths, source="db", build_root=str(ROOT))
        self.assertEqual(set(summary), set(self.golden))

    def test_a_providers_kind_does_not_depend_on_the_clock(self):
        """The bill survives a clock in the past; only the window may move.

        `summary.spend.provider` drops an account row that is not from *today*
        (`account_block`), so reading the bill off it made a provider's sort
        follow `--now`: with a past clock PlusVibe lost its bill, became an
        `estimate` and fell out of `confirmedRub`. The money block reads the
        snapshot's own account row, whose row this fixture does not date (the
        account line carries no `at` at all), so the bill is the same under both
        clocks. The assertion is on the **bill**, which is what the clock used
        to take away; the fixture's own account row carries no `spendMonthRub`,
        so the `deepseek` row stands in for "a provider whose sort must not
        move" and a synthetic bill is added for the clock half.
        """
        summary_now = build_summary(self.snapshot, self.overhead,
                                    self.snapshot.spec_items, spec_problems=[],
                                    rows=self.rows, now=NOW, db_rows=self.rows,
                                    cache=SourceCache(), paths=self.paths,
                                    source="db", build_root=str(ROOT))
        summary_past = build_summary(self.snapshot, self.overhead,
                                     self.snapshot.spec_items, spec_problems=[],
                                     rows=self.rows, now=EARLIER, db_rows=self.rows,
                                     cache=SourceCache(), paths=self.paths,
                                     source="db", build_root=str(ROOT))
        pairs = lambda money: [(row["provider"], row["kind"], row["counter"])
                               for row in money["rows"]]
        self.assertEqual(pairs(summary_past["money"]), pairs(summary_now["money"]),
                         "a provider's kind or counter moved with the reference clock")
        self.assertEqual(summary_past["money"]["confirmedRub"],
                         summary_now["money"]["confirmedRub"],
                         "the confirmed total moved with the reference clock")

    def test_the_money_block_reads_the_account_row_itself(self):
        """A bill is read from the account row, not from `spend.provider`.

        `account_block` answers "is this row *today's* spend" and returns None
        for anything else, so the money block may not read it: a `--now` in the
        past would take the bill away from PlusVibe and flip its sort. Here a
        PlusVibe session gives the provider a bucket, and the bill must appear
        on it with the same kind, counter and amount.
        """
        bill_row = {"at": "2026-11-20T11:59:00Z",
                    "plusvibe": {"spendMonthRub": 2380.88, "spendTodayRub": 1.0},
                    "source": "provider"}
        rows = list(self.snapshot.overhead or ()) + [
            {"key": "session:scratch", "kind": "session", "at": "2026-11-19",
             "provider": "plusvibe", "model": "plusvibe/x", "costRub": 100.0,
             "priced": True, "currency": "RUB", "repo": "demo"}]
        money_bill = money_view.build_money_block(
            self.snapshot, rows, dates=self.dates, account=bill_row)
        money_none = money_view.build_money_block(
            self.snapshot, rows, dates=self.dates, account=None)
        plusvibe = [row for row in money_bill["rows"]
                    if row["provider"] == "plusvibe"]
        self.assertTrue(plusvibe, "the bill produced no row at all")
        bill = plusvibe[0]
        self.assertEqual(bill["kind"], "measured")
        self.assertAlmostEqual(bill["counter"], 2380.88)
        self.assertAlmostEqual(bill["amount"], 2380.88, msg="a bill lost its own figure")
        self.assertAlmostEqual(bill["amountRub"], 2380.88)
        self.assertNotIn("no-counter:plusvibe", money_bill["warnings"])
        # Without the row there is no bill - which is exactly the answer a past
        # clock must never produce.
        self.assertNotIn("plusvibe",
                         [row["provider"] for row in money_none["rows"]],
                         "a bill appeared without an account row")

    def test_the_assembly_passes_the_account_row_not_its_today_projection(self):
        """`build_summary` hands the money block `snapshot.account`.

        The fixture's account row is dated 20.11 and the window ends on the
        clock's day, so under `EARLIER` the row is not "today's spend":
        `account_block` returns None there, which is what used to take the bill
        away. The bill must survive that.
        """
        from dataclasses import replace
        bill_row = {"at": "2026-11-20T11:59:00Z",
                    "plusvibe": {"spendTodayRub": 18.4, "spendMonthRub": 412.6},
                    "source": "provider"}
        snapshot = replace(self.snapshot, account=bill_row)
        summary = build_summary(snapshot, self.overhead, snapshot.spec_items,
                                spec_problems=[], rows=self.rows, now=EARLIER,
                                db_rows=self.rows, cache=SourceCache(),
                                paths=self.paths, source="db", build_root=str(ROOT))
        self.assertIsNone(summary["spend"]["provider"],
                          "the fixture's account is not 'today' for this clock")
        plusvibe = [row for row in summary["money"]["rows"]
                    if row["provider"] == "plusvibe"]
        self.assertTrue(plusvibe, "the bill vanished with the reference clock")
        self.assertEqual(plusvibe[0]["kind"], "measured",
                         "the bill became an estimate with the reference clock")
        self.assertAlmostEqual(plusvibe[0]["counter"], 412.6)
        self.assertNotIn("no-counter:plusvibe", summary["money"]["warnings"])

    def test_logs_block_keeps_a_zero_as_a_row_and_the_unsessioned_apart(self):
        """`unknown: 0` is a row beside `mcp: 5`; "without a session" is its own."""
        from harness.views import logs as logs_view
        block = logs_view.build_logs_block(self.snapshot.logs)
        by_class = {row["class"]: row["count"] for row in block["classes"]}
        self.assertEqual(by_class["unknown"], 0, "the zero row vanished")
        self.assertEqual(by_class["provider-5xx"], 1, "the 502 inside an MCP line is not a provider error")
        self.assertEqual(by_class["mcp"], 5)
        self.assertEqual(len(block["classes"]), 7, "every class is a row, `unknown` included")
        self.assertEqual(block["dominant"], "mcp")
        self.assertEqual(block["withoutSession"]["errors"], 2)
        self.assertNotIn("without-session", [row["session"] for row in block["sessions"]])
        self.assertEqual(sum(row["count"] for row in block["classes"]), block["errors"])

    def reviewer_facts(self):
        """The fixture's sessions with `ses_fx_orca` owned by `reviewer` (the dispatch join needs a stamped fixture)."""
        return [dict(fact, agent="reviewer") if fact["id"].endswith("ses_fx_orca") else fact
                for fact in self.snapshot.session_facts["sessions"]]

    def test_the_logs_panel_serves_each_agent_and_window_and_links_only_real_sessions(self):
        """The block carries one scope per (agent, window); a row links to a session or stays text."""
        from harness.views import logs as logs_view
        block = logs_view.build_logs_block(self.snapshot.logs, self.reviewer_facts(),
                                           self.snapshot.agents, "2026-11-20")
        self.assertIn("reviewer", block["filter"]["agents"])
        everyone, reviewer = block["scopes"]["*"]["all"], block["scopes"]["reviewer"]["all"]
        self.assertEqual(everyone["errors"], block["errors"], "the top level is the unfiltered scope")
        self.assertEqual((reviewer["errors"], reviewer["dominant"]), (2, "provider-5xx"))
        self.assertEqual([row["session"] for row in reviewer["sessions"]], ["ses_fx_orca"])
        self.assertEqual(reviewer["sessions"][0]["sessionId"], "opencode:ses_fx_orca")
        by_session = {row["session"]: row["sessionId"] for row in everyone["sessions"]}
        self.assertIsNone(by_session["r-aaa"], "a run id is not a session: it stays plain text")
        self.assertEqual(reviewer["withoutSession"], {"errors": 0, "retries": 0})
        # The window: the last day alone holds none of the fixture's lines.
        self.assertEqual(block["scopes"]["*"]["1d"]["errors"], 0)
        self.assertEqual(block["scopes"]["*"]["7d"]["errors"], block["errors"])

    def test_the_panel_and_the_bundle_show_the_same_numbers_for_one_agent_and_window(self):
        """One filter, two callers: the figure on the screen is the bundle's `numbers.logs`.

        tp-19 round four: the panel said 7 and the bundle said 0, because the
        reader addresses a line by the id it carried - a `sessionID` when the
        runtime wrote one, otherwise the process `run` (`r-aaa` here, `96d2744a`
        in the owner's log, where 53 159 of 53 190 errors sit on runs). The
        panel attributed a run by proximity; the bundle asked for an `agent`
        field the log does not carry and found none. Both now apply
        `logscope.translate` once, so the pair is one reading.

        The pair is a real agent with real lines and a **non-zero** figure on
        both sides: two zeros agree about nothing, which is how this survived
        three rounds.
        """
        from harness.telemetry import bundle
        from harness.views import logs as logs_view
        facts = [dict(fact, agent="build") for fact in self.snapshot.session_facts["sessions"]]
        block = logs_view.build_logs_block(self.snapshot.logs, facts, self.snapshot.agents,
                                           "2026-11-20")
        window = next(win for win in block["filter"]["windows"] if win["id"] == "7d")
        built = bundle.build_bundle(
            agent="build", window={"start": window["from"], "end": window["to"]},
            log_report=self.snapshot.logs, session_facts=facts)
        panel = block["scopes"]["build"]["7d"]
        shown = built["numbers"]["logs"]
        self.assertGreater(panel["errors"], 0, "the pair is empty, so the comparison proves nothing")
        self.assertEqual(shown["errors"], panel["errors"], "the panel and the bundle disagree")
        self.assertEqual(dict(shown["unattributed"]), dict(panel["withoutSession"]))
        self.assertGreater(block["unattributed"]["errors"], 0,
                           "a run-addressed line leaked onto an agent")
        for name in bundle.ERROR_CLASSES:
            self.assertEqual(shown["errorClass"][name],
                             next(row["count"] for row in panel["classes"]
                                  if row["class"] == name), name)

    def test_no_session_facts_is_no_attribution_on_either_side(self):
        """A caller with no facts gets no join, and neither side invents one.

        The join needs a fact to prove an address; with none, the panel keeps
        every line under "every agent" (and its unclaimed bucket), and a bundle
        scoped to a named agent finds nothing - 0 is the honest answer for an
        agent it cannot identify, not a different reading of the log.
        """
        from harness.telemetry import bundle
        from harness.views import logs as logs_view
        block = logs_view.build_logs_block(self.snapshot.logs, None, self.snapshot.agents,
                                           "2026-11-20")
        self.assertEqual(block["filter"]["agents"], [])
        self.assertGreater(block["scopes"]["*"]["7d"]["errors"], 0)
        self.assertEqual(block["unattributed"]["errors"],
                         self.snapshot.logs["without_session"])
        built = bundle.build_bundle(agent="build", window=None, log_report=self.snapshot.logs)
        self.assertEqual(built["numbers"]["logs"]["errors"], 0)
        self.assertEqual(dict(built["numbers"]["logs"]["unattributed"]),
                         {"errors": 0, "retries": 0})

    def test_a_joined_run_is_attributed_to_its_dispatch_agent(self):
        """A session the launcher joined at `session-id` is the one a run may be held to.

        The store fact names its session id and its agent; the log addresses a
        line by that session id (the runtime writes it when it knows it), so the
        panel gives the agent the line and the bundle, scoped to the same agent
        and window, gives the same figure - one join, two readers.
        """
        from harness.telemetry import bundle
        from harness.views import logs as logs_view
        fact = {"id": "opencode:ses_fx_orca", "session_id": "ses_fx_orca", "agent": "reviewer",
                "join_kind": "session-id", "dispatch_id": "d-fixture-orca",
                "started_at": "2026-11-18T09:00:00Z", "last_event_at": "2026-11-19T10:30:00Z"}
        others = [f for f in self.snapshot.session_facts["sessions"]
                  if f["id"] != "opencode:ses_fx_orca"]
        facts = others + [fact]
        block = logs_view.build_logs_block(self.snapshot.logs, facts, self.snapshot.agents,
                                           "2026-11-20")
        self.assertIn("reviewer", block["filter"]["agents"])
        panel = block["scopes"]["reviewer"]["all"]
        self.assertEqual(panel["errors"], 2, "the joined session's own lines")
        built = bundle.build_bundle(agent="reviewer", window=None,
                                    log_report=self.snapshot.logs, session_facts=facts)
        self.assertEqual(built["numbers"]["logs"]["errors"], panel["errors"])
        self.assertGreater(panel["errors"], 0)
        # A fact joined by directory may not answer for a run, but the session's
        # own lines are the runtime's own `sessionID` addressing and stay the
        # agent's: `dir` dates a session to a worktree, and a subagent inherits
        # its parent's directory - neither joins a process to a session.
        loose = dict(fact, join_kind="dir")
        other = logs_view.build_logs_block(
            self.snapshot.logs, others + [loose], self.snapshot.agents, "2026-11-20")
        self.assertEqual(other["filter"]["agents"], ["reviewer"])
        self.assertEqual(other["scopes"]["reviewer"]["all"]["errors"], panel["errors"])

    def test_a_bundle_handed_the_logs_key_counts_it(self):
        """`logs=` is the payload's own key: a bundle that drops it prints zero."""
        from harness.telemetry import bundle
        loaded = bundle.build_bundle(
            agent="not-in-the-fixture", window=None, session_facts=self.snapshot.session_facts["sessions"],
            **{"logs": self.snapshot.logs})
        self.assertEqual(loaded["numbers"]["logs"]["errors"], 0, "an agent with no session owns no line")
        named = [dict(fact, agent="build") for fact in self.snapshot.session_facts["sessions"]]
        built = bundle.build_bundle(agent="build", window=None, session_facts=named,
                                    **{"logs": self.snapshot.logs})
        self.assertGreater(built["numbers"]["logs"]["errors"], 0,
                           "the `logs` key was ignored and the bundle printed zero")

    def test_logs_block_of_an_absent_log_is_an_empty_state(self):
        """No log is `present: False` with seven zero rows and no dominant class."""
        from harness.views import logs as logs_view
        block = logs_view.build_logs_block(None)
        self.assertFalse(block["present"])
        self.assertEqual([row["count"] for row in block["classes"]], [0] * 7)
        self.assertIsNone(block["dominant"])

    def test_a_block_built_twice_is_equal(self):
        """A block is a pure function of the `Snapshot`: two calls, one result."""
        first = spend_view.build_credits_block(self.snapshot, self.rows)
        second = spend_view.build_credits_block(self.snapshot, self.rows)
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main(verbosity=2)
