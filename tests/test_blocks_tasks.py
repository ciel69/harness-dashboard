#!/usr/bin/env python3
"""Owner test for `tasks.rows`: `collectors/tasks.py`.

`.opencode/specs/live-dashboard/tasks.md` task 6:

    py -3 tests/test_blocks_tasks.py

Three behaviours, one test each:

1. **parity** - the block's `ledger` equals `build_payload(...)["ledger"]` on
   `tests/fixtures/state-dir` with `NOW = 2026-11-20T12:00:00Z` (the same
   fixture and clock every parity test uses). The fixture carries a journal, so
   this is the "rows are the journal's" path;
2. **a ledger change is a new revision** - a state directory without a journal
   (the rows come from the ledger file) grows one row, and the block revision
   moves. That is the "rows are the files'" path, and the frame the socket
   would send;
3. **a minute is not a frame** - `clock="minute"`: a clock shift over unchanged
   files rebuilds the block (the scheduler's minute bucket), the rebuilt value
   is the same masked revision, and nothing is framed. The claim counter
   (`claim.minutesSinceStart`) is masked by `views.volatile.HASH_MASKS` and
   rides along with the next real frame instead of making one of its own.

Stdlib only, no network; the ledger-change case writes only into a temp dir.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.app.blocks import registry  # noqa: E402
from harness.app.blocks.descriptor import BlockContext  # noqa: E402
from harness.app.blocks.guarded import GuardedReads  # noqa: E402
from harness.app.blocks.reads import Reads  # noqa: E402
from harness.app.blocks.revision import block_revision  # noqa: E402
from harness.app.blocks.scheduler import Scheduler  # noqa: E402
from harness.app.blocks.store import BlockStore  # noqa: E402
from harness.app.payload import _revision_roots, build_payload  # noqa: E402
from harness.config import resolve_paths  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
STATE_DIR = ROOT / "tests" / "fixtures" / "state-dir"
EVALS = STATE_DIR / "harness-evals.jsonl"

BLOCK_ID = "tasks.rows"

# What a state directory without a journal still has to carry for the block to
# build its rows and price their credit estimates.
STATE_FILES = ("harness-ledger.jsonl", "harness-credits-pricing.json",
               "harness-account.jsonl", "harness-overhead.jsonl",
               "harness-rules.jsonl")


def paths_map(state_dir=STATE_DIR, evals=EVALS):
    return resolve_paths(str(state_dir), str(evals), None)


def collect(paths, reads):
    """The block's one collector call over a guarded view of its own needs."""
    block = registry.get(BLOCK_ID)
    context = BlockContext(reads=GuardedReads(reads, block.needs), now=reads.now(),
                           paths=paths, allow_run=False)
    return block.collector(context)


class TaskParityTests(unittest.TestCase):
    """1. The block's `ledger` is the old document's `ledger`, and its row."""

    @classmethod
    def setUpClass(cls):
        cls.paths = paths_map()
        ctx = web.context_for(cls.paths, revision_roots=_revision_roots(str(STATE_DIR)),
                              allow_run=False, now=NOW)
        cls.old = build_payload(ctx)
        cls.reads = Reads(cls.paths, clock=lambda: NOW)
        cls.result = collect(cls.paths, cls.reads)

    def test_the_registry_carries_the_block_and_its_contract(self):
        block = registry.get(BLOCK_ID)
        self.assertIsNotNone(block, "tasks.rows is not registered")
        self.assertEqual(block.carries, ("ledger",))
        self.assertEqual(block.needs, ("ledger", "journal", "overhead", "pricing"))
        self.assertEqual(block.clock, "minute")
        self.assertFalse(block.slow)
        self.assertFalse(block.inline)
        self.assertFalse(block.warm)

    def test_the_ledger_equals_the_old_document(self):
        self.assertEqual(self.result.data["ledger"], self.old["ledger"])

    def test_every_row_carries_its_claim_through_the_masked_counter(self):
        """The row is the old one, and the clock-dependent part is a claim."""
        self.assertTrue(self.result.data["ledger"], "the fixture produced no rows")
        for row in self.result.data["ledger"]:
            self.assertIn("claim", row)
            self.assertIn("minutesSinceStart", row["claim"])


class LedgerChangeTests(unittest.TestCase):
    """2. A new ledger row is a new revision - the frame the socket sends."""

    def test_a_new_ledger_row_moves_the_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state-dir"
            state.mkdir()
            for name in STATE_FILES:
                (state / name).write_bytes((STATE_DIR / name).read_bytes())
            # No journal here: the rows are the ledger's own, which is the only
            # way an appended line can reach the block's `ledger`.
            paths = paths_map(state, EVALS)
            before = collect(paths, Reads(paths, clock=lambda: NOW))
            first_row = json.loads(
                (state / "harness-ledger.jsonl").read_text(encoding="utf-8").splitlines()[0])
            extra = dict(first_row, key="demo-showcase/9.9", task="9.9", taskNum="9.9",
                         outcome="open", createdAt="2026-11-21T10:00:00.0000000Z")
            with (state / "harness-ledger.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(extra) + "\n")
            after = collect(paths, Reads(paths, clock=lambda: NOW))

            self.assertEqual(len(after.data["ledger"]),
                             len(before.data["ledger"]) + 1)
            self.assertNotEqual(block_revision(before.data),
                                block_revision(after.data),
                                "a new ledger row kept the revision, so no frame would go out")


class _Registry:
    """The design's duck-typed registry: `get/ids/warm_ids` for one block."""

    def __init__(self, descriptor):
        self._descriptor = descriptor

    def get(self, block_id):
        return self._descriptor if block_id == self._descriptor.id else None

    def ids(self):
        return [self._descriptor.id]

    def warm_ids(self):
        return []


class _Hub:
    """A hub that records every frame; the block has one subscriber."""

    def __init__(self):
        self.published = []
        self.errors = []

    def count(self):
        return 1

    def wanted(self):
        return {BLOCK_ID}

    def publish(self, block_id, frame, revision=None):
        self.published.append((block_id, revision))
        return 1

    def publish_error(self, block_id, frame):
        self.errors.append((block_id, frame))
        return 1


class MinuteFrameTests(unittest.TestCase):
    """3. A minute passing is a rebuild and zero frames."""

    def test_a_minute_rebuilds_without_framing(self):
        descriptor = registry.get(BLOCK_ID)
        moment = {"at": NOW}
        paths = paths_map()
        reads = Reads(paths, clock=lambda: moment["at"])
        store = BlockStore()
        hub = _Hub()
        scheduler = Scheduler(
            _Registry(descriptor), reads, store, hub, clock=lambda: moment["at"],
            context_of=lambda block, at: BlockContext(
                reads=GuardedReads(reads, block.needs), now=at, paths=paths,
                allow_run=False))
        # No pools: `tick()` builds inline, so the test never sleeps.

        scheduler.tick()
        self.assertEqual(len(scheduler.built), 1, "the first tick built nothing")
        self.assertEqual(len(hub.published), 1, "the first build framed nothing")
        first = store.get(BLOCK_ID).revision
        self.assertLess(first, 1 << 53)

        moment["at"] = NOW + dt.timedelta(minutes=1)
        scheduler.tick()
        self.assertEqual(len(scheduler.built), 2,
                         "the minute bucket did not rebuild the block")
        self.assertEqual(len(hub.published), 1,
                         "an unchanged revision sent a frame for the minute")
        self.assertEqual(store.get(BLOCK_ID).revision, first)


if __name__ == "__main__":
    unittest.main(verbosity=2)
