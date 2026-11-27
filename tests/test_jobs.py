#!/usr/bin/env python3
"""Owner test for the one process runner (W4c).

    py -3 tests/test_jobs.py

`harness/app/jobs.py` holds `EvalJobs`, `kill_tree` and `eval_argv` - the only
place in the package allowed to import `subprocess` (`tests/test_layering.py`).
Five behaviours, one owner test each:

1. a job started with a short-lived command reaches `done` and carries its exit
   code and seconds;
2. `cancel_all()` on a long-running job kills its whole tree and the job settles
   as a failure - and the grandchild the command spawned is gone too, which is
   what `kill_tree` exists for (a plain child kill would leave it alive);
3. a `POST /api/eval-run` with `allow_run=False` is refused (403) and no process
   is spawned - proved by attempting the POST over a socket against a real
   runner and watching its job table stay empty, never by reading the flag;
4. `eval_argv` builds today's argv for each allowed mode (`control`, `live`,
   `check`, `compare`) and rejects an unknown one;
5. `cli.server_context` gives each context its own runner and its own hub, so a
   job from a second context never reaches the first server's sessions - and
   `EvalJobs.attach` overwrites a binding rather than skipping it, and `None`
   detaches.

The real `EvalJobs` is used where a thread is the subject, and the commands it
spawns are python one-liners chosen by this test, so nothing here calls the
lab script and nothing touches the harness.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE_DIR = os.path.join(HERE, "fixtures", "state-dir")
EVALS = os.path.join(STATE_DIR, "harness-evals.jsonl")

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.app import jobs  # noqa: E402
from harness.app import server as web  # noqa: E402
from harness.config import resolve_paths  # noqa: E402  (the fixture's path map)

# A command that ends at once with a code this test chose. It is python itself,
# so no shell quoting is involved and nothing beyond exit status is spawned.
FAST_EXIT = [sys.executable, "-c", "import sys; sys.exit(3)"]


def wait_for(predicate, timeout=30.0, step=0.05):
    """Poll `predicate` until it is true; the value it returned, or None."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    return None


def process_alive(pid):
    """True while `pid` names a live process, by the Windows task list."""
    if not pid:
        return False
    listing = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
                             capture_output=True, text=True).stdout
    return str(pid) in listing


def request(port, method, path, headers=None, body=b""):
    """(status, headers, body) for one request over a fresh loopback socket."""
    if isinstance(body, str):
        body = body.encode("utf-8")
    head = ["%s %s HTTP/1.1" % (method, path), "Host: 127.0.0.1:%d" % port,
            "Connection: close"]
    for name, value in (headers or {}).items():
        head.append("%s: %s" % (name, value))
    if body:
        head.append("Content-Length: %d" % len(body))
    raw = ("\r\n".join(head) + "\r\n\r\n").encode("latin-1") + body
    with socket.create_connection(("127.0.0.1", port), timeout=30) as sock:
        sock.sendall(raw)
        chunks = []
        while True:
            piece = sock.recv(65536)
            if not piece:
                break
            chunks.append(piece)
    head_bytes, _, payload = b"".join(chunks).partition(b"\r\n\r\n")
    lines = head_bytes.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1])
    found = {}
    for line in lines[1:]:
        if ":" in line:
            name, _, value = line.partition(":")
            found[name.strip().lower()] = value.strip()
    return status, found, payload


class FastJobTests(unittest.TestCase):
    """1. A job that ends reaches `done` with its own exit code."""

    def test_short_job_finishes_with_its_exit_code(self):
        runner = jobs.EvalJobs()
        record = runner.start(FAST_EXIT, 30, {"mode": "control", "task": ""})
        self.assertEqual(record["state"], "running", "a started job begins running")
        self.assertEqual(record["argv"], FAST_EXIT[3:], "argv is what the job reports")

        done = wait_for(lambda: (lambda job: job if job and job["state"] == "done" else None)(
            runner.get(record["id"])))
        self.assertIsNotNone(done, "the job never reached done")
        self.assertEqual(done["code"], 3, "the exit code must be the command's own")
        self.assertIs(done["ok"], False, "a non-zero exit is not ok")
        self.assertIs(done["cancelled"], False)
        self.assertIsInstance(done["seconds"], float)
        self.assertIsNone(done["process"], "a finished job keeps no live pipe")


class CancelTests(unittest.TestCase):
    """2. `cancel_all()` stops the tree, not just the child."""

    def test_cancel_all_kills_the_tree_and_reports_cancelled(self):
        runner = jobs.EvalJobs()
        # The child starts a grandchild and leaves its pid in a temp file, so the
        # test can prove both levels are gone: a plain child kill would leave the
        # grandchild alive holding whatever the worker was doing.
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = os.path.join(tmp, "grandchild.pid")
            command = [sys.executable, "-c",
                       "import subprocess, sys, time;"
                       "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)']);"
                       "open(sys.argv[1], 'w').write(str(child.pid));"
                       "time.sleep(300)", pid_file]
            record = runner.start(command, 300, {"mode": "control", "task": ""})
            self.assertEqual(record["argv"], command[3:],
                             "the job reports argv without its first three words")

            live = wait_for(lambda: (lambda job: job if job and job.get("pid") else None)(
                runner.get(record["id"])))
            self.assertIsNotNone(live, "the job never got a pid")

            grandchild_pid = wait_for(lambda: _read_pid(pid_file))
            self.assertIsNotNone(grandchild_pid, "the command never wrote its grandchild pid")
            self.assertTrue(process_alive(grandchild_pid),
                            "the grandchild was not alive before the cancel")
            self.assertEqual(runner.get(record["id"])["state"], "running",
                             "the job must still be running when it is cancelled")

            runner.cancel_all()
            done = wait_for(lambda: (lambda job: job if job and job["state"] == "done" else None)(
                runner.get(record["id"])))
            self.assertIsNotNone(done, "the cancelled job never settled")
            self.assertIs(done["ok"], False, "a stopped run is not a success")
            self.assertNotEqual(done["code"], 0, "a killed tree cannot report success")
            self.assertLess(done["seconds"], 60, "the job ended when it was cancelled, not on its own")
            self.assertTrue(wait_for(lambda: not process_alive(grandchild_pid), timeout=20),
                            "the grandchild survived cancel_all: kill_tree did not reach it")


def _read_pid(path):
    """The pid a helper process wrote, or None while the file is absent/empty."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read().strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


class RunnerPerServerTests(unittest.TestCase):
    """5. Two contexts in one process never share a publisher.

    `cli.server_context` builds a hub per context, so it must give each context
    its own runner too: a job started through the second context's runner
    publishes only into the second context's hub, never into the first
    context's sessions - which is exactly what a shared module-level `EvalJobs`
    would do.
    """

    def test_second_context_publishes_only_into_its_own_hub(self):
        from harness.app import cli

        paths = resolve_paths(STATE_DIR, EVALS)
        first = cli.server_context(paths, "127.0.0.1", True)
        second = cli.server_context(paths, "127.0.0.1", True)
        self.assertIsNot(first.evals, second.evals,
                         "each context must own its own runner, not a shared one")
        self.assertIsNot(first.blocks.hub, second.blocks.hub,
                         "each context must own its own hub")
        first_session = first.blocks.hub.open(label="first")
        second_session = second.blocks.hub.open(label="second")
        states = []

        def drain():
            """Write the session's frames out as `job` states this test reads."""
            while True:
                frames = second_session.take(1)
                if not frames:
                    if second_session.gone:
                        return
                    continue
                for _block, _revision, frame in frames:
                    message = json.loads(frame.decode("utf-8"))
                    if message.get("type") == "job":
                        states.append(message["payload"]["state"])
                        if message["payload"]["state"] == "finished":
                            return

        poller = threading.Thread(target=drain, daemon=True)
        poller.start()
        try:
            record = second.evals.start([sys.executable, "-c", "import sys; sys.exit(0)"],
                                        30, {"mode": "control", "task": ""})
            done = wait_for(lambda: (lambda job: job if job and job["state"] == "done"
                                     else None)(second.evals.get(record["id"])))
            self.assertIsNotNone(done, "the job started by the second context never finished")
            self.assertTrue(wait_for(lambda: states[-1:] == ["finished"], timeout=20),
                            "the second hub never saw its own job's frames: %r" % states)
            self.assertEqual(states[:2], ["started", "finished"])
            self.assertEqual(first_session.take(0.2), [],
                             "a job from the second context reached the first hub")
        finally:
            poller.join(timeout=5)
            first.blocks.hub.drop(first_session)
            second.blocks.hub.drop(second_session)
        first.blocks.stop()
        second.blocks.stop()

    def test_attach_overwrites_a_previous_publisher_and_detaches(self):
        """`attach` owns the binding: it replaces, never silently keeps, and `None` clears."""
        old, new = [], []
        runner = jobs.EvalJobs(publish=old.append)
        runner.attach(new.append)
        runner._publish_job("job1", "started")
        self.assertEqual(old, [], "attach must overwrite the previous binding")
        self.assertEqual([m["payload"]["id"] for m in new], ["job1"])
        runner.attach(None)
        runner._publish_job("job2", "finished")
        self.assertEqual(len(new), 1, "a detached runner publishes nowhere")


class AllowRunRefusalTests(unittest.TestCase):
    """3. `POST /api/eval-run` with runs closed spawns nothing."""

    def setUp(self):
        self.runner = jobs.EvalJobs()
        paths = resolve_paths(STATE_DIR, EVALS)
        self.server = web.make_server(
            "127.0.0.1", 0,
            web.context_for(paths, allow_run=False, evals=self.runner))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.runner.cancel_all()
        self.server.shutdown()
        self.server.server_close()

    def count_jobs(self):
        """Live jobs the real runner knows, via its own public view."""
        with self.runner._lock:  # the job table has no public reader
            return len(self.runner._jobs)

    def test_refused_post_spawns_no_process(self):
        before = self.count_jobs()
        status, headers, body = request(
            self.port, "POST", "/api/eval-run",
            {"Content-Type": "application/json"}, json.dumps({"mode": "control"}))
        self.assertEqual(status, 403, "runs closed must be refused")
        self.assertTrue(headers["content-type"].startswith("application/json"), headers)
        self.assertIn("disabled", json.loads(body)["error"])
        time.sleep(0.2)  # a spawned thread would have registered by now
        self.assertEqual(self.count_jobs(), before,
                         "a refused run reached the runner and started a job")
        self.assertEqual(self.runner.get("anything"), None)

    def test_refused_control_run_spawns_no_process(self):
        """The control route is the one the button uses; it is refused the same way."""
        status, _headers, _body = request(
            self.port, "POST", "/api/eval-control",
            {"Content-Type": "application/json"}, json.dumps({}))
        self.assertEqual(status, 403)
        self.assertEqual(self.count_jobs(), 0, "the control route started a job")


class EvalArgvTests(unittest.TestCase):
    """4. `eval_argv` builds today's argv and refuses anything else."""

    def test_control_and_compare_need_no_task(self):
        for mode, flag in (("control", "-Control"), ("compare", "-Compare")):
            argv, timeout, writes = jobs.eval_argv(mode, "")
            self.assertEqual(argv[:4], ["powershell", "-NoProfile", "-File",
                                        jobs.EVAL_SCRIPT])
            self.assertEqual(argv[4], flag)
            self.assertEqual(timeout, 600)
            self.assertIs(writes, False)

    def test_check_and_live_carry_the_task(self):
        for mode, flag, timeout, writes in (("check", "-CheckResult", 900, False),
                                            ("live", "-Live", 1800, True)):
            argv, got_timeout, got_writes = jobs.eval_argv(mode, "fixture-1")
            self.assertEqual(argv[4:], [flag, "-Task", "fixture-1"])
            self.assertEqual(got_timeout, timeout)
            self.assertIs(got_writes, writes)

    def test_check_record_appends_the_flag(self):
        argv, _timeout, _writes = jobs.eval_argv("check", "fixture-1", record=True)
        self.assertEqual(argv[-1], "-Record")
        plain, _t, _w = jobs.eval_argv("check", "fixture-1")
        self.assertNotIn("-Record", plain, "only a requested record is written")

    def test_task_modes_require_a_valid_id(self):
        for mode in ("check", "live"):
            with self.assertRaises(ValueError):
                jobs.eval_argv(mode, "")
            with self.assertRaises(ValueError):
                jobs.eval_argv(mode, "bad id; rm -rf")

    def test_unknown_mode_is_rejected(self):
        with self.assertRaises(ValueError) as caught:
            jobs.eval_argv("destroy", "fixture-1")
        self.assertIn("unknown mode", str(caught.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
