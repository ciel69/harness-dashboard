#!/usr/bin/env python3
"""Owner tests for `scripts/harness-db.py` - the only writer of state/harness.db.

Pure python, standard library only, no network, no writes outside temp dirs:

    py -3 tests/test_harness_db.py          # built-in runner
    py -3 -m pytest -q tests/test_harness_db.py

Each test drives the real CLI as a subprocess, exactly the way the orchestrator
hooks call it, and each covers one of the eleven properties from
`.opencode/specs/live-sync/design.md` («Свойства selftest»).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "harness-db.py")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "harness-db")
OUTBOX = "harness-db-outbox.jsonl"
STATE_ENV = "HARNESS_DB_STATE_DIR"

# Every subprocess point the writer at a throwaway state directory, so a test can
# never append to the real ~/.config/opencode/state/harness-db-outbox.jsonl.
_SANDBOX = tempfile.mkdtemp(prefix="harness-db-sandbox-")
os.environ[STATE_ENV] = _SANDBOX


def run(*args, expect=0, state=None):
    """Run the writer, return (exit code, stdout JSON or None, stderr)."""
    env = dict(os.environ)
    env[STATE_ENV] = state or _SANDBOX
    proc = subprocess.run([sys.executable, SCRIPT] + [str(a) for a in args],
                          capture_output=True, text=True, encoding="utf-8", env=env)
    if expect is not None and proc.returncode != expect:
        raise AssertionError("exit %s (wanted %s) for %r\nstdout: %s\nstderr: %s"
                             % (proc.returncode, expect, args, proc.stdout, proc.stderr))
    payload = None
    if proc.stdout.strip():
        lines = proc.stdout.strip().splitlines()
        assert len(lines) == 1, "a command prints exactly one JSON line: %r" % proc.stdout
        payload = json.loads(lines[0])
    return proc.returncode, payload, proc.stderr


def sql(db, statement, params=()):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(statement, params).fetchall()]
    finally:
        conn.close()


class DbTestCase(unittest.TestCase):
    """A throwaway directory per test: the DB, its outbox and nothing else."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="harness-db-test-")
        self.db = os.path.join(self.dir, "harness.db")
        run("--db", self.db, "init")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def cli(self, *args, expect=0):
        return run("--db", self.db, *args, expect=expect)


class SchemaTests(DbTestCase):
    # Property 1
    def test_init_creates_every_table_and_is_idempotent(self):
        names = {row["name"] for row in sql(self.db, "SELECT name FROM sqlite_master "
                                                     "WHERE type = 'table' "
                                                     "AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(names, {"schema_meta", "tasks", "dispatches", "gates",
                                 "spec_items", "costs", "events"})
        indexes = {row["name"] for row in sql(self.db, "SELECT name FROM sqlite_master "
                                                       "WHERE type = 'index'")}
        self.assertTrue({"tasks_status", "dispatches_task", "gates_task", "events_at"}
                        <= indexes)
        self.assertEqual(sql(self.db, "SELECT version FROM schema_meta")[0]["version"], 1)
        _, payload, _ = self.cli("init")
        self.assertTrue(payload["ok"])
        self.assertEqual(sql(self.db, "SELECT COUNT(*) AS n FROM schema_meta")[0]["n"], 1)

    def test_task_row_carries_commit_columns(self):
        columns = {row["name"] for row in sql(self.db, "PRAGMA table_info(tasks)")}
        self.assertTrue({"last_commit_at", "last_commit_sha"} <= columns)


class UpsertTests(DbTestCase):
    # Property 2
    def test_task_twice_updates_one_row_and_grows_updated_at(self):
        # A deliberately stale updated_at proves the upsert refreshes it, not the wall clock.
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO tasks (key, status, updated_at) VALUES (?, ?, ?)",
                     ("demo/t1", "active", "2000-01-01T00:00:00.000000Z"))
        conn.commit()
        conn.close()
        _, payload, _ = self.cli("task", "--key", "demo/t1", "--status", "closed")
        self.assertEqual((payload["ok"], payload["table"], payload["key"]),
                         (True, "tasks", "demo/t1"))
        rows = sql(self.db, "SELECT * FROM tasks WHERE key = ?", ("demo/t1",))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "closed")
        self.assertGreater(rows[0]["updated_at"], "2000-01-01T00:00:00.000000Z")

    def test_task_alias_key_and_task_are_the_same_column(self):
        # `--key demo/t2 --task demo/t2` is exactly what the hooks pass
        self.cli("task", "--key", "demo/t2", "--task", "demo/t2", "--status", "active")
        rows = sql(self.db, "SELECT key, task FROM tasks")
        self.assertEqual([(row["key"], row["task"]) for row in rows],
                         [("demo/t2", "demo/t2")])

    # Property 3
    def test_dispatch_finish_updates_the_same_row(self):
        self.cli("dispatch", "--id", "d1", "--task", "demo/t1", "--status", "running",
                 "--started-at", "2026-11-19T10:00:00Z", "--cost-rub", "0.4")
        self.cli("dispatch", "--id", "d1", "--task", "demo/t1", "--status", "exited",
                 "--finished-at", "2026-11-19T10:20:00Z", "--exit-code", "0")
        rows = sql(self.db, "SELECT * FROM dispatches")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "exited")
        self.assertEqual(rows[0]["exit_code"], 0)
        self.assertEqual(rows[0]["finished_at"], "2026-11-19T10:20:00Z")
        # the second call names no money: the earlier price stays
        self.assertAlmostEqual(rows[0]["cost_rub"], 0.4)

    def test_gate_upserts_by_id(self):
        self.cli("gate", "--id", "g1", "--task", "demo/t1", "--kind", "routine")
        self.cli("gate", "--id", "g1", "--task", "demo/t1", "--kind", "routine",
                 "--verdict", "APPROVED", "--credits", "0.43")
        rows = sql(self.db, "SELECT * FROM gates")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["verdict"], "APPROVED")
        self.assertAlmostEqual(rows[0]["credits"], 0.43)

    def test_gate_kind_outside_the_enum_is_bad_arguments(self):
        code, payload, stderr = self.cli("gate", "--id", "g2", "--task", "demo/t1",
                                         "--kind", "casual", expect=None)
        self.assertEqual(code, 2)
        self.assertIsNone(payload)
        self.assertIn("error", stderr)

    # Property 5
    def test_spec_item_upserts_on_repo_spec_num(self):
        for marker in (" ", "~", "x"):
            self.cli("spec-item", "--repo", "demo", "--spec", "specs/demo/tasks.md",
                     "--num", "1.1", "--marker", marker)
        rows = sql(self.db, "SELECT * FROM spec_items")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["marker"], "x")


class EventTests(DbTestCase):
    # Property 4
    def test_event_appends_and_never_revises(self):
        _, first, _ = self.cli("event", "--kind", "task-created", "--task", "demo/t1")
        first_id = int(first["key"])
        self.cli("event", "--kind", "dispatch-started", "--task", "demo/t1",
                 "--payload-json", '{"dispatch":"d1"}')
        _, third, _ = self.cli("event", "--kind", "gate-verdict")
        rows = sql(self.db, "SELECT * FROM events ORDER BY id")
        self.assertEqual(len(rows), 3)
        self.assertEqual([row["id"] for row in rows],
                         sorted(row["id"] for row in rows))
        self.assertGreater(int(third["key"]), first_id)
        self.assertEqual(rows[0]["kind"], "task-created")
        self.assertEqual(rows[1]["payload"], '{"dispatch":"d1"}')

    def test_event_rejects_a_payload_that_is_not_json(self):
        code, _, _ = self.cli("event", "--kind", "x", "--payload-json", "{oops", expect=2)
        self.assertEqual(code, 2)
        self.assertEqual(sql(self.db, "SELECT COUNT(*) AS n FROM events")[0]["n"], 0)


class PayloadFileTests(DbTestCase):
    """`--payload-file`: PowerShell 5.1 splits an inline two-word JSON value."""

    def write(self, name, content, encoding="utf-8"):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding=encoding) as handle:
            handle.write(content)
        return path

    def payloads(self):
        return [row["payload"] for row in sql(self.db, "SELECT payload FROM events "
                                                      "ORDER BY id")]

    # The defect: a two-word verdict in `--payload-json` loses the event.
    def test_a_two_word_value_survives_from_a_file(self):
        path = self.write("verdict.json",
                          '{"gate":"g-1","verdict":"CHANGES REQUESTED","kind":"deep"}')
        _, payload, _ = self.cli("event", "--kind", "gate-verdict", "--task", "demo/t1",
                                 "--payload-file", path)
        self.assertEqual(payload["table"], "events")
        rows = sql(self.db, "SELECT * FROM events")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "gate-verdict")
        self.assertEqual(rows[0]["task_key"], "demo/t1")
        self.assertEqual(json.loads(rows[0]["payload"])["verdict"], "CHANGES REQUESTED")
        # byte-identical to what `--payload-json` stores for the same object
        _, _, _ = self.cli("event", "--kind", "gate-verdict",
                           "--payload-json", rows[0]["payload"])
        first, second = self.payloads()
        self.assertEqual(first, second)
        self.assertEqual(first, '{"gate": "g-1", "kind": "deep", '
                                '"verdict": "CHANGES REQUESTED"}')

    def test_a_byte_order_mark_is_tolerated(self):
        path = self.write("bom.json", '{"verdict":"APPROVED"}', encoding="utf-8-sig")
        self.cli("event", "--kind", "gate-verdict", "--payload-file", path)
        self.assertEqual(self.payloads(), ['{"verdict": "APPROVED"}'])

    def test_a_missing_file_is_bad_arguments(self):
        missing = os.path.join(self.dir, "nope.json")
        code, payload, stderr = self.cli("event", "--kind", "x", "--payload-file",
                                         missing, expect=2)
        self.assertEqual(code, 2)
        self.assertIsNone(payload)
        self.assertIn("payload file not found: %s" % missing, stderr)
        self.assertEqual(self.payloads(), [])

    def test_invalid_json_in_the_file_is_bad_arguments(self):
        path = self.write("broken.json", "{oops")
        code, _, stderr = self.cli("event", "--kind", "x", "--payload-file", path,
                                   expect=2)
        self.assertEqual(code, 2)
        self.assertIn("bad arguments:", stderr)
        self.assertEqual(self.payloads(), [])

    def test_a_non_object_payload_is_bad_arguments(self):
        for index, content in enumerate(("[1, 2]", '"text"', "null", "42")):
            path = self.write("scalar-%d.json" % index, content)
            code, _, stderr = self.cli("event", "--kind", "x", "--payload-file", path,
                                       expect=2)
            self.assertEqual(code, 2, content)
            self.assertIn("not a JSON object", stderr)
        self.assertEqual(self.payloads(), [])

    def test_both_flags_is_bad_arguments_naming_both(self):
        path = self.write("both.json", '{"a":1}')
        code, _, stderr = self.cli("event", "--kind", "x", "--payload-json", '{"a":1}',
                                   "--payload-file", path, expect=2)
        self.assertEqual(code, 2)
        self.assertIn("--payload-json", stderr)
        self.assertIn("--payload-file", stderr)
        self.assertEqual(self.payloads(), [])

    def test_neither_flag_still_stores_a_null_payload(self):
        self.cli("event", "--kind", "plain")
        self.assertEqual(self.payloads(), [None])

    def test_a_dry_run_prints_the_file_payload_and_writes_nothing(self):
        path = self.write("dry.json", '{"verdict":"CHANGES REQUESTED"}')
        _, payload, _ = self.cli("--dry-run", "event", "--kind", "gate-verdict",
                                 "--payload-file", path)
        self.assertTrue(payload["dryRun"])
        self.assertEqual(payload["params"]["payload"],
                         '{"verdict": "CHANGES REQUESTED"}')
        self.assertEqual(self.payloads(), [])


class BackfillTests(DbTestCase):
    def backfill(self, **kw):
        return self.cli("backfill",
                        "--ledger", os.path.join(FIXTURES, "ledger.jsonl"),
                        "--overhead", os.path.join(FIXTURES, "overhead.jsonl"),
                        "--state", os.path.join(FIXTURES, "state.json"))

    def test_backfill_imports_the_fixtures(self):
        self.backfill()
        cost_keys = {row["key"] for row in sql(self.db, "SELECT key FROM costs")}
        # three ledger rows + three distinct overhead keys (the duplicate collapses)
        self.assertEqual(len(cost_keys), 6)
        self.assertEqual(sql(self.db, "SELECT COUNT(*) AS n FROM dispatches")[0]["n"], 3)

    # Property 6
    def test_backfill_twice_does_not_grow_costs(self):
        self.backfill()
        before = sql(self.db, "SELECT COUNT(*) AS n FROM costs")[0]["n"]
        self.backfill()
        after = sql(self.db, "SELECT COUNT(*) AS n FROM costs")[0]["n"]
        self.assertEqual(before, after)
        # the second overhead row for the same session wins
        row = sql(self.db, "SELECT cost_rub FROM costs WHERE key = ?",
                  ("session:ses_demo",))[0]
        self.assertAlmostEqual(row["cost_rub"], 3.10)

    # Property 9
    def test_backfill_never_touches_lifecycle_of_an_existing_task(self):
        self.cli("task", "--key", "demo-repo/task-1.1", "--status", "active",
                 "--last-commit-at", "2026-11-19T12:30:00Z")
        self.backfill()
        row = sql(self.db, "SELECT * FROM tasks WHERE key = ?",
                  ("demo-repo/task-1.1",))[0]
        self.assertEqual(row["status"], "active")
        self.assertIsNone(row["closed_at"])
        self.assertEqual(row["last_commit_at"], "2026-11-19T12:30:00Z")

    def test_backfill_is_idempotent_across_a_second_run(self):
        self.backfill()
        first = sql(self.db, "SELECT COUNT(*) AS n FROM tasks")[0]["n"]
        self.backfill()
        self.assertEqual(sql(self.db, "SELECT COUNT(*) AS n FROM tasks")[0]["n"], first)

    def test_backfill_translates_both_sources(self):
        self.backfill()
        rows = {row["key"]: row for row in sql(self.db, "SELECT * FROM tasks")}
        # the ledger row is the ledger outcome, without a clock
        self.assertEqual(rows["demo-repo/task-1.1"]["status"], "merged")
        self.assertIsNone(rows["demo-repo/task-1.1"]["closed_at"])
        # the state file fills the lifecycle the ledger does not carry
        self.assertEqual(rows["demo-repo/task-9.9"]["status"], "active")

    def test_backfill_creates_a_task_the_state_file_knows(self):
        self.cli("backfill", "--state", os.path.join(FIXTURES, "state.json"))
        rows = {row["key"]: row for row in sql(self.db, "SELECT * FROM tasks")}
        self.assertEqual(sorted(rows), ["demo-repo/task-1.1", "demo-repo/task-9.9"])
        self.assertEqual(rows["demo-repo/task-1.1"]["closed_at"], "2026-11-19T10:41:00")


class QueryTests(DbTestCase):
    # Property 7
    def test_tasks_active_returns_only_open_tasks(self):
        self.cli("task", "--key", "demo/open", "--status", "active")
        self.cli("task", "--key", "demo/done", "--status", "closed",
                 "--closed-at", "2026-11-19T10:00:00Z")
        _, payload, _ = self.cli("query", "--name", "tasks-active")
        self.assertEqual([row["key"] for row in payload["rows"]], ["demo/open"])

    def test_backfill_closes_no_task_by_itself(self):
        # the ledger knows `outcome = merged` but carries no close clock
        self.cli("backfill", "--ledger", os.path.join(FIXTURES, "ledger.jsonl"))
        _, payload, _ = self.cli("query", "--name", "tasks-active")
        self.assertEqual([row["key"] for row in payload["rows"]],
                         ["demo-repo/task-1.1", "demo-repo/task-1.2", "demo-repo/task-1.3"])

    def test_dispatching_returns_running_rows_only(self):
        self.cli("dispatch", "--id", "d-run", "--task", "demo/open", "--status", "running")
        self.cli("dispatch", "--id", "d-done", "--task", "demo/open", "--status", "exited")
        _, payload, _ = self.cli("query", "--name", "dispatching")
        self.assertEqual([row["id"] for row in payload["rows"]], ["d-run"])

    def test_gates_recent_returns_the_last_fifty(self):
        for index in range(55):
            self.cli("gate", "--id", "g%02d" % index, "--task", "demo/open",
                     "--kind", "routine", "--finished-at", "2026-11-19T10:%02d:00Z" % index)
        _, payload, _ = self.cli("query", "--name", "gates-recent")
        self.assertEqual(len(payload["rows"]), 50, payload)

    def test_sql_is_read_only_and_bad_sql_is_bad_arguments(self):
        code, _, _ = self.cli("query", "--sql", "DELETE FROM tasks", expect=2)
        self.assertEqual(code, 2)
        code, _, _ = self.cli("query", "--sql", "SELECT * FROM nope", expect=2)
        self.assertEqual(code, 2)

    def test_a_bare_path_instead_of_sql_is_bad_arguments(self):
        # `py -3 harness-db.py query harness.db "select ..."` -- the quoting mistake
        code, _, _ = self.cli("query", "harness.db", "select * from tasks", expect=2)
        self.assertEqual(code, 2)


class OutboxTests(unittest.TestCase):
    """Property 8 and 10: a lost write is queued in the state dir and replayed later."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="harness-db-outbox-")
        self.state = os.path.join(self.dir, "state")
        os.makedirs(self.state)
        self.outbox = os.path.join(self.state, OUTBOX)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def cli(self, *args, **kwargs):
        """Point the state dir at this test's temp folder, never the real one."""
        kwargs.setdefault("state", self.state)
        return run(*args, **kwargs)

    def missing_db(self):
        """A DB inside a folder that does not exist - the defect's exact setup."""
        return os.path.join(self.dir, "no-such-dir", "harness.db")

    def read_outbox(self):
        if not os.path.exists(self.outbox):
            return []
        with open(self.outbox, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle.read().splitlines() if line]

    # Property 8 - the exact defect: the queue must not follow the DB into a folder
    # that does not exist.
    def test_db_in_a_missing_folder_queues_one_line_in_the_state_dir(self):
        db = self.missing_db()
        code, payload, stderr = self.cli("--db", db, "task", "--key", "demo/t1",
                                         "--status", "active", expect=None)
        self.assertEqual(code, 3)
        self.assertIsNone(payload)          # nothing on stdout
        self.assertNotIn("Traceback", stderr)
        self.assertIn("db-write-failed", stderr)
        self.assertFalse(os.path.exists(os.path.dirname(db)))  # never created
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(db), OUTBOX)))
        lines = self.read_outbox()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["argv"][:2], ["--db", db])
        self.assertEqual(lines[0]["argv"][2:], ["task", "--key", "demo/t1",
                                                "--status", "active"])
        self.assertIn("at", lines[0])

    # Property 10
    def test_that_queued_line_drains_into_a_good_db_and_the_queue_is_emptied(self):
        good = os.path.join(self.state, "harness.db")
        self.cli("--db", good, "init")
        lost = self.missing_db()
        self.cli("--db", lost, "task", "--key", "demo/lost", "--status", "active",
                 expect=None)
        self.assertEqual(len(self.read_outbox()), 1)
        _, payload, _ = self.cli("--db", good, "task", "--key", "demo/fresh",
                                 "--status", "active")
        self.assertEqual(payload["key"], "demo/fresh")
        keys = {row["key"] for row in sql(good, "SELECT key FROM tasks")}
        self.assertEqual(keys, {"demo/lost", "demo/fresh"})
        self.assertEqual(self.read_outbox(), [])
        self.assertEqual(os.path.getsize(self.outbox), 0)

    def test_a_read_only_state_dir_falls_back_and_reports_outbox_failed(self):
        # Neither the DB folder nor the state dir can take the queue: say so, exit 3.
        blocked = os.path.join(self.dir, "blocked")
        with open(blocked, "w", encoding="utf-8"):
            pass  # a *file* where the state dir should be
        code, payload, stderr = self.cli("--db", self.missing_db(), "event",
                                         "--kind", "x", expect=None, state=blocked)
        self.assertEqual(code, 3)
        self.assertIsNone(payload)
        self.assertIn("outbox-failed:", stderr)

    def test_the_queue_is_ordered_and_keeps_every_line(self):
        good = os.path.join(self.state, "harness.db")
        self.cli("--db", good, "init")
        lost = self.missing_db()
        for index in range(3):
            self.cli("--db", lost, "event", "--kind", "step-%d" % index, expect=None)
        kinds = [entry["argv"][-1] for entry in self.read_outbox()]
        self.assertEqual(kinds, ["step-0", "step-1", "step-2"])
        self.cli("--db", good, "event", "--kind", "after")
        kinds = [row["kind"] for row in sql(good, "SELECT kind FROM events ORDER BY id")]
        self.assertEqual(kinds, ["step-0", "step-1", "step-2", "after"])

    def read_text(self):
        if not os.path.exists(self.outbox):
            return ""
        with open(self.outbox, encoding="utf-8") as handle:
            return handle.read()

    def test_a_dry_run_does_not_create_or_drain_the_outbox(self):
        # No queue yet: a failing dry run must not create one.
        self.cli("--db", self.missing_db(), "--dry-run", "task", "--key", "demo/x",
                 expect=None)
        self.assertFalse(os.path.exists(self.outbox))
        # A queue that already exists: a dry run leaves it byte-identical.
        self.cli("--db", self.missing_db(), "event", "--kind", "step-0", expect=None)
        before = self.read_text()
        self.cli("--db", os.path.join(self.state, "harness.db"), "--dry-run", "task",
                 "--key", "demo/y", expect=None)
        self.assertEqual(self.read_text(), before)


class DryRunTests(DbTestCase):
    # Property 11
    def test_dry_run_writes_nothing(self):
        self.cli("task", "--key", "demo/t1", "--status", "active")
        before = (os.path.getsize(self.db), os.stat(self.db).st_mtime_ns,
                  sql(self.db, "SELECT COUNT(*) AS n FROM tasks")[0]["n"])

        _, task_payload, _ = self.cli("--dry-run", "task", "--key", "demo/t2",
                                      "--status", "active")
        self.assertTrue(task_payload["dryRun"])
        self.assertEqual(task_payload["table"], "tasks")
        self.assertIn("status", task_payload["columns"])
        self.assertEqual(task_payload["params"], {"key": "demo/t2", "status": "active"})

        _, dispatch_payload, _ = self.cli("dispatch", "--id", "d9", "--task", "demo/t1",
                                          "--status", "running", "--dry-run")
        self.assertTrue(dispatch_payload["dryRun"])
        self.assertEqual(dispatch_payload["table"], "dispatches")

        after = (os.path.getsize(self.db), os.stat(self.db).st_mtime_ns,
                 sql(self.db, "SELECT COUNT(*) AS n FROM tasks")[0]["n"])
        self.assertEqual(before, after)


def load_tests(loader, tests, pattern):
    return tests


if __name__ == "__main__":
    unittest.main(verbosity=2)
