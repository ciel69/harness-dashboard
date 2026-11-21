#!/usr/bin/env python3
"""Owner test for the ledger source: `harness/sources/ledger.py`.

    py -3 tests/test_sources_ledger.py

The four things every source test proves, against
``tests/fixtures/state-dir/harness-ledger.jsonl`` (never the live state dir):

1. the happy path keeps the data shape the carrier renders - concrete values;
2. a missing file is ``present=False``, an empty list and no problem;
3. a broken row is one ``Problem`` with a meaningful code while its neighbours
   still load;
4. ``fingerprint()`` changes when the file moves and not on a second read.

Reads only; the copy for the mtime check is written in ``tempfile``.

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

from harness.domain.violations import row_violations  # noqa: E402
from harness.sources.cache import SourceCache  # noqa: E402
from harness.sources.ledger import fingerprint, load_ledger  # noqa: E402

LEDGER = ROOT / "tests" / "fixtures" / "state-dir" / "harness-ledger.jsonl"
HAPPY_ROWS = 6


def load(path, strict=False):
    return load_ledger(SourceCache(), str(path), strict, violations_of=row_violations)


class LedgerSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """Requirement 4.2: the rows keep their keys and their numbers."""
        result = load(LEDGER)
        self.assertTrue(result.present)
        self.assertEqual(result.problems, [])
        rows = {row["key"]: row for row in result.data}
        self.assertEqual(len(rows), HAPPY_ROWS)
        self.assertEqual(rows["demo-showcase/1.1"]["outcome"], "merged")
        self.assertEqual(rows["demo-showcase/1.1"]["minutesTotal"], 44.0)
        self.assertEqual(rows["demo-showcase/1.1"]["attempts"], 1)

    def test_fixture_derives_numeric_and_parsed_fields(self):
        """Requirement 4.2: the derived fields are still computed, not passed on."""
        rows = {row["key"]: row for row in load(LEDGER).data}
        active = rows["demo-showcase/2.2"]
        self.assertEqual(active["credits"], 2.75)
        self.assertEqual(active["creditCap"], 15.0)
        self.assertFalse(active["overCap"])
        self.assertEqual(active["createdAtParsed"], "2026-11-17T08:00:00+00:00")
        self.assertEqual(rows["demo-showcase/1.3"]["violationKinds"],
                         ["task-over-30min", "continue-after-gate"])


    def test_missing_file_is_an_empty_state(self):
        """Requirement 4.2: an absent ledger is `present=False`, never a problem."""
        with tempfile.TemporaryDirectory() as tmp:
            result = load(Path(tmp) / "harness-ledger.jsonl")
        self.assertFalse(result.present)
        self.assertEqual(result.data, [])
        self.assertEqual(result.problems, [])

    def test_broken_row_is_one_problem_and_rows_still_load(self):
        """Requirement 4.3: one bad line is one `ledger-row-<n>`, the rest load."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-ledger.jsonl"
            path.write_text(
                '{"key": "a/1", "repo": "a", "task": "1", "outcome": "merged",'
                ' "createdAt": "2026-11-05T10:00:00Z"}\n'
                '{"repo": "a", "task": "2", "outcome": "merged"}\n'
                '{"key": "a/3", "repo": "a", "task": "3", "outcome": "merged",'
                ' "createdAt": "2026-11-05T10:00:00Z"}\n',
                encoding="utf-8",
            )
            result = load(path)
        self.assertTrue(result.present)
        # A row is reported, never dropped: the good ones keep their keys and the
        # broken one is still on the board with the key it does not have.
        self.assertEqual(len(result.data), 3)
        self.assertEqual([row.get("key") for row in result.data], ["a/1", None, "a/3"])
        # A row can yield more than one finding; every one of them names row 2.
        self.assertTrue(result.problems)
        self.assertEqual({p.code for p in result.problems}, {"ledger-row-2"})
        self.assertIn("missing key, createdAt", result.problems[0].render())


    def test_fingerprint_follows_the_file(self):
        """Requirement 4.2: `(mtime_ns, size)` moves on touch, stable otherwise."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness-ledger.jsonl"
            shutil.copyfile(LEDGER, path)
            before = fingerprint(str(path))
            self.assertIsNotNone(before)
            self.assertEqual(fingerprint(str(path)), before)
            stat = os.stat(path)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(fingerprint(str(path)), before)

    def test_fingerprint_of_a_missing_file_is_none(self):
        """Requirement 4.2: nothing to read is None, not a zero-sized stat."""
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(fingerprint(str(Path(tmp) / "absent.jsonl")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
