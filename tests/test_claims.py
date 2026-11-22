#!/usr/bin/env python3
"""Owner test for the `METRICS:` claim and its accuracy.

`.opencode/specs/telemetry-plane/tasks.md` task 9 (requirements 5.4, 5.5, 7.3):

    py -3 tests/test_claims.py

Six cases, and each one is a rule the parser can get wrong:

* a well-formed block parses into numbers;
* a malformed value lands in `malformed` and the other keys survive;
* no block at all gives every expected key in `missing`, and no exception;
* `report: false` gives no claim and no `claim_missing`;
* accuracy: one key matching, one mismatching, one unobserved - `True`, `False`,
  `None`, and the summary counts only the first two;
* a 20 KB tail is read as the 8 KB window cut from the end, so a block at the very
  start of the window is not half-read and reported as a claim.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.telemetry import claims  # noqa: E402

BLOCK = ("All done.\n\n"
         "METRICS: files_changed=4 tests_passed=12 tests_failed=0 duration=38m\n")

# A 20 KB tail whose block sits at the very start, so the 8 KB window the
# launcher cuts (from the end) begins in the middle of that block.
PADDING = ("log line with some worker output in it\n" * 520)
BIG = BLOCK + PADDING + "the final line of the report\n"


class ParseTests(unittest.TestCase):
    def test_well_formed_block_parses_into_numbers(self):
        claim = claims.parse_claim(BLOCK)
        self.assertEqual(claim["capability"], "claimed")
        self.assertEqual(claim["values"],
                         {"files_changed": 4, "tests_passed": 12, "tests_failed": 0})
        self.assertEqual(claim["missing"], [])
        self.assertIsInstance(claim["values"]["files_changed"], int)

    def test_malformed_value_keeps_the_rest_of_the_block(self):
        tail = ("METRICS: files_changed=4 tests_passed=lots tests_failed=0 duration=38m\n")
        claim = claims.parse_claim(tail)
        self.assertEqual(claim["values"], {"files_changed": 4, "tests_failed": 0})
        self.assertTrue(any("tests_passed=lots" in item for item in claim["malformed"]))
        # A key that was written and rejected is wrong, not missing.
        self.assertEqual(claim["missing"], [])

    def test_prose_outside_the_block_is_not_a_metric(self):
        tail = "files_changed=99 tests_passed=99\nhere is my report\n" + BLOCK
        claim = claims.parse_claim(tail)
        self.assertEqual(claim["values"]["files_changed"], 4)
        self.assertEqual(claim["values"]["tests_passed"], 12)
        self.assertIn("files_changed=99 tests_passed=99", claim["prose"])

    def test_unit_value_is_malformed_but_the_key_is_claimed(self):
        """`duration=38m` is the task's own example block: matched, not numbers."""
        claim = claims.parse_claim(BLOCK)
        self.assertNotIn("duration", claim["values"])
        self.assertTrue(claim["malformed"])

    def test_no_block_gives_every_key_missing_and_no_exception(self):
        claim = claims.parse_claim("I finished the task. Nothing else to say.\n")
        self.assertEqual(claim["capability"], "claimed")
        self.assertEqual(claim["values"], {})
        self.assertEqual(sorted(claim["missing"]), sorted(claims.EXPECTED_KEYS))
        self.assertEqual(claims.parse_claim(None)["missing"], list(claims.EXPECTED_KEYS))
        self.assertEqual(claims.parse_claim("")["missing"], list(claims.EXPECTED_KEYS))

    def test_report_false_gives_no_claim_and_no_claim_missing(self):
        claim = claims.parse_claim(BLOCK, report=False)
        self.assertEqual(claim["capability"], "no_claim")
        self.assertEqual(claim["values"], {})
        self.assertEqual(claim["missing"], [])
        self.assertNotIn("claim_missing", claim)

    def test_twenty_kilobyte_tail_is_not_half_read(self):
        self.assertGreater(len(BIG.encode("utf-8")), 20000)
        window = claims.tail_window(BIG)
        self.assertLessEqual(len(window.encode("utf-8")), claims.TAIL_BYTES)
        claim = claims.parse_claim(window)
        # The cut lands inside the block, so its prefix is gone: the answer is a
        # missing block with every key, never a claim invented from the stump.
        self.assertEqual(claim["values"], {})
        self.assertEqual(sorted(claim["missing"]), sorted(claims.EXPECTED_KEYS))
        # The same tail with the block whole at the end of the window parses.
        tail = PADDING + BLOCK
        size = len(claims.tail_window(tail).encode("utf-8"))
        self.assertEqual(size, claims.TAIL_BYTES)
        whole = claims.parse_claim(claims.tail_window(tail))
        self.assertEqual(whole["values"]["files_changed"], 4)
        self.assertNotIn("files_changed", whole["missing"])


class AccuracyTests(unittest.TestCase):
    def test_one_match_one_mismatch_one_unobserved(self):
        claim = {"capability": "claimed",
                 "values": {"files_changed": 4, "tests_passed": 12, "tests_failed": 0},
                 "missing": [], "malformed": []}
        # The plane counted three files, the tests passed as claimed, and the test
        # run recorded no failures figure at all.
        result = claims.accuracy(claim, {"files_changed": 3, "tests_passed": 12,
                                         "tests_failed": None})
        self.assertIs(result["keys"]["files_changed"]["match"], False)
        self.assertIs(result["keys"]["tests_passed"]["match"], True)
        self.assertIs(result["keys"]["tests_failed"]["match"], None)
        self.assertEqual(result["summary"], {"compared": 2, "matched": 1, "mismatched": 1})

    def test_no_observation_at_all_is_no_mismatch(self):
        claim = claims.parse_claim(BLOCK)
        result = claims.accuracy(claim, {})
        self.assertEqual(result["summary"], {"compared": 0, "matched": 0, "mismatched": 0})
        self.assertIs(result["keys"]["files_changed"]["match"], None)


class MainTests(unittest.TestCase):
    def test_stdin_gives_the_parser_own_json(self):
        script = str(ROOT / "harness" / "telemetry" / "claims.py")
        done = subprocess.run([sys.executable, script, "--stdin"], input=BLOCK,
                              capture_output=True, text=True, encoding="utf-8",
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        self.assertEqual(done.returncode, 0, done.stderr)
        claim = json.loads(done.stdout)
        self.assertEqual(claim["values"]["files_changed"], 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
