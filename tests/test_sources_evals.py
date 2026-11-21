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
from harness.sources.evals import TASK_ID, fingerprint, load_evals, load_eval_tasks  # noqa: E402
from harness.app import jobs  # noqa: E402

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


class EvalTasksTests(unittest.TestCase):
    """`load_eval_tasks` (W5a): the picker's list, and the one pattern behind it."""

    def tasks(self, payload):
        """The picker's list for one `tasks.json` payload, in a temp lab dir."""
        import json
        with tempfile.TemporaryDirectory() as tmp:
            if payload is not None:
                with open(Path(tmp) / "tasks.json", "w", encoding="utf-8") as handle:
                    json.dump(payload, handle)
            return load_eval_tasks(tmp)

    def test_missing_lab_is_an_empty_picker(self):
        """A lab with no `tasks.json` is an empty list, never an error."""
        self.assertEqual(self.tasks(None), [])

    def test_ids_are_read_from_every_shape_and_deduplicated(self):
        """`{tasks: [...]}`, both item spellings, one id once, sorted."""
        payload = {"tasks": [{"id": "b"}, {"task": "a"}, "c", {"name": "a"},
                             {"id": "not a task"}, {"id": None}]}
        self.assertEqual(self.tasks(payload), ["a", "b", "c"])

    def test_bare_list_is_accepted_and_other_shapes_are_empty(self):
        self.assertEqual(self.tasks(["x", "y"]), ["x", "y"])
        self.assertEqual(self.tasks({"tasks": "nope"}), [])
        self.assertEqual(self.tasks({"other": []}), [])

    def test_task_pattern_matches_the_runner(self):
        """The source may not import `app`, so its copy of the pattern is pinned here."""
        self.assertEqual(TASK_ID.pattern, jobs.TASK_ID.pattern)
        for value in ("fixture-1", "a.b_c", "1.1", "x" * 64):
            self.assertIsNotNone(TASK_ID.match(value), value)
        for value in ("", "a b", "a;b", "x" * 65):
            self.assertIsNone(TASK_ID.match(value), value)


if __name__ == "__main__":
    unittest.main(verbosity=2)
