#!/usr/bin/env python3
"""Owner test for `rules.list` and `review.list`: parity with the old document,
and who a new review moves.

`.opencode/specs/live-dashboard/tasks.md` task 7:

    py -3 tests/test_blocks_rules.py

Two behaviours:

1. **parity** - the old document is the **frozen** pre-block `/api/state`
   payload (`tests/fixtures/golden/legacy-state.json`) on
   `tests/fixtures/state-dir` with `NOW = 2026-11-20T12:00:00Z` (the fixture and
   clock `tests/test_blocks_overview.py` uses). The paths `rules` and `reviews`
   must hold the old document's values exactly (property P8), folded through
   `legacy_state.portable`; the registry must still import and own both paths,
   neither of which an `overview.*` block carries.
2. **a new review file moves one block** - on a copy of the fixture, a valid
   `harness-review-*.json` added to the reviews directory changes `review.list`'s
   revision and leaves `rules.list`'s revision alone. The fingerprint of
   `reviews` is the directory, so the whole directory is the block's content.

Stdlib only, no network, no writes outside temp dirs.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
import tempfile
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
from harness.app.blocks.revision import block_revision  # noqa: E402
from harness.config import resolve_paths  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
STATE_DIR = ROOT / "tests" / "fixtures" / "state-dir"
EVALS = STATE_DIR / "harness-evals.jsonl"

SHIPPED = ("rules.list", "review.list")

# The design's "Реестр блоков" row for each block: carries, needs, clock.
DESIGN = {
    "rules.list": (("rules",), ("rules",), "none"),
    "review.list": (("reviews",), ("reviews",), "none"),
}


def at_path(document, path):
    """The value at a dotted document path, or a marker when it is not there."""
    current = document
    for step in path.split("."):
        if not isinstance(current, dict) or step not in current:
            return "<missing>"
        current = current[step]
    return current


def paths_map(state_dir):
    return resolve_paths(str(state_dir), str(Path(state_dir) / EVALS.name), None)


def build(block_id, paths, now=NOW):
    """One block's `BlockResult` over `paths`, with the guard of its own needs."""
    block = registry.get(block_id)
    reads = Reads(paths, clock=lambda: now)
    context = BlockContext(reads=GuardedReads(reads, block.needs), now=now,
                           paths=paths, allow_run=False)
    return block.collector(context)


class ParityTests(unittest.TestCase):
    """The old document is the oracle: both paths must match it exactly."""

    @classmethod
    def setUpClass(cls):
        cls.paths = paths_map(STATE_DIR)
        cls.old = legacy_state.load()
        cls.results = {block_id: build(block_id, cls.paths)
                       for block_id in SHIPPED}

    def test_every_carried_path_equals_the_old_document(self):
        for block_id in SHIPPED:
            block = registry.get(block_id)
            produced = legacy_state.portable(self.results[block_id].data)
            for path in block.carries:
                with self.subTest(block=block_id, path=path):
                    self.assertEqual(at_path(produced, path),
                                     at_path(self.old, path))

    def test_the_registry_imports_and_owns_both_paths(self):
        """An import is the check: a duplicate id or a path conflict raises."""
        table = registry.all()
        for block_id in SHIPPED:
            self.assertIn(block_id, table)
        owners = {path: block_id for block_id, block in table.items()
                  for path in block.carries}
        self.assertEqual(owners.get("rules"), "rules.list")
        self.assertEqual(owners.get("reviews"), "review.list")

    def test_the_descriptors_are_the_design_row(self):
        for block_id in SHIPPED:
            block = registry.get(block_id)
            carries, needs, clock = DESIGN[block_id]
            with self.subTest(block=block_id):
                self.assertEqual(block.carries, carries)
                self.assertEqual(block.needs, needs)
                self.assertEqual(block.clock, clock)
                self.assertFalse(block.slow)
                self.assertFalse(block.inline)
                self.assertFalse(block.warm)


class NewReviewMovesOneBlockTests(unittest.TestCase):
    """An added review is content of `review.list` and of nothing else."""

    def test_a_new_review_file_changes_review_list_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state-dir"
            shutil.copytree(STATE_DIR, state_dir)
            paths = paths_map(state_dir)
            before = {
                block_id: block_revision(build(block_id, paths).data)
                for block_id in SHIPPED
            }

            added = state_dir / "harness-reviews" / "harness-review-2026-11-19.json"
            added.write_text(json.dumps({
                "date": "2026-11-19",
                "history": {"lines": 1},
                "decide": [],
            }), encoding="utf-8")

            after = {
                block_id: block_revision(build(block_id, paths).data)
                for block_id in SHIPPED
            }
            self.assertNotEqual(after["review.list"], before["review.list"])
            self.assertEqual(after["rules.list"], before["rules.list"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
