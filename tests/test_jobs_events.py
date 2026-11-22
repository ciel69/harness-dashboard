#!/usr/bin/env python3
"""Owner test for the `job` events a run publishes (realtime task 7, server half).

    py -3 tests/test_jobs_events.py

`harness/app/jobs.py` gained a publisher: `start` says `started`, the end of a
run says `finished`, `cancel` says `cancelled`. The wire shape is
`protocol.job_envelope`, and it is pinned here exactly as the client half will
read it. Five behaviours, one owner test each:

1. `start` publishes exactly one `started` envelope, for the id `get()` answers,
   with no outcome yet;
2. the run publishes one `finished` carrying the process's own exit code and
   the `ok` that belongs to it, both ways round;
3. `cancel` publishes `cancelled`, and an unknown or already-finished job
   publishes nothing;
4. a publisher that raises does not stop the run: it still finishes and `get()`
   still answers;
5. the envelope and its payload have exactly the keys the contract names.

The commands the jobs spawn are python one-liners chosen here, so nothing calls
the lab script and nothing touches the harness. Stdlib only.
"""
from __future__ import annotations

import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.app import jobs  # noqa: E402
from harness.app.realtime import protocol  # noqa: E402

# The command shape `EvalJobs` reports argv from: the first three words are the
# interpreter invocation and `start` records only the tail.
FAST_OK = [sys.executable, "-c", "import sys; sys.exit(0)"]
FAST_FAIL = [sys.executable, "-c", "import sys; sys.exit(4)"]
SLOW = [sys.executable, "-c", "import time; time.sleep(300)"]


def wait_for(predicate, timeout=30.0, step=0.05):
    """Poll `predicate` until it is true; the value it returned, or None."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    return None


def finished(runner, job_id):
    """The record once it has settled as `done`, or None while it has not."""
    job = runner.get(job_id)
    return job if job and job["state"] == "done" else None


class Recorder:
    """A publisher that keeps every envelope, and an optional fault to raise."""

    def __init__(self, raises=None):
        self.envelopes = []
        self.raises = raises

    def __call__(self, envelope):
        if self.raises is not None:
            raise self.raises
        self.envelopes.append(envelope)

    def states(self):
        return [message["payload"]["state"] for message in self.envelopes]


class StartedTests(unittest.TestCase):
    """1. `start` says `started` once, for the id the polling route answers."""

    def test_start_publishes_one_started_for_the_answered_id(self):
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(FAST_OK, 30, {"mode": "control", "task": ""})
        started = [m for m in recorder.envelopes
                   if m["type"] == protocol.JOB and m["payload"]["state"] == "started"]
        self.assertEqual(len(started), 1, "start must publish exactly one started")
        payload = started[0]["payload"]
        self.assertEqual(payload["id"], record["id"])
        self.assertIsNotNone(runner.get(payload["id"]), "the id must be pollable")
        self.assertIsNone(payload["exitCode"], "a started run has no exit code yet")
        self.assertIsNone(payload["ok"], "a started run has no verdict yet")
        self.assertTrue(wait_for(lambda: finished(runner, record["id"])))


class FinishedTests(unittest.TestCase):
    """2. The end of a run publishes `finished` with its own code and verdict."""

    def _finished_payload(self, command):
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(command, 30, {"mode": "control", "task": ""})
        self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))
        done = [m for m in recorder.envelopes
                if m["payload"]["state"] == "finished" and m["payload"]["id"] == record["id"]]
        self.assertEqual(len(done), 1, "a run publishes exactly one finished")
        return done[0]["payload"], runner.get(record["id"])

    def test_success_publishes_zero_and_ok_true(self):
        payload, job = self._finished_payload(FAST_OK)
        self.assertEqual(payload["exitCode"], 0)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["exitCode"], job["code"], "the event agrees with the poll")

    def test_failure_publishes_its_code_and_ok_false(self):
        payload, job = self._finished_payload(FAST_FAIL)
        self.assertEqual(payload["exitCode"], 4, "the real exit code, not a zero")
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["exitCode"], job["code"])


class CancelledTests(unittest.TestCase):
    """3. `cancel` says `cancelled` only when a process was actually signalled."""

    def test_cancel_of_a_running_job_publishes_cancelled(self):
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(SLOW, 300, {"mode": "control", "task": ""})
        self.assertIsNotNone(wait_for(lambda: (runner.get(record["id"]) or {}).get("pid")))
        runner.cancel(record["id"])
        cancelled = [m for m in recorder.envelopes
                     if m["payload"]["state"] == "cancelled"]
        self.assertEqual(len(cancelled), 1)
        self.assertEqual(cancelled[0]["payload"]["id"], record["id"])
        self.assertIsNone(cancelled[0]["payload"]["exitCode"])
        self.assertIs(cancelled[0]["payload"]["ok"], False)
        self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))

    def test_cancel_of_an_unknown_job_publishes_nothing(self):
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        self.assertIsNone(runner.cancel("no-such-job"))
        self.assertEqual(recorder.envelopes, [], "an unknown id is not an event")

    def test_cancel_of_a_finished_job_publishes_nothing(self):
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(FAST_OK, 30, {"mode": "control", "task": ""})
        self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))
        before = len(recorder.envelopes)
        runner.cancel(record["id"])
        self.assertNotIn("cancelled", recorder.states())
        self.assertEqual(len(recorder.envelopes), before,
                         "a finished job has no process left to signal")


class BrokenStreamTests(unittest.TestCase):
    """4. A publisher that raises costs the stream, never the run."""

    def test_a_raising_publisher_does_not_stop_the_job(self):
        recorder = Recorder(raises=RuntimeError("stream is gone"))
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(FAST_FAIL, 30, {"mode": "control", "task": ""})
        done = wait_for(lambda: finished(runner, record["id"]))
        self.assertIsNotNone(done, "the job must finish despite the broken publish")
        self.assertEqual(done["code"], 4, "get() still answers with the real result")
        self.assertIs(done["ok"], False)
        self.assertEqual(recorder.envelopes, [])

    def test_a_runner_with_no_publisher_still_runs(self):
        runner = jobs.EvalJobs()
        record = runner.start(FAST_OK, 30, {"mode": "control", "task": ""})
        self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))


class WireTests(unittest.TestCase):
    """5. The shape the client half is built against, pinned key by key."""

    def test_envelope_has_the_contract_keys(self):
        at = "2026-11-23T10:00:00Z"
        message = protocol.job_envelope(42, "abc123", protocol.JOB_FINISHED, at,
                                        exit_code=1, ok=False)
        self.assertEqual(set(message), {"v", "type", "revision", "at", "payload"})
        self.assertEqual(message["v"], protocol.PROTOCOL_VERSION)
        self.assertEqual(message["type"], "job")
        self.assertEqual(message["revision"], 42)
        self.assertEqual(message["at"], at)
        self.assertEqual(set(message["payload"]),
                         {"id", "state", "exitCode", "ok"})
        self.assertEqual(message["payload"], {"id": "abc123", "state": "finished",
                                              "exitCode": 1, "ok": False})
        self.assertTrue(protocol.is_valid(message), "a job frame passes the read check")

    def test_started_carries_no_outcome(self):
        message = protocol.job_envelope(0, "abc123", protocol.JOB_STARTED,
                                        "2026-11-23T10:00:00Z")
        self.assertIsNone(message["payload"]["exitCode"])
        self.assertIsNone(message["payload"]["ok"])
        self.assertEqual(message["revision"], 0, "no watcher is no revision, not an error")


if __name__ == "__main__":
    unittest.main(verbosity=2)
