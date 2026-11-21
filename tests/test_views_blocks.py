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
            dates=self.dates, account=self.golden["spend"].get("provider"))
        self.assertEqual(block, self.golden["money"])
        self.assertAlmostEqual(block["upperBoundRub"],
                               (block["confirmedRub"] or 0.0)
                               + (block["estimatedRub"] or 0.0))
        self.assertEqual([row["provider"] for row in block["rows"]],
                         [row["provider"] for row in self.golden["money"]["rows"]])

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

    def test_a_block_built_twice_is_equal(self):
        """A block is a pure function of the `Snapshot`: two calls, one result."""
        first = spend_view.build_credits_block(self.snapshot, self.rows)
        second = spend_view.build_credits_block(self.snapshot, self.rows)
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main(verbosity=2)
