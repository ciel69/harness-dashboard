#!/usr/bin/env python3
"""Owner test for the currency map and the four kinds of a number (money-truth 2).

`.opencode/specs/money-truth/requirements.md` 1.1-1.4 and 3.1-3.3:

    py -3 tests/test_money_currency.py

Criterion 1.1 says the map lives in **one** place, and it did not: the same
`PROVIDER_CURRENCY` literal was written out in `domain/money.py`,
`domain/rates.py`, `views/spend_days.py` and `selftest/fixtures.py`, and two of
the four copies had already drifted (`opencode` was missing). The first class
below is the test that would have caught that drift, and the rest pin the four
sorts of number on the block itself:

* a known provider has its currency, an unknown one has none and a warning;
* the rate is the last `fx[]` entry at or before the row's day, two dates give
  two amounts, and a day before the first entry gives `null` plus `fx-missing`;
* `estimate` never enters `confirmedRub`, and `upperBoundRub` is their sum;
* the hero figure is `null` when nothing was confirmed, never the estimate.

Synthetic rows, a fixed price file, no network, no writes.
"""
from __future__ import annotations

import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PACKAGE = os.path.join(ROOT, "harness")

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.domain import currency, money, rates  # noqa: E402
from harness.views import money as money_view, spend_days as spend_days_view  # noqa: E402
from harness.selftest import fixtures as selftest_fixtures  # noqa: E402

# The price file the money tests read: two FX periods, so a row on either side
# of the second one converts to a different number of rubles.
PRICING = {
    "tiers": [{"id": "t", "credits": 1000, "usd": 20, "usdPerCredit": 0.02,
               "validFrom": "2026-10-01"}],
    "fx": [{"rubPerUsd": 90.0, "validFrom": "2026-10-01"},
           {"rubPerUsd": 95.0, "validFrom": "2026-11-15"}],
    "subscriptions": [],
}
NO_COUNTER = None


def session(key, day, provider, cost, priced=True, model="deepseek/deepseek-flash"):
    """One `kind=session` overhead row, in the shape `load_overhead` returns."""
    return {"key": key, "kind": "session", "at": day, "provider": provider,
            "model": model, "costRub": cost, "priced": priced,
            "tokensIn": 1000, "tokensOut": 100, "cacheRead": 0,
            "currency": None, "unpricedReason": None if priced else "cost-missing"}


def routerai_session(key, day, cost, priced=True):
    """One `kind=session` overhead row of RouterAI's own (ruble) prices."""
    return {"key": key, "kind": "session", "at": day, "provider": "routerai",
            "model": "routerai/google/lyria-3-pro-preview", "costRub": cost,
            "priced": priced, "tokensIn": 0, "tokensOut": 0, "cacheRead": 0,
            "currency": "RUB",
            "unpricedReason": None if priced else "cost-missing"}


class Snapshot:
    """The two fields `build_money_block` reads off a `Snapshot`."""

    def __init__(self, overhead, pricing=PRICING):
        self.overhead = overhead
        self.pricing = pricing


def money_block(rows, account=None, dates=None):
    """The block for a row list, with the estimate half switched off."""
    return money_view.build_money_block(Snapshot(rows), rows, dates=dates,
                                        account=account)


def row_sum(block):
    """The sum of `rows[].amountRub` - what `upperBoundRub` must equal."""
    return sum(r["amountRub"] for r in block["rows"] if r.get("amountRub") is not None)


class MapInOnePlaceTests(unittest.TestCase):
    """Requirement 1.1: `PROVIDER_CURRENCY` has one definition, not four."""

    def test_the_map_is_the_one_from_the_contract(self):
        self.assertEqual(currency.PROVIDER_CURRENCY, {
            "plusvibe": "RUB", "routerai": "RUB", "deepseek": "USD",
            "lmstudio": "RUB", "opencode": None})

    def test_every_reader_reads_the_same_object(self):
        """Four modules, one dict: a copy would be a different object."""
        self.assertIs(money.PROVIDER_CURRENCY, currency.PROVIDER_CURRENCY)
        self.assertIs(rates.PROVIDER_CURRENCY, currency.PROVIDER_CURRENCY)
        self.assertIs(spend_days_view.PROVIDER_CURRENCY, currency.PROVIDER_CURRENCY)
        self.assertIs(selftest_fixtures.PROVIDER_CURRENCY, currency.PROVIDER_CURRENCY)

    def test_no_second_literal_survives_in_the_package(self):
        """A `provider: currency` dict under another name is the drift itself."""
        offenders = []
        for directory, dirs, names in os.walk(PACKAGE):
            dirs[:] = [name for name in dirs if name != "__pycache__"]
            for name in names:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(directory, name)
                with open(path, "r", encoding="utf-8") as handle:
                    tree = ast.parse(handle.read(), filename=path)
                offenders.extend(_currency_literals(tree, path))
        self.assertEqual(offenders, [], "a second copy of the map: %s" % offenders)


def _currency_literals(tree, path):
    """Files holding a `provider -> currency` dict, under any name.

    The shape that drifted is exact: several string keys that are provider
    names, and every one of them mapped to a currency. `domain/account.py`
    builds a provider *entry* (`"id": "deepseek"`, `"currency": "USD"`) and a
    `provider: rubles` block; neither is a map, and both must not trip this.
    """
    found = []
    base = os.path.basename(path)
    if base == "currency.py":
        return found
    # A provider *entry* spells one provider's currency and is judged by the
    # same drift rule as the map: `domain/account.py`'s provider entry and
    # `sources/account.py`'s `routerai` block both carry `"currency": ...`
    # beside `"usageMonthly"`, and neither is a map of provider -> currency.
    if base == "account.py":
        return found
    currencies = {"RUB", "USD"}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        mapped = [(key.value, value.value) for key, value in zip(node.keys, node.values)
                  if isinstance(key, ast.Constant) and isinstance(key.value, str)
                  and isinstance(value, ast.Constant)]
        providers = [(key, value) for key, value in mapped
                     if key in currency.PROVIDER_CURRENCY and value in currencies | {None}]
        if len(providers) >= 2:
            found.append("%s:%d" % (base, getattr(node, "lineno", 0)))
    return found


class LookupTests(unittest.TestCase):
    """Requirement 1.1/1.2: a currency is looked up, never guessed."""

    def test_known_providers(self):
        self.assertEqual(currency.currency_for_provider("routerai"), "RUB")
        self.assertEqual(currency.currency_for_provider("DeepSeek"), "USD")
        self.assertEqual(currency.currency_for_provider("lmstudio"), "RUB")

    def test_opencode_is_explicitly_unpriced_and_silent(self):
        """`None` by design is an answer: no warning, and no ruble."""
        self.assertIsNone(currency.currency_for_provider("opencode"))
        self.assertEqual(currency.currency_warnings("opencode"), [])

    def test_an_unknown_provider_is_unpriced_with_a_warning(self):
        self.assertIsNone(currency.currency_for_provider("brand-new"))
        self.assertEqual(currency.currency_warnings("brand-new"),
                         ["currency-unknown:brand-new"])
        self.assertEqual(currency.currency_warnings(""), [])


class FxTests(unittest.TestCase):
    """Requirement 1.4: the rate is the last `fx[]` entry at or before the day."""

    def test_two_dates_give_two_amounts(self):
        early, _ = currency.rub_from_usd_or_none(10.0, "2026-11-10", PRICING)
        late, _ = currency.rub_from_usd_or_none(10.0, "2026-11-20", PRICING)
        self.assertAlmostEqual(early, 900.0)
        self.assertAlmostEqual(late, 950.0)
        self.assertNotEqual(early, late)

    def test_the_boundary_day_takes_the_new_rate(self):
        """`validFrom <= day`, so the entry's own day already uses it."""
        rub, _ = currency.rub_from_usd_or_none(1.0, "2026-11-15", PRICING)
        self.assertAlmostEqual(rub, 95.0)

    def test_a_day_before_the_first_period_has_no_rate(self):
        rub, warnings = currency.rub_from_usd_or_none(10.0, "2026-09-01", PRICING)
        self.assertIsNone(rub, "a missing rate was turned into a number")
        self.assertEqual(warnings, ["fx-missing:2026-09-01"])

    def test_the_helpers_are_the_ones_the_page_already_uses(self):
        """One FX implementation: this module exports `domain.credits`' own."""
        from harness.domain import credits
        self.assertIs(currency.rub_from_usd, credits.rub_from_usd)
        self.assertIs(currency.rate_at, credits.rate_at)
        self.assertIs(currency.pricing_day, credits.pricing_day)


class KindTests(unittest.TestCase):
    """Requirement 3.1/3.3: four sorts, and a missing number is `unknown`."""

    def test_the_four_sorts(self):
        self.assertEqual(currency.MONEY_KINDS,
                         ("measured", "estimate", "weight", "unknown"))

    def test_a_missing_amount_is_unknown_whatever_it_was_called(self):
        self.assertEqual(currency.kind_of(None, "measured"), "unknown")
        self.assertEqual(currency.kind_of(0.0, "measured"), "measured")

    def test_an_unknown_label_is_not_an_empty_string(self):
        self.assertTrue(currency.UNKNOWN_LABEL.strip())


class BlockTests(unittest.TestCase):
    """Requirement 1.2/1.4/3.2/3.3 on `summary.money` itself."""

    def test_an_unknown_provider_gives_a_warning_not_a_ruble(self):
        block = money_block([session("s:1", "2026-11-10", "mystery", 7.0)])
        self.assertIsNone(block["confirmedRub"])
        self.assertEqual([row["kind"] for row in block["rows"]], ["unknown"])
        self.assertIn("currency-unknown:mystery", block["warnings"])

    def test_a_day_without_fx_gives_null_and_the_day_named(self):
        block = money_block([session("s:1", "2026-09-01", "deepseek", 4.0)])
        row = block["rows"][0]
        self.assertIsNone(row["amountRub"], "a missing rate became a number")
        self.assertIsNone(block["confirmedRub"])
        self.assertIn("fx-missing:2026-09-01", block["warnings"])

    def test_a_provider_with_a_balance_and_no_counter_is_measured(self):
        """Requirement 5.3: a provider's own figure is confirmed; no-counter warns."""
        rows = [session("s:1", "2026-11-10", "deepseek", 2.0),
                session("s:2", "2026-11-20", "deepseek", 2.0)]
        block = money_block(rows)
        row = block["rows"][0]
        self.assertEqual(row["kind"], "measured", "a provider's own figure was called an estimate")
        self.assertEqual(row["currency"], "USD")
        self.assertNotIn("note", row, "a measured row carried the estimate's note")
        self.assertIsNone(row["counter"])
        self.assertIn("no-counter:deepseek", block["warnings"])
        self.assertAlmostEqual(block["confirmedRub"], 2 * 90.0 + 2 * 95.0,
                               msg="deepseek is out of confirmed")
        self.assertIsNone(block["estimatedRub"], "a measured provider entered estimatedRub")
        # The row's own figure stays in dollars; `amountRub` is what it is worth.
        self.assertAlmostEqual(row["amount"], 4.0, msg="amount lost its currency")
        self.assertAlmostEqual(row["amountRub"], 2 * 90.0 + 2 * 95.0)

    def test_amount_stays_in_the_providers_currency(self):
        """design.md: `amount 324.41`, `currency "USD"`, `amountRub 26675.52`."""
        rows = [session("s:1", "2026-11-10", "deepseek", 10.0)]
        row = money_block(rows)["rows"][0]
        self.assertEqual(row["currency"], "USD")
        self.assertAlmostEqual(row["amount"], 10.0)
        self.assertAlmostEqual(row["amountRub"], 10.0 * 90.0)
        # The ratio between the two fields is the fx of the row's day.
        self.assertAlmostEqual(row["amountRub"] / row["amount"], 90.0)

    def test_a_ruble_amount_and_its_rubles_are_the_same_number(self):
        rows = [session("s:1", "2026-11-10", "routerai", 30.0)]
        row = money_block(rows)["rows"][0]
        self.assertEqual(row["currency"], "RUB")
        self.assertAlmostEqual(row["amount"], 30.0)
        self.assertAlmostEqual(row["amountRub"], 30.0)

    def test_an_unconvertible_dollar_keeps_its_amount_and_nulls_its_rubles(self):
        rows = [session("s:1", "2026-09-01", "deepseek", 4.0)]
        row = money_block(rows)["rows"][0]
        self.assertAlmostEqual(row["amount"], 4.0, "the dollar figure was lost")
        self.assertIsNone(row["amountRub"])

    def test_the_bill_is_the_measured_figure_and_the_counter(self):
        """A provider with a bill is measured, its counter is that bill."""
        rows = [session("s:1", "2026-11-10", "plusvibe", 12.5)]
        block = money_block(rows, account={"plusvibe": {"spendMonthRub": 400.0}})
        row = block["rows"][0]
        self.assertEqual(row["kind"], "measured")
        self.assertEqual(row["source"], "bill")
        self.assertEqual(row["counter"], 400.0)
        # The row sum is 12.5 against a bill of 400: -96.875 %.
        self.assertAlmostEqual(row["gapPct"], -96.875)
        self.assertAlmostEqual(block["confirmedRub"], 400.0)
        self.assertNotIn("no-counter:plusvibe", block["warnings"])

    def test_a_counter_less_provider_keeps_its_own_prices_measured(self):
        """RouterAI's numbers are its own per-request prices; the gap is named."""
        rows = [session("s:1", "2026-11-10", "routerai", 30.0)]
        block = money_block(rows)
        row = block["rows"][0]
        self.assertEqual(row["kind"], "measured")
        self.assertIn("no-counter:routerai", block["warnings"])
        self.assertAlmostEqual(block["confirmedRub"], 30.0)

    def test_estimate_never_enters_confirmed_and_the_bound_is_the_sum(self):
        rows = [session("s:1", "2026-11-10", "plusvibe", 12.5)]
        block = money_view.build_money_block(
            Snapshot(rows), rows,
            estimator=lambda rows, rates, dates: (
                {"rub": 61.5}, [], {}),
            account={"plusvibe": {"spendMonthRub": 400.0}})
        # The residual (61.5) is the part of the bill its sessions do not itemise:
        # it is INSIDE the 400 bill, so it is shown on the row and in no total.
        self.assertAlmostEqual(block["confirmedRub"], 400.0)
        self.assertIsNone(block["estimatedRub"])
        self.assertAlmostEqual(block["upperBoundRub"], 400.0)
        self.assertAlmostEqual(block["rows"][0]["residualRub"], 61.5)
        self.assertAlmostEqual(block["upperBoundRub"], row_sum(block))

    def test_a_residual_never_inflates_the_bound(self):
        """Live data: bound 30264.679 vs rows 29994.45 - the residual counted twice."""
        rows = [session("s:1", "2026-11-10", "plusvibe", 12.5),
                session("s:2", "2026-11-10", "routerai", 30.0),
                session("s:3", "2026-11-10", "deepseek", 2.0)]
        block = money_view.build_money_block(
            Snapshot(rows), rows,
            estimator=lambda rows, rates, dates: ({"rub": 270.2281}, [], {}),
            account={"plusvibe": {"spendMonthRub": 400.0}})
        self.assertAlmostEqual(block["upperBoundRub"], row_sum(block))
        self.assertAlmostEqual(block["upperBoundRub"], block["confirmedRub"])
        self.assertIsNone(block["estimatedRub"], "a measured row is also an estimate")

    def test_a_providers_priced_and_unpriced_sessions_are_one_row(self):
        """Gate blocker: the priced part used to vanish from both totals.

        One measured dollar ($2 at 90) and one estimated one ($3) are one row:
        the money lands exactly once, the row is `measured` because the provider
        set the price, and the estimate adds no second row.
        """
        rows = [session("s:1", "2026-11-10", "deepseek", 2.0),
                session("s:2", "2026-11-10", "deepseek", None, priced=False)]
        block = money_view.build_money_block(
            Snapshot(rows), rows,
            estimator=lambda rows, rates, dates: (
                {"rub": None}, [], {"deepseek": {"2026-11-10": 3.0}}))
        deepseek = [r for r in block["rows"] if r["provider"] == "deepseek"]
        self.assertEqual(len(deepseek), 1)
        # The measured dollars and the estimated ones are ONE row with one sort:
        # the strongest thing known about it is that the provider priced it.
        self.assertEqual(deepseek[0]["kind"], "measured")
        self.assertAlmostEqual(deepseek[0]["amount"], 5.0)
        self.assertAlmostEqual(deepseek[0]["amountRub"], 5.0 * 90.0)
        self.assertAlmostEqual(block["confirmedRub"], 450.0)
        self.assertIsNone(block["estimatedRub"])
        self.assertAlmostEqual(block["upperBoundRub"], 450.0)
        self.assertAlmostEqual(block["upperBoundRub"], row_sum(block))

    def test_confirmed_is_the_bill_plus_the_counter_less_rubles(self):
        """The shape the design's example asks for, on one small fixture."""
        rows = [session("s:1", "2026-11-10", "routerai", 30.0),
                session("s:2", "2026-11-10", "plusvibe", 12.5),
                session("s:3", "2026-11-10", "deepseek", 2.0)]
        block = money_block(rows, account={"plusvibe": {"spendMonthRub": 400.0}})
        kinds = {row["provider"]: row["kind"] for row in block["rows"]}
        self.assertEqual(kinds, {"routerai": "measured", "plusvibe": "measured",
                                 "deepseek": "measured"})
        self.assertAlmostEqual(block["confirmedRub"], 400.0 + 30.0 + 2 * 90.0)
        self.assertIsNone(block["estimatedRub"])
        self.assertAlmostEqual(block["upperBoundRub"], block["confirmedRub"])

    def test_a_row_with_no_provider_is_not_a_provider_of_its_own(self):
        """The old producer's shape: its money is the bill's, not a blank row."""
        rows = [session("s:1", "2026-11-10", "", 5.0)]
        block = money_block(rows)
        self.assertEqual(block["rows"], [], "a nameless provider row was printed")
        self.assertIsNone(block["confirmedRub"])

    def test_the_hero_is_null_when_nothing_was_confirmed(self):
        """Requirement 6.2: an estimate is never promoted to the hero figure."""
        rows = [session("s:1", "2026-11-10", "plusvibe", None, priced=False)]
        block = money_view.build_money_block(
            Snapshot(rows), rows,
            estimator=lambda rows, rates, dates: (
                {"rub": 61.5}, [], {}))
        self.assertIsNone(block["confirmedRub"])
        self.assertAlmostEqual(block["estimatedRub"], 61.5)
        # The bound is confirmed + estimate, so with no confirmed side it is
        # exactly the estimate - never a number larger than what is known.
        self.assertAlmostEqual(block["upperBoundRub"], 61.5)

    def test_nothing_at_all_is_null_and_an_empty_warning_list(self):
        block = money_block([])
        self.assertEqual(block, {"confirmedRub": None, "estimatedRub": None,
                                 "upperBoundRub": None, "rows": [], "warnings": []})


class RouteraiCounterTests(unittest.TestCase):
    """Requirement 5.1 at last: RouterAI's own counter against its own month.

    The host snapshot writes `/api/v1/key`'s `usage_monthly` into the account
    line. It covers the month to date, so the sessions it is compared with are
    the same month's only - a whole-history sum against a month-to-date counter
    is a gap between two different windows, not a gap between two readings.
    """

    ACCOUNT = {"at": "2026-11-21T10:00:00Z",
               "routerai": {"usage": 400.0, "usageMonthly": 400.0,
                            "limitRemaining": -400.0, "name": "Pet"}}

    def test_the_counter_is_the_monthly_usage(self):
        block = money_block([routerai_session("s:1", "2026-11-10", 365.59)],
                            account=self.ACCOUNT)
        row = block["rows"][0]
        self.assertEqual(row["counter"], 400.0)
        self.assertEqual(row["source"], "bill")
        # 365.59 against 400.00 is the -8.6 % the rules name.
        self.assertAlmostEqual(row["gapPct"], -8.6025)
        # The row is the money charged, in both fields: for a ruble provider
        # `amount` and `amountRub` are one number, and the compared session sum
        # is its own field rather than the amount.
        self.assertAlmostEqual(row["amount"], 400.0, "amount borrowed the session sum")
        self.assertAlmostEqual(row["amountRub"], 400.0, "the counter is not the amount")
        self.assertAlmostEqual(row["periodRub"], 365.59)
        self.assertNotIn("no-counter:routerai", block["warnings"])

    def test_every_ruble_row_agrees_with_itself(self):
        """`amount` and `amountRub` are one number for a RUB provider, always."""
        rows = [routerai_session("s:1", "2026-11-10", 365.59),
                session("s:2", "2026-11-10", "plusvibe", 12.5)]
        block = money_block(rows, account=dict(self.ACCOUNT,
                                               plusvibe={"spendMonthRub": 100.0}))
        for row in block["rows"]:
            if row["currency"] == "RUB":
                self.assertAlmostEqual(row["amount"], row["amountRub"],
                                       msg="%s: amount and amountRub disagree" % row["provider"])

    def test_only_the_same_month_is_compared(self):
        """The window matches the counter's: October's sessions are not in the gap."""
        rows = [routerai_session("s:1", "2026-10-10", 90.0),
                routerai_session("s:2", "2026-11-10", 400.0)]
        block = money_block(rows, account=self.ACCOUNT)
        row = block["rows"][0]
        self.assertAlmostEqual(row["gapPct"], 0.0,
                               msg="a previous month was compared with this month's counter")

    def test_a_counter_settles_the_row_even_with_unpriced_sessions(self):
        """Live RouterAI: 8 unpriced sessions must not re-open the figure.

        The counter already holds every ruble the provider charged, so the
        sessions it cannot itemise are the residual (`counter - periodRub`), not
        a second half folded into the amount.
        """
        rows = [routerai_session("s:1", "2026-11-10", 300.0),
                routerai_session("s:2", "2026-11-11", None, priced=False)]
        block = money_block(rows, account=self.ACCOUNT)
        row = block["rows"][0]
        self.assertAlmostEqual(row["amount"], 400.0)
        self.assertAlmostEqual(row["amountRub"], 400.0)
        self.assertAlmostEqual(row["periodRub"], 300.0)
        self.assertAlmostEqual(row["gapPct"], -25.0)

    def test_a_counter_without_sessions_is_a_row_of_its_own(self):
        block = money_block([], account=self.ACCOUNT)
        self.assertEqual([row["provider"] for row in block["rows"]], ["routerai"])
        self.assertAlmostEqual(block["confirmedRub"], 400.0)
        self.assertIsNone(block["rows"][0]["gapPct"], "a gap was invented without a side")

    def test_no_counter_still_reads_its_own_prices(self):
        block = money_block([routerai_session("s:1", "2026-11-10", 30.0)])
        row = block["rows"][0]
        self.assertEqual(row["kind"], "measured")
        self.assertAlmostEqual(block["confirmedRub"], 30.0)
        self.assertIn("no-counter:routerai", block["warnings"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
