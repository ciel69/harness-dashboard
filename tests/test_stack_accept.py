#!/usr/bin/env python3
"""Owner test for `scripts/stack-accept.py` - the end-to-end acceptance run (`harness-in-vm` R14).

What is pinned here is the harness's *contract*, not a live stack's numbers (those are the
acceptance run itself):

* the exit codes - 0 every step passed, 1 an assertion failed, **2 unavailable** - and specifically
  that "the store is not answering" is 2, never 1;
* a response that carries `Access-Control-Allow-Origin` fails step 2, and the missing header
  passes;
* `grafanaBase` answered as a string while the Grafana profile is off fails step 3, while `null`
  passes;
* a block row that says `confirmed: true` on a snapshot older than the TTL fails the stale check -
  the age decides, the flag does not;
* step 4 is judged on the payload `collectors/presence.py` really emits: the collector's own
  `summary.presence` (sessions only, no `confirmed`/`ageSeconds`) FAILs with the wiring gap named
  and the read half's row count, and the read half's real `terminals.rows()` rows make it pass;
* the private probes and the revision step run **real** bare `serve.py` processes on free ports,
  each with its own `tempfile` state directory: no container is started, stopped or touched, and
  no live stack is needed.

Every HTTP step is exercised against `http.server` stubs; the block socket is a stub that speaks
the real v2 handshake. Stdlib only, no network beyond loopback, no writes outside temp dirs.

    py -3 tests/test_stack_accept.py
    py -3 -m pytest tests/test_stack_accept.py -q
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import socket
import sqlite3
import struct
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.journal_writer import ingest_rows, schema, terminals  # noqa: E402
from harness.views import presence as presence_view  # noqa: E402

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# The fixed clock the presence payloads are built at: a real snapshot's age is
# measured against it, so an assertion never depends on the wall clock.
NOW = dt.datetime(2026, 12, 3, 12, 0, 0, tzinfo=dt.timezone.utc)
FRESH_AGE = 60
STALE_AGE = terminals.DEFAULT_TTL_SECONDS + 300

# One `sessions` row as the collector's input: `summary.presence` is built from the
# journal's own table (`collectors/presence.py`), so the payload under test is built
# by the view itself, never hand-written.
SESSIONS = [{"id": "ses-1", "agent": "backend", "role": "backend", "runtime": "opencode",
             "repo": "demo", "spec": "harness-in-vm", "task_key": "15",
             "last_event_at": "2026-12-03T11:59:00Z", "liveness": "active"}]


def terminal_row(handle="stack-accept-row", title="backend · stack-accept/row"):
    """One terminal of a snapshot, in the shape the sender pushes (R4.1)."""
    return {"handle": handle, "title": title, "status": "running",
            "last_output_at": None, "dispatch_id": None, "dispatch_known": False}


def journal_with_snapshot(state, rows, age_seconds=FRESH_AGE, now=NOW):
    """A journal built by the writer's schema and filled by the ingest's own writer."""
    path = os.path.join(state, "harness.db")
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        schema.ensure_schema(conn)
        stamp = (now - dt.timedelta(seconds=age_seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        ingest_rows.write_presence(conn, "stack-accept", stamp, list(rows))
    finally:
        conn.close()
    return path


def collector_payload(sessions, terminal_rows=None, now=NOW):
    """`agents.presence` as the collector builds it (plus its terminal rows once wired).

    The block half is `presence_view.build_block`'s own output; `terminal_rows` is the
    read half's `terminals.rows()` output, the shape design.md mandates for the block.
    """
    block = presence_view.build_block(sessions, now)
    if terminal_rows is not None:
        block["terminals"] = terminal_rows
    return {"summary": {"presence": block}}


def load_accept():
    """The script as its own module: the file name carries a dash, so it is loaded by path."""
    spec = importlib.util.spec_from_file_location("stack_accept",
                                                  ROOT / "scripts" / "stack-accept.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ACCEPT = load_accept()


def server_frame(payload, opcode=0x1):
    """One unmasked server frame; a block frame's `data` is already an object here."""
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    length = len(data)
    if length <= 125:
        head = bytes((0x80 | opcode, length))
    elif length <= 0xFFFF:
        head = bytes((0x80 | opcode, 126)) + struct.pack("!H", length)
    else:
        head = bytes((0x80 | opcode, 127)) + struct.pack("!Q", length)
    return head + data


class StubHandler(BaseHTTPRequestHandler):
    """One stub server for HTTP routes and for the `/api/live` handshake.

    `self.server.routes` is `{(method, path): (status, headers, body)}` with `"*"` as the method
    wildcard; `self.server.frames` is the list of block frames the socket answers a subscription
    with. The websocket half speaks just enough of RFC 6455 and `live_protocol` v2 for
    `Blocks` to subscribe and read a frame.
    """

    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if "websocket" in str(self.headers.get("Upgrade") or "").lower():
            self._websocket()
        else:
            self._answer("GET")

    def do_POST(self):
        self._answer("POST")

    def log_message(self, *args):  # keep the test output readable
        pass

    def _answer(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self.server.seen.append((method, self.path, dict(self.headers), body))
        path = self.path.partition("?")[0]
        status, headers, payload = (self.server.routes.get((method, path))
                                    or self.server.routes.get(("*", path))
                                    or (404, {}, b"{}"))
        if not isinstance(payload, bytes):
            payload = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _websocket(self):
        key = str(self.headers.get("Sec-WebSocket-Key") or "")
        accept = base64.b64encode(
            hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.wfile.write(server_frame({"type": "hello", "v": 2, "boot": "stub",
                                       "blocks": ["agents.presence", "overview.kpi"],
                                       "limits": {"maxSubscriptions": 32, "pingSeconds": 20}}))
        self.wfile.write(server_frame({"type": "block", "block": "hello", "revision": 1,
                                       "at": "2026-12-03T00:00:00Z", "data": {}}))
        self._read_client_frame()          # the subscription; its content is the client's
        for block_id, revision, data in self.server.frames:
            self.wfile.write(server_frame({"type": "block", "block": block_id,
                                           "revision": revision,
                                           "at": "2026-12-03T00:00:00Z", "data": data}))
        self.wfile.flush()
        try:
            while self._read_client_frame() is not None:
                pass
        except (OSError, EOFError):
            pass
        self.close_connection = True

    def _read_client_frame(self):
        head = self.rfile.read(2)
        if len(head) < 2:
            return None
        opcode = head[0] & 0x0F
        length = head[1] & 0x7F
        masked = bool(head[1] & 0x80)
        if length == 126:
            length = struct.unpack("!H", self.rfile.read(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self.rfile.read(8))[0]
        mask = self.rfile.read(4) if masked else b""
        data = self.rfile.read(length) if length else b""
        if masked:
            data = bytes(value ^ mask[index % 4] for index, value in enumerate(data))
        if opcode == 0x8:
            return None
        return opcode, data


class Stub:
    """One loopback stub server: `routes` for HTTP, `frames` for the block socket."""

    def __init__(self):
        self.routes = {}
        self.frames = []
        self.seen = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
        self.server.routes = self.routes
        self.server.frames = self.frames
        self.server.seen = self.seen
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc_info):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)
        return False

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.server.server_address[1]

    def route(self, method, path, status=200, payload=None, headers=None):
        body = payload if payload is not None else {}
        self.routes[(method, path)] = (status, dict(headers or {}), body)


def dead_base():
    """A loopback address nothing listens on: the bind is released before the caller dials it."""
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    port = holder.getsockname()[1]
    holder.close()
    return "http://127.0.0.1:%d" % port


class MetricsTests(unittest.TestCase):
    """Step 1: the synthetic gauge reaches Prometheus and the harness's own query route."""

    def test_the_series_reaches_both_surfaces(self):
        store = {"status": "success", "data": {"result": [{"value": [1, "1"]}]}}
        with Stub() as stub:
            stub.route("POST", "/v1/metrics", 200, {})
            stub.route("GET", "/api/v1/query", 200, store)
            stub.route("GET", "/api/otel/query", 200, store)
            detail = ACCEPT.step_metrics(stub.base, stub.base, stub.base, timeout=10)
        self.assertIn("stack_accept_", detail)
        posted = [entry for entry in stub.seen if entry[0] == "POST" and entry[1] == "/v1/metrics"]
        self.assertEqual(len(posted), 1, "the collector received no metric post")
        body = json.loads(posted[0][3].decode("utf-8"))
        self.assertIn("resourceMetrics", body)

    def test_a_series_that_never_lands_fails(self):
        empty = {"status": "success", "data": {"result": []}}
        with Stub() as stub:
            stub.route("POST", "/v1/metrics", 200, {})
            stub.route("GET", "/api/v1/query", 200, empty)
            with self.assertRaises(ACCEPT.Failed):
                ACCEPT.step_metrics(stub.base, stub.base, stub.base, timeout=0.3)

    def test_the_harness_route_must_see_the_series_too(self):
        store = {"status": "success", "data": {"result": [{"value": [1, "1"]}]}}
        empty = {"status": "success", "data": {"result": []}}
        with Stub() as stub:
            stub.route("POST", "/v1/metrics", 200, {})
            stub.route("GET", "/api/v1/query", 200, store)
            stub.route("GET", "/api/otel/query", 200, empty)
            with self.assertRaises(ACCEPT.Failed):
                ACCEPT.step_metrics(stub.base, stub.base, stub.base, timeout=10)


class CorsTests(unittest.TestCase):
    """Step 2: the query route is same-origin, exactly (R1.3)."""

    def test_the_missing_header_passes(self):
        with Stub() as stub:
            stub.route("GET", "/api/otel/query", 200, {"status": "success"})
            self.assertIn("no Access-Control-Allow-Origin", ACCEPT.step_cors(stub.base))

    def test_the_header_fails_the_step(self):
        with Stub() as stub:
            stub.route("GET", "/api/otel/query", 200, {"status": "success"},
                       headers={"Access-Control-Allow-Origin": "*"})
            with self.assertRaises(ACCEPT.Failed):
                ACCEPT.step_cors(stub.base)

    def test_the_origin_header_is_actually_sent(self):
        with Stub() as stub:
            stub.route("GET", "/api/otel/query", 200, {})
            ACCEPT.step_cors(stub.base)
        sent = {name.lower(): value for name, value in stub.seen[0][2].items()}
        self.assertEqual(sent.get("origin"), "http://example.invalid")


class ConfigTests(unittest.TestCase):
    """Step 3: `grafanaBase` is `null` with the profile off and an address otherwise (R2.5)."""

    def test_null_with_the_profile_off_passes(self):
        with Stub() as stub:
            stub.route("GET", "/api/otel/config", 200, {"grafanaBase": None})
            self.assertIn("null", ACCEPT.step_config(stub.base, grafana_off=True))

    def test_a_string_with_the_profile_off_fails(self):
        with Stub() as stub:
            stub.route("GET", "/api/otel/config", 200, {"grafanaBase": "http://127.0.0.1:3300"})
            with self.assertRaises(ACCEPT.Failed):
                ACCEPT.step_config(stub.base, grafana_off=True)

    def test_a_missing_key_fails(self):
        with Stub() as stub:
            stub.route("GET", "/api/otel/config", 200, {})
            with self.assertRaises(ACCEPT.Failed):
                ACCEPT.step_config(stub.base, grafana_off=None)

    def test_an_address_with_the_profile_on_passes(self):
        with Stub() as stub:
            stub.route("GET", "/api/otel/config", 200, {"grafanaBase": "http://127.0.0.1:3300"})
            self.assertIn("3300", ACCEPT.step_config(stub.base, grafana_off=False))


class PresenceTests(unittest.TestCase):
    """Step 4: an accepted push is judged on what `agents.presence` really publishes.

    The payloads are built by the collector's own view and by the read half's own
    `terminals.rows()`: the step's verdict therefore follows the block, not a row
    this test invented.
    """

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="stack-accept-presence-")
        self.addCleanup(shutil.rmtree, self.state, True)

    def test_a_block_publishing_the_read_halfs_rows_passes(self):
        path = journal_with_snapshot(self.state, [terminal_row()])
        real = terminals.rows(now=NOW, db_path=path)
        with Stub() as stub:
            stub.route("POST", "/api/ingest/presence", 202, {"accepted": 1})
            stub.frames.append(("agents.presence", 7,
                                collector_payload(SESSIONS, terminal_rows=real)))
            detail = ACCEPT.step_presence(stub.base, token="tok", ttl=900, timeout=3)
        self.assertIn("confirmed", detail)
        self.assertIn("block payload", detail)

    def test_the_collectors_own_payload_fails_naming_the_gap(self):
        """`summary.presence` carries sessions only: the step names the gap, never passes."""
        path = journal_with_snapshot(self.state, [terminal_row()])
        with Stub() as stub:
            stub.route("POST", "/api/ingest/presence", 202, {})
            stub.frames.append(("agents.presence", 7, collector_payload(SESSIONS)))
            with self.assertRaises(ACCEPT.Failed) as caught:
                ACCEPT.step_presence(stub.base, token="tok", ttl=900, timeout=0.6,
                                     store_path=path)
        message = str(caught.exception)
        self.assertIn("does not publish confirmed/ageSeconds", message)
        self.assertIn("read half still reports 1 row(s)", message)

    def test_a_block_with_rows_that_are_not_confirmed_fails(self):
        path = journal_with_snapshot(self.state, [terminal_row()], age_seconds=STALE_AGE)
        stale = terminals.rows(now=NOW, db_path=path)
        with Stub() as stub:
            stub.route("POST", "/api/ingest/presence", 202, {})
            stub.frames.append(("agents.presence", 7,
                                collector_payload(SESSIONS, terminal_rows=stale)))
            with self.assertRaises(ACCEPT.Failed) as caught:
                ACCEPT.step_presence(stub.base, token="tok", ttl=900, timeout=0.6)
        self.assertIn("no confirmed terminal", str(caught.exception))

    def test_a_store_that_cannot_be_written_is_unavailable(self):
        with Stub() as stub:
            stub.route("POST", "/api/ingest/presence", 503, {"error": "store unavailable"})
            with self.assertRaises(ACCEPT.Unavailable):
                ACCEPT.step_presence(stub.base, token="tok", ttl=900, timeout=0.6)

    def test_ingest_off_is_unavailable(self):
        with Stub() as stub:
            stub.route("POST", "/api/ingest/presence", 404, {"error": "ingest is off"})
            with self.assertRaises(ACCEPT.Unavailable):
                ACCEPT.step_presence(stub.base, token="tok", ttl=900, timeout=0.6)

    def test_a_refused_token_is_a_failed_assertion(self):
        with Stub() as stub:
            stub.route("POST", "/api/ingest/presence", 401, {"error": "unauthorized"})
            with self.assertRaises(ACCEPT.Failed):
                ACCEPT.step_presence(stub.base, token="wrong", ttl=900, timeout=0.6)


class ParityTests(unittest.TestCase):
    """Step 7's comparison half: excluded blocks are named with a reason, warnings are dropped."""

    def test_every_excluded_block_carries_a_reason(self):
        for block_id, reason in ACCEPT.PARITY_EXCLUDED.items():
            self.assertTrue(reason, block_id)
        self.assertIn("warnings", ACCEPT.PARITY_DROPPED_KEYS)

    def test_the_warnings_union_is_dropped_before_comparing(self):
        document = ACCEPT.parity_document('{"warnings": ["/home/orca/x"], "allowRun": false}')
        self.assertNotIn("warnings", document)
        self.assertIn("allowRun", document)

    def test_a_difference_names_its_path(self):
        self.assertEqual(
            ACCEPT.differing_paths({"summary": {"counts": 1}}, {"summary": {"counts": 2}}),
            ["summary.counts"])

    def test_the_excluded_blocks_are_not_compared(self):
        blocks = ACCEPT.parity_blocks()
        self.assertNotIn("meta.shell", blocks)
        self.assertIn("overview.kpi", blocks)


class StalePresenceTests(unittest.TestCase):
    """Step 10's judgement: the age decides, not the block's own `confirmed` flag."""

    def test_confirmed_true_on_an_old_snapshot_fails(self):
        with self.assertRaises(ACCEPT.Failed):
            ACCEPT.assert_stale([{"handle": "h", "confirmed": True, "ageSeconds": 1000}], 900)

    def test_an_unconfirmed_old_snapshot_passes(self):
        ACCEPT.assert_stale([{"handle": "h", "confirmed": False, "ageSeconds": 1000}], 900)

    def test_a_row_inside_the_ttl_fails_the_stale_check(self):
        with self.assertRaises(ACCEPT.Failed):
            ACCEPT.assert_stale([{"handle": "h", "confirmed": False, "ageSeconds": 10}], 900)


class ConfirmRowTests(unittest.TestCase):
    """The row contract: the read half's real rows are found wherever the block puts them."""

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="stack-accept-rows-")
        self.addCleanup(shutil.rmtree, self.state, True)
        path = journal_with_snapshot(self.state, [terminal_row()])
        self.real = terminals.rows(now=NOW, db_path=path)

    def test_rows_beside_the_session_rows_are_found(self):
        rows = ACCEPT.terminal_rows({"summary": {"presence": {
            "rows": [{"agent": "backend"}], "terminals": self.real}}})
        self.assertEqual(len(rows), 1)
        self.assertIs(rows[0]["confirmed"], True)

    def test_a_row_merged_into_rows_is_found(self):
        rows = ACCEPT.terminal_rows({"summary": {"presence": {"rows": self.real}}})
        self.assertEqual(len(rows), 1)

    def test_a_boolean_that_is_not_a_flag_is_not_a_row(self):
        self.assertEqual(ACCEPT.terminal_rows({"rows": [{"confirmed": "yes"}]}), [])


class DistTests(unittest.TestCase):
    """Step 6: the built client carries no absolute stack address (R1.4)."""

    def test_a_clean_bundle_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            (pathlib.Path(directory) / "app.js").write_text(
                'fetch("/api/otel/query"); var p = "8787";', encoding="utf-8")
            self.assertIn("none carries", ACCEPT.step_dist(directory))

    def test_a_baked_in_address_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            (pathlib.Path(directory) / "app.js").write_text(
                'var prom = "http://127.0.0.1:9090";', encoding="utf-8")
            with self.assertRaises(ACCEPT.Failed):
                ACCEPT.step_dist(directory)

    def test_no_dist_is_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ACCEPT.Unavailable):
                ACCEPT.step_dist(pathlib.Path(directory) / "dist")


class ExitCodeTests(unittest.TestCase):
    """The exit contract: 1 only for a failed assertion, 2 for "could not check"."""

    def test_all_ok_is_zero(self):
        self.assertEqual(ACCEPT.report([("OK", "a", "")], stream=io.StringIO()), 0)

    def test_a_failed_assertion_is_one(self):
        self.assertEqual(ACCEPT.report([("FAIL", "a", "x")], stream=io.StringIO()), 1)

    def test_a_skip_is_two(self):
        self.assertEqual(ACCEPT.report([("SKIP", "a", "x")], stream=io.StringIO()), 2)

    def test_a_failure_outranks_a_skip(self):
        results = [("SKIP", "a", "x"), ("FAIL", "b", "y")]
        self.assertEqual(ACCEPT.report(results, stream=io.StringIO()), 1)

    def test_no_storage_is_two_not_one(self):
        dead = dead_base()
        result = ACCEPT.guarded("metrics",
                                lambda: ACCEPT.step_metrics(dead, dead, dead, timeout=0.2))
        self.assertEqual(result[0], "SKIP", result)
        self.assertEqual(ACCEPT.report([result], stream=io.StringIO()), 2)

    def test_a_step_that_raises_does_not_take_the_run_down(self):
        def broken():
            raise KeyError("boom")

        result = ACCEPT.guarded("broken", broken)
        self.assertEqual(result[0], "FAIL")
        self.assertIn("KeyError", result[2])


class RevisionTests(unittest.TestCase):
    """Step 5: a bare serve.py, its own temp state dir, and a revision that moves on os.replace."""

    def test_a_file_change_moves_the_revision(self):
        detail = ACCEPT.step_revision(timeout=10)
        self.assertIn("revision", detail)
        self.assertIn("->", detail)


class ProbeTests(unittest.TestCase):
    """R14.2-R14.4: each probe starts its own bare process; none touches a container."""

    def test_the_dead_prometheus_probe(self):
        detail = ACCEPT.probe_dead_prometheus()
        self.assertIn("502", detail)
        self.assertIn("200", detail)

    def test_the_ingest_probe_four_negatives(self):
        detail = ACCEPT.probe_ingest()
        self.assertIn("401", detail)
        self.assertIn("409", detail)
        self.assertIn("413", detail)
        self.assertIn("dispatchKnown:false", detail)

    def test_the_stale_presence_probe(self):
        detail = ACCEPT.probe_stale_presence()
        self.assertIn("confirmed:false", detail)
        self.assertIn("ageSeconds", detail)


if __name__ == "__main__":
    unittest.main(verbosity=2)
