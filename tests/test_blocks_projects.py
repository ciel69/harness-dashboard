#!/usr/bin/env python3
"""Owner test for `projects.list`: parity of `summary.specs` and `summary.projects`.

`.opencode/specs/live-dashboard/tasks.md` task 9:

    py -3 tests/test_blocks_projects.py

The old document is the **frozen** pre-block `/api/state` payload
(`tests/fixtures/golden/legacy-state.json`) on `tests/fixtures/state-dir` with
`NOW = 2026-11-20T12:00:00Z` (the fixture and clock `tests/test_state_parity.py`
and `tests/test_blocks_overview.py` use). Both paths the block carries must hold
the old document's value at that path - property P8, folded through
`legacy_state.portable` - and the block's policy must stay the design's row: the
two paths, five read labels, the day clock, neither inline nor warm.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
for entry in (ROOT, FIXTURES):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import legacy_state  # noqa: E402  (the frozen old document)
from harness.app.blocks import registry  # noqa: E402
from harness.app.blocks.descriptor import BlockContext  # noqa: E402
from harness.app.blocks.guarded import GuardedReads  # noqa: E402
from harness.app.blocks.reads import Reads  # noqa: E402
from harness.config import resolve_paths  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
STATE_DIR = ROOT / "tests" / "fixtures" / "state-dir"
EVALS = STATE_DIR / "harness-evals.jsonl"
BLOCK_ID = "projects.list"


def at_path(document, path):
    """The value at a dotted document path, or a marker when it is not there."""
    current = document
    for step in path.split("."):
        if not isinstance(current, dict) or step not in current:
            return "<missing>"
        current = current[step]
    return current


def paths_map():
    return resolve_paths(str(STATE_DIR), str(EVALS), None)


class ProjectsParityTests(unittest.TestCase):
    """One fixture, one old document, one comparison for the block."""

    @classmethod
    def setUpClass(cls):
        cls.paths = paths_map()
        cls.old = legacy_state.load()
        block = registry.get(BLOCK_ID)
        context = BlockContext(reads=GuardedReads(Reads(cls.paths, clock=lambda: NOW),
                                                  block.needs),
                               now=NOW, paths=cls.paths, allow_run=False)
        cls.result = block.collector(context)

    def test_every_carried_path_equals_the_old_document(self):
        block = registry.get(BLOCK_ID)
        produced = legacy_state.portable(self.result.data)
        for path in block.carries:
            with self.subTest(path=path):
                self.assertEqual(at_path(produced, path),
                                 at_path(self.old, path))

    def test_the_block_declares_the_design_policy(self):
        block = registry.get(BLOCK_ID)
        self.assertEqual(block.carries, ("summary.specs", "summary.projects"))
        self.assertEqual(block.needs, ("ledger", "journal", "overhead",
                                       "dispatches", "pricing"))
        self.assertEqual(block.clock, "day")
        self.assertFalse(block.slow)
        self.assertFalse(block.inline)
        self.assertFalse(block.warm)


if __name__ == "__main__":
    unittest.main(verbosity=2)
