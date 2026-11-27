#!/usr/bin/env python3
"""Owner test for the fan-out rules `realtime/bus.py` used to own (live-dashboard 19).

    py -3 tests/test_bus.py

The bus is gone (`/api/events` was deleted by task 19). Its bounded per-subscriber
queue was replaced by the hub's two rules, and those are what this file asserts on
the real `Hub` and `Session` objects:

1. **one pending value per block, never a backlog** - a reader that lags behind
   three publishes takes **one** frame, the last value; a reader that keeps up
   takes every value and is never delayed by the slow one (the bus's overflow
   `reload`, restated as "the newer bytes win");
2. **the job queue is bounded at eight, oldest evicted** - a session that lets
   twelve `job` frames pile up takes the latest eight, in order, with nothing
   from the first four.

No socket here: `Hub` and `Session` *are* the fan-out, and the socket path already
has its owner in `test_live_socket.py` (a frame reaches every tab, a job frame
reaches a connection with no subscriptions).

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app.blocks.hub import JOB_QUEUE, Hub  # noqa: E402
from harness.app.realtime import live_protocol  # noqa: E402

BLOCK = "overview.kpi"


def frame(n):
    """A stored block frame at revision `n`, as the hub queues it."""
    return live_protocol.block_frame(BLOCK, n, b'{"n":%d}' % n, "2026-11-27T10:00:00Z")


class FanOutTests(unittest.TestCase):
    """Two sessions on one hub; one keeps up, one does not."""

    def setUp(self):
        self.hub = Hub()
        self.fast = self.hub.open("fast")
        self.slow = self.hub.open("slow")
        refs = [{"id": BLOCK}]
        snapshot = lambda block_id: (1, frame(1))      # noqa: E731
        for session in (self.fast, self.slow):
            self.hub.subscribe(session, refs, {BLOCK}, snapshot)
            session.take(0.05)                          # the subscribe frame itself

    # -- 1. a lagging reader keeps the latest value only -------------------- #

    def test_a_lagging_reader_holds_one_value_and_the_fast_one_sees_every(self):
        """Three publishes while one reader is behind: it takes the last, once."""
        seen = []
        for revision in (2, 3, 4):
            self.assertEqual(self.hub.publish(BLOCK, frame(revision), revision), 2,
                             "a publish must reach both sessions")
            taken = self.fast.take(0.05)
            self.assertEqual(len(taken), 1, "the fast reader was delayed or doubled")
            seen.append(taken[0][1])
        self.assertEqual(seen, [2, 3, 4], "the fast reader missed a value")

        pending = self.slow.take(0.05)
        self.assertEqual(len(pending), 1, "the lagging reader took a backlog: %r"
                         % (pending,))
        self.assertEqual(pending[0][1], 4, "the lagging reader did not get the latest value")
        self.assertEqual(pending[0][2], frame(4), "the queued bytes are not revision 4's")
        self.assertEqual(self.slow.take(0.01), [], "a second take found a stale frame")

    def test_an_unsubscribe_drops_the_pending_value_with_its_subscription(self):
        """A frame queued before an unsubscribe is never written for it."""
        self.hub.publish(BLOCK, frame(9), 9)
        self.hub.unsubscribe(self.slow, [{"id": BLOCK}])
        self.assertEqual(self.slow.take(0.05), [], "an unsubscribed frame was written")

    # -- 2. job frames keep the latest eight -------------------------------- #

    def test_twelve_job_frames_leave_the_latest_eight(self):
        """`JOB_QUEUE` bounds the queue and the oldest evicted is the oldest published."""
        for n in range(12):
            self.assertTrue(self.hub.publish_job({"type": "job", "payload": {"n": n}},
                                                 frame=b'{"n": %d}' % n))
        taken = self.fast.take(0.05)
        self.assertEqual(len(taken), JOB_QUEUE, "the job queue is not bounded at %d"
                         % JOB_QUEUE)
        self.assertEqual(taken, [(None, None, b'{"n": %d}' % n)
                                 for n in range(12 - JOB_QUEUE, 12)],
                         "the queue kept the wrong eight job frames")


if __name__ == "__main__":
    unittest.main(verbosity=2)
