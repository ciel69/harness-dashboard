#!/usr/bin/env python3
"""Owner test for the evals source: `harness/sources/evals.py`.

    py -3 tests/test_sources_evals.py

Proves the four things every source test proves against
``tests/fixtures/state-dir/harness-evals.jsonl``. The file is documented as
optional, so a missing one is an empty matrix, not a problem. Read-only; the
copy for the mtime check lives in ``tempfile``.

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
from harness.sources.evals import fingerprint, load_evals  # noqa: E402

EVALS = ROOT / "tests" / "fixtures" / "state-dir" / "harness-evals.jsonl"
GOOD = ('{"run": "run_x", "task": "1.1", "result": "pass",'
        ' "at": "2026-11-06T12:00:00Z", "minutes": 12.5}\n')


def load(path):
    return load_evals(SourceCache(), str(path))


class EvalsSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """The one fixture run keeps its keys, numbers and parsed timestamp."""
        result = load(EVALS)
        self.assertTrue(result.present)
        self.assertEqual(result.problems, [])
        self.assertEqual(len(result.data), 1)
        run = result.data[0]
        self.assertEqual(run["run"], "run_demo")
        self.assertEqual(run["result"], "pass")
        self.assertEqual(run["minutes"], 12.5)
        self.assertEqual(run["gateRounds"], 1.0)
        self.assertEqual(run["atParsed"], "2026-11-06T12:00:00+00:00")

    def test_missing_file_is_an_empty_state(self):
        """The file is optional: absent is `present=False`, no problem, no rows."""
        with tempfile.TemporaryDirectory() as tmp:
            result = load(Path(tmp) / "harness-evals.jsonl")
        self.assertFalse(result.present)
        self.assertEqual(result.data, [])
        self.assertEqual(result.problems, [])

    def test_broken_row_is_one_problem_and_the_rest_load(self):
        """An unknown `result` is one `eval-row-2`; both neighbours still load."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-evals.jsonl"
            path.write_text(GOOD + GOOD.replace('"pass"', '"maybe"') + GOOD,
                            encoding="utf-8")
            result = load(path)
        self.assertEqual(len(result.data), 3)
        self.assertEqual([p.code for p in result.problems], ["eval-row-2"])
        self.assertIn("unknown result 'maybe'", result.problems[0].render())

    def test_fingerprint_follows_the_file(self):
        """`(mtime_ns, size)` moves on touch and is stable on a second read."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-evals.jsonl"
            shutil.copyfile(EVALS, path)
            before = fingerprint(str(path))
            self.assertIsNotNone(before)
            self.assertEqual(fingerprint(str(path)), before)
            stat = os.stat(path)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(fingerprint(str(path)), before)
        self.assertIsNone(fingerprint(str(ROOT / "no-such-evals.jsonl")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
