#!/usr/bin/env python3
"""Owner test for the bill allocation (money-truth 2.3, 2.4; rule M8).

    py -3 tests/test_money_alloc.py

One subject, two halves: `domain/money.allocate_bill` is the arithmetic that
shares an invoice by weight and must sum to it **to the kopeck**, and
`views/project_spend.build_block` is the block that puts those shares on the
project rows - over the sessions the bill actually paid for, in the bill's own
month. `sources/external/ccusage.py` is the weight source the design names; the
CLI is not installed on the machine the spec was measured on, so it is held
against a recorded sample instead of a live run.

Every case here is hermetic: no store is opened, no CLI is run, no file is
written outside temp dirs.

Stdlib only, no network.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.domain.money import allocate_bill  # noqa: E402
from harness.sources.external import ccusage  # noqa: E402
from harness.views.project_spend import build_block, month_of  # noqa: E402

# The recorded `ccusage session --json` output (see tests/fixtures/ccusage).
SAMPLE = (ROOT / "tests" / "fixtures" / "ccusage" / "sessions.sample.json").read_text(
    encoding="utf-8")

# The bill and its window, spelled the way the account row's `at` spells it.
BILL_ROW = {"at": "2026-11-20T11:59:00Z",
            "plusvibe": {"spendMonthRub": 1000.0, "currency": "RUB"}}


def paid(session, project, tokens, day="2026-11-06", cost=0.0):
    """A session row the plusvibe bill paid for: no price of its own, plusvibe."""
    return {"session": session, "provider": "plusvibe", "cost": cost,
            "tokens": tokens, "project": project, "startedAt": day + "T10:00:00Z"}


def by_project(block):
    return {row["project"]: row for row in block["rows"]}


class AllocateBillTests(unittest.TestCase):
    """Rule M8: bill * weight / sum(weight), and the parts are the bill exactly."""

    def test_one_two_seven_splits_one_thousand_into_hundreds(self):
        """The design's own case: weights 1/2/7 of 1 000 give 100/200/700."""
        self.assertEqual(allocate_bill(1000.0, [1, 2, 7]), [100.0, 200.0, 700.0])

    def test_the_split_sums_to_the_bill_for_ugly_weights(self):
        """A third of 1 000 has no exact decimal: the residual keeps the sum whole."""
        shares = allocate_bill(1000.0, [1, 1, 1])
        self.assertAlmostEqual(sum(shares), 1000.0, places=4)
        self.assertEqual(round(sum(shares), 4), 1000.0)

    def test_the_residual_lands_on_the_largest_weight(self):
        """Every other share keeps its plain rounded value; the biggest absorbs the rest."""
        shares = allocate_bill(1000.0, [1, 1, 7])
        self.assertEqual(shares[0], 111.1111)
        self.assertEqual(shares[1], 111.1111)
        self.assertEqual(round(shares[2], 4), round(1000.0 - 111.1111 - 111.1111, 4))

    def test_a_live_shaped_bill_sums_to_the_kopeck(self):
        """The measured bill, split by the all-time token weights, is exact."""
        shares = allocate_bill(2929.9282, [58.7, 37.9, 2.6, 0.7])
        self.assertEqual(round(sum(shares), 4), 2929.9282)
        self.assertEqual(len(shares), 4)

    def test_no_weights_share_nothing_and_divide_nothing(self):
        self.assertEqual(allocate_bill(1000.0, []), [])
        self.assertEqual(allocate_bill(1000.0, [0, 0]), [0.0, 0.0])
        self.assertEqual(allocate_bill(1000.0, [None, 0]), [0.0, 0.0])

    def test_no_bill_gives_zeros_and_no_exception(self):
        """A missing bill is the caller's decision, never an error here (M4)."""
        self.assertEqual(allocate_bill(None, [1, 2]), [0.0, 0.0])
        self.assertEqual(allocate_bill(-5.0, [1, 2]), [0.0, 0.0])

    def test_a_tiny_weight_still_gets_a_positive_share(self):
        """Rounding a share down to zero would delete a session from the bill."""
        shares = allocate_bill(10.0, [1, 0.001])
        self.assertGreater(shares[1], 0.0)
        self.assertEqual(round(sum(shares), 4), 10.0)


class CcusageParserTests(unittest.TestCase):
    """`sources/external/ccusage.py`: the CLI's JSON as a weight map, never raising."""

    def test_a_recorded_sample_parses_into_weights(self):
        costs = ccusage.session_costs(SAMPLE)
        self.assertEqual(costs["ses_cc_a"], 12.5)
        self.assertEqual(costs["ses_cc_b"], 5.25)
        self.assertEqual(costs["ses_cc_d"], 2.0, "totalCost is the fallback id of the cost")

    def test_an_entry_with_no_cost_is_skipped_not_zeroed(self):
        self.assertNotIn("ses_cc_no_cost", ccusage.session_costs(SAMPLE))

    def test_a_bare_list_is_accepted(self):
        text = json.dumps([{"id": "x", "cost": 3.0}, {"sessionId": "y", "cost": 1.0}])
        self.assertEqual(ccusage.session_costs(text), {"x": 3.0, "y": 1.0})

    def test_garbage_and_empty_give_no_weights_and_no_exception(self):
        for text in ("not json", "", "{}", "[]", "[1, 2, 3]", None):
            self.assertEqual(ccusage.session_costs(text), {})

    def test_ids_name_the_sessions_the_tool_reported(self):
        self.assertEqual(ccusage.session_ids(SAMPLE),
                         ["ses_cc_a", "ses_cc_b", "ses_cc_c", "ses_cc_d"])

    def test_read_reports_both_answers_and_whether_the_cli_spoke(self):
        answer = ccusage.read(SAMPLE)
        self.assertTrue(answer["available"])
        self.assertEqual(answer["ids"], ccusage.session_ids(SAMPLE))
        self.assertFalse(ccusage.read(None)["available"],
                         "the CLI is absent on this machine, so no weights are claimed")


class MonthWindowTests(unittest.TestCase):
    """The bill covers a month, so a session outside it takes no share of it."""

    def test_the_month_comes_from_the_stamp(self):
        self.assertEqual(month_of("2026-11-20T11:59:00Z"), "2026-11")
        self.assertIsNone(month_of("2026-1"))
        self.assertIsNone(month_of(None))


class AllocationBlockTests(unittest.TestCase):
    """`summary.spendByProject.allocation` and `rows[].allocatedRub`."""

    def rows(self):
        return [paid("s1", "a", 100), paid("s2", "b", 200), paid("s3", "c", 700)]

    def test_the_shares_are_the_bill_and_each_project_carries_its_own(self):
        block = build_block(self.rows(), 1000.0, fx_rate=90.0, account=BILL_ROW)
        self.assertEqual(block["allocation"], {
            "billRub": 1000.0, "allocatedRub": 1000.0, "weightSource": "tokens",
            "window": "2026-11", "sessions": 3})
        shares = by_project(block)
        self.assertEqual(shares["a"]["allocatedRub"], 100.0)
        self.assertEqual(shares["b"]["allocatedRub"], 200.0)
        self.assertEqual(shares["c"]["allocatedRub"], 700.0)

    def test_a_bill_split_by_ugly_weights_still_sums_to_it(self):
        block = build_block(self.rows(), 1000.0, fx_rate=90.0,
                            account=dict(BILL_ROW, plusvibe={"spendMonthRub": 999.99}))
        self.assertEqual(block["allocation"]["allocatedRub"], 999.99)
        self.assertEqual(round(sum(row["allocatedRub"] for row in block["rows"]), 4),
                         999.99)

    def test_a_session_the_bill_did_not_pay_for_takes_no_share(self):
        """A priced session, another provider and last month all keep their own money."""
        rows = self.rows() + [
            paid("s4", "a", 999, cost=5.0),
            {"session": "s5", "provider": "deepseek", "cost": 0.0, "tokens": 999,
             "project": "a", "startedAt": "2026-11-08T10:00:00Z"},
            paid("s6", "a", 999, day="2026-10-31"),
        ]
        block = build_block(rows, 1000.0, fx_rate=90.0, account=BILL_ROW)
        self.assertEqual(block["allocation"]["sessions"], 3)
        self.assertEqual(by_project(block)["a"]["allocatedRub"], 100.0,
                         "a priced or foreign session was billed for")

    def test_the_live_shape_of_a_plusvibe_session_gets_a_share(self):
        """The gateway's rows carry `cost: 0` and no price: exactly the bill's."""
        block = build_block([paid("s1", "a", 50)], 100.0, fx_rate=90.0,
                            account=dict(BILL_ROW, plusvibe={"spendMonthRub": 100.0}))
        self.assertEqual(block["allocation"]["sessions"], 1)
        self.assertEqual(by_project(block)["a"]["allocatedRub"], 100.0)

    def test_the_allocation_never_enters_rub_the_residual_or_the_kind(self):
        """2.3 sits beside `rub`; the residual still compares confirmed against store."""
        block = build_block(self.rows(), 1000.0, fx_rate=90.0, account=BILL_ROW)
        self.assertEqual(block["rub"], 0.0)
        self.assertEqual(by_project(block)["a"]["rub"], 0.0)
        self.assertEqual(block["residual"], {
            "confirmedRub": 1000.0, "storeRub": 0.0, "unexplainedRub": 1000.0,
            "note": "kiro-credits-and-bills"})
        self.assertEqual(by_project(block)["a"]["kind"], "unknown")

    def test_a_ccusage_answer_makes_the_weights_the_tools(self):
        """The CLI's costs replace the tokens, and `weightSource` says so."""
        block = build_block(self.rows(), 1000.0, fx_rate=90.0, account=BILL_ROW,
                            external={"available": True,
                                      "costs": {"s1": 1.0, "s2": 1.0, "s3": 2.0}})
        self.assertEqual(block["allocation"]["weightSource"], "ccusage")
        shares = by_project(block)
        self.assertEqual([shares[key]["allocatedRub"] for key in ("a", "b", "c")],
                         [250.0, 250.0, 500.0])

    def test_a_session_the_cli_did_not_report_keeps_its_token_weight(self):
        """Weights 1 (the CLI's) / 200 / 700 tokens: `a` keeps its token share."""
        block = build_block(self.rows(), 1000.0, fx_rate=90.0, account=BILL_ROW,
                            external={"available": True, "costs": {"s1": 1.0}})
        shares = by_project(block)
        self.assertEqual(shares["a"]["allocatedRub"], 1.1099)
        self.assertEqual(shares["b"]["allocatedRub"], 221.9756)
        self.assertEqual(round(sum(row["allocatedRub"] for row in block["rows"]), 4),
                         1000.0)

    def test_no_bill_means_no_allocation_and_a_null_share(self):
        """The block says it cannot scope the bill instead of inventing a window."""
        block = build_block(self.rows(), 1000.0, fx_rate=90.0)
        self.assertIsNone(block["allocation"])
        self.assertTrue(all(row["allocatedRub"] is None for row in block["rows"]))

    def test_a_bill_with_no_month_is_not_scoped_either(self):
        block = build_block(self.rows(), 1000.0, fx_rate=90.0,
                            account={"plusvibe": {"spendMonthRub": 1000.0}})
        self.assertIsNone(block["allocation"])

    def test_the_block_without_an_account_keeps_every_other_field(self):
        """The allocation is additive: a caller that never passes an account is unchanged."""
        block = build_block(self.rows(), 1000.0, fx_rate=90.0)
        self.assertEqual(block["rub"], 0.0)
        self.assertEqual(block["residual"]["storeRub"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
