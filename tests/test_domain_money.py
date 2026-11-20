#!/usr/bin/env python3
"""Owner test for `harness.domain.money` (W1).

`.opencode/specs/backend-structure/requirements.md` requirement 4.1: pin the
behaviour this wave keeps, **including the defects**. `spend_components` is
where the two writers of the same money meet - the ledger row and the journal
(overhead) row of one task - and where today they are combined rather than
reconciled.

    py -3 tests/test_domain_money.py

The disagreement this file pins:

    ledger row demo-showcase/2.2   credits 2.75   costWorkRub null  costReported null
    journal row kiro:fixture01     credits 1.20                    2026-11-17

The ledger row contributes **no rubles and no credits of its own** to the day
(`costReported` is null, so `work_breakdown` returns zeroes and the row is not
priced); the journal row contributes 1.2 credits. Because the two rows sit on
*different days*, 17 Nov shows the journal's 1.2 credits while the ledger's 2.75
land nowhere, and 14 Nov shows 2.75 credits with no rubles attached. `money-truth`
owns the reconciliation; W1 only pins what the board says today.

Reads `tests/fixtures/state-dir`, never the live state directory.
"""

from __future__ import annotations

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE_DIR = os.path.join(HERE, "fixtures", "state-dir")

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.domain import money  # noqa: E402

# The rate the fixture's price file yields on and after 2026-10-01:
# usdPerCredit 0.02 ($20 / 1000 credits) x rubPerUsd 92.5 = 1.85 RUB per credit.
FIXTURE_RATE = 0.02 * 92.5


def read_jsonl(name):
    rows = []
    with open(os.path.join(STATE_DIR, name), "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def fixture_pricing():
    """The fixture's price file in the shape `_validate_pricing` returns.

    `_validate_pricing` is the carrier's (file I/O); the one derived field it
    adds, `usdPerCredit`, is computed here so a `domain` test never imports the
    carrier.
    """
    with open(os.path.join(STATE_DIR, "harness-credits-pricing.json"), "r",
              encoding="utf-8") as handle:
        raw = json.load(handle)
    tiers = [{"id": tier["id"], "credits": tier["credits"], "usd": tier["usd"],
              "validFrom": tier["validFrom"],
              "usdPerCredit": tier["usd"] / tier["credits"]}
             for tier in raw["tiers"]]
    return {"tiers": tiers, "fx": raw["fx"],
            "subscriptions": raw.get("subscriptions") or []}


def ledger_row(key):
    for row in read_jsonl("harness-ledger.jsonl"):
        if row["key"] == key:
            return row
    raise AssertionError("no ledger row %s" % key)


class CurrencyTests(unittest.TestCase):
    """`currency_for_provider` / `currency_for_work`: a guessing currency is a defect."""

    def test_known_providers_have_a_currency(self):
        self.assertEqual(money.currency_for_provider("plusvibe"), "RUB")
        self.assertEqual(money.currency_for_provider("DeepSeek"), "USD")
        self.assertEqual(money.currency_for_provider("lmstudio"), "RUB")

    def test_opencode_is_explicitly_unpriced_not_missing(self):
        """A runtime name is not a bill: its `None` is the answer, not a gap."""
        self.assertIn("opencode", money.PROVIDER_CURRENCY)
        self.assertIsNone(money.currency_for_provider("opencode"))

    def test_an_unknown_provider_is_unpriced(self):
        self.assertIsNone(money.currency_for_provider("no-such-provider"))
        self.assertIsNone(money.currency_for_provider(None))

    def test_a_composed_model_is_read_by_its_first_prefixed_part(self):
        self.assertEqual(money.currency_for_work("claude-opus-5.5,deepseek/x"), "USD")
        self.assertEqual(money.currency_for_work("deepseek/deepseek-flash"), "USD")
        # A bare Kiro name carries no prefix and belongs to the credit half.
        self.assertIsNone(money.currency_for_work("claude-sonnet-4.5"))


class WorkBreakdownTests(unittest.TestCase):
    """`work_breakdown`: the gates are rubles, the work part is the model's currency."""

    def test_an_unpriced_row_contributes_nothing_and_counts_zero_unpriced(self):
        """`costReported` null means unknown; unknown is not an unpriced row here."""
        row = ledger_row("demo-showcase/2.2")
        self.assertEqual(money.work_breakdown(row), (0.0, 0.0, 0.0, 0))

    def test_a_priced_ruble_row_adds_its_work_and_gates(self):
        """`costReported > 0` is the switch that turns the figures on."""
        row = dict(ledger_row("demo-showcase/1.1"), costReported=2)
        rub, usd, credits, unpriced = money.work_breakdown(row)
        self.assertAlmostEqual(rub, 1.2345 + 0.5 + 0.0)
        self.assertEqual(usd, 0.0)
        self.assertEqual(credits, 0.0)
        self.assertEqual(unpriced, 0)

    def test_a_dollar_row_puts_its_work_in_usd_and_its_gates_in_rubles(self):
        """A DeepSeek model bills in USD; the gates still went through PlusVibe."""
        row = dict(ledger_row("demo-showcase/1.2"), costReported=3,
                   model="deepseek/deepseek-flash")
        rub, usd, _credits, unpriced = money.work_breakdown(row)
        self.assertAlmostEqual(usd, 2.75)
        self.assertAlmostEqual(rub, 0.4 + 0.9)
        self.assertEqual(unpriced, 0)

    def test_a_row_whose_model_has_no_currency_counts_as_unpriced(self):
        row = dict(ledger_row("demo-showcase/1.1"), costReported=2,
                   model="mystery-model")
        rub, usd, _credits, unpriced = money.work_breakdown(row)
        self.assertEqual((rub, usd), (0.0, 0.0))
        self.assertEqual(unpriced, 1)


class SpendComponentsFixtureTests(unittest.TestCase):
    """The day series, pinned on the committed fixture - defects included."""

    @classmethod
    def setUpClass(cls):
        cls.ledger = read_jsonl("harness-ledger.jsonl")
        cls.overhead = read_jsonl("harness-overhead.jsonl")
        cls.pricing = fixture_pricing()
        cls.days, cls.problems = money.spend_components(
            cls.ledger, cls.overhead, cls.pricing, True)

    def test_the_window_is_exactly_the_days_the_rows_touch(self):
        self.assertEqual(sorted(self.days),
                         ["2026-11-05", "2026-11-07", "2026-11-11",
                          "2026-11-14", "2026-11-17", "2026-11-19"])

    def test_the_usd_day_converts_at_the_fixture_rate(self):
        """The session is provider `deepseek` = USD, costRub 2.75 on 5 Nov."""
        day = self.days["2026-11-05"]
        self.assertAlmostEqual(day["usdRub"], round(2.75 * 92.5, 4))
        self.assertIsNone(day["rub"], "no ruble row reached this day")

    def test_a_ruble_day_with_no_ruble_row_is_null_not_zero(self):
        """11 Nov carries a row, but that row is unpriced: no ruble part at all."""
        self.assertIsNone(self.days["2026-11-11"]["rub"])

    def test_the_residual_invoice_replaces_plusvibe_and_names_the_basis(self):
        """The invoice of 7 Nov is 0 RUB, so the day's ruble part is 0.0, not null."""
        day = self.days["2026-11-07"]
        self.assertEqual(day["basis"], "provider")
        self.assertEqual(day["rub"], 0.0)

    def test_the_subscription_is_spread_over_the_month(self):
        """$20 x 92.5 over 30 November days = 61.6667 RUB per day."""
        self.assertAlmostEqual(self.days["2026-11-05"]["subscriptionsRub"], 61.6667)

    def test_the_kiro_row_prices_credits_at_the_fixture_rate(self):
        """1.2 credits x 1.85 RUB = 2.22 RUB on 17 Nov."""
        self.assertAlmostEqual(self.days["2026-11-17"]["creditsRub"],
                               round(1.2 * FIXTURE_RATE, 4))

    def test_no_row_was_unpriced_or_thin_in_this_fixture(self):
        self.assertEqual(self.problems["rows"], 0)
        self.assertEqual(self.problems["thinPairs"], 0)
        self.assertEqual(self.problems["unverified"], {"units": 0.0, "sessions": 0})


class LedgerVersusJournalTests(unittest.TestCase):
    """The disagreement the wave keeps: two writers, two days, one task."""

    @classmethod
    def setUpClass(cls):
        cls.ledger = read_jsonl("harness-ledger.jsonl")
        cls.overhead = read_jsonl("harness-overhead.jsonl")
        cls.days, _problems = money.spend_components(
            cls.ledger, cls.overhead, fixture_pricing(), True)

    def test_the_ledger_row_carries_credits_the_day_series_never_shows(self):
        """DEFECT, `money-truth` owns the fix.

        The ledger says 2.75 credits for demo-showcase/2.2 on 2026-11-17; its
        `costReported` is null, so `work_breakdown` returns zero and the day
        takes its credits from the journal row (1.2) instead. The ledger's
        figure is silently absent from the day series - 2.75 credits of money
        that no day displays.
        """
        row = ledger_row("demo-showcase/2.2")
        self.assertEqual(row["credits"], 2.75)
        self.assertIsNone(row["costReported"])
        self.assertEqual(row["createdAt"][:10], "2026-11-17")
        self.assertAlmostEqual(self.days["2026-11-17"]["creditsRub"],
                               round(1.2 * FIXTURE_RATE, 4))
        self.assertNotAlmostEqual(self.days["2026-11-17"]["creditsRub"],
                                  round(2.75 * FIXTURE_RATE, 4))

    def test_the_journal_credit_row_is_the_only_credit_source_of_its_day(self):
        """1.2 from the journal, never 1.2 + 2.75: the two are not summed today."""
        self.assertEqual(self.days["2026-11-17"]["creditsRub"], round(1.2 * FIXTURE_RATE, 4))

    def test_a_ledger_row_without_a_journal_row_leaves_no_ruble_part(self):
        """14 Nov: a priced row, but the model currency resolves and rubles stay null."""
        self.assertIsNone(self.days["2026-11-14"]["rub"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
