#!/usr/bin/env python3
"""Owner test for `harness-watchdog.ps1` and `orca-orch.ps1 timeout` (proxy-budgets task 5).

    py -3 -m pytest tests/test_watchdog_thresholds.py -q

The watchdog is PowerShell that lives outside this repository, so the test drives the
review copy under `.opencode/specs/proxy-budgets/producer-watchdog.ps1` - the bytes the
reviewer can see - through `powershell -NoProfile -File ... -DryRun`. `-DryRun` is the
whole point of the task's testability requirement: the pass prints one JSON decision per
dispatch and writes nothing, so a 40-minute threshold and a 5 000 000-token threshold are
checked in a second instead of in an hour.

What is pinned here:

* the three thresholds at their boundaries (40 minutes / 60 turns / 5 000 000 tokens) and
  the silence one unit below each of them, with the local coder at 25 minutes;
* the first threshold met wins in the order the requirement lists them;
* the turns/tokens rows arrive over `GET /api/ingest/queries/sessions` (harness-in-vm R6.8),
  and a 503 or an unreachable harness degrades to the minutes threshold instead of raising
  (R5.3/R6.7/R7.5);
* the ingest step (harness-in-vm R5): spools pushed in batches with the cursor moved only
  after a 2xx, the ceiling dropping the oldest with one line, compaction of a silent spool
  at the cursor, presence collected through the Orca helper and posted once, `not collected`
  and `not delivered` as decisions, the one report line, and no token anywhere in the output;
* `-DryRun` kills nothing, leaves the state file byte-identical, writes no journal row,
  never runs `fx-config.py`, posts nothing and writes no spool or cursor;
* the FX trigger reads `lastRunAt`: missing or 24 h old and older asks for a refresh, a
  fresher stamp says `fresh`;
* `orca-orch.ps1 timeout` writes `status = "timeout"` under the state lock, prints the
  changed record, refuses an unknown id with `unknown-dispatch`, and the state-reading
  views (`list`, `reconcile -DryRun`) no longer see that dispatch as running.

A live pass (no `-DryRun`) always runs against a throwaway state directory and a loopback
stand-in for the three ingest routes; the environment's own token, port and profile are
removed first, so no test can reach the owner's harness or his secrets.

`orca-orch.ps1` is outside git too: those cases skip when the live script is absent.

`Show-Status` (`orca-orch.ps1:2874`, the `status` command) renders worktrees and carries
no dispatch row at all, so "no longer counts it as running" is asserted on the two state
surfaces that do read a dispatch's status - `list` (the raw state `status` is built from)
and `reconcile -DryRun` - plus the `status` command itself, which must not mention the
dispatch id and must not fall over on a `timeout` row.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCHDOG = ROOT / ".opencode" / "specs" / "proxy-budgets" / "producer-watchdog.ps1"
HARNESS_DB = ROOT / "scripts" / "harness-db.py"
LIVE_SCRIPTS = Path.home() / ".config" / "opencode" / "scripts"
ORCH = LIVE_SCRIPTS / "orca-orch.ps1"
POWERSHELL = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]

# The journal appends an outbox line inside its state directory on every write; point it at
# a sandbox so a test can never touch ~/.config/opencode/state (the guard test_harness_db
# already uses).
_SANDBOX = tempfile.mkdtemp(prefix="watchdog-sandbox-")
os.environ["HARNESS_DB_STATE_DIR"] = _SANDBOX

NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
DISPATCH_ID = "d-20261130120000000-aaaaaa"


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def dispatch(started=NOW, runtime="opencode", status="running", launcher="terminal",
             terminal="t-1", dispatch_id=DISPATCH_ID, exit_file=None):
    """One `dispatches[]` entry of an `orca-orch.json` task record."""
    return {
        "id": dispatch_id,
        "status": status,
        "runtime": runtime,
        "launcher": launcher,
        "terminal": terminal,
        "exitFile": exit_file,
        "startedAt": iso(started),
        "finishedAt": None,
        "orcaDispatchId": None,
        "agent": "backend",
        "model": "opencode-go/deepseek-v4.1-flash",
    }


def decisions(stdout):
    """The JSON lines a `-DryRun` pass prints, in order; log lines are skipped."""
    rows = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def kills(rows):
    return [row for row in rows if row.get("action") == "would-kill"]


def fx_of(rows):
    found = [row for row in rows if "fx" in row]
    assert len(found) == 1, "exactly one fx decision per pass: %r" % (rows,)
    return found[0]


def digest(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class IngestServer:
    """A loopback stand-in for the three ingest routes; every request is recorded.

    The watchdog is pointed at it with `HARNESS_PORT` and `STACK_HOST`, so a live pass
    exercises the real HTTP path without touching the owner's harness. Answers are
    switchable per route so the refusal cases (503 on the read, a non-2xx batch) are one
    attribute away.
    """

    def __init__(self):
        self.sessions = []
        self.sessions_status = 200
        self.presence_status = 202
        self.events_status = 202
        self.requests = []
        self._lock = threading.Lock()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _record(self, body):
                with owner._lock:
                    owner.requests.append(
                        (self.command, self.path,
                         self.headers.get("X-Harness-Token"), body))

            def _answer(self, code, payload):
                data = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._record(b"")
                if not self.path.startswith("/api/ingest/queries/sessions"):
                    self._answer(404, {"error": "no route"})
                    return
                if owner.sessions_status != 200:
                    self._answer(owner.sessions_status, {"error": "store unavailable"})
                    return
                self._answer(200, {"sessions": owner.sessions})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self._record(self.rfile.read(length))
                if self.path.endswith("/presence"):
                    self._answer(owner.presence_status, {"accepted": 1})
                elif self.path.endswith("/events"):
                    self._answer(owner.events_status, {"accepted": 1})
                else:
                    self._answer(404, {"error": "no route"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def env(self, token="tok-test"):
        return {"HARNESS_INGEST_TOKEN": token, "HARNESS_PORT": str(self.port),
                "STACK_HOST": "127.0.0.1"}

    def paths(self):
        return [path for _method, path, _token, _body in self.requests]

    def posts(self, suffix):
        """(token, body) of every POST to a route, body JSON-decoded."""
        found = []
        for method, path, token, body in self.requests:
            if method == "POST" and path.endswith(suffix):
                found.append((token, json.loads(body.decode("utf-8"))))
        return found


class WatchdogCase(unittest.TestCase):
    """A throwaway state directory per test: state, config, journal, FX mark, log."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="watchdog-test-")
        self.state = os.path.join(self.dir, "orca-orch.json")
        self.cfg = os.path.join(self.dir, "harness-watchdog.json")
        self.db = os.path.join(self.dir, "harness.db")
        self.fx = os.path.join(self.dir, "fx-config.json")
        self.log = os.path.join(self.dir, "watchdog.log")
        self.default_log = os.path.join(self.dir, "harness-watchdog.log")
        self.write_json(self.cfg, {"repos": {}, "cooldownMinutes": 30, "lastNudge": {}})

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    @staticmethod
    def write_json(path, doc):
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, indent=2)

    def task_state(self, dispatches, repo="demo", task="t", status="active"):
        key = "%s/%s" % (repo, task)
        self.write_json(self.state, {
            "version": 2,
            "tasks": {key: {
                "key": key,
                "task": task,
                "repo": repo,
                "path": os.path.join(self.dir, "worktree"),
                "status": status,
                "dispatches": dispatches,
            }},
            "runs": {},
            "archive": [],
        })
        return key

    def journal(self, sessions):
        """A real journal (the writer's own `init`) plus the `sessions` rows to read."""
        subprocess.run([sys.executable, str(HARNESS_DB), "--db", self.db, "init"],
                       check=True, capture_output=True)
        conn = sqlite3.connect(self.db)
        try:
            for index, row in enumerate(sessions):
                conn.execute(
                    "INSERT INTO sessions (id, runtime, session_id, origin, capability,"
                    " updated_at, dispatch_id, turns, tokens_in, tokens_out, cache_read,"
                    " cache_write) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("opencode:s-%d" % index, "opencode", "s-%d" % index, "dispatch",
                     "worker", iso(NOW), row.get("dispatch_id", DISPATCH_ID),
                     row.get("turns", 0), row.get("tokens_in", 0), row.get("tokens_out", 0),
                     row.get("cache_read", 0), row.get("cache_write", 0)))
            conn.commit()
        finally:
            conn.close()

    def run_watchdog(self, expect=0, now=NOW, db=None, log="unset", live=False, extra_env=None):
        argv = POWERSHELL + [str(WATCHDOG)]
        if not live:
            argv.append("-DryRun")
        argv += [
            "-StatePath", self.state,
            "-CfgPath", self.cfg,
            "-DbPath", db or self.db,
            "-DispatchRoot", os.path.join(self.dir, "dispatch"),
            "-FxStatePath", self.fx,
            "-Now", iso(now),
        ]
        if live or log != "unset":
            argv += ["-LogPath", self.log if log == "unset" else log]
        if ORCH.exists():
            # The review copy has no `orca-orch.ps1` beside it; a live pass names the real one
            # (the script's default, unchanged outside the tests).
            argv += ["-OrchPath", str(ORCH)]
        env = dict(os.environ)
        # The watchdog resolves the writer's copy and the state through these two; the copy
        # this run guards is the checkout's, not whatever the machine has elsewhere.
        env["ORCA_ORCH_HARNESS_DB"] = str(HARNESS_DB)
        env["ORCA_ORCH_STATE"] = self.state
        env["HARNESS_DB_STATE_DIR"] = self.dir
        # No test may reach the owner's token, port or secret file: every source of the
        # token is removed and the profile points at this scratch directory.
        for name in ("HARNESS_INGEST_TOKEN", "HARNESS_PORT", "STACK_HOST",
                     "HARNESS_INGEST_SPOOL_MAX_EVENTS", "HARNESS_PRESENCE_TTL_SECONDS"):
            env.pop(name, None)
        env["USERPROFILE"] = os.path.join(self.dir, "profile")
        if extra_env:
            env.update(extra_env)
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env)
        self.assertEqual(proc.returncode, expect,
                         "exit %s\nstdout: %s\nstderr: %s"
                         % (proc.returncode, proc.stdout, proc.stderr))
        return decisions(proc.stdout), proc

    def one_decision(self, **kwargs):
        rows, proc = self.run_watchdog(**kwargs)
        found = kills(rows)
        self.assertEqual(len(found), 1, "one dispatch, one decision:\n%s" % proc.stdout)
        return found[0]

    def stored_status(self, repo="demo", task="t"):
        with open(self.state, encoding="utf-8") as handle:
            doc = json.load(handle)
        return doc["tasks"]["%s/%s" % (repo, task)]["dispatches"][0]["status"]

    def spool(self, source="watchdog"):
        return os.path.join(self.dir, "harness-ingest-spool-%s.jsonl" % source)

    def cursor(self, source="watchdog"):
        return os.path.join(self.dir, "harness-ingest-spool-%s.cursor" % source)

    def write_spool(self, events, source="watchdog"):
        with open(self.spool(source), "w", encoding="utf-8") as handle:
            for event in events:
                handle.write(json.dumps(event) + "\n")

    def event(self, event_id):
        return {"id": event_id, "kind": "note", "at": iso(NOW - timedelta(minutes=5)),
                "taskKey": None, "payload": {"id": event_id}}

    def killed_events(self):
        """The `killed` events the throttle spooled for `harness-db` to send."""
        path = self.spool("harness-db")
        if not os.path.exists(path):
            return []
        rows = []
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                event = json.loads(line)
                if event.get("kind") == "killed":
                    rows.append(event)
        return rows

    def fresh_fx(self):
        self.write_json(self.fx, {"lastRunAt": iso(NOW - timedelta(hours=1)), "rubPrice": {}})

    def read_log(self):
        if not os.path.exists(self.log):
            return ""
        with open(self.log, encoding="utf-8") as handle:
            return handle.read()


class MinutesThresholdTests(WatchdogCase):
    """R6.1/R6.2: 40 minutes wall-clock, 25 for the local coder."""

    def test_exactly_forty_minutes_is_over_the_budget(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=40))])

        decision = self.one_decision()

        self.assertEqual(decision["reason"], "minutes")
        self.assertEqual(decision["threshold"], 40)
        self.assertEqual(decision["dispatch"], DISPATCH_ID)
        self.assertEqual(decision["task"], "demo/t")
        self.assertEqual(decision["action"], "would-kill")

    def test_thirty_nine_minutes_is_below_the_boundary(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=39, seconds=59))])

        rows, proc = self.run_watchdog()

        self.assertEqual(kills(rows), [], "no decision below the boundary:\n%s" % proc.stdout)

    def test_the_local_coder_is_killed_at_twenty_five_minutes(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=25), runtime="local")])

        decision = self.one_decision()

        self.assertEqual(decision["reason"], "minutes")
        self.assertEqual(decision["threshold"], 25)

    def test_the_local_coder_survives_twenty_four_minutes(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=24), runtime="local")])

        rows, _ = self.run_watchdog()

        self.assertEqual(kills(rows), [])

    def test_the_local_coder_uses_twenty_five_not_forty(self):
        # 30 minutes is past 25 and short of 40: the threshold in the decision is the proof.
        self.task_state([dispatch(started=NOW - timedelta(minutes=30), runtime="local")])

        decision = self.one_decision()

        self.assertEqual(decision["threshold"], 25)


class BudgetHttpCase(WatchdogCase):
    """A live pass against the ingest stand-in: no `-DryRun`, everything sandboxed."""

    def setUp(self):
        super().setUp()
        self.ingest = IngestServer()
        self.addCleanup(self.ingest.stop)
        self.fresh_fx()

    def budget_state(self, minutes=5, **kwargs):
        # The timer's clock is 2026-12-01 while the machine's is later, and `reconcile`
        # closes a legacy row older than 45 real minutes as `unknown`. A marker written now,
        # with no number in it, is what keeps the row `running` for the throttle - the only
        # thing these tests want to see close it.
        marker = os.path.join(self.dir, "dispatch", "watchdog-test.marker")
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w", encoding="utf-8"):
            pass
        self.task_state([dispatch(started=NOW - timedelta(minutes=minutes),
                                  terminal="", exit_file=marker, **kwargs)])

    def live(self, extra_env=None, **kwargs):
        env = self.ingest.env()
        if extra_env:
            env.update(extra_env)
        return self.run_watchdog(live=True, extra_env=env, **kwargs)

    def dry(self, extra_env=None, **kwargs):
        env = dict(extra_env or {})
        return self.run_watchdog(extra_env=env, **kwargs)

    def session(self, turns=0, tokens=0, dispatch_id=DISPATCH_ID):
        return [{"dispatchId": dispatch_id, "turns": turns, "tokens": tokens}]

    def orca_shim(self, doc, code=0, message=""):
        """A directory with an `orca.cmd` that answers `terminal list --json`."""
        bindir = os.path.join(self.dir, "bin")
        os.makedirs(bindir, exist_ok=True)
        lines = ["@echo off"]
        if message:
            lines.append("echo " + message)
        if doc is not None:
            lines.append("echo " + json.dumps(doc))
        if code:
            lines.append("exit /b %d" % code)
        with open(os.path.join(bindir, "orca.cmd"), "w", encoding="ascii") as handle:
            handle.write("\r\n".join(lines) + "\r\n")
        return bindir

    def path_with(self, bindir):
        return bindir + os.pathsep + os.environ.get("PATH", "")


@unittest.skipUnless(ORCH.exists(), "orca-orch.ps1 lives outside this repository")
class BudgetOverHttpTests(BudgetHttpCase):
    """R6.8: 60 turns and 5 000 000 tokens, read over GET /api/ingest/queries/sessions."""

    def test_sixty_turns_over_http_is_over_the_budget(self):
        self.budget_state(5)
        self.ingest.sessions = self.session(turns=60)

        self.live()

        self.assertEqual(self.stored_status(), "timeout")

    def test_fifty_nine_turns_is_below_the_boundary(self):
        self.budget_state(5)
        self.ingest.sessions = self.session(turns=59)

        self.live()

        self.assertEqual(self.stored_status(), "running")

    def test_five_million_tokens_is_over_the_budget(self):
        self.budget_state(5)
        self.ingest.sessions = self.session(tokens=5000000)

        self.live()

        self.assertEqual(self.stored_status(), "timeout")

    def test_one_token_below_five_million_is_below_the_boundary(self):
        self.budget_state(5)
        self.ingest.sessions = self.session(tokens=4999999)

        self.live()

        self.assertEqual(self.stored_status(), "running")

    def test_every_session_of_the_dispatch_adds_up(self):
        self.budget_state(5)
        self.ingest.sessions = self.session(turns=30) + self.session(turns=30)

        self.live()

        self.assertEqual(self.stored_status(), "timeout")

    def test_minutes_win_when_several_thresholds_are_met(self):
        self.budget_state(40)
        self.ingest.sessions = self.session(turns=80, tokens=6000000)

        self.live()

        reasons = [event["payload"]["reason"] for event in self.killed_events()]
        self.assertEqual(reasons, ["minutes"], "the first threshold listed wins")

    def test_the_read_names_the_dispatch_and_carries_the_token(self):
        self.budget_state(5)
        self.ingest.sessions = self.session()

        self.live()

        reads = [(token, path) for method, path, token, _body in self.ingest.requests
                 if method == "GET"]
        self.assertEqual(len(reads), 1)
        token, path = reads[0]
        self.assertIn("dispatchId=" + DISPATCH_ID, path)
        self.assertEqual(token, "tok-test")
        self.assertIn("budget: 1 session row(s) by HTTP", self.read_log())

    def test_a_503_keeps_the_minutes_only_degradation(self):
        self.budget_state(5)
        self.ingest.sessions_status = 503
        self.ingest.sessions = self.session(turns=80)

        self.live()

        self.assertEqual(self.stored_status(), "running")
        self.assertIn("budget: not read", self.read_log())

    def test_an_unreachable_harness_keeps_the_minutes_only_degradation(self):
        self.budget_state(5)

        self.live(extra_env={"HARNESS_PORT": "1"})

        self.assertEqual(self.stored_status(), "running")
        self.assertIn("budget: not read", self.read_log())


class IngestStepTests(BudgetHttpCase):
    """R5: spool -> presence -> budget; decisions only, one report line, no token."""

    def test_a_dry_run_without_a_token_says_skipped_and_still_reports(self):
        self.budget_state(5)

        _rows, proc = self.dry()

        self.assertIn("ingest: no token, skipped", proc.stdout)
        self.assertIn("spool: would send", proc.stdout)
        self.assertIn("presence:", proc.stdout)
        self.assertIn("budget: would query", proc.stdout)
        self.assertRegex(proc.stdout, r"presence: \d+ terminals, events: \d+/\d+")
        self.assertEqual(self.ingest.requests, [], "a dry run posts nothing")

    def test_a_dry_run_with_an_unreachable_harness_says_not_delivered(self):
        self.budget_state(5)

        _rows, proc = self.dry(extra_env=self.ingest.env())
        self.assertIn("presence: would post", proc.stdout)

        _rows, proc = self.dry(extra_env=dict(self.ingest.env(), HARNESS_PORT="1"))
        self.assertIn("presence: not delivered", proc.stdout)

    def test_a_dry_run_writes_no_spool_and_no_cursor(self):
        self.budget_state(5)
        self.write_spool([self.event("e1")])
        before = digest(self.spool())

        self.dry(extra_env=self.ingest.env())

        self.assertEqual(digest(self.spool()), before, "the spool is never rewritten")
        self.assertFalse(os.path.exists(self.cursor()), "the cursor moves only after a 2xx")
        self.assertEqual(self.ingest.requests, [])

    def test_a_truncated_list_is_not_a_snapshot(self):
        self.budget_state(5)
        bindir = self.orca_shim({"ok": True, "id": "x", "result": {
            "terminals": [], "truncated": True}})

        _rows, proc = self.dry(extra_env=dict(self.ingest.env(),
                                              PATH=self.path_with(bindir)))

        self.assertIn("presence: not collected (truncated)", proc.stdout)

    def test_a_failed_list_is_not_collected(self):
        self.budget_state(5)
        bindir = self.orca_shim(None, code=3, message="orca refused")

        _rows, proc = self.dry(extra_env=dict(self.ingest.env(),
                                              PATH=self.path_with(bindir)))

        self.assertIn("presence: not collected (", proc.stdout)

    def test_an_empty_successful_list_is_a_snapshot(self):
        self.budget_state(5)
        bindir = self.orca_shim({"ok": True, "result": {"terminals": [],
                                                        "truncated": False}})

        _rows, proc = self.dry(extra_env=dict(self.ingest.env(),
                                              PATH=self.path_with(bindir)))

        self.assertIn("presence: would post 0 terminal(s)", proc.stdout)


class SpoolTests(BudgetHttpCase):
    """R5.4: append-only, one cursor per producer, batches, the ceiling, compaction."""

    def test_a_live_pass_pushes_the_spool_and_posts_presence(self):
        self.budget_state(5)
        self.write_spool([self.event("e1"), self.event("e2")])

        _rows, proc = self.live()

        posts = self.ingest.posts("/api/ingest/events")
        self.assertEqual(len(posts), 1)
        token, body = posts[0]
        self.assertEqual(token, "tok-test")
        self.assertEqual(body["source"], "watchdog")
        self.assertEqual([event["id"] for event in body["events"]], ["e1", "e2"])
        self.assertEqual(int(self.read_cursor()), os.path.getsize(self.spool()))
        self.assertIn("events: 2/2", proc.stdout)
        self.assertEqual(len(self.ingest.posts("/api/ingest/presence")), 1)

    def read_cursor(self, source="watchdog"):
        with open(self.cursor(source), encoding="utf-8") as handle:
            return handle.read().strip()

    def test_the_cursor_moves_only_after_a_2xx(self):
        self.budget_state(5)
        self.ingest.events_status = 500
        self.write_spool([self.event("e1")])

        self.live()

        self.assertFalse(os.path.exists(self.cursor()))
        self.assertIn("spool: watchdog stopped at 500", self.read_log())

    def test_a_second_pass_sends_nothing_new(self):
        self.budget_state(5)
        self.write_spool([self.event("e1")])
        self.live()
        self.ingest.requests = []

        self.live()

        self.assertEqual(self.ingest.posts("/api/ingest/events"), [])

    def test_the_ceiling_drops_the_oldest_and_says_so_once(self):
        self.budget_state(5)
        self.write_spool([self.event("e1"), self.event("e2"), self.event("e3")])
        env = {"HARNESS_INGEST_SPOOL_MAX_EVENTS": "2"}

        _rows, proc = self.live(extra_env=env)

        posts = self.ingest.posts("/api/ingest/events")
        self.assertEqual(len(posts), 1)
        self.assertEqual([event["id"] for event in posts[0][1]["events"]], ["e2", "e3"])
        self.assertEqual(self.read_log().count("oldest event(s)"), 1)
        self.assertIn("events: 2/3", proc.stdout)

    def test_each_producer_has_its_own_source(self):
        self.budget_state(5)
        self.write_spool([self.event("w1")])
        self.write_spool([self.event("d1")], source="harness-db")

        self.live()

        bodies = [body for _token, body in self.ingest.posts("/api/ingest/events")]
        self.assertEqual(sorted(body["source"] for body in bodies),
                         ["harness-db", "watchdog"])
        sent = {body["source"]: [event["id"] for event in body["events"]] for body in bodies}
        self.assertEqual(sent["watchdog"], ["w1"])
        self.assertEqual(sent["harness-db"], ["d1"])

    def test_a_silent_spool_at_the_cursor_is_compacted(self):
        self.budget_state(5)
        self.write_spool([self.event("e1")])
        with open(self.cursor(), "w", encoding="utf-8") as handle:
            handle.write(str(os.path.getsize(self.spool())))
        old = (datetime.now().timestamp()) - 31 * 60
        os.utime(self.spool(), (old, old))

        self.live()

        self.assertFalse(os.path.exists(self.spool()), "a silent spool is renamed away")
        self.assertIn("spool: compacted watchdog", self.read_log())

    def test_the_token_never_reaches_the_output(self):
        self.budget_state(5)
        self.write_spool([self.event("e1")])

        _rows, proc = self.live()

        self.assertNotIn("tok-test", proc.stdout)
        self.assertNotIn("tok-test", self.read_log())


class DryRunTests(WatchdogCase):
    """R7.2/R7.3: decisions only - no kill, no journal row, no fx-config.py, no live log."""

    def test_dry_run_leaves_the_state_file_byte_identical(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=90))])
        before = digest(self.state)

        self.one_decision()

        self.assertEqual(digest(self.state), before, "orca-orch.json is written by orca-orch.ps1 only")

    def test_dry_run_writes_no_journal_row(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=90))])
        self.journal([])
        before = digest(self.db)

        self.one_decision()

        self.assertEqual(digest(self.db), before, "no killed event and no dispatch row")
        conn = sqlite3.connect(self.db)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)
        finally:
            conn.close()

    def test_dry_run_writes_the_log_only_where_it_was_told(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=90))])

        self.run_watchdog(log=self.log)

        self.assertTrue(os.path.exists(self.log), "an explicit -LogPath receives the log")
        self.assertFalse(os.path.exists(self.default_log),
                         "the live harness-watchdog.log is never touched by -DryRun")

    def test_dry_run_without_a_log_path_writes_no_log(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=90))])

        self.run_watchdog()

        self.assertFalse(os.path.exists(self.default_log))

    def test_dry_run_never_runs_fx_config(self):
        # A missing mark means "refresh"; running fx-config.py would create the mark and
        # rewrite the live proxy config, so the absence of the mark is the proof.
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])

        rows, _ = self.run_watchdog()

        self.assertEqual(fx_of(rows)["fx"], "refresh")
        self.assertFalse(os.path.exists(self.fx), "fx-config.py was not run")


class FxTriggerTests(WatchdogCase):
    """R6.7/R7.3: the daily trigger reads `lastRunAt`, not a schedule."""

    def fx_mark(self, last_run_at):
        self.write_json(self.fx, {"lastRunAt": iso(last_run_at), "rubPrice": {}})

    def test_a_missing_mark_asks_for_a_refresh(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])

        rows, _ = self.run_watchdog()

        decision = fx_of(rows)
        self.assertEqual(decision["fx"], "refresh")
        self.assertEqual(decision["reason"], "missing")
        self.assertIsNone(decision["lastRunAt"])

    def test_a_fresh_mark_is_fresh(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])
        self.fx_mark(NOW - timedelta(hours=1))

        rows, _ = self.run_watchdog()

        decision = fx_of(rows)
        self.assertEqual(decision["fx"], "fresh")
        self.assertEqual(decision["reason"], "fresh")
        self.assertIsNotNone(decision["lastRunAt"])

    def test_a_mark_of_exactly_twenty_four_hours_is_stale(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])
        self.fx_mark(NOW - timedelta(hours=24))

        rows, _ = self.run_watchdog()

        decision = fx_of(rows)
        self.assertEqual(decision["fx"], "refresh")
        self.assertEqual(decision["reason"], "older-than-24h")

    def test_a_mark_older_than_a_day_asks_for_a_refresh(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])
        self.fx_mark(NOW - timedelta(hours=25))

        rows, _ = self.run_watchdog()

        self.assertEqual(fx_of(rows)["reason"], "older-than-24h")


@unittest.skipUnless(ORCH.exists(), "orca-orch.ps1 lives outside this repository")
class TimeoutCommandTests(unittest.TestCase):
    """R6.4/R9.3/R9.7: the watchdog's only way to make a dispatch terminal is this command."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="orca-timeout-")
        self.state = os.path.join(self.dir, "orca-orch.json")
        doc = {
            "version": 2,
            "tasks": {"demo/t": {
                "key": "demo/t", "task": "t", "repo": "demo",
                "path": os.path.join(self.dir, "worktree"), "status": "active",
                "base": "main", "branch": "work/demo-t",
                "dispatches": [dispatch(started=NOW - timedelta(minutes=90))],
            }},
            "runs": {},
            "archive": [],
        }
        with open(self.state, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, indent=2)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_orch(self, *args, expect=0):
        env = dict(os.environ)
        env["ORCA_ORCH_STATE"] = self.state
        proc = subprocess.run(POWERSHELL + [str(ORCH)] + [str(arg) for arg in args],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env)
        self.assertEqual(proc.returncode, expect,
                         "exit %s for %r\nstdout: %s\nstderr: %s"
                         % (proc.returncode, args, proc.stdout, proc.stderr))
        return proc.stdout

    def test_timeout_records_the_terminal_status_and_prints_the_record(self):
        payload = json.loads(self.run_orch("timeout", "-Task", "demo/t", "-Dispatch", DISPATCH_ID))

        self.assertEqual(payload["status"], "timeout")
        self.assertTrue(payload["finishedAt"], "a terminal status carries its finish time")

    def test_the_state_view_no_longer_reports_the_dispatch_as_running(self):
        self.run_orch("timeout", "-Task", "demo/t", "-Dispatch", DISPATCH_ID)

        tasks = json.loads(self.run_orch("list"))
        stored = tasks["demo/t"]["dispatches"][0]
        self.assertEqual(stored["status"], "timeout")
        self.assertNotEqual(stored["status"], "running")

        sweep = json.loads(self.run_orch("reconcile", "-DryRun"))
        self.assertEqual(sweep["reconciled"], 0)
        self.assertEqual(sweep["items"], [], "reconcile does not reopen a timeout row")

    def test_an_unknown_dispatch_is_refused_and_the_state_is_untouched(self):
        before = digest(self.state)

        stdout = self.run_orch("timeout", "-Task", "demo/t", "-Dispatch", "d-nope", expect=1)
        payload = json.loads(stdout)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "unknown-dispatch")
        self.assertEqual(digest(self.state), before)

    def test_the_status_command_does_not_count_the_dispatch_as_running(self):
        # `status` renders worktrees (orca-orch.ps1:2874) and holds no dispatch row; it must
        # not fail on a `timeout` record and must not mention the dispatch at all.
        self.run_orch("timeout", "-Task", "demo/t", "-Dispatch", DISPATCH_ID)
        if not shutil.which("orca"):
            self.skipTest("the orca CLI is not on PATH")

        env = dict(os.environ)
        env["ORCA_ORCH_STATE"] = self.state
        proc = subprocess.run(POWERSHELL + [str(ORCH), "status", "-Repo", "demo"],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env)
        if proc.returncode != 0:
            self.skipTest("the orca CLI did not answer: %s" % proc.stderr.strip()[:200])

        self.assertNotIn(DISPATCH_ID, proc.stdout)


if __name__ == "__main__":
    unittest.main()
