#!/usr/bin/env python3
"""Owner test for the overhead source: `harness/sources/overhead.py`.

    py -3 tests/test_sources_overhead.py

Proves the four things every source test proves against
``tests/fixtures/state-dir/harness-overhead.jsonl``. This reader is stricter than
the others: a broken row is skipped, not repaired. Read-only; the copy for the
mtime check lives in ``tempfile``.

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

from harness.sources.cache import SourceCache  # noqa: E402
from harness.sources.overhead import fingerprint, load_overhead  # noqa: E402

OVERHEAD = ROOT / "tests" / "fixtures" / "state-dir" / "harness-overhead.jsonl"
GOOD = ('{"key": "session:s1", "kind": "session", "at": "2026-11-05",'
        ' "costRub": 2.75, "priced": true}\n')


def load(path):
    return load_overhead(SourceCache(), str(path))


class OverheadSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """The four fixture rows keep their kinds, flags and amounts."""
        result = load(OVERHEAD)
        self.assertTrue(result.present)
        self.assertEqual(result.problems, [])
        rows = {row["key"]: row for row in result.data}
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows["session:ses_fixture_a"]["kind"], "session")
        self.assertEqual(rows["session:ses_fixture_a"]["costRub"], 2.75)
        self.assertTrue(rows["session:ses_fixture_a"]["priced"])
        self.assertFalse(rows["session:ses_fixture_b"]["priced"])
        self.assertIsNone(rows["session:ses_fixture_b"]["costRub"])
        self.assertEqual(rows["kiro:fixture01"]["credits"], 1.2)

    def test_missing_file_is_an_empty_state(self):
        """The producer has not run yet: absent is `present=False`, no problem."""
        with tempfile.TemporaryDirectory() as tmp:
            result = load(Path(tmp) / "harness-overhead.jsonl")
        self.assertFalse(result.present)
        self.assertEqual(result.data, [])
        self.assertEqual(result.problems, [])

    def test_broken_row_is_one_problem_and_the_rest_load(self):
        """An unknown `kind` is one `overhead-row-2` and the row is skipped."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-overhead.jsonl"
            path.write_text(GOOD + GOOD.replace('"session"', '"mystery"') + GOOD,
                            encoding="utf-8")
            result = load(path)
        self.assertEqual(len(result.data), 2)
        self.assertEqual([p.code for p in result.problems], ["overhead-row-2"])
        self.assertIn("unknown kind 'mystery'", result.problems[0].render())

    def test_priced_flag_must_agree_with_the_amount(self):
        """A price without its flag, or a flag without a price, is a problem."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-overhead.jsonl"
            path.write_text(GOOD.replace("true", "false"), encoding="utf-8")
            result = load(path)
        self.assertEqual([p.code for p in result.problems], ["overhead-row-1"])
        self.assertIn("priced=false with costRub 2.75", result.problems[0].render())

    def test_fingerprint_follows_the_file(self):
        """`(mtime_ns, size)` moves on touch and is stable on a second read."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-overhead.jsonl"
            shutil.copyfile(OVERHEAD, path)
            before = fingerprint(str(path))
            self.assertIsNotNone(before)
            self.assertEqual(fingerprint(str(path)), before)
            stat = os.stat(path)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(fingerprint(str(path)), before)
        self.assertIsNone(fingerprint(str(ROOT / "no-such-overhead.jsonl")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
