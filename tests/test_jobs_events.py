#!/usr/bin/env python3
"""Owner test for the `job` events a run publishes (realtime task 7, server half).

    py -3 tests/test_jobs_events.py

`harness/app/jobs.py` gained a publisher: `start` says `started`, the end of a
run says `finished`, `cancel` asks for `cancelled`. The wire shape is
`protocol.job_envelope`, and it is pinned here exactly as the client half reads
it. Since live-dashboard 19 these frames travel on `/api/live` only - the SSE
route that used to carry them is gone; the socket end of that path is owned by
`test_realtime.py` and `test_live_socket.py`, and this file stays the owner of
the frame's content. One owner test per behaviour:

1. `start` publishes exactly one `started` envelope, for the id `get()` answers,
   with no outcome yet - and it goes out before the thread can start, so a job
   that exits instantly still yields `started` first;
2. the run publishes exactly one `finished` carrying the process's own exit code
   and the `ok` that belongs to it, both ways round - and a full cycle publishes
   one too, not two;
3. `_run` owns the terminal frame: a cancel that arrives when the run is already
   done says `finished` on both the frame and `get()` (window A), a cancel before
   the process exists kills the tree at the spawn and says `started` then
   `cancelled` once each (window B), a repeated cancel still kills the tree, and
   a cancel on a live job draws exactly `started` then `cancelled`;
4. a publisher that raises does not stop the run: it still finishes and `get()`
   still answers;
5. the envelope and its payload have exactly the keys the contract names, and
   `get()` carries no `terminal` bookkeeping key;
6. the terminal frame carries `output_tail` - the tail of the run's output,
   `""` for a run that printed nothing - and `started` carries no `output_tail`
   key at all. The budget is measured on the **wire**: `OUTPUT_TAIL_BYTES` (2048)
   is raw text, `protocol.MAX_BYTES` (4096) is the serialized frame, and escaping
   inflates the second far past the first, so the tail is shrunk until the frame
   fits and the terminal frame is published every time (worst case: `\n` and
   ANSI only); no terminal state is recorded without a frame that went out.

The commands the jobs spawn are python one-liners chosen here, so nothing calls
the lab script and nothing touches the harness. Stdlib only.
"""
from __future__ import annotations

import atexit
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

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
# A run that prints and exits 0: the terminal frame's `output_tail` is this
# text, so the test can say what the tail must be instead of only its size.
PRINTS = [sys.executable, "-c", "print('line one\\nline two')"]
# A run whose output is far past the frame's budget: `'a' * BIG` is one line,
# so the tail is unambiguous - the last `OUTPUT_TAIL_BYTES` characters of it.
BIG = 30000
PRINTS_BIG = [sys.executable, "-c", "print('a' * %d)" % BIG]
# A long-running job the test kills. It is python written to a temp file rather
# than `python -c`: a command line that itself contains `sleep(300)` would match
# `taskkill /T`'s filter and take the test process down with it.
SLOW_SOURCE = "import time\ntime.sleep(300)\n"


class Slow:
    """A pid-free `SLOW` command: the source lands in a temp dir on first use.

    The file is removed when the interpreter exits, so a test run leaves nothing
    behind outside the temp directory it belongs to.
    """

    argv = None

    @classmethod
    def get(cls):
        if cls.argv is None:
            # A directory of its own, not a bare file: the killed worker is a
            # different interpreter, and it can still read what the writer wrote.
            tmp = tempfile.mkdtemp(prefix="jobs-slow-")
            name = os.path.join(tmp, "slow.py")
            with open(name, "w", encoding="utf-8") as handle:
                handle.write(SLOW_SOURCE)
            atexit.register(_cleanup, tmp, name)
            cls.argv = [sys.executable, name]
        return cls.argv


def _cleanup(tmp, name):
    """Remove the slow command and its directory; a missing file is fine."""
    for path in (name, tmp):
        try:
            os.remove(path) if path is name else os.rmdir(path)
        except OSError:
            pass


class _FakeProcess:
    """A canned `Popen`: `communicate` answers at once and the exit code is 0.

    The full-cycle test builds one through `mock.patch.object(jobs.subprocess,
    "Popen", ...)`: the cycle runs the lab script twice, and that test is about
    the frames it publishes, not about spawning. `pid` is 0, so when a kill does
    reach `kill_tree` it is a no-op and no real process is touched.
    """

    returncode = 0
    pid = 0

    def __init__(self, *args, **kwargs):
        pass

    def communicate(self, timeout=None):
        return "", ""

    def poll(self):
        return 0


class _GatedProcess:
    """A stub `Popen` that lets a test stand inside window A by handshake.

    * `parked` - `communicate` sets it and then waits for `returning`, so once
      it is set `_run` sits right after `communicate()` and has not decided yet;
    * `exiting` - set by the test to say "the process has exited"; `poll()`
      answers `returncode` from then on instead of None;
    * `returning` - the test sets it to let `_run` read the result.

    `pid` is `0` (or a value the test plants), so a cancel issued while the gate
    is shut finds "alive" and reaches `kill_tree`, which the test patches to
    record instead of taskkill. No real process is touched.
    """

    def __init__(self, exit_code=1, pid=0, exited=False):
        self.parked = threading.Event()
        self.exiting = threading.Event()
        self.returning = threading.Event()
        self.returncode = exit_code
        self.pid = pid
        if exited:
            self.exiting.set()

    def communicate(self, timeout=None):
        self.parked.set()
        self.returning.wait(30)
        return "", ""

    def poll(self):
        return self.returncode if self.exiting.is_set() else None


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

    def test_started_goes_out_before_a_run_that_exits_instantly(self):
        """The thread starts after `started`, so an immediate exit cannot beat it."""
        order = []

        class RecordingThread:
            def __init__(self, target, args, daemon):
                self.target, self.args = target, args

            def start(self):
                order.append((list(recorder.states()), "thread.start"))

        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        with mock.patch.object(jobs.threading, "Thread", RecordingThread), \
                mock.patch.object(jobs.EvalJobs, "_run", lambda _self, *a: None):
            record = runner.start(FAST_OK, 30, {"mode": "control", "task": ""})
        self.assertEqual(order, [(["started"], "thread.start")],
                         "`started` must be published before the thread is started")
        self.assertEqual(recorder.envelopes[0]["payload"]["id"], record["id"])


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

    def test_full_cycle_publishes_one_finished(self):
        """`_run_full_cycle` used to announce the end twice; it announces once."""
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        # The cycle's only subprocess seam is its inner `run`; patching `Popen`
        # to a canned process keeps the whole `_run_full_cycle` under test
        # without spawning the lab script or touching `worker_done`.
        with mock.patch.object(jobs.subprocess, "Popen", _FakeProcess), \
                mock.patch.object(jobs, "worker_done", lambda _task: True):
            record = runner.start(["powershell", "-File", "eval.ps1", "-Task", "t"],
                                  30, {"mode": "run", "task": "fixture-1"})
            self.assertTrue(wait_for(lambda: finished(runner, record["id"])))
        done = [m for m in recorder.envelopes
                if m["payload"]["state"] == "finished" and m["payload"]["id"] == record["id"]]
        self.assertEqual(len(done), 1, "a full cycle publishes exactly one finished")
        self.assertEqual(recorder.states()[0], "started")


class CancelledTests(unittest.TestCase):
    """3. `_run` owns the terminal frame; a cancel only asks and kills.

    The frame is decided after the process is read, so it can never disagree
    with `get()`. The three faces of the old blocker each get their test: window
    A (`test_window_a...`), window B (`test_window_b...`) and the regression
    (`test_a_repeat_cancel_still_kills`).
    """

    def test_cancel_of_a_running_job_publishes_cancelled(self):
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(Slow.get(), 300, {"mode": "control", "task": ""})
        self.assertIsNotNone(wait_for(lambda: (runner.get(record["id"]) or {}).get("pid")))
        runner.cancel(record["id"])
        self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))
        cancelled = [m for m in recorder.envelopes
                     if m["payload"]["state"] == "cancelled"]
        self.assertEqual(len(cancelled), 1)
        self.assertEqual(cancelled[0]["payload"]["id"], record["id"])
        self.assertIsNone(cancelled[0]["payload"]["exitCode"])
        self.assertIs(cancelled[0]["payload"]["ok"], False)

    def test_cancelled_job_yields_started_then_cancelled_and_no_finished(self):
        """The killed run reaches the end of `_run` too; it must not say finished."""
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(Slow.get(), 300, {"mode": "control", "task": ""})
        self.assertIsNotNone(wait_for(lambda: (runner.get(record["id"]) or {}).get("pid")))
        runner.cancel(record["id"])
        self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])),
                             "the killed run still settles in the job table")
        self.assertEqual(recorder.states(), ["started", "cancelled"],
                         "a cancelled job draws started then cancelled, never finished")

    def test_window_a_exit_before_the_read_is_a_finish(self):
        """Window A, the blocking one: a cancel after the exit, before the read.

        The process has exited with 0 but `_run` has not read it yet: the gate
        keeps `communicate` from returning while the exit code is already 0. The
        test issues `cancel()` in that gap. The frame must be `finished` with
        code 0 and `get()` must agree - the stream and the polling route answer
        the same thing about one job. The exit is `returncode = 0` and `poll()`
        reports it, so this is a status read, not a sleep race.
        """
        process = _GatedProcess(exit_code=0, pid=4321)
        killed = []
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        with mock.patch.object(jobs.subprocess, "Popen", lambda *a, **k: process), \
                mock.patch.object(jobs, "kill_tree", lambda pid: killed.append(pid)):
            record = runner.start(FAST_OK, 30, {"mode": "control", "task": ""})
            self.assertTrue(process.parked.wait(10), "the run never reached the read")
            self.assertEqual(runner.get(record["id"])["state"], "running")
            process.exiting.set()                # the process exited, cleanly, code 0
            runner.cancel(record["id"])          # lands after the exit, before the claim
            process.returning.set()              # now `_run` reads the status
            self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))
        self.assertEqual(killed, [], "a cancel after the exit found nothing to kill")
        job = runner.get(record["id"])
        self.assertEqual(recorder.states(), ["started", "finished"],
                         "a cancel after a clean exit does not override the finish")
        frame = [m for m in recorder.envelopes
                 if m["payload"]["state"] == "finished"][0]["payload"]
        self.assertEqual(frame["exitCode"], 0)
        self.assertIs(frame["ok"], True)
        self.assertEqual(job["code"], 0, "get() agrees with the frame")
        self.assertIs(job["ok"], True)
        self.assertIs(job["cancelled"], False)

    def test_window_b_cancel_before_spawn_kills_the_new_tree(self):
        """Window B: a cancel that finds no process kills the tree at the spawn.

        The gate holds `_run` before `Popen`, so a cancel issued the moment
        `start` returns lands with no process yet: it leaves `cancelRequested`
        set and kills nothing (window B, exactly). When the gate opens, `_run`
        spawns the command, reads the flag right after and kills the tree it just
        made - the job closes at once instead of running to its timeout, and the
        frames are `started` then `cancelled`, once each.
        """
        gate = threading.Event()   # shut: every spawn is held until the test opens it
        spawned = []
        killed = []
        spawn = jobs.subprocess.Popen

        def held(*args, **kwargs):
            gate.wait(30)
            process = spawn(*args, **kwargs)
            spawned.append(process.pid)
            return process

        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        with mock.patch.object(jobs.subprocess, "Popen", held), \
                mock.patch.object(jobs, "kill_tree", lambda pid: killed.append(pid)):
            record = runner.start(FAST_OK, 300, {"mode": "control", "task": ""})
            self.assertIsNone(runner.get(record["id"]).get("process"),
                              "the cancel must land pre-spawn")
            runner.cancel(record["id"])
            gate.set()
            self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))
        self.assertEqual(recorder.states(), ["started", "cancelled"],
                         "a pre-spawn cancel draws started then cancelled, once each")
        self.assertEqual(len(spawned), 1, "the run spawned exactly once")
        self.assertEqual(killed, spawned, "the spawn's tree is what the run killed")
        self.assertLess(runner.get(record["id"])["seconds"], 60,
                        "the job closed at once, not on its own timeout")

    def test_a_repeat_cancel_still_kills(self):
        """The regression: the early return must not be on the terminal frame.

        A second `cancel()` on a job whose first cancel did not stop the process
        used to return early and kill nothing. Now each call reaches `kill_tree`
        while the record is live, so a process the first kill missed can still be
        stopped by the next. The run is parked in `communicate` with a live-looking
        pid; the frame is decided once by `_run` after the read.
        """
        killed = []
        # The process stays "alive" (poll() is None) so both cancels find a tree
        # to kill; `_run` is parked in `communicate` and only reads after it.
        process = _GatedProcess(exit_code=1, pid=777)
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        with mock.patch.object(jobs.subprocess, "Popen", lambda *a, **k: process), \
                mock.patch.object(jobs, "kill_tree", lambda pid: killed.append(pid)):
            record = runner.start(FAST_OK, 30, {"mode": "control", "task": ""})
            self.assertTrue(process.parked.wait(10), "the run never reached the read")
            runner.cancel(record["id"])
            runner.cancel(record["id"])
            self.assertEqual(killed, [777, 777], "both cancels reached kill_tree")
            process.returning.set()
            self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))
        self.assertEqual(recorder.states(), ["started", "cancelled"],
                         "the second cancel adds no frame on top of the first end")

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
                         {"id", "state", "exitCode", "ok", "output_tail"})
        self.assertEqual(message["payload"], {"id": "abc123", "state": "finished",
                                              "exitCode": 1, "ok": False,
                                              "output_tail": ""})
        self.assertLess(protocol.size(message), protocol.MAX_BYTES,
                        "a job frame must fit the wire")

    def test_get_has_no_terminal_bookkeeping_key(self):
        """The frame flag lives outside the record, so the polling JSON has none.

        A finished job's `get()` carries the outcome and nothing a client could
        mistake for the stream's own bookkeeping: `terminal` is not a record key.
        """
        runner = jobs.EvalJobs()
        record = runner.start(FAST_OK, 30, {"mode": "control", "task": ""})
        self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))
        self.assertNotIn("terminal", runner.get(record["id"]),
                         "the terminal flag must not leak into the polling payload")

    def test_started_carries_no_outcome(self):
        message = protocol.job_envelope(0, "abc123", protocol.JOB_STARTED,
                                        "2026-11-23T10:00:00Z")
        self.assertIsNone(message["payload"]["exitCode"])
        self.assertIsNone(message["payload"]["ok"])
        self.assertEqual(message["revision"], 0, "no revision to name, not an error")


class OutputTailTests(unittest.TestCase):
    """6. The terminal frame carries the tail of the run's output, and nothing more.

    The `started` frame must not carry the key at all, which is why one test
    reads its payload's key set rather than a value: an `output_tail` present
    as `None` or `""` on a start would still be a contract break.
    """

    def _terminal_payload(self, command):
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(command, 30, {"mode": "control", "task": ""})
        self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))
        done = [m for m in recorder.envelopes
                if m["payload"]["state"] == "finished" and m["payload"]["id"] == record["id"]]
        self.assertEqual(len(done), 1, "a run publishes exactly one finished")
        return done[0]["payload"], runner.get(record["id"])

    def test_a_finished_frame_carries_the_tail_of_the_output(self):
        payload, job = self._terminal_payload(PRINTS)
        self.assertIn("output_tail", payload, "a finished frame carries its output")
        self.assertEqual(payload["output_tail"], job["output"],
                         "a short output is carried whole - it is already the tail")
        self.assertIn("line two", payload["output_tail"],
                      "the end of the output is what a human reads")

    def test_a_big_output_is_cut_to_the_tail_within_the_byte_budget(self):
        payload, _job = self._terminal_payload(PRINTS_BIG)
        tail = payload["output_tail"]
        self.assertLessEqual(len(tail.encode("utf-8")), jobs.OUTPUT_TAIL_BYTES,
                             "output_tail must fit the byte budget")
        self.assertEqual(tail, "a" * len(tail), "the tail is the run's own characters")
        self.assertEqual(len(tail), jobs.OUTPUT_TAIL_BYTES,
                         "a long ASCII output gives a full byte budget of tail")

    def test_the_cut_lands_on_a_character_boundary(self):
        """A byte cut through a multi-byte character would not be valid UTF-8.

        Driven on `output_tail` directly with real non-ASCII text: the job
        pipeline decodes a child's stdout with the parent's locale codec, so a
        run that prints UTF-8 bytes is mangled before `output_tail` ever sees
        it - that mangling is the console encoding, not this function - and the
        boundary rule must be pinned on the text this function is handed.
        """
        wide = "\u00e9" * 5000          # two UTF-8 bytes each: a cut can leave a partial one
        tail = jobs.output_tail(wide, limit=101)
        self.assertLessEqual(len(tail.encode("utf-8")), 101, "the budget is bytes")
        self.assertTrue(tail, "the wide output has a tail")
        self.assertEqual(set(tail), {"\u00e9"},
                         "no character was split: only whole characters survive")
        self.assertEqual(tail.encode("utf-8").decode("utf-8"), tail, "valid UTF-8 text")
        self.assertEqual(len(tail.encode("utf-8")), 100,
                         "100 bytes fit 50 characters; the 51st is not split")
        self.assertTrue(wide.endswith(tail), "the answer is the true tail of the input")

    def test_a_limit_inside_a_by_word_is_not_split(self):
        """A two-byte character straddling the cut is dropped whole, not halved."""
        self.assertEqual(jobs.output_tail("\u00e9" * 10, limit=5), "\u00e9" * 2)
        self.assertEqual(jobs.output_tail("ab\u00e9", limit=3), "b\u00e9")

    def test_a_full_ascii_tail_frame_passes_the_protocol_read_check(self):
        """An ASCII tail has nothing for JSON to escape, so it fits as it is.

        This is the *easy* case on purpose: `b` needs no escaping, so a full raw
        budget serializes to little more than itself. The worst case - output
        made of `\\n` and ANSI escapes - is
        `test_worst_case_escaping_tail_is_measured_on_the_wire`.
        """
        tail = jobs.output_tail("b" * 20000)
        message = protocol.job_envelope(0, "abc123", protocol.JOB_FINISHED,
                                        "2026-11-23T10:00:00Z", exit_code=0, ok=True,
                                        output_tail=tail)
        self.assertLess(protocol.size(message), protocol.MAX_BYTES,
                        "output_tail must not push the frame past MAX_BYTES")
        self.assertEqual(len(message["payload"]["output_tail"].encode("utf-8")),
                         jobs.OUTPUT_TAIL_BYTES)

    def test_worst_case_escaping_tail_is_measured_on_the_wire(self):
        """The worst case: a full raw tail of `\\n` and ANSI, serialized size < MAX_BYTES.

        `OUTPUT_TAIL_BYTES` is raw UTF-8, but the frame's limit is the
        serialized envelope: `\\n` becomes 2 bytes and `\\x1b` becomes 6. A
        full raw budget of nothing but those serializes to roughly 12 KB, so a
        frame built from it used to raise `EnvelopeTooLarge` - and the terminal
        frame was lost. The tail that goes out must be shrunk until the frame's
        own `protocol.size()` fits, and the frame must still be published.
        """
        escaping = "\n\x1b" * (jobs.OUTPUT_TAIL_BYTES // 2)
        tail = jobs.output_tail(escaping)
        self.assertEqual(len(tail.encode("utf-8")), jobs.OUTPUT_TAIL_BYTES,
                         "the raw budget is full - this is the worst case")
        with self.assertRaises(protocol.EnvelopeTooLarge,
                               msg="the raw tail alone must not fit the wire"):
            protocol.job_envelope(0, "abc123", protocol.JOB_FINISHED,
                                  "2026-11-23T10:00:00Z", exit_code=0, ok=True,
                                  output_tail=tail)
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        published = runner._publish_job("abc123", protocol.JOB_FINISHED,
                                        exit_code=0, ok=True, tail=escaping)
        self.assertTrue(published, "the terminal frame must still be published")
        self.assertEqual(len(recorder.envelopes), 1, "exactly one frame")
        frame = recorder.envelopes[0]
        self.assertLess(protocol.size(frame), protocol.MAX_BYTES,
                        "the published frame's serialized size is under the limit")
        sent = frame["payload"]["output_tail"]
        self.assertTrue(escaping.endswith(sent), "what went out is the tail")
        self.assertEqual(sent, ("\n\x1b" * (len(sent) // 2))[:len(sent)],
                         "cut on a character boundary, no escape half-written")

    def test_a_job_whose_output_inflates_past_the_limit_still_publishes_one_terminal_frame(self):
        """The guarantee: no terminal state is ever recorded without its frame.

        A run whose output serializes past `MAX_BYTES` (every line is an escape,
        every line an ANSI sequence) must publish exactly one terminal frame,
        under the limit, carrying a tail of that output - and the job must not
        carry a terminal record that was never announced.
        """
        inflating = [sys.executable, "-c",
                     "import sys\n"
                     "sys.stdout.write('\\n\\x1b' * %d)\n"
                     "sys.stdout.flush()" % (jobs.OUTPUT_TAIL_BYTES // 2)]
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(inflating, 60, {"mode": "control", "task": ""})
        job = wait_for(lambda: finished(runner, record["id"]))
        self.assertIsNotNone(job, "the run settles")
        terminal = [m for m in recorder.envelopes
                    if m["type"] == protocol.JOB and m["payload"]["state"] == "finished"
                    and m["payload"]["id"] == record["id"]]
        self.assertEqual(len(terminal), 1,
                         "exactly one terminal frame, however inflated the output")
        frame = terminal[0]
        self.assertLess(protocol.size(frame), protocol.MAX_BYTES,
                        "the frame that went out fits the wire")
        self.assertEqual(runner._terminal.get(record["id"]), "finished",
                         "the terminal state is recorded - and its frame went out")
        self.assertTrue(frame["payload"]["output_tail"],
                        "an inflated run still sends the tail it could carry")

    def test_a_refused_terminal_frame_is_not_a_recorded_terminal_state(self):
        """A publish that never landed must not claim the job was announced."""
        recorder = Recorder(raises=RuntimeError("stream is gone"))
        runner = jobs.EvalJobs(publish=recorder)
        claimed = runner._claim_terminal("abc123", protocol.JOB_FINISHED,
                                         exit_code=0, ok=True, tail="")
        self.assertFalse(claimed, "a dropped frame is not a claim")
        self.assertEqual(runner._terminal.get("abc123"), None,
                         "no terminal state without a frame that went out")

    def test_an_unpublishable_frame_does_not_claim_the_job(self):
        """Even `""` too large is not the tail's fault - and still no claim."""
        runner = jobs.EvalJobs(publish=Recorder())
        claimed = runner._publish_job("x" * protocol.MAX_BYTES, protocol.JOB_FINISHED,
                                      exit_code=0, ok=True, tail="")
        self.assertFalse(claimed, "the id alone is past the limit: no frame, no claim")

    def test_a_frame_that_cannot_be_built_returns_false_instead_of_raising(self):
        """A bad `exit_code` is not the tail's fault, and it must not escape.

        `job_envelope` calls `int(exit_code)`; a non-numeric code raises before
        any frame exists. That exception used to sit inside the blanket `except`,
        and once the tail path narrowed it to `EnvelopeTooLarge` it reached `_run`
        (and `start()` on the caller's thread) and took the job down with no frame
        at all - the very loss this round removes. It must be `False`, and
        `_claim_terminal` must therefore never record a state for it.
        """
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        self.assertFalse(
            runner._publish_job("abc123", protocol.JOB_FINISHED,
                                exit_code="not-a-number", ok=True, tail="some output"),
            "an unbuildable frame is a refusal, not an exception")
        self.assertEqual(recorder.envelopes, [], "nothing reached the publisher")

    def test_an_empty_output_carries_an_empty_tail_not_a_missing_key(self):
        """Decided: `""` and present. A client reads `output_tail` unconditionally."""
        payload, job = self._terminal_payload(FAST_OK)
        self.assertIn("output_tail", payload, "the key is present even with no output")
        self.assertEqual(payload["output_tail"], "")
        self.assertEqual(job["output"], "")

    def test_started_carries_no_output_tail_key(self):
        recorder = Recorder()
        runner = jobs.EvalJobs(publish=recorder)
        record = runner.start(PRINTS, 30, {"mode": "control", "task": ""})
        started = [m for m in recorder.envelopes
                   if m["payload"]["state"] == "started"]
        self.assertEqual(len(started), 1)
        self.assertNotIn("output_tail", started[0]["payload"],
                         "output_tail belongs to a terminal frame only")
        self.assertEqual(set(started[0]["payload"]),
                         {"id", "state", "exitCode", "ok"})
        self.assertIsNotNone(wait_for(lambda: finished(runner, record["id"])))

    def test_the_cancelled_frame_carries_a_tail_too(self):
        """Every terminal state carries the key; `cancelled` gets the `""` one."""
        message = protocol.job_envelope(0, "abc123", protocol.JOB_CANCELLED,
                                        "2026-11-23T10:00:00Z")
        self.assertIn("output_tail", message["payload"])
        self.assertEqual(message["payload"]["output_tail"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
