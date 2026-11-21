#!/usr/bin/env python3
"""Owner test for the price source: `harness/sources/pricing.py`.

    py -3 tests/test_sources_pricing.py

Proves the four things every source test proves against
``tests/fixtures/state-dir/harness-credits-pricing.json``. One broken rule
invalidates the whole file, because a wrong rate would turn an estimate into a
number that reads as measured. Read-only; the copy for the mtime check lives in
``tempfile``.

Stdlib only, no network.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.domain.credits import pricing_day  # noqa: E402
from harness.sources.cache import SourceCache  # noqa: E402
from harness.sources.pricing import fingerprint, load_pricing  # noqa: E402

PRICING = ROOT / "tests" / "fixtures" / "state-dir" / "harness-credits-pricing.json"


def load(path):
    return load_pricing(SourceCache(), str(path), pricing_day=pricing_day)


class PricingSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """The fixture file gives one tier, one fx rate and one subscription."""
        result = load(PRICING)
        self.assertTrue(result.present)
        self.assertEqual(result.problems, [])
        self.assertEqual(result.data["currency"], "USD")
        self.assertEqual(result.data["tiers"], [
            {"id": "fixture-1000", "credits": 1000.0, "usd": 20.0,
             "validFrom": "2026-10-01", "usdPerCredit": 0.02}])
        self.assertEqual(result.data["fx"], [{"rubPerUsd": 92.5, "validFrom": "2026-10-01"}])
        self.assertEqual(result.data["subscriptions"][0]["name"], "Kiro Pro")

    def test_missing_file_is_an_empty_state(self):
        """An absent price file is a state (`pricing` None), never a warning."""
        with tempfile.TemporaryDirectory() as tmp:
            result = load(Path(tmp) / "harness-credits-pricing.json")
        self.assertFalse(result.present)
        self.assertIsNone(result.data)
        self.assertEqual(result.problems, [])

    def test_broken_rule_invalidates_the_file(self):
        """A tier without a rate is one `credits-pricing-invalid` naming the field."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-credits-pricing.json"
            raw = json.loads(PRICING.read_text(encoding="utf-8"))
            raw["tiers"][0]["credits"] = 0
            path.write_text(json.dumps(raw), encoding="utf-8")
            result = load(path)
        self.assertTrue(result.present)
        self.assertIsNone(result.data)
        self.assertEqual([p.code for p in result.problems], ["credits-pricing-invalid"])
        self.assertIn("tiers.credits", result.problems[0].render())

    def test_fingerprint_follows_the_file(self):
        """`(mtime_ns, size)` moves on touch and is stable on a second read."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-credits-pricing.json"
            shutil.copyfile(PRICING, path)
            before = fingerprint(str(path))
            self.assertIsNotNone(before)
            self.assertEqual(fingerprint(str(path)), before)
            stat = os.stat(path)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(fingerprint(str(path)), before)
        self.assertIsNone(fingerprint(str(ROOT / "no-such-pricing.json")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
