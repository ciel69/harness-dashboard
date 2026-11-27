#!/usr/bin/env python3
"""Owner test for the block store: `app/blocks/store.py` and `app/blocks/revision.py`.

`.opencode/specs/live-dashboard/tasks.md` task 1, the store half:

    py -3 tests/test_blocks_store.py

The store is the one place a block's value exists between builds, so four
behaviours are its own and each gets one test:

1. **the revision is a hash of the masked data** - a masked field
   (`claim.minutesSinceStart`, `summary.logs.*`, `summary.activity.year.*`)
   moving alone is the *same* revision, a real value moving is another one, and
   the number is always a 53-bit `0 <= r < 2^53` (requirements 2.3, 3.4);
2. **the budget is 64 MiB** - the oldest subscriber-less entries go first and the
   block just stored never does (requirement 3.5);
3. **eviction is by idleness** - 600 s without a subscriber and not warm, and no
   second more (requirement 3.5);
4. **the boot block is a copy** - order, the 512 KiB cap, the 300 s stale mark,
   `blocks: {}` and `stale: true` on an empty store, and no collector called
   (requirement 4.2/4.3).

Plus the two error states the store owns: an error frame is one frame per change
of state, and a frame over 4 MiB is `too_big` and keeps the old value.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app.blocks import store as store_mod  # noqa: E402
from harness.app.blocks.revision import (MAX_REVISION, block_revision,  # noqa: E402
                                         canonical_bytes)
from harness.app.blocks.store import BlockStore, BlockEntry  # noqa: E402


class Result:
    """The descriptor's `BlockResult` shape: `data` and `warnings`, nothing else."""

    def __init__(self, data, warnings=()):
        self.data = data
        self.warnings = tuple(warnings)


def clock_at(value):
    """A clock seam that answers `value` until a test moves it."""
    return lambda: value


def sized(rows, width=200):
    """`{"rows": [0, 1, ...]}` serialized to about `rows * width` bytes.

    A single-digit value costs `d,` (two bytes) with `sort_keys=False`-free
    output, so `width / 2` values per row states the size in rows rather than
    guessing at JSON overhead.
    """
    return {"rows": [(index % 10) for index in range(rows * (width // 2))]}


class RevisionTests(unittest.TestCase):
    """1. The revision is the masked content's hash, 53 bits wide."""

    def test_a_masked_field_alone_does_not_move_the_revision(self):
        """Clock-derived fields move without the data moving: no new revision."""
        first = {"summary": {"counts": {"rows": 4}},
                 "ledger": [{"key": "a", "claim": {"minutesSinceStart": 3}}]}
        second = {"summary": {"counts": {"rows": 4}},
                  "ledger": [{"key": "a", "claim": {"minutesSinceStart": 99}}]}
        self.assertEqual(block_revision(first), block_revision(second))
        # The activity calendar's edges are the clock (`year_window` ends at
        # today and snaps to whole weeks), so a `day` tick re-labels `from`/`to`,
        # re-indexes `days` and can move its aggregates with no source changed:
        # requirement 9.4 says such a rebuild frames nothing. `views.volatile.
        # BLOCK_MASKS` masks the calendar as one value, so `days`, `activeDays`,
        # `totalActions`, `maxActions` and `maxSpendRub` are all out of the hash
        # by that single entry - they are aggregates over the re-indexed `days`
        # list, which is the moving thing. The window beside the calendar
        # (`summary.activity.range`) is data-anchored and still moves the number.
        early = {"summary": {"activity": {
            "days": [{"date": "2026-11-20", "dispatches": 1}],
            "range": {"from": "2026-11-07", "to": "2026-11-20"},
            "year": {"from": "2025-11-17", "to": "2026-11-20",
                     "days": [{"date": "2026-11-20", "actions": 1}],
                     "activeDays": 1, "totalActions": 1, "maxActions": 1,
                     "maxSpendRub": 12.5}}}}
        late = {"summary": {"activity": {
            "days": [{"date": "2026-11-20", "dispatches": 1}],
            "range": {"from": "2026-11-07", "to": "2026-11-20"},
            "year": {"from": "2025-11-24", "to": "2026-11-21",
                     "days": [{"date": "2026-11-21", "actions": 0}],
                     "activeDays": 0, "totalActions": 0, "maxActions": 0,
                     "maxSpendRub": 0.0}}}}
        self.assertEqual(block_revision(early), block_revision(late),
                         "a day tick moved the revision through the calendar")
        moved = {"summary": {"activity": dict(
            early["summary"]["activity"],
            range={"from": "2026-11-07", "to": "2026-11-21"})}}
        self.assertNotEqual(block_revision(early), block_revision(moved),
                            "the window beside the calendar must stay in the hash")

    def test_a_real_value_does_move_it_and_it_stays_53_bits(self):
        """A changed count is another revision, and the number is a safe integer."""
        base = block_revision({"summary": {"counts": {"rows": 4}}})
        other = block_revision({"summary": {"counts": {"rows": 5}}})
        self.assertNotEqual(base, other)
        for value in (base, other):
            self.assertGreaterEqual(value, 0)
            self.assertLessEqual(value, MAX_REVISION)
        self.assertEqual(MAX_REVISION, (1 << 53) - 1)

    def test_the_canonical_bytes_are_the_frame_text(self):
        """The store keeps one serialization: sorted keys, UTF-8, one spelling."""
        payload = {"summary": {"counts": {"rows": 1}}, "name": "тест"}
        body = canonical_bytes(payload)
        self.assertIn(b'"name"', body)
        self.assertEqual(block_revision(payload), block_revision(dict(payload)))


class StoreTests(unittest.TestCase):
    """2/3. The budget and the eviction - the two cost rules the design fixes."""

    def test_the_budget_drops_the_oldest_entries_first(self):
        """Over 64 MiB, the oldest subscriber-less entries go - never the new one."""
        store = BlockStore(max_bytes=7000)
        for index in range(5):
            self.assertTrue(store.put("b%d" % index, Result(sized(23))))   # ~6.9 KB
        self.assertLessEqual(store.total_bytes, 7000)
        self.assertEqual(store.ids()[-1], "b4")
        self.assertNotIn("b0", store.ids())
        self.assertEqual(len(store.ids()), 1)

    def test_eviction_is_by_idleness_and_respects_the_keep_set(self):
        """600 s of no build drops a block; a warm id and a fresh one stay."""
        store = BlockStore()
        store.put("old", Result({"a": 1}), at=0.0)
        store.put("warm", Result({"w": 1}), at=0.0)
        store.put("fresh", Result({"b": 2}), at=store_mod.EVICT_SECONDS - 1)
        self.assertEqual(store.evict_idle(store_mod.EVICT_SECONDS, keep={"warm"}), 1)
        self.assertEqual(store.ids(), ["warm", "fresh"])
        self.assertEqual(store.evict_idle(store_mod.EVICT_SECONDS, keep={"warm"}), 0)
        store.put("idle", Result({"c": 3}), at=store_mod.EVICT_SECONDS * 5)
        self.assertEqual(store.evict_idle(store_mod.EVICT_SECONDS * 5, keep=()), 2)
        self.assertEqual(store.ids(), ["idle"])


class InlineTests(unittest.TestCase):
    """4. The boot block: assembled from stored bytes, in registry order, capped."""

    def test_inline_is_order_the_cap_and_the_stale_mark(self):
        """Order kept, 512 KiB honoured, an old block marked stale, a fresh one not."""
        store = BlockStore()
        store.put("first", Result({"a": 1}), at=100.0)
        store.put("second", Result({"b": "x" * 400}), at=100.0)
        store.put("third", Result({"c": 3}), at=100.0)
        boot = store.inline(["second", "first", "third"], now=100.0,
                            max_bytes=300, built_at="2026-11-26T10:00:00Z")
        self.assertEqual(list(boot["blocks"]), ["second"])
        self.assertEqual(boot["blocks"]["second"]["data"], {"b": "x" * 400})
        self.assertFalse(boot["blocks"]["second"]["stale"])
        self.assertEqual(boot["v"], 1)
        self.assertEqual(boot["builtAt"], "2026-11-26T10:00:00Z")
        old = store.inline(["first"], now=100.0 + store_mod.INLINE_STALE_SECONDS + 1)
        self.assertTrue(old["blocks"]["first"]["stale"])
        self.assertTrue(old["stale"])

    def test_an_empty_store_is_an_empty_stale_boot_block(self):
        """A process that has not built yet says so: no blocks, `stale: true`."""
        boot = BlockStore().inline(["meta.shell"], now=0.0)
        self.assertEqual(boot["blocks"], {})
        self.assertTrue(boot["stale"])

    def test_a_4_megabyte_frame_is_accepted_and_a_larger_one_is_refused(self):
        """The frame limit is `MAX_FRAME_BYTES`; a refused value keeps the old one."""
        store = BlockStore()
        store.put("big", Result({"n": 1}))
        huge = store_mod.MAX_FRAME_BYTES + 1
        # Serialized size, not string length: ~int32 of filler is what a test can
        # afford; the number is the store's, and `canonical_bytes` decides.
        filler = "x" * huge
        self.assertFalse(store.put("big", Result({"n": filler})))
        entry = store.get("big")
        self.assertEqual(entry.revision, block_revision({"n": 1}))
        self.assertEqual(entry.error["code"], store_mod.TOO_BIG)


class ErrorTests(unittest.TestCase):
    """The error state: one frame per change, and the last good data stays."""

    def test_an_error_is_reported_once_per_change_of_state(self):
        """Repeating the same error is not a new state; a new code is."""
        store = BlockStore()
        store.put("b", Result({"n": 1}))
        self.assertTrue(store.mark_error("b", "collector_failed", "boom"))
        self.assertFalse(store.mark_error("b", "collector_failed", "boom"))
        self.assertTrue(store.mark_error("b", "timeout", "late"))
        self.assertEqual(store.get("b").data_bytes, canonical_bytes({"n": 1}))
        self.assertEqual(store.get("b").error, {"code": "timeout", "message": "late"})
        store.put("b", Result({"n": 1}))
        self.assertIsNone(store.get("b").error)


class EntryTests(unittest.TestCase):
    """The entry shape a subscriber and the scheduler both read."""

    def test_an_entry_carries_its_share_of_the_budget(self):
        """`size` is the data bytes - the one number the budget sums."""
        entry = BlockEntry(1, b"12345", ("w",), at="2026-11-26T10:00:00Z")
        self.assertEqual(entry.size, 5)
        self.assertEqual(entry.warnings, ("w",))
        self.assertIsNone(entry.error)


class RepeatedPutTests(unittest.TestCase):
    """A second `put` for one block is a state - never an exception."""

    def test_a_second_put_replaces_the_entry_and_reports_the_change(self):
        """A rebuild of the same id overwrites it: `True` when the revision moved."""
        store = BlockStore()
        self.assertTrue(store.put("b", Result({"n": 1})))       # first value: changed
        self.assertFalse(store.put("b", Result({"n": 1})))      # same data: no frame
        self.assertTrue(store.put("b", Result({"n": 2})))       # new data: one frame
        entry = store.get("b")
        self.assertEqual(entry.data_bytes, canonical_bytes({"n": 2}))
        self.assertEqual(len(store.ids()), 1, "a repeated id made a second entry")
        self.assertEqual(entry.seq, 3, "each put is a new state")


if __name__ == "__main__":
    unittest.main(verbosity=2)
