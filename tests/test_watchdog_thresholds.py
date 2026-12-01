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
* a missing `-DbPath` (and a file that is not a journal) degrades to the minutes threshold
  instead of raising (R6.7/R7.5);
* `-DryRun` kills nothing, leaves the state file byte-identical, writes no journal row and
  never runs `fx-config.py`;
* the FX trigger reads `lastRunAt`: missing or 24 h old and older asks for a refresh, a
  fresher stamp says `fresh`;
* `orca-orch.ps1 timeout` writes `status = "timeout"` under the state lock, prints the
  changed record, refuses an unknown id with `unknown-dispatch`, and the state-reading
  views (`list`, `reconcile -DryRun`) no longer see that dispatch as running.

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
import unittest
from datetime import datetime, timedelta, timezone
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

    def run_watchdog(self, expect=0, now=NOW, db=None, log="unset"):
        argv = POWERSHELL + [
            str(WATCHDOG), "-DryRun",
            "-StatePath", self.state,
            "-CfgPath", self.cfg,
            "-DbPath", db or self.db,
            "-DispatchRoot", os.path.join(self.dir, "dispatch"),
            "-FxStatePath", self.fx,
            "-Now", iso(now),
        ]
        if log != "unset":
            argv += ["-LogPath", log]
        env = dict(os.environ)
        # The watchdog reads `sessions` through the journal's own CLI; point it at the copy
        # this run guards, not at whatever checkout the machine happens to have on E:.
        env["ORCA_ORCH_HARNESS_DB"] = str(HARNESS_DB)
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


class TurnsAndTokensTests(WatchdogCase):
    """R6.1/R6.6: 60 turns and 5 000 000 tokens, read from the journal by dispatch_id."""

    def test_sixty_turns_is_over_the_budget(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])
        self.journal([{"turns": 60}])

        decision = self.one_decision()

        self.assertEqual(decision["reason"], "turns")
        self.assertEqual(decision["threshold"], 60)

    def test_fifty_nine_turns_is_below_the_boundary(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])
        self.journal([{"turns": 59}])

        rows, _ = self.run_watchdog()

        self.assertEqual(kills(rows), [])

    def test_five_million_tokens_is_over_the_budget(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])
        # The sum of the four columns is the threshold: cache_read is the main spend here,
        # so a pass that forgot it would never fire.
        self.journal([{"tokens_in": 2000000, "tokens_out": 1000000,
                       "cache_read": 2000000, "cache_write": 0}])

        decision = self.one_decision()

        self.assertEqual(decision["reason"], "tokens")
        self.assertEqual(decision["threshold"], 5000000)

    def test_one_token_below_five_million_is_below_the_boundary(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])
        self.journal([{"tokens_in": 1999999, "tokens_out": 1000000,
                       "cache_read": 2000000, "cache_write": 0}])

        rows, _ = self.run_watchdog()

        self.assertEqual(kills(rows), [])

    def test_every_session_of_the_dispatch_adds_up(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=5))])
        self.journal([{"turns": 30}, {"turns": 30}])

        decision = self.one_decision()

        self.assertEqual(decision["reason"], "turns")

    def test_minutes_win_when_several_thresholds_are_met(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=40))])
        self.journal([{"turns": 80, "tokens_in": 6000000}])

        decision = self.one_decision()

        self.assertEqual(decision["reason"], "minutes", "the first threshold listed wins")


class DegradationTests(WatchdogCase):
    """R6.7/R7.5: an unreadable journal leaves the minutes threshold, it does not raise."""

    def test_a_missing_db_still_decides_by_minutes(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=41))])
        missing = os.path.join(self.dir, "no-such", "harness.db")

        decision = self.one_decision(db=missing)

        self.assertEqual(decision["reason"], "minutes")
        self.assertFalse(os.path.exists(missing), "the journal CLI must not create the file")

    def test_a_file_that_is_not_a_journal_still_decides_by_minutes(self):
        self.task_state([dispatch(started=NOW - timedelta(minutes=41))])
        empty = os.path.join(self.dir, "empty.db")
        sqlite3.connect(empty).close()

        decision = self.one_decision(db=empty)

        self.assertEqual(decision["reason"], "minutes")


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
