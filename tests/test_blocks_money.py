#!/usr/bin/env python3
"""Owner test for `money.by-project`: the slow lane's block.

`.opencode/specs/live-dashboard/tasks.md` task 10:

    py -3 tests/test_blocks_money.py

The block is the expensive one - `read_sessions` is the multi-gigabyte store -
so the task's own behaviours are the parity and the lane, not a view's numbers:

1. **parity** - every path the block carries (`summary.spendByProject`) holds the
   old `build_payload` document's value on `tests/fixtures/state-dir` with
   `NOW = 2026-11-20T12:00:00Z`, and the residual's `confirmedRub` is the money
   block's own figure from the same assembly;
2. **`read_session_facts` is never called** - the 11.8 s read nothing carries;
3. **two lanes** - a `money.by-project` parked inside a frozen `sessions` read
   does not keep `overview.money` off the fast lane (requirement 3.3);
4. **the read fingerprints** - `sessions` is the store's file, `ccusage` a 300 s
   bucket, exactly as `Reads` names them.

The scheduler is the real one with the real registry; only the store read is
parked on an event, and only on the fixture's own source.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import datetime as dt
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.app.blocks import registry  # noqa: E402
from harness.app.blocks.descriptor import BlockContext  # noqa: E402
from harness.app.blocks.guarded import GuardedReads  # noqa: E402
from harness.app.blocks.reads import Reads  # noqa: E402
from harness.app.blocks.scheduler import Scheduler  # noqa: E402
from harness.app.blocks.store import BlockStore  # noqa: E402
from harness.app.payload import _revision_roots, build_payload  # noqa: E402
from harness.config import resolve_paths  # noqa: E402
from harness.sources import sessions as sessions_source  # noqa: E402
from harness.sources.base import file_fingerprint  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
STATE_DIR = ROOT / "tests" / "fixtures" / "state-dir"
EVALS = STATE_DIR / "harness-evals.jsonl"
BLOCK_ID = "money.by-project"


def paths_map():
    return resolve_paths(str(STATE_DIR), str(EVALS), None)


def at_path(document, path):
    """The value at a dotted document path, or a marker when it is not there."""
    current = document
    for step in path.split("."):
        if not isinstance(current, dict) or step not in current:
            return "<missing>"
        current = current[step]
    return current


def collect(paths, reads=None):
    """Build the block once over the fixture, as the scheduler would."""
    reads = reads or Reads(paths, clock=lambda: NOW)
    block = registry.get(BLOCK_ID)
    context = BlockContext(reads=GuardedReads(reads, block.needs), now=NOW,
                           paths=paths, allow_run=False)
    return block, block.collector(context)


class HubStub:
    """Just enough hub for a scheduler pass: who wants what, and what went out."""

    def __init__(self, wanted):
        self._wanted = set(wanted)
        self.sessions = 1
        self.published = []
        self.errors = []

    def count(self):
        return self.sessions

    def wanted(self):
        return set(self._wanted)

    def publish(self, block_id, frame, revision=None):
        self.published.append((block_id, revision, frame))
        return 1

    def publish_error(self, block_id, frame):
        self.errors.append((block_id, frame))
        return 1


def settle(predicate, seconds=10.0):
    """Wait for an event, not a budget: the first instant the predicate holds."""
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class ParityTests(unittest.TestCase):
    """1. The block carries exactly what `assemble` put at the same path."""

    @classmethod
    def setUpClass(cls):
        cls.paths = paths_map()
        context = web.context_for(
            cls.paths, revision_roots=_revision_roots(str(STATE_DIR)),
            allow_run=False, now=NOW)
        cls.old = build_payload(context)
        cls.block, cls.result = collect(cls.paths)

    def test_the_block_is_registered_with_the_design_s_contract(self):
        self.assertIs(registry.get(BLOCK_ID), self.block)
        self.assertEqual(self.block.carries, ("summary.spendByProject",))
        self.assertEqual(self.block.needs,
                         ("sessions", "pricing", "account", "ccusage", "ledger",
                          "journal", "rules", "overhead", "dispatches"))
        self.assertTrue(self.block.slow)
        self.assertEqual(self.block.clock, "day")

    def test_the_carried_path_equals_the_old_document(self):
        self.assertEqual(at_path(self.result.data, "summary.spendByProject"),
                         at_path(self.old, "summary.spendByProject"))

    def test_the_residual_confirmation_is_the_money_block_s_own(self):
        """`unexplainedRub` is `confirmedRub - storeRub`; the first is shared."""
        residual = self.result.data["summary"]["spendByProject"]["residual"]
        self.assertEqual(residual["confirmedRub"],
                         at_path(self.old, "summary.money.confirmedRub"))


class SessionFactsTests(unittest.TestCase):
    """2. `read_session_facts` is the read nothing carries: zero calls."""

    def test_read_session_facts_is_never_called(self):
        calls = []

        def refuse(*args, **kwargs):
            calls.append((args, kwargs))
            raise AssertionError("read_session_facts must not be called")

        original = sessions_source.read_session_facts
        sessions_source.read_session_facts = refuse
        try:
            collect(paths_map())
        finally:
            sessions_source.read_session_facts = original
        self.assertEqual(calls, [])


class FingerprintTests(unittest.TestCase):
    """3. `sessions` names the store, `ccusage` a 300 s bucket."""

    def test_sessions_is_the_store_file_and_ccusage_a_five_minute_bucket(self):
        paths = paths_map()
        reads = Reads(paths, clock=lambda: NOW)
        store = sessions_source.resolve_store(state_dir=paths["state_dir"])
        self.assertEqual(reads.fingerprint("sessions"), file_fingerprint(store))
        self.assertEqual(reads.fingerprint("ccusage"), reads.clock_bucket(300))
        later = Reads(paths, clock=lambda: NOW + dt.timedelta(seconds=301))
        self.assertNotEqual(later.fingerprint("ccusage"),
                            reads.fingerprint("ccusage"))


class LaneTests(unittest.TestCase):
    """4. A parked store read leaves the `overview.money` frame on the fast lane."""

    def test_a_frozen_sessions_read_does_not_hold_overview_money(self):
        paths = paths_map()
        reads = Reads(paths, clock=lambda: NOW)
        inside = threading.Event()
        release = threading.Event()
        original = sessions_source.read_sessions

        def parked(store=None, state_dir=None):
            inside.set()
            release.wait(10)
            return original(store=store, state_dir=state_dir)

        hub = HubStub(wanted=("overview.money", BLOCK_ID))
        store = BlockStore()

        def context_of(descriptor, at):
            return BlockContext(reads=GuardedReads(reads, descriptor.needs),
                                now=at, paths=paths, allow_run=False)

        scheduler = Scheduler(registry, reads, store, hub, clock=lambda: NOW,
                              context_of=context_of)
        slow_pool = ThreadPoolExecutor(1)
        scheduler._pools = (ThreadPoolExecutor(1), slow_pool)
        sessions_source.read_sessions = parked
        try:
            scheduler.tick()
            self.assertTrue(inside.wait(10), "the slow build never started")
            # Not a sleep: the fast block lands while the slow one is provably
            # still inside the store read.
            self.assertTrue(settle(lambda: store.get("overview.money") is not None),
                            "a frozen store read held the fast lane")
            self.assertIsNone(store.get(BLOCK_ID),
                              "the slow block finished before the release")
            release.set()
            self.assertTrue(settle(lambda: store.get(BLOCK_ID) is not None),
                            "the slow block never landed")
        finally:
            release.set()
            sessions_source.read_sessions = original
            slow_pool.shutdown(wait=True)
        published = [block_id for block_id, _revision, _frame in hub.published]
        self.assertIn("overview.money", published)
        self.assertIn(BLOCK_ID, published)
        self.assertGreater(published.index(BLOCK_ID), published.index("overview.money"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
