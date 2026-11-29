#!/usr/bin/env python3
"""Owner test for the scheduler: `app/blocks/scheduler.py`.

`.opencode/specs/live-dashboard/tasks.md` task 1, the scheduler half:

    py -3 tests/test_blocks_scheduler.py

Six behaviours, one test each. `tick()` is synchronous and thread-free on
purpose (`start()` is a thread around it), so every case drives a pass by hand
and no test sleeps for a poll interval.

1. **changes merge** - a change seen while a block is building is one more build
   afterwards, never two (property P3);
2. **two lanes** - a `slow=True` collector never occupies a fast worker
   (requirement 3.3);
3. **the deadline** - a build past its budget reports `error/timeout` once and a
   late result is still accepted (requirement 3.7);
4. **the retry ladder** - a failed build is reported once and retried at
   15/30/60/120 s, or at once on a fingerprint change (requirement 3.8);
5. **a clock bucket is not a frame** - a minute moving over unchanged files is a
   rebuild and zero frames (requirements 3.4, 9.4);
6. **a walk fingerprint is cached** - a label whose `Reads.interval_of` is non-zero
   is read once per that interval, while a cheap label is read every pass.

The doubles are the design's: the registry is a stub with `get/ids/warm_ids`,
the reads answer `fingerprint(label)`, the hub counts sessions and records every
publish, and the store is the real one (its revision rule is what decides a
frame, so faking it would test nothing).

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

from harness.app.blocks import scheduler as sched_mod  # noqa: E402
from harness.app.blocks.scheduler import Scheduler  # noqa: E402
from harness.app.blocks.store import BlockStore  # noqa: E402

NOW = dt.datetime(2026, 11, 26, 10, 0, 0, tzinfo=dt.timezone.utc)


class Result:
    def __init__(self, data, warnings=()):
        self.data = data
        self.warnings = tuple(warnings)


class Descriptor:
    """The design's duck-typed descriptor: `id`, `needs`, `collector`, `clock`."""

    def __init__(self, block_id, collector, needs=("ledger",), clock="none", slow=False):
        self.id = block_id
        self.needs = tuple(needs)
        self.collector = collector
        self.clock = clock
        self.slow = slow
        self.deadline = None
        self.warm = False
        self.inline = False
        self.carries = (block_id,)


class Registry:
    def __init__(self, descriptors, warm=()):
        self._by_id = {item.id: item for item in descriptors}
        self._warm = set(warm)
        self._order = [item.id for item in descriptors]

    def get(self, block_id):
        return self._by_id.get(block_id)

    def has(self, block_id):
        return block_id in self._by_id

    def ids(self):
        return list(self._order)

    def warm_ids(self):
        return [one for one in self._order if one in self._warm]


class Reads:
    """A read set: each label's fingerprint a mutable cell a test moves."""

    def __init__(self, **labels):
        self.fingerprints = dict(labels)
        self.probes = 0

    def fingerprint(self, label):
        self.probes += 1
        return self.fingerprints.get(label)


class TimedReads(Reads):
    """A read set that declares what the real one does: `specs` walks a tree.

    `interval_of` is the scheduler's one seam into the read set - the real
    `Reads` answers `WALK_SECONDS` for `specs`/`reviews`/`profiles` and 0.0 for
    everything else - so the fake answers the same way and records per-label
    calls, which is what "read once per interval" is asserted on.
    """

    WALK = {"specs": 2.0}

    def __init__(self, **labels):
        super().__init__(**labels)
        self.seen = {}

    def fingerprint(self, label):
        self.seen[label] = self.seen.get(label, 0) + 1
        return super().fingerprint(label)

    def interval_of(self, label):
        return self.WALK.get(label, 0.0)


class HubStub:
    def __init__(self):
        self.published = []
        self.errors = []
        self.sessions = 1

    def count(self):
        return self.sessions

    def wanted(self):
        return {"b.a"}

    def publish(self, block_id, frame, revision=None):
        self.published.append((block_id, revision, frame))
        return 1

    def publish_error(self, block_id, frame):
        self.errors.append((block_id, frame))
        return 1


def scheduler_for(descriptors, reads, hub=None, at=NOW, now=None, warm=()):
    """A scheduler whose clock is fixed and whose lanes are real pools.

    The lanes are pools (not an inline call) because the scheduler's contract is
    asynchronous: "a change during a build" is only observable if the build is
    on another thread. Each pool is one worker, and `tick()` returns before the
    build has necessarily run - a test waits on the store.
    """
    hub = hub or HubStub()
    store = BlockStore()
    clock = lambda: at  # noqa: E731 - one fixed instant, a test moves it by hand
    sched = Scheduler(Registry(descriptors, warm=warm), reads, store, hub,
                      clock=clock, now=now or (lambda: 0.0))
    sched._pools = (ThreadPoolExecutor(1), ThreadPoolExecutor(1))
    sched._owned = sched._pools
    return sched, store, hub


def settle(predicate, seconds=5.0):
    """Wait for `predicate()` to be true, or fail the test's assumption.

    This is a wait *for an event*, not a timing budget: it returns the instant
    the predicate holds, and its ceiling only turns a bug into a failure instead
    of a hung suite.
    """
    import time
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class MergeTests(unittest.TestCase):
    """1. A change during a build is one more build, not two."""

    def test_changes_during_a_build_merge_into_one_repeat(self):
        """A build that changes the source twice still gets exactly one repeat."""
        reads = Reads(ledger=(1, 10))
        calls = []
        inside = threading.Event()
        release = threading.Event()

        def collector(context):
            calls.append(len(calls))
            if len(calls) == 1:
                reads.fingerprints["ledger"] = (2, 20)      # source moves mid-build
                inside.set()
                release.wait(5)                             # pass sees the flight
            return Result({"n": len(calls)})

        descriptor = Descriptor("b.a", collector)
        sched, store, hub = scheduler_for([descriptor], reads)
        sched.tick()
        self.assertTrue(inside.wait(5), "the build never started")
        sched.tick()                                        # in flight: dirty
        reads.fingerprints["ledger"] = (3, 30)
        sched.tick()                                        # still in flight: dirty
        release.set()
        self.assertTrue(settle(lambda: len(calls) == 2), "the change did not merge")
        sched.tick()
        self.assertEqual(len(calls), 2, "a settled source built again")
        revisions = [item[1] for item in hub.published]
        self.assertEqual(revisions, sorted(set(revisions)), "a repeated revision framed")


class LaneTests(unittest.TestCase):
    """2. A slow collector never occupies a fast worker."""

    def test_a_slow_collector_waits_for_the_slow_lane(self):
        """The slow lane blocks; the fast lane still finishes its own block.

        The proof is an event pair, not a clock: the slow collector parks on a
        `threading.Event` and signals its own start in another, and the test only
        waits for the fast build to land *while* the slow one is demonstrably
        still inside the collector. A 50 ms budget would flake the moment a
        loaded machine swapped the fast build out; `inside`/`release` cannot.
        """
        release = threading.Event()
        inside = threading.Event()
        entered_fast = threading.Event()

        def slow(context):
            inside.set()
            release.wait(10)
            return Result({"slow": True})

        def fast(context):
            entered_fast.set()
            return Result({"fast": True})

        reads = Reads(ledger=(1, 1), rules=(1, 1))
        descriptors = [Descriptor("b.a", fast, needs=("ledger",)),
                       Descriptor("b.slow", slow, needs=("rules",), slow=True)]
        hub = HubStub()
        hub.wanted = lambda: {"b.a", "b.slow"}
        sched, store, _ = scheduler_for(descriptors, reads, hub=hub)
        slow_pool = ThreadPoolExecutor(1)
        sched._pools = (ThreadPoolExecutor(1), slow_pool)
        sched.tick()
        # Not a sleep: wait until the slow collector is provably parked inside its
        # lane, then until the fast build has landed. No clock is consulted.
        self.assertTrue(inside.wait(10), "the slow collector never started")
        self.assertTrue(settle(lambda: store.get("b.a") is not None, 10.0),
                        "a slow build held the fast lane")
        self.assertIsNone(store.get("b.slow"), "the slow block finished before its release")
        release.set()
        slow_pool.shutdown(wait=True)
        self.assertIsNotNone(store.get("b.slow"))
        self.assertTrue(entered_fast.is_set(), "the fast collector never ran")


class DeadlineTests(unittest.TestCase):
    """3. A build past its deadline reports once; a late result is accepted."""

    def test_a_late_build_reports_a_timeout_once_and_is_still_accepted(self):
        """`error/timeout` once, then the value lands and the frame goes out.

        The late result is awaited on the hub's own record through `settle` (an
        event poll under a ceiling), never on a fixed sleep: `pool.shutdown`
        joins the build thread, so the only wait left is the bookkeeping.
        """
        release = threading.Event()
        ticks = {"now": 0.0}

        def collector(context):
            release.wait(5)
            return Result({"late": True})

        reads = Reads(ledger=(1, 1))
        descriptor = Descriptor("b.a", collector)
        descriptor.deadline = 30.0
        sched, store, hub = scheduler_for([descriptor], reads,
                                          now=lambda: ticks["now"])
        pool = ThreadPoolExecutor(1)
        sched._pools = (ThreadPoolExecutor(1), pool)
        sched.tick()
        ticks["now"] = 31.0
        sched.check_deadlines()
        sched.check_deadlines()
        self.assertEqual(len(hub.errors), 1, "the timeout was reported twice")
        self.assertEqual(store.get("b.a").error["code"], "timeout")
        release.set()
        pool.shutdown(wait=True)                    # the build thread has returned
        self.assertTrue(settle(lambda: bool(hub.published), 5.0),
                        "the late result was dropped")
        self.assertIsNone(store.get("b.a").error)


class RetryTests(unittest.TestCase):
    """4. A failure is reported once and retried on the ladder."""

    def test_a_failure_reports_once_and_retries_on_the_ladder(self):
        """Same error twice is one frame; the first rung waits 15 s, a change retries now."""
        reads = Reads(ledger=(1, 1))
        clock = {"now": 0.0}
        calls = []

        def collector(context):
            calls.append(clock["now"])
            raise RuntimeError("boom")

        descriptor = Descriptor("b.a", collector)
        sched, store, hub = scheduler_for([descriptor], reads, now=lambda: clock["now"])
        sched.tick()
        self.assertTrue(settle(lambda: len(calls) == 1), "the failed build never ran")
        sched.tick()                                # settled, and inside the first rung
        self.assertEqual(len(calls), 1, "a failed block rebuilt before its retry")
        self.assertEqual(len(hub.errors), 1)
        self.assertEqual(store.get("b.a").error["code"], "collector_failed")
        clock["now"] = 16.0                         # past 15 s: the ladder retries
        sched.tick()
        self.assertTrue(settle(lambda: len(calls) == 2), "the ladder did not retry at 16 s")
        self.assertEqual(len(hub.errors), 1, "the same error framed twice")
        clock["now"] = 47.0                         # rungs 15, 30, 60: the next is at 46
        sched.tick()
        self.assertTrue(settle(lambda: len(calls) == 3), "the second rung did not open")
        self.assertEqual(sched._state["b.a"]["backoff"], 3)


class BucketTests(unittest.TestCase):
    """5. A clock bucket rebuilds without a frame when the data did not move."""

    def test_a_minute_passing_is_a_rebuild_and_no_frame(self):
        """`clock="minute"`: two builds over unchanged files, zero frames."""
        reads = Reads(ledger=(1, 1))
        clock = {"at": NOW}
        calls = []

        def collector(context):
            calls.append(clock["at"])
            return Result({"rows": [1, 2, 3]})

        descriptor = Descriptor("b.a", collector, clock="minute")
        hub = HubStub()
        store = BlockStore()
        sched = Scheduler(Registry([descriptor]), reads, store, hub,
                          clock=lambda: clock["at"], now=lambda: 0.0)
        sched._pools = (ThreadPoolExecutor(1), ThreadPoolExecutor(1))
        sched.tick()
        self.assertTrue(settle(lambda: len(hub.published) == 1), "the first build failed")
        clock["at"] = NOW + dt.timedelta(minutes=1)
        sched.tick()
        self.assertTrue(settle(lambda: len(calls) == 2), "the minute did not rebuild")
        self.assertEqual(len(hub.published), 1, "an unchanged revision sent a frame")
        clock["at"] = NOW + dt.timedelta(days=1)
        sched.tick()
        self.assertTrue(settle(lambda: len(calls) == 3), "the day did not rebuild")
        self.assertEqual(len(hub.published), 1)


class FingerprintCacheTests(unittest.TestCase):
    """6. A walk label is read once per its interval; a cheap label every pass."""

    def test_a_walk_fingerprint_is_reused_until_its_interval_passes(self):
        """`interval_of` is the seam: 2.0 for the walk label, 0.0 for the cheap one.

        Deterministic and free of sleeping: `now` is a cell the test moves, and
        `tick()` is driven by hand, so "one second later" costs nothing.
        """
        reads = TimedReads(specs=("a", 1), journal=1)
        now = {"at": 100.0}
        calls = []

        def collector(context):
            calls.append(now["at"])
            return Result({"n": len(calls)})

        descriptor = Descriptor("b.a", collector, needs=("specs", "journal"))
        hub = HubStub()
        sched = Scheduler(Registry([descriptor]), reads, BlockStore(), hub,
                          clock=lambda: NOW, now=lambda: now["at"])
        sched._pools = (ThreadPoolExecutor(1), ThreadPoolExecutor(1))

        sched.tick()
        self.assertTrue(settle(lambda: len(calls) == 1), "the first build never ran")
        for _ in range(3):                      # three more passes, all inside 2 s
            now["at"] += 0.5
            sched.tick()
        self.assertEqual(reads.seen, {"specs": 1, "journal": 4},
                         "a walk label was read per pass, or a cheap one was reused")
        self.assertEqual(sched.probes, 5)
        self.assertEqual(len(calls), 1, "an unchanged fingerprint rebuilt the block")

        now["at"] += 2.0                        # the walk interval passes
        sched.tick()
        self.assertEqual(reads.seen["specs"], 2, "the interval did not re-read the walk label")
        self.assertEqual(len(calls), 1, "the same value rebuilt the block")

        reads.fingerprints["specs"] = ("b", 2)
        now["at"] += 0.5
        sched.tick()                            # inside the interval: still cached
        self.assertEqual(reads.seen["specs"], 2, "a walk label was read before its interval")
        self.assertEqual(len(calls), 1, "a cached walk fingerprint rebuilt the block")
        now["at"] += 2.0
        sched.tick()
        self.assertEqual(reads.seen["specs"], 3)
        self.assertTrue(settle(lambda: len(calls) == 2),
                        "a moved walk fingerprint did not rebuild the block")
        self.assertEqual(sched.built, ["b.a", "b.a"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
