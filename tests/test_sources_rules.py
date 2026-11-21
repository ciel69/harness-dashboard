#!/usr/bin/env python3
"""Owner test for the rules source: `harness/sources/rules.py`.

    py -3 tests/test_sources_rules.py

Proves the four things every source test proves, against
``tests/fixtures/state-dir/harness-rules.jsonl``. Read-only; the copy for the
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

from harness.domain.violations import outcome_of  # noqa: E402
from harness.sources.cache import SourceCache  # noqa: E402
from harness.sources.rules import fingerprint, load_rules  # noqa: E402

RULES = ROOT / "tests" / "fixtures" / "state-dir" / "harness-rules.jsonl"
GOOD = ('{"id": "a", "status": "active", "metric": "violations:task-over-30min",'
        ' "text": "t"}\n')


def load(path):
    return load_rules(SourceCache(), str(path), outcome_of=outcome_of)


class RulesSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """The three fixture rules keep their ids, statuses and derived kinds."""
        result = load(RULES)
        self.assertTrue(result.present)
        self.assertEqual(result.problems, [])
        rules = {rule["id"]: rule for rule in result.data}
        self.assertEqual(sorted(rules), ["first-gate", "no-continue", "work-limit"])
        self.assertEqual(rules["work-limit"]["status"], "active")
        self.assertEqual(rules["work-limit"]["thresholds"], {"max": 30})
        self.assertEqual(rules["work-limit"]["kind"], "task-over-30min")
        self.assertEqual(rules["no-continue"]["status"], "legacy")

    def test_missing_file_is_an_empty_state(self):
        """An absent rules file is `present=False` with nothing to report."""
        with tempfile.TemporaryDirectory() as tmp:
            result = load(Path(tmp) / "harness-rules.jsonl")
        self.assertFalse(result.present)
        self.assertEqual(result.data, [])
        self.assertEqual(result.problems, [])

    def test_broken_row_is_one_problem_and_the_rest_load(self):
        """One unknown status is one `rule-row-2`; both neighbours still load."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-rules.jsonl"
            path.write_text(
                GOOD + GOOD.replace('"active"', '"bogus"') + GOOD, encoding="utf-8")
            result = load(path)
        self.assertEqual(len(result.data), 3)
        self.assertEqual([p.code for p in result.problems], ["rule-row-2"])
        self.assertIn("unknown status 'bogus'", result.problems[0].render())

    def test_fingerprint_follows_the_file(self):
        """`(mtime_ns, size)` moves on touch and is stable on a second read."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-rules.jsonl"
            shutil.copyfile(RULES, path)
            before = fingerprint(str(path))
            self.assertIsNotNone(before)
            self.assertEqual(fingerprint(str(path)), before)
            stat = os.stat(path)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(fingerprint(str(path)), before)
        self.assertIsNone(fingerprint(str(ROOT / "no-such-rules.jsonl")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
