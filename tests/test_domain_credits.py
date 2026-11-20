#!/usr/bin/env python3
"""Owner test for `harness.domain.credits` (W1).

`.opencode/specs/backend-structure/requirements.md` requirement 4.1: a wave that
moves `util`/`domain` out of the carrier pins the behaviour it keeps, **including
the defects** - it does not fix them. This file pins the two properties that
matter for credits:

1. the rate a price file gives a day (`rate_selection` / `rate_at`), and that a
   day before the first period prices nothing instead of guessing;
2. `build_valuation`'s known defect: it **sums** the cumulative
   `usage_summary` events of a session instead of taking the final value.

The second one is the point of the file. `docs/money-rules.md` M13 and
`docs/telemetry-plane.md` row 8 measured the defect on real Kiro sessions: the
sum of every `usage_summary` event gave 17 645 credits where the final value was
2 762, a 6.4x overstatement. The producer is being fixed under `money-truth`;
until it is, the number on the page is a sum, and a refactor that quietly
changed it would move money without anyone noticing. So the fixture below is a
handful of cumulative rows for **one** session, and the assertion is the sum -
5.0 + 1.9 + 3.4 + 5.0 would be wrong to write here; 11.1 is today's answer and
the test says so out loud.

    py -3 tests/test_domain_credits.py

Stdlib only, reads the committed fixture, never the live state directory.
"""

from __future__ import annotations

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
CREDITS_SAMPLE = os.path.join(FIXTURES, "credits-sample.jsonl")
PRICING_SAMPLE = os.path.join(FIXTURES, "credits", "credits.pricing.sample.json")

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.domain import credits  # noqa: E402  (after the path is set)


def read_jsonl(path):
    """The fixture's rows, in file order."""
    rows = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def sample_pricing():
    """The committed price file as the carrier's own validator would return it.

    `_validate_pricing` adds `usdPerCredit` to each tier; the fixture is the raw
    file, so the derived field is added here rather than by importing the
    carrier into a `domain` test.
    """
    raw = read_json(PRICING_SAMPLE)
    tiers = [{"id": tier["id"], "credits": tier["credits"], "usd": tier["usd"],
              "validFrom": tier["validFrom"],
              "usdPerCredit": tier["usd"] / tier["credits"]}
             for tier in raw["tiers"]]
    return {"tiers": tiers, "fx": raw["fx"], "subscriptions": raw.get("subscriptions") or []}


def valuation_rows(path):
    """One `build_valuation` row per event, the shape `credit_rows` produces.

    The producer writes one row per session, not one per event; this helper
    hands `build_valuation` one row per **event** on purpose - that is the
    defect. `source` is the session id, `date` the event's day, `credits` the
    event's running total.
    """
    rows = []
    for event in read_jsonl(path):
        rows.append({"source": event["session"], "key": event["session"],
                     "ledger": False, "repo": "",
                     "credits": event["credits"],
                     "date": event["at"][:10]})
    return rows


class PricingRateTests(unittest.TestCase):
    """`rate_selection` / `rate_at`: one rate per day, chosen by `validFrom`."""

    def test_a_day_inside_the_first_period_uses_the_first_tier_and_fx(self):
        pricing = sample_pricing()
        rate, ref = credits.rate_at(pricing, "2026-10-05")
        self.assertAlmostEqual(rate, 0.02 * 92.5)
        self.assertEqual(ref, "tier:sub-1000@2026-10-01/fx@2026-10-01")

    def test_a_day_after_a_new_fx_rate_takes_the_new_rate_on_the_same_tier(self):
        pricing = sample_pricing()
        rate, ref = credits.rate_at(pricing, "2026-10-15")
        self.assertAlmostEqual(rate, 0.02 * 95.0)
        self.assertEqual(ref, "tier:sub-1000@2026-10-01/fx@2026-10-15")

    def test_a_day_before_the_first_period_is_unpriced_not_zero(self):
        """The boundary: a period starts ON its `validFrom`, not before it."""
        pricing = sample_pricing()
        self.assertEqual(credits.rate_at(pricing, "2026-09-30"), (None, None))
        self.assertIsNotNone(credits.rate_at(pricing, "2026-10-01")[0])

    def test_packages_sharing_a_day_name_the_smallest_id(self):
        """Three packages start on 2026-10-01; the reference must not depend on order."""
        pricing = sample_pricing()
        tier, _fx = credits.rate_selection(pricing, "2026-10-10")
        self.assertEqual(tier["id"], "sub-1000")


class CumulativeEventsDefectTests(unittest.TestCase):
    """The defect W1 keeps: `build_valuation` sums cumulative events."""

    @classmethod
    def setUpClass(cls):
        cls.events = read_jsonl(CREDITS_SAMPLE)

    def test_fixture_is_cumulative_for_one_session(self):
        """The fixture has to be the defect's shape, or the pin means nothing."""
        sessions = {event["session"] for event in self.events}
        self.assertEqual(len(sessions), 1, sessions)
        running = [event["credits"] for event in self.events]
        self.assertEqual(running, sorted(running), "credits must be cumulative")
        self.assertEqual(len(set(running)), len(running), "a repeat is not a total")

    def test_valuation_credits_is_the_sum_of_every_event(self):
        """KNOWN DEFECT - `money-truth` owns the fix: this must become 5.0.

        The true credits of the session are the **final** event, 5.0. The carrier
        sums all four cumulative events and reports 11.1. W1 moves the body
        unchanged, so the number stays 11.1 until the producer stops writing one
        row per event; this assertion is what forces that change to be explicit.
        """
        valuation = credits.build_valuation(valuation_rows(CREDITS_SAMPLE),
                                            sample_pricing())
        self.assertEqual(valuation["credits"], 11.1)
        self.assertEqual(valuation["rows"], 4)

    def test_the_sum_overstates_the_true_credits_by_the_measured_ratio(self):
        """11.1 / 5.0 = 2.22x on this fixture; the live ratio was 6.4x (M13)."""
        true_credits = self.events[-1]["credits"]
        valuation = credits.build_valuation(valuation_rows(CREDITS_SAMPLE),
                                            sample_pricing())
        self.assertGreater(valuation["credits"], true_credits)
        self.assertAlmostEqual(valuation["credits"] / true_credits, 2.22)

    def test_estimated_rub_is_the_same_sum_priced_on_each_event_day(self):
        """The estimate inherits the defect: every event of 5 Nov is priced.

        5 Nov falls after the fixture's second FX date (95.0 RUB/USD), so the
        rate is 0.02 x 95.0 = 1.90 RUB per credit: 11.1 x 1.90 = 21.09 RUB.
        """
        valuation = credits.build_valuation(valuation_rows(CREDITS_SAMPLE),
                                            sample_pricing())
        self.assertAlmostEqual(valuation["estimatedRub"], 21.09)
        self.assertEqual(valuation["coveragePct"], 100.0)
        self.assertEqual(valuation["rateRefs"][0]["rubPerUsd"], 95.0)

    def test_no_rows_is_a_warning_not_a_zero(self):
        valuation = credits.build_valuation([], sample_pricing())
        self.assertEqual(valuation["credits"], 0.0)
        self.assertIsNone(valuation["estimatedRub"])
        self.assertEqual(valuation["warnings"], ["no-credit-rows"])

    def test_no_pricing_returns_none_instead_of_a_block(self):
        self.assertIsNone(credits.build_valuation(valuation_rows(CREDITS_SAMPLE), None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
