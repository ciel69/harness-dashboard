#!/usr/bin/env python3
"""Owner test for the account source: `harness/sources/account.py`.

    py -3 tests/test_sources_account.py

Proves the four things every source test proves against
``tests/fixtures/state-dir/harness-account.jsonl``. The file is a log of sync
runs and the newest row wins. The three line readers are handed in by the
carrier, so the test passes the very ones `harness.domain.account` exports.
Read-only; the copy for the mtime check lives in ``tempfile``.

Stdlib only, no network.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.domain.account import (  # noqa: E402
    _account_currency, _account_deepseek, _account_plusvibe)
from harness.sources.account import fingerprint, load_account  # noqa: E402
from harness.sources.cache import SourceCache  # noqa: E402

ACCOUNT = ROOT / "tests" / "fixtures" / "state-dir" / "harness-account.jsonl"
GOOD = ('{"at": "2026-11-20T11:59:00Z", "plusvibe": {"spendTodayRub": 18.4,'
        ' "spendMonthRub": 412.6, "balanceRub": 1560.0}}\n')


def load(path):
    return load_account(SourceCache(), str(path), plusvibe_of=_account_plusvibe,
                        deepseek_of=_account_deepseek, currency_of=_account_currency)


class AccountSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """The fixture's one row keeps its spend, balance and legacy flat keys."""
        result = load(ACCOUNT)
        self.assertTrue(result.present)
        self.assertEqual(result.problems, [])
        self.assertEqual(result.data["at"], "2026-11-20T11:59:00Z")
        self.assertEqual(result.data["plusvibe"]["spendTodayRub"], 18.4)
        self.assertEqual(result.data["plusvibe"]["spendMonthRub"], 412.6)
        self.assertEqual(result.data["balanceRub"], 1560.0)
        self.assertEqual(result.data["deepseek"]["balanceUsd"], 17.62)
        # The host snapshot's `/api/v1/key` counter for the key's current month.
        self.assertEqual(result.data["routerai"]["usageMonthly"], 195.5)
        self.assertEqual(result.data["routerai"]["name"], "Pet Projects")

    def test_missing_file_is_an_empty_state(self):
        """Absent is `present=False` with no row, and one named `account-missing`."""
        with tempfile.TemporaryDirectory() as tmp:
            result = load(Path(tmp) / "harness-account.jsonl")
        self.assertFalse(result.present)
        self.assertIsNone(result.data)
        self.assertEqual([p.code for p in result.problems], ["account-missing"])

    def test_broken_row_is_one_problem_and_yields_no_row(self):
        """A spend that is not a number is one `account-unreadable`, not a crash."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-account.jsonl"
            path.write_text(GOOD.replace("18.4", '"lots"'), encoding="utf-8")
            result = load(path)
        self.assertTrue(result.present)
        self.assertIsNone(result.data)
        self.assertEqual([p.code for p in result.problems], ["account-unreadable"])
        self.assertIn("non-numeric spend", result.problems[0].render())

    def test_fingerprint_follows_the_file(self):
        """`(mtime_ns, size)` moves on touch and is stable on a second read."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-account.jsonl"
            shutil.copyfile(ACCOUNT, path)
            before = fingerprint(str(path))
            self.assertIsNotNone(before)
            self.assertEqual(fingerprint(str(path)), before)
            stat = os.stat(path)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(fingerprint(str(path)), before)
        self.assertIsNone(fingerprint(str(ROOT / "no-such-account.jsonl")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
