#!/usr/bin/env python3
"""Owner test for the reconciliation codes (money-truth task 5).

    py -3 tests/test_reconcile.py

`harness/views/reconcile.py` turns the blocks of one `summary` into the four
codes of the design's "Сверки" table. Every case is a pure function over
hand-built dicts: no fixture store, no live data, no writes.

Each code has its positive case, its just-under and just-over boundaries, and
the "no rows at all" case proves the module is silent and never raises.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.views import reconcile  # noqa: E402


def summary(money=None, allocation=None, days=None, per_day=None, cost=None):
    """A `summary` skeleton carrying only what a reconciliation code reads."""
    return {
        "money": money if money is not None else {"rows": []},
        "spendByProject": {"allocation": allocation},
        "days": days or [],
        "overhead": {"perDay": per_day or []},
        "cost": cost if cost is not None else {"totalRub": None},
    }


def money_row(provider, gap):
    return {"provider": provider, "gapPct": gap}


class CounterGapTests(unittest.TestCase):
    def test_gap_beyond_the_band_fires_with_two_decimals(self):
        """-35.0936 renders as `-35.09`: the sign and two decimals, as the design's row shows."""
        found = reconcile.counter_gaps({"rows": [money_row("routerai", -35.0936)]})
        self.assertEqual(found, ["counter-gap:routerai:-35.09"])

    def test_positive_gap_keeps_its_sign(self):
        found = reconcile.counter_gaps({"rows": [money_row("plusvibe", 4.5)]})
        self.assertEqual(found, ["counter-gap:plusvibe:4.50"])

    def test_just_under_the_band_does_not_fire(self):
        found = reconcile.counter_gaps({"rows": [money_row("routerai", -2.0)]})
        self.assertEqual(found, [])

    def test_just_over_the_band_fires(self):
        found = reconcile.counter_gaps({"rows": [money_row("routerai", 2.01)]})
        self.assertEqual(found, ["counter-gap:routerai:2.01"])

    def test_row_without_a_counter_is_silent(self):
        """`gapPct: None` is `no-counter`, which the money block already names."""
        found = reconcile.counter_gaps({"rows": [money_row("deepseek", None)]})
        self.assertEqual(found, [])


class BillMismatchTests(unittest.TestCase):
    def test_exact_allocation_is_silent(self):
        """`allocate_bill` sums to the bill, so the ordinary payload never fires."""
        found = reconcile.bill_mismatches({"billRub": 2991.96578277,
                                           "allocatedRub": 2991.9658})
        self.assertEqual(found, [])

    def test_just_under_the_band_does_not_fire(self):
        found = reconcile.bill_mismatches({"billRub": 1000.0, "allocatedRub": 990.5,
                                           "sessions": 3})
        self.assertEqual(found, [])

    def test_just_over_the_band_fires(self):
        found = reconcile.bill_mismatches({"billRub": 1000.0, "allocatedRub": 989.5,
                                           "sessions": 3})
        self.assertEqual(found, ["bill-mismatch:plusvibe"])

    def test_no_allocation_is_silent(self):
        self.assertEqual(reconcile.bill_mismatches(None), [])
        self.assertEqual(reconcile.bill_mismatches({"billRub": None,
                                                    "allocatedRub": None}), [])

    def test_a_bill_with_no_session_to_spread_over_is_a_residual(self):
        """The golden fixture's shape: an unsliced bill is the residual, not a mismatch."""
        found = reconcile.bill_mismatches({"billRub": 412.6, "allocatedRub": 0,
                                           "sessions": 0})
        self.assertEqual(found, [])


class BookOverBillTests(unittest.TestCase):
    def test_book_above_the_bill_fires_with_the_day(self):
        found = reconcile.book_over_bills(
            [{"start": "2026-11-19", "cost": 1844.78}],
            {"perDay": [{"at": "2026-11-19", "providerTotalRub": 1641.40}]})
        self.assertEqual(found, ["book-over-bill:2026-11-19"])

    def test_book_below_the_bill_is_silent(self):
        """Booking less is the ordinary gap, not a contradiction."""
        found = reconcile.book_over_bills(
            [{"start": "2026-11-19", "cost": 1600.0}],
            {"perDay": [{"at": "2026-11-19", "providerTotalRub": 1641.40}]})
        self.assertEqual(found, [])

    def test_equal_is_silent(self):
        found = reconcile.book_over_bills(
            [{"start": "2026-11-19", "cost": 1641.40}],
            {"perDay": [{"at": "2026-11-19", "providerTotalRub": 1641.40}]})
        self.assertEqual(found, [])

    def test_day_without_a_provider_figure_is_not_compared(self):
        found = reconcile.book_over_bills(
            [{"start": "2026-11-21", "cost": 500.0}],
            {"perDay": [{"at": "2026-11-21", "providerTotalRub": None}]})
        self.assertEqual(found, [])


class StoreDivergenceTests(unittest.TestCase):
    def test_ledger_and_day_sum_agreeing_are_silent(self):
        days = [{"start": "2026-11-17", "cost": 139.7027},
                {"start": "2026-11-18", "cost": 0.0}]
        found = reconcile.store_divergences({"totalRub": 139.7027}, days)
        self.assertEqual(found, [])

    def test_rounding_of_the_last_place_is_silent(self):
        days = [{"start": "2026-11-17", "cost": 100.004}]
        found = reconcile.store_divergences({"totalRub": 100.008}, days)
        self.assertEqual(found, [])

    def test_a_broken_sum_fires(self):
        days = [{"start": "2026-11-17", "cost": 1008.86}]
        found = reconcile.store_divergences({"totalRub": 5878.09}, days)
        self.assertEqual(found, ["store-divergence"])

    def test_nothing_priced_proves_nothing(self):
        self.assertEqual(reconcile.store_divergences({"totalRub": None}, []), [])
        self.assertEqual(reconcile.store_divergences({"totalRub": 5.0}, []), [])


class AssemblyTests(unittest.TestCase):
    def test_every_code_comes_out_of_one_call(self):
        built = summary(
            money={"rows": [money_row("routerai", -35.0936)]},
            allocation={"billRub": 1000.0, "allocatedRub": 900.0, "sessions": 4},
            days=[{"start": "2026-11-19", "cost": 1844.78},
                  {"start": "2026-11-20", "cost": 1.0}],
            per_day=[{"at": "2026-11-19", "providerTotalRub": 1641.40}],
            cost={"totalRub": 2000.0})
        self.assertEqual(reconcile.warnings(built), [
            "counter-gap:routerai:-35.09",
            "bill-mismatch:plusvibe",
            "book-over-bill:2026-11-19",
            "store-divergence",
        ])

    def test_no_rows_at_all_is_silent_and_does_not_raise(self):
        self.assertEqual(reconcile.warnings(summary()), [])
        self.assertEqual(reconcile.warnings(None), [])

    def test_credit_accumulation_is_deliberately_absent(self):
        """Task 1 was cancelled: nothing in the module emits or accepts that code."""
        source = (ROOT / "harness" / "views" / "reconcile.py").read_text(encoding="utf-8")
        self.assertNotIn("CREDIT_ACCUMULATION =", source)
        self.assertIn("cancelled by the owner's ruling", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
