#!/usr/bin/env python3
"""Owner test for the Orca source: `harness/sources/orca.py`.

    py -3 tests/test_sources_orca.py

Proves the four things every source test proves against
``tests/fixtures/state-dir/orca-orch.json``. The fixture keeps `<FIXTURE>` in
every path, so `repo_root` resolves nowhere on purpose: the test proves the
flat dispatch list and the key set, not this machine's directory layout.
Read-only; the copy for the mtime check lives in ``tempfile``.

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
from harness.sources.orca import (  # noqa: E402
    fingerprint, load_dispatches, load_orca_task_keys)

ORCA = ROOT / "tests" / "fixtures" / "state-dir" / "orca-orch.json"
GOOD = {"tasks": {"demo/a": {"task": "a", "repo": "demo",
                             "dispatches": [{"role": "backend", "status": "done",
                                             "startedAt": "2026-11-05T09:00:00Z",
                                             "costRub": 1.5}]}}}


class OrcaSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """The three fixture tasks give their key set and an empty dispatch list."""
        cache = SourceCache()
        keys = load_orca_task_keys(cache, str(ORCA))
        self.assertTrue(keys.present)
        self.assertEqual(keys.data, {"demo-showcase/1.1", "demo-showcase/1.2",
                                     "demo-showcase/2.2"})
        self.assertEqual(load_dispatches(cache, str(ORCA)).data, [])

    def test_dispatches_are_flattened_one_per_run(self):
        """A dispatch keeps its repo, role, day and amount on the flat list."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "orca-orch.json"
            path.write_text(json.dumps(GOOD), encoding="utf-8")
            result = load_dispatches(SourceCache(), str(path))
        self.assertTrue(result.present)
        self.assertEqual(result.data, [{"id": None, "claim": None,
                                        "repo": "demo", "task": "a", "role": "backend",
                                        "status": "done",
                                        "startedAt": "2026-11-05T09:00:00Z",
                                        "day": "2026-11-05", "costRub": 1.5,
                                        "costSource": ""}])

    def test_missing_file_is_an_empty_state(self):
        """Nothing is proven missing from a file never read: empty set, empty list."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "orca-orch.json"
            keys = load_orca_task_keys(SourceCache(), str(path))
            dispatches = load_dispatches(SourceCache(), str(path))
        self.assertFalse(keys.present)
        self.assertEqual(keys.data, set())
        self.assertFalse(dispatches.present)
        self.assertEqual(dispatches.data, [])

    def test_unparsable_file_is_one_problem_and_no_data(self):
        """A state file that does not parse is one `orca-unreadable`, never a raise."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "orca-orch.json"
            path.write_text("{not json", encoding="utf-8")
            result = load_dispatches(SourceCache(), str(path))
        self.assertTrue(result.present)
        self.assertEqual(result.data, [])
        self.assertEqual([p.code for p in result.problems], ["orca-unreadable"])
        self.assertIn("orca state unreadable", result.problems[0].render())

    def test_fingerprint_follows_the_file(self):
        """`(mtime_ns, size)` moves on touch and is stable on a second read."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "orca-orch.json"
            shutil.copyfile(ORCA, path)
            before = fingerprint(str(path))
            self.assertIsNotNone(before)
            self.assertEqual(fingerprint(str(path)), before)
            stat = os.stat(path)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(fingerprint(str(path)), before)
        self.assertIsNone(fingerprint(str(ROOT / "no-such-orca.json")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
