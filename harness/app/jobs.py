"""The one place a process is spawned: `EvalJobs`, `kill_tree` and `eval_argv`.

`POST /api/eval-run` is the only entry point that can start something, and this
module is what it starts. Three pieces live here together because they are one
mechanism:

* `eval_argv` turns whitelisted request values - a mode, a validated task id, a
  boolean - into argv, so a request can never smuggle command text;
* `EvalJobs` runs the argv in a thread and is polled by id, so a ten minute
  `-Live` does not depend on one HTTP connection staying open;
* `kill_tree` stops the whole tree, because `subprocess.kill()` only reaps the
  direct child: `run_eval.ps1` starts python and `-Live` starts a worker, so a
  timeout or a cancel used to leave those grandchildren alive holding a worktree
  and a paid session.

Layering: `subprocess` is allowed in exactly this file and in `sources/external/`
(`tests/test_layering.py`), which is why the runner is here and not in the
handler. `harness/app/handlers/eval_runs.py` keeps the HTTP face and the two
refusals (403 when runs are closed, 503 when no runner is attached); the
`--no-run` and non-loopback guards are the CLI's, and they are what keeps the
dashboard read-only by default.

Nothing here writes to disk: a job spawns the eval script, and whatever that
script writes is what it wrote before the move.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import threading
import time
import uuid

from harness.app.realtime import protocol

# The lab script every allowed mode runs. The path is the absolute one the
# carrier has always used; `cwd` for every spawn is its directory.
EVAL_SCRIPT = r"E:\my-projects\harness-lab\run_eval.ps1"
ORCA_ORCH = os.path.join(os.path.expanduser("~"), ".config", "opencode", "scripts", "orca-orch.ps1")
ORCA_STATE = os.path.join(os.path.expanduser("~"), ".config", "opencode", "state", "orca-orch.json")
FIXTURE_REPO = "harness-lab-fixture"


def kill_tree(pid):
    """Kill a process and everything it started.

    subprocess.kill() only reaps the direct child: run_eval.ps1 starts python,
    and -Live starts a worker, so a timeout or a cancel used to leave those
    grandchildren alive holding a worktree and a paid session.
    """
    if not pid:
        return
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, timeout=20)
    except Exception:  # noqa: BLE001 - best effort, the job is already gone
        pass


class EvalJobs:
    """Runs live in a thread and are polled by id: a ten minute -Live must not
    depend on one HTTP connection staying open, and a dropped connection must
    not lose the result.

    `publish` is how a run reaches the realtime stream (`bus.publish`, in a
    serving process; `None` in a test or a bare runner). Every event is an
    addition to `get()`'s answer, never a replacement: a client that reconnects
    after the finish still reads the result from the polling route. A publish
    that raises is swallowed - a broken stream is not a failed eval. A job
    announces exactly one terminal frame, `finished` or `cancelled`, whichever
    comes first; every later attempt to announce the end is a no-op.
    """

    MAX_JOBS = 20

    def __init__(self, publish=None):
        self._lock = threading.Lock()
        self._jobs = {}
        self._publish = publish

    def attach(self, publish):
        """Bind this runner to one publisher (`None` detaches it).

        The publisher is a per-server bus, so a runner handed to a second
        context must be re-taught rather than left publishing into the first
        server's stream: this always overwrites, it never silently keeps an old
        binding. The attribute is private to this class, which is why this setter
        exists - no caller writes `_publish` from outside.
        """
        with self._lock:
            self._publish = publish

    def _publish_job(self, job_id, state, exit_code=None, ok=None):
        """Send one `job` envelope; nothing a publisher does can reach the job.

        The envelope is built here so the protocol stays the only shape owner,
        and the call is inside `try/except Exception`: a bus that is gone, a
        subscriber that raised while a frame was assembled - none of it is a
        reason for a run to fail or hang (a broken stream is not a failed eval).

        `revision` is `0`: a job frame is not a state change, so there is no
        watcher revision to carry, and the publisher's innards are not guessed at.
        """
        publisher = self._publish
        if publisher is None:
            return
        at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        at = at[:-6] + "Z" if at.endswith("+00:00") else at
        try:
            publisher(protocol.job_envelope(
                0, job_id, state, at, exit_code=exit_code, ok=ok))
        except Exception:  # noqa: BLE001 - a broken stream is not a failed eval
            pass

    def start(self, argv, timeout, meta):
        job_id = uuid.uuid4().hex[:12]
        record = {
            "id": job_id,
            "state": "running",
            "argv": argv[3:],
            "mode": meta.get("mode"),
            "task": meta.get("task") or None,
            "writes": meta.get("writes", False),
            "startedAt": time.strftime("%H:%M:%S"),
            "code": None,
            "seconds": None,
            "output": "",
        }
        with self._lock:
            self._jobs[job_id] = record
            while len(self._jobs) > self.MAX_JOBS:
                oldest = next(iter(self._jobs))
                self._jobs.pop(oldest, None)
        # `started` goes out after the record exists (the id is pollable) and
        # before the thread does, so a run that exits instantly can never reach
        # `finished` first: the order the client draws is always started, end.
        self._publish_job(job_id, protocol.JOB_STARTED)
        thread = threading.Thread(
            target=self._run, args=(job_id, argv, timeout, meta.get("task") or None), daemon=True)
        thread.start()
        return record

    def cancel(self, job_id):
        """Stop the whole tree of a running job. Returns the job or None.

        `cancelled` is claimed before the kill is signalled, so it is the frame
        the client draws for a cancel the human asked for even though the killed
        run then reaches the end of `_run` and computes a finish of its own: the
        first terminal frame wins, and that first frame is `cancelled`. The
        finish's own announcement is therefore a no-op, and a repeat `cancel()`
        on a job that already announced its end publishes nothing.
        """
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return None
            if record.get("terminal"):
                return dict(record)
            process = record.get("process")
            record["cancelRequested"] = True
            record["terminal"] = protocol.JOB_CANCELLED
        self._publish_job(job_id, protocol.JOB_CANCELLED,
                          exit_code=None, ok=False)
        if process is not None and process.poll() is None:
            kill_tree(process.pid)
        with self._lock:
            return dict(self._jobs.get(job_id) or {})

    def _claim_terminal(self, job_id, state, exit_code=None, ok=None):
        """Publish one terminal frame, the first for this job, and no other.

        The guard is one flag the job record owns, set under `_lock`, so a
        cancel racing a finish and a repeated cancel all agree on the winner:
        whichever gets here first announces the end and marks the record, every
        later call is a no-op and publishes nothing.
        """
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.get("terminal"):
                return False
            record["terminal"] = state
        self._publish_job(job_id, state, exit_code=exit_code, ok=ok)
        return True

    def cancel_all(self):
        with self._lock:
            processes = [r.get("process") for r in self._jobs.values() if r.get("process")]
        for process in processes:
            if process.poll() is None:
                kill_tree(process.pid)

    def _run(self, job_id, argv, timeout, task=None):
        """Live, then wait for the worker, then judge and record: the human pressed
        one button, so the job owns the whole cycle."""
        if task:
            return self._run_full_cycle(job_id, argv, timeout, task)
        started = time.time()
        flags = 0
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        process = subprocess.Popen(
            argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            cwd=os.path.dirname(EVAL_SCRIPT), creationflags=flags)
        with self._lock:
            record = self._jobs.get(job_id)
            if record is not None:
                record["process"] = process
                record["pid"] = process.pid

        timed_out = False
        try:
            output = process.communicate(timeout=timeout)[0] or ""
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_tree(process.pid)
            try:
                output = process.communicate(timeout=15)[0] or ""
            except subprocess.TimeoutExpired:
                output = ""
        except Exception as exc:  # noqa: BLE001 - a job must fail visibly
            kill_tree(process.pid)
            output = "%s: %s" % (type(exc).__name__, exc)

        with self._lock:
            cancelled = bool((self._jobs.get(job_id) or {}).get("cancelRequested"))
        code = process.returncode
        if timed_out:
            tail = "\n\ntimed out after %d s; the process tree was stopped" % timeout
        elif cancelled:
            tail = "\n\nstopped by hand; the process tree was stopped"
        else:
            tail = ""
        update = {
            "state": "done",
            "ok": (not timed_out) and (not cancelled) and code == 0,
            "code": code,
            "cancelled": cancelled or timed_out,
            "output": (output[-8000:] + tail).strip(),
            "seconds": round(time.time() - started, 1),
            "pid": None,
            "process": None,
        }
        with self._lock:
            record = self._jobs.get(job_id)
            if record is not None:
                record.update(update)
        self._claim_terminal(job_id, protocol.JOB_FINISHED,
                             exit_code=code, ok=update["ok"])

    def _run_full_cycle(self, job_id, argv, timeout, task):
        started = time.time()
        chunks = []

        def emit(text):
            if text:
                chunks.append(text.rstrip())

        def run(args, limit, label):
            emit("$ " + " ".join(args[3:]))
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, cwd=os.path.dirname(EVAL_SCRIPT), creationflags=flags)
            with self._lock:
                record = self._jobs.get(job_id)
                if record is not None:
                    record["process"] = proc
                    record["pid"] = proc.pid
            try:
                out = proc.communicate(timeout=limit)[0] or ""
            except subprocess.TimeoutExpired:
                kill_tree(proc.pid)
                out = "%s timed out after %d s" % (label, limit)
            emit(out)
            return proc.returncode

        live = ["powershell", "-NoProfile", "-File", EVAL_SCRIPT, "-Live", "-Task", task]
        run(live, timeout, "Live")

        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                record = self._jobs.get(job_id)
                if record is not None and record.get("cancelRequested"):
                    emit("stopped by hand")
                    break
            if worker_done(task):
                emit("worker done, judging")
                break
            if self._jobs.get(job_id) is None:
                break
            time.sleep(10)
        else:
            emit("worker did not report in %d s; judging the worktree anyway" % timeout)

        check = ["powershell", "-NoProfile", "-File", EVAL_SCRIPT,
                 "-CheckResult", "-Task", task, "-Record"]
        code = run(check, 900, "CheckResult")

        with self._lock:
            record = self._jobs.get(job_id)
            if record is not None:
                record.update({
                    "state": "done",
                    "ok": code == 0,
                    "code": code,
                    "output": "\n".join(chunks)[-8000:],
                    "seconds": round(time.time() - started, 1),
                    "process": None,
                    "pid": None,
                })
        self._claim_terminal(job_id, protocol.JOB_FINISHED,
                             exit_code=code, ok=code == 0)

    def get(self, job_id):
        with self._lock:
            record = self._jobs.get(job_id)
            return dict(record) if record else None


EVAL_MODES = {
    # mode: (argv tail for run_eval.ps1, timeout seconds, writes to the harness)
    "control": (["-Control"], 600, False),
    "compare": (["-Compare"], 600, False),
    "check": (["-CheckResult"], 900, False),
    "live": (["-Live"], 1800, True),
    # what the one button uses: dispatch, wait, judge, record
    "run": (["-Live"], 2700, True),
}

# Closing the Orca space a -Live run created: the runner never removes it, and a
# leftover workspace keeps a worktree and a terminal alive behind the page.
CLOSE_TIMEOUT = 300
TASK_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def worker_done(task):
    """Has the worker of this fixture task reported?

    Only the dispatch record is consulted, and only its terminal states count.
    The Orchestration inbox would be the precise signal, but `orca orchestration
    check` consumes the messages it prints, so a dashboard that polls it would
    steal the human's own inbox. Until there is a non-destructive hook, a task
    that never flips shows as "not done" and the cycle falls through to judging
    on its timeout (see .orca/QUESTIONS.md, question 5).
    """
    try:
        with open(ORCA_STATE, "r", encoding="utf-8-sig") as handle:
            state = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return False
    record = (state.get("tasks") or {}).get("%s/%s" % (FIXTURE_REPO, task))
    if not isinstance(record, dict):
        return False
    if (record.get("status") or "") == "closed":
        return True
    dispatches = record.get("dispatches") or []
    last = dispatches[-1] if dispatches else None
    if not isinstance(last, dict):
        return False
    return (last.get("status") or "") in ("done", "exited", "failed")


def eval_argv(mode, task, record=False):
    """Build the argv for one run. Only whitelisted modes and validated ids, so a
    request can never turn into arbitrary command text."""
    if mode == "close":
        if not task or not TASK_ID.match(task):
            raise ValueError("mode close needs a task id")
        argv = ["powershell", "-NoProfile", "-File", ORCA_ORCH,
                "close", "-Repo", FIXTURE_REPO, "-Task", task]
        return argv, CLOSE_TIMEOUT, True
    if mode not in EVAL_MODES:
        raise ValueError("unknown mode: %s" % mode)
    tail, timeout, writes = EVAL_MODES[mode]
    argv = ["powershell", "-NoProfile", "-File", EVAL_SCRIPT] + list(tail)
    if mode in ("live", "check", "run"):
        if not task or not TASK_ID.match(task):
            raise ValueError("mode %s needs a task id" % mode)
        argv += ["-Task", task]
    if record and mode == "check":
        argv.append("-Record")
    return argv, timeout, writes
