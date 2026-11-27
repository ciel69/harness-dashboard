#!/usr/bin/env python3
"""Owner test for the eval-run path on `/api/live` (live-dashboard 19).

    py -3 tests/test_realtime.py

This file used to own the SSE endpoint (`/api/events`, `sse.py`,
`handlers/events.py`). Task 19 deleted that channel: `job` frames already travel
over the block socket through `blocks/hub.py`, so what the SSE tests protected is
asserted here against the socket instead of deleted with the route:

1. a run's `started` and `finished` frames reach an open `/api/live` connection -
   the runner publishes through `hub.publish_job`, which is what `cli.py`
   attaches, and the frames arrive **without any block subscription**;
2. a tab that closes does not kill the run: the socket goes away mid-run and the
   job still finishes with the process's own exit code.

The transport, the hub, the store and `live_protocol` are the production ones; the
registry and its collectors are doubles (`tests/_live_support.py`), because this
file owns the run-to-socket path and not the block engine. Commands are python
one-liners chosen here, so nothing calls the lab script and nothing touches the
harness.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import _live_support as live  # noqa: E402
from harness.app import server as web  # noqa: E402
from harness.app.jobs import EvalJobs  # noqa: E402

FAST_OK = [sys.executable, "-c", "import sys; sys.exit(0)"]
# A run that outlives the socket it was started from, but not the suite.
SHORT = [sys.executable, "-c", "import time; time.sleep(0.6)"]


def settled(runner, job_id):
    """The record once it has settled as `done`, or None while it has not."""
    job = runner.get(job_id)
    return job if job and job["state"] == "done" else None


def wait_for(predicate, timeout=30.0, step=0.05):
    """Poll `predicate` until it is true; the value it returned, or None."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    return None


class RunOnSocketTests(unittest.TestCase):
    """One server and one runner per test; the socket is closed by the case."""

    def setUp(self):
        self.blocks = live.two_blocks()
        self.context = web.context_for({}, blocks=self.blocks)
        self.server, self.port, self.stop = live.serve(self.context)
        self.runner = EvalJobs()
        self.runner.attach(self.blocks.hub.publish_job)
        self.sockets = []

    def tearDown(self):
        for sock in self.sockets:
            sock.close()
        self.runner.cancel_all()
        self.stop()

    def open(self):
        """One upgraded socket, past `hello`; it is subscribed to nothing."""
        sock = live.Socket(self.port)
        self.sockets.append(sock)
        self.assertEqual(sock.message()["type"], "hello")
        return sock

    # -- 1. started then finished, on a socket with no subscriptions ---------- #

    def test_a_run_publishes_started_and_finished_to_the_socket(self):
        """`hub.publish_job` is the one publisher, and every session receives it."""
        sock = self.open()
        record = self.runner.start(FAST_OK, 30, {"mode": "control", "task": ""})
        self.assertIsNotNone(self.runner.get(record["id"]), "the id must be pollable")

        started = sock.wait_for("job")
        self.assertEqual(started["payload"]["state"], "started")
        self.assertEqual(started["payload"]["id"], record["id"])
        self.assertIsNone(started["payload"]["exitCode"], "a started run has no code yet")

        finished = sock.wait_for("job")
        self.assertEqual(finished["payload"]["state"], "finished")
        self.assertEqual(finished["payload"]["id"], record["id"])
        self.assertEqual(finished["payload"]["exitCode"], 0)
        self.assertIs(finished["payload"]["ok"], True)
        self.assertIn("output_tail", finished["payload"], "a terminal frame carries the tail")
        self.assertEqual(self.blocks.hub.count(), 1, "the run cost the socket its session")

    # -- 2. a closed tab is not a cancelled run ------------------------------ #

    def test_a_closed_tab_does_not_kill_the_run(self):
        """The socket going away drops its session; the process runs to its own end."""
        sock = self.open()
        record = self.runner.start(SHORT, 60, {"mode": "control", "task": ""})
        self.assertIsNotNone(self.runner.get(record["id"]))
        sock.close()
        self.assertEqual(wait_for(lambda: self.blocks.hub.count() == 0 or None),
                         True, "the closed tab left its session in the hub")
        done = wait_for(lambda: settled(self.runner, record["id"]))
        self.assertIsNotNone(done, "the closed tab took the job down with it")
        self.assertEqual(done["code"], 0, "the run should have finished on its own")
        self.assertIs(done["ok"], True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
