#!/usr/bin/env python3
"""Owner test for the reviews source: `harness/sources/reviews.py`.

    py -3 tests/test_sources_reviews.py

Proves the four things every source test proves against
``tests/fixtures/state-dir/harness-reviews/`` - the JSON report and its markdown
twin. Read-only; the copy for the mtime check lives in ``tempfile``.

Stdlib only, no network.
"""

from __future__ import annotations

import json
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
from harness.sources.reviews import fingerprint, load_reviews  # noqa: E402

REVIEWS = ROOT / "tests" / "fixtures" / "state-dir" / "harness-reviews"
GOOD = {"date": "2026-11-18", "history": {"tasks": 4}, "decide": []}


def write(directory, name, payload):
    path = Path(directory) / name
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class ReviewsSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """The fixture review keeps its date, decision and parsed markdown."""
        result = load_reviews(SourceCache(), str(REVIEWS))
        self.assertTrue(result.present)
        self.assertEqual(result.problems, [])
        self.assertEqual(len(result.data), 1)
        review = result.data[0]
        self.assertEqual(review["file"], "harness-review-2026-11-18.json")
        self.assertEqual(review["date"], "2026-11-18")
        self.assertEqual(review["history"]["tasks"], 4)
        self.assertEqual(review["decide"], [{"id": "work-limit", "verdict": "keep",
                                             "reason": "fixture decision"}])
        self.assertEqual(review["markdown"]["file"], "harness-review-2026-11-18.md")
        self.assertIn("1 over 30 minutes", review["parsed"]["historyLine"])

    def test_missing_directory_is_an_empty_state(self):
        """A harness that never produced a review still renders: nothing to read."""
        with tempfile.TemporaryDirectory() as tmp:
            result = load_reviews(SourceCache(), str(Path(tmp) / "harness-reviews"))
        self.assertFalse(result.present)
        self.assertEqual(result.data, [])
        self.assertEqual(result.problems, [])

    def test_broken_report_is_one_problem_and_the_rest_load(self):
        """A report missing `decide` is one `review-<file>`; the other still lands."""
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "harness-review-2026-11-18.json", GOOD)
            write(tmp, "harness-review-2026-11-19.json",
                  {"date": "2026-11-19", "history": {}})
            result = load_reviews(SourceCache(), str(tmp))
        self.assertEqual([r["date"] for r in result.data], ["2026-11-18", "2026-11-19"])
        self.assertEqual([p.code for p in result.problems],
                         ["review-harness-review-2026-11-19.json"])
        self.assertIn("missing decide", result.problems[0].render())

    def test_fingerprint_follows_the_file(self):
        """The directory fingerprint moves on touch and is stable on a re-read."""
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(REVIEWS, Path(tmp) / "reviews")
            directory = Path(tmp) / "reviews"
            before = fingerprint(str(directory))
            self.assertIsNotNone(before)
            self.assertEqual(fingerprint(str(directory)), before)
            target = directory / "harness-review-2026-11-18.json"
            stat = os.stat(target)
            os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(fingerprint(str(directory)), before)
        self.assertIsNone(fingerprint(str(ROOT / "no-such-reviews")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
