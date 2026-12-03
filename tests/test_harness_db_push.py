"""`harness-in-vm` task 9: the writers push to their own spools (R6.1/R6.3/R5.4).

`harness-db.py --push` and `harness-ingest.py --push` must never open the journal:
the VM appends one JSON line per event to `state/harness-ingest-spool-<source>.jsonl`
and the pusher forwards it. This file is the owner of that contract:

* `--push event` writes into this producer's file and creates no database file;
* a repeated `dispatch --id` appends nothing;
* `--direct event` is the old database write;
* two producers keep two files and never touch each other's;
* the negatives: an unreachable endpoint does not fail the writer (exit 0, the
  spool grows), and no spool is ever left without its `-<source>` suffix.

The spool line is the shape `POST /api/ingest/events` reads (`id`, `kind`, `at`,
`taskKey`, `payload`), so the id is the sender's own sha1 and the route's
`external_id` idempotency works on a re-sent batch.
"""
import datetime as dt
import http.server
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_SCRIPT = os.path.join(ROOT, "scripts", "harness-db.py")
INGEST_SCRIPT = os.path.join(ROOT, "scripts", "harness-ingest.py")
STATE_ENV = "HARNESS_DB_STATE_DIR"
TOKEN_ENV = "HARNESS_INGEST_TOKEN"
SPOOL_DB = "harness-ingest-spool-harness-db.jsonl"
SPOOL_INGEST = "harness-ingest-spool-harness-ingest.jsonl"


def run(script, *args, state, expect=0, token=None, extra=None):
    """Run one script; return (exit code, the one JSON line or None, stderr)."""
    env = dict(os.environ)
    env[STATE_ENV] = state
    env.pop(TOKEN_ENV, None)
    env.pop("HARNESS_PORT", None)
    env.pop("STACK_HOST", None)
    if token is not None:
        env[TOKEN_ENV] = token
    env.update(extra or {})
    proc = subprocess.run([sys.executable, script] + [str(a) for a in args],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env)
    if expect is not None and proc.returncode != expect:
        raise AssertionError("exit %s (wanted %s) for %r\nstdout: %s\nstderr: %s"
                             % (proc.returncode, expect, args, proc.stdout, proc.stderr))
    payload = None
    if proc.stdout.strip():
        lines = proc.stdout.strip().splitlines()
        assert len(lines) == 1, "a command prints exactly one JSON line: %r" % proc.stdout
        payload = json.loads(lines[0])
    return proc.returncode, payload, proc.stderr


def lines_of(path):
    """Every parsed line of a spool/JSONL file, in order."""
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _ms(stamp):
    """An ISO stamp as epoch milliseconds (the store's own unit)."""
    return int(dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() * 1000)


def _make_store(directory, session_id="s1"):
    """A minimal `session_v2` + `session_message` store holding one session."""
    path = os.path.join(directory, "opencode.db")
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, parent_id TEXT,"
        " title TEXT, model TEXT, time_created INTEGER, time_updated INTEGER,"
        " time_archived INTEGER, idle_outcome TEXT);"
        "CREATE TABLE session_message (session_id TEXT, type TEXT,"
        " time_created INTEGER, data TEXT);")
    started, last = "2026-12-03T09:00:00Z", "2026-12-03T09:10:00Z"
    conn.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?)",
                 (session_id, "E:/my-projects/demo", None, "purpose " + session_id,
                  None, _ms(started), _ms(last), None, None))
    conn.execute("INSERT INTO session_message VALUES (?,?,?,?)",
                 (session_id, "assistant", _ms(last),
                  json.dumps({"model": {"id": "m1"},
                              "time": {"created": _ms(started), "completed": _ms(last)},
                              "content": []})))
    conn.commit()
    conn.close()
    return path


class SpoolTestCase(unittest.TestCase):
    """One throwaway state directory per test, so no spool reaches the real one."""

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="harness-db-push-")
        self.db = os.path.join(self.state, "harness.db")

    def tearDown(self):
        shutil.rmtree(self.state, ignore_errors=True)

    def spool(self, name):
        return os.path.join(self.state, name)

    def assert_no_suffixless_spool(self):
        stray = os.path.join(self.state, "harness-ingest-spool.jsonl")
        self.assertFalse(os.path.exists(stray),
                         "a spool without its -<source> suffix is a queue nobody drains")


class PushEventTests(SpoolTestCase):
    def test_push_event_writes_its_own_spool_and_creates_no_database(self):
        _, payload, _ = run(DB_SCRIPT, "--push", "--db", self.db,
                            "event", "--kind", "test.kind", "--task", "t1",
                            "--payload-json", '{"a": 1}', state=self.state)

        self.assertFalse(os.path.exists(self.db), "push mode must not create the journal")
        rows = lines_of(self.spool(SPOOL_DB))
        self.assertEqual(len(rows), 1, "one event, one line")
        event = rows[0]
        self.assertEqual(event["kind"], "test.kind")
        self.assertEqual(event["taskKey"], "t1")
        self.assertEqual(event["payload"], {"a": 1})
        self.assertIsInstance(event["id"], str, "the sender assigns the id")
        self.assertTrue(event["id"], "the id is what the route deduplicates on")
        self.assertTrue(event["at"].endswith("Z"), "at is the route's ISO-8601 UTC")
        self.assertEqual(payload["duplicate"], False)
        self.assert_no_suffixless_spool()

    def test_a_repeated_dispatch_id_does_not_duplicate_the_line(self):
        args = ("--push", "dispatch", "--id", "d-1", "--task", "k1",
                "--status", "running", "--started-at", "2026-12-03T10:00:00Z")
        run(DB_SCRIPT, "--db", self.db, *args, state=self.state)
        _, again, _ = run(DB_SCRIPT, "--db", self.db, *args, state=self.state)

        rows = lines_of(self.spool(SPOOL_DB))
        self.assertEqual(len(rows), 1, "the same --id and payload is one event")
        self.assertTrue(again["duplicate"])

    def test_a_later_dispatch_state_is_a_second_event(self):
        run(DB_SCRIPT, "--push", "dispatch", "--id", "d-1", "--task", "k1",
            "--status", "running", "--started-at", "2026-12-03T10:00:00Z",
            state=self.state)
        run(DB_SCRIPT, "--push", "dispatch", "--id", "d-1", "--task", "k1",
            "--status", "finished", "--started-at", "2026-12-03T10:00:00Z",
            "--finished-at", "2026-12-03T10:05:00Z", state=self.state)

        rows = lines_of(self.spool(SPOOL_DB))
        self.assertEqual(len(rows), 2, "a new status is a new row, not a duplicate")
        self.assertEqual([row["payload"]["status"] for row in rows],
                         ["running", "finished"])

    def test_the_default_follows_the_vm_token(self):
        """No flag and the VM's token set: push; the host's default stays direct."""
        run(DB_SCRIPT, "event", "--kind", "test.kind", state=self.state, token="t0ken")

        self.assertFalse(os.path.exists(self.db))
        self.assertEqual(len(lines_of(self.spool(SPOOL_DB))), 1)


class DirectTests(SpoolTestCase):
    def test_direct_event_writes_the_database_as_before(self):
        _, payload, _ = run(DB_SCRIPT, "--direct", "--db", self.db,
                            "event", "--kind", "test.kind", "--task", "t1",
                            "--payload-json", '{"a": 1}', state=self.state)

        self.assertTrue(os.path.isfile(self.db), "--direct is the database path")
        self.assertEqual(payload["table"], "events")
        conn = sqlite3.connect(self.db)
        try:
            rows = conn.execute("SELECT kind, task_key FROM events").fetchall()
        finally:
            conn.close()
        self.assertEqual(rows, [("test.kind", "t1")])
        self.assertEqual(lines_of(self.spool(SPOOL_DB)), [], "no spool in direct mode")


class ProducerTests(SpoolTestCase):
    def test_two_producers_keep_two_files_and_touch_nothing_else(self):
        run(DB_SCRIPT, "--push", "event", "--kind", "test.kind", state=self.state)
        before = lines_of(self.spool(SPOOL_DB))

        store = _make_store(self.state)
        _, summary, _ = run(INGEST_SCRIPT, "--push", "--state-dir", self.state,
                            "--store", store, state=self.state)

        self.assertEqual(summary["sessions"], 1, "the fixture session was read")
        self.assertEqual(summary["problems"], [])
        self.assertEqual(lines_of(self.spool(SPOOL_DB)), before,
                         "harness-db's file is not harness-ingest's to touch")
        ingest_rows = lines_of(self.spool(SPOOL_INGEST))
        self.assertTrue(ingest_rows, "the ingest pass wrote its own spool")
        self.assertEqual({row["kind"] for row in ingest_rows} & {"session", "span"},
                         {"session", "span"})
        self.assert_no_suffixless_spool()

    def test_a_second_ingest_tick_appends_nothing(self):
        store = _make_store(self.state)
        run(INGEST_SCRIPT, "--push", "--state-dir", self.state, "--store", store,
            state=self.state)
        first = lines_of(self.spool(SPOOL_INGEST))
        run(INGEST_SCRIPT, "--push", "--state-dir", self.state, "--store", store,
            state=self.state)

        self.assertEqual(lines_of(self.spool(SPOOL_INGEST)), first,
                         "the spool cursor keeps a repeat pass out of the file")


class NegativeTests(SpoolTestCase):
    def test_an_unreachable_endpoint_does_not_fail_the_writer(self):
        """Nothing here talks HTTP, so a dead harness cannot lose the event."""
        dead = {"HARNESS_PORT": "1", "STACK_HOST": "127.0.0.1"}
        for kind in ("first.kind", "second.kind"):
            _, payload, _ = run(DB_SCRIPT, "--push", "event", "--kind", kind,
                                state=self.state, extra=dead)
            self.assertFalse(payload["duplicate"])
        self.assertEqual(len(lines_of(self.spool(SPOOL_DB))), 2, "the spool grew")
        self.assert_no_suffixless_spool()

    def test_push_refuses_a_command_with_no_ingest_route(self):
        _, _, stderr = run(DB_SCRIPT, "--push", "gate", "--id", "g1", "--task", "k1",
                           "--kind", "routine", state=self.state, expect=2)
        self.assertIn("--direct", stderr)
        self.assertFalse(os.path.exists(self.db), "the refusal must not open the journal")

    def test_a_dead_route_fails_the_one_read(self):
        run(DB_SCRIPT, "--push", "query", "--dispatch-id", "d-1", state=self.state,
            token="t0ken", extra={"HARNESS_PORT": "1"}, expect=3)


class _SessionsHandler(http.server.BaseHTTPRequestHandler):
    """`GET /api/ingest/queries/sessions` with a fixed body; records the token."""

    seen = {}

    def do_GET(self):  # noqa: N802 - http.server's own name
        _SessionsHandler.seen = {"path": self.path,
                                 "token": self.headers.get("X-Harness-Token")}
        body = json.dumps({"sessions": [{"dispatchId": "d-1", "turns": 7,
                                        "tokens": 900}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test's stderr
        pass


class QueryPushTests(SpoolTestCase):
    def setUp(self):
        super().setUp()
        self.server = http.server.HTTPServer(("127.0.0.1", 0), _SessionsHandler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def test_query_push_reads_the_sessions_route(self):
        _, payload, _ = run(DB_SCRIPT, "--push", "query", "--dispatch-id", "d-1",
                            state=self.state, token="t0ken",
                            extra={"HARNESS_PORT": str(self.port)})

        self.assertEqual(payload["table"], "sessions")
        self.assertEqual(payload["rows"], [{"dispatchId": "d-1", "turns": 7,
                                            "tokens": 900}])
        seen = _SessionsHandler.seen
        self.assertEqual(seen["token"], "t0ken", "the one header carries the token")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(seen["path"]).query)
        self.assertEqual(query.get("dispatchId"), ["d-1"])

    def test_query_push_refuses_arbitrary_sql(self):
        _, _, stderr = run(DB_SCRIPT, "--push", "query", "--sql", "SELECT 1",
                           state=self.state, token="t0ken",
                           extra={"HARNESS_PORT": str(self.port)}, expect=2)
        self.assertIn("--dispatch-id", stderr)


class HelpTests(unittest.TestCase):
    def test_help_names_push(self):
        out = subprocess.run([sys.executable, DB_SCRIPT, "--help"],
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace")
        self.assertEqual(out.returncode, 0)
        self.assertIn("--push", out.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
