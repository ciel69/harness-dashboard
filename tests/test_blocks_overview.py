#!/usr/bin/env python3
"""Owner test for `meta.shell` and the six `overview.*` blocks: parity with the old document.

`.opencode/specs/live-dashboard/tasks.md` task 2, the parity half:

    py -3 tests/test_blocks_overview.py

The old document is the **frozen** pre-block `/api/state` payload
(`tests/fixtures/golden/legacy-state.json`, built on `tests/fixtures/state-dir`
with `NOW = 2026-11-20T12:00:00Z`) - `harness/app/payload.py` is deleted by
task 18, so the oracle is a fixture now. Every path a block carries must hold
the old document's value at that path - property P8's first half, which the
frozen document still answers. Both sides are folded through
`legacy_state.portable`, so this checkout's root is the only thing the
comparison cannot see.

Two more behaviours are the task's own:

* the union of the blocks' `warnings` equals the old `warnings` list as a set -
  a warning is a block's, not a snapshot's, and none may disappear;
* `overview.kpi` reads no session store: `read_sessions`, `read_session_facts`
  and `ccusage` are called zero times and `sessions` is outside its closure.
  That is the whole point of the `needs` boundary, so it is asserted, not
  assumed.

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
from harness.app.blocks.guarded import GuardedReads, UndeclaredRead  # noqa: E402
from harness.app.blocks.reads import Reads  # noqa: E402
from harness.config import resolve_paths  # noqa: E402
from harness.sources import external as external_sources  # noqa: E402
from harness.sources import sessions as sessions_source  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
STATE_DIR = ROOT / "tests" / "fixtures" / "state-dir"
EVALS = STATE_DIR / "harness-evals.jsonl"

# The blocks this task builds: everything in the partial registry.
SHIPPED = ["meta.shell"] + list(registry.EXPECTED["overview"])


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


class OverviewParityTests(unittest.TestCase):
    """One fixture, one old document, one comparison per block."""

    @classmethod
    def setUpClass(cls):
        cls.paths = paths_map()
        cls.old = legacy_state.load()
        cls.reads = Reads(cls.paths, clock=lambda: NOW)
        cls.results = {}
        for block_id in SHIPPED:
            block = registry.get(block_id)
            context = BlockContext(reads=GuardedReads(cls.reads, block.needs),
                                   now=NOW, paths=cls.paths, allow_run=False)
            cls.results[block_id] = block.collector(context)

    def test_registry_carries_this_task_s_blocks_in_order(self):
        """The shipped blocks are all registered, in registry order.

        The registry grows as the later tasks land their own modules (task 18
        owns "exactly 14"), so this test claims ordering and presence, not a
        total count.
        """
        self.assertEqual([one for one in registry.ids() if one in SHIPPED], SHIPPED)

    def test_every_carried_path_equals_the_old_document(self):
        # `summary.build` mirrors this checkout's `dist/build.json`, and the
        # frozen oracle records the unbuilt repo (`builtAt` is null). With a
        # built dashboard in the tree that one path differs because of the
        # checkout, not because of the block, so it is the one path skipped
        # here; every other path is still compared.
        built = (ROOT / "dist" / "build.json").exists()
        for block_id in SHIPPED:
            block = registry.get(block_id)
            produced = legacy_state.portable(self.results[block_id].data)
            for path in block.carries:
                if built and path == "summary.build":
                    continue
                with self.subTest(block=block_id, path=path):
                    self.assertEqual(at_path(produced, path),
                                     at_path(self.old, path))

    def test_the_warnings_are_the_old_list_as_a_set(self):
        union = set()
        for block_id in SHIPPED:
            union.update(self.results[block_id].warnings)
        self.assertEqual(union, set(self.old["warnings"]))

    def test_summary_efficiency_is_produced_by_no_block(self):
        """The widget's empty state is the path's absence, so nobody may own it."""
        for block_id in SHIPPED:
            self.assertNotIn("summary.efficiency", registry.get(block_id).carries)
        produced = at_path({block_id: result.data for block_id, result in
                            self.results.items()}, "meta.shell.summary.efficiency")
        self.assertEqual(produced, "<missing>")

    def test_generated_at_is_not_a_block_s_path(self):
        for block_id in SHIPPED:
            carries = registry.get(block_id).carries
            self.assertNotIn("generatedAt", carries)
            self.assertNotIn("summary.generatedAt", carries)


class KpiBoundaryTests(unittest.TestCase):
    """`overview.kpi` must not reach the session store, and cannot."""

    def test_kpi_reads_no_session_store(self):
        counts = {"sessions": 0, "session_facts": 0, "ccusage": 0}
        originals = {
            "sessions": sessions_source.read_sessions,
            "session_facts": sessions_source.read_session_facts,
            "ccusage": external_sources.ccusage.read,
        }

        def counted(name, original):
            def wrapper(*args, **kwargs):
                counts[name] += 1
                return original(*args, **kwargs)
            return wrapper

        sessions_source.read_sessions = counted("sessions", originals["sessions"])
        sessions_source.read_session_facts = counted("session_facts",
                                                     originals["session_facts"])
        external_sources.ccusage.read = counted("ccusage", originals["ccusage"])
        try:
            block = registry.get("overview.kpi")
            reads = Reads(paths_map(), clock=lambda: NOW)
            context = BlockContext(reads=GuardedReads(reads, block.needs), now=NOW,
                                   paths=paths_map(), allow_run=False)
            block.collector(context)
        finally:
            sessions_source.read_sessions = originals["sessions"]
            sessions_source.read_session_facts = originals["session_facts"]
            external_sources.ccusage.read = originals["ccusage"]
        self.assertEqual(counts, {"sessions": 0, "session_facts": 0, "ccusage": 0})

    def test_sessions_is_outside_the_kpi_closure(self):
        block = registry.get("overview.kpi")
        guarded = GuardedReads(Reads(paths_map(), clock=lambda: NOW), block.needs)
        with self.assertRaises(UndeclaredRead) as caught:
            guarded.read("sessions")
        self.assertEqual(caught.exception.code, "undeclared_read")


if __name__ == "__main__":
    unittest.main(verbosity=2)
