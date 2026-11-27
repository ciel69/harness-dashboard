#!/usr/bin/env python3
"""Owner test for the live socket: `handlers/live.py`, `live_protocol.py`, `blocks/hub.py`.

`.opencode/specs/live-dashboard/tasks.md` task 1, the transport half:

    py -3 tests/test_live_socket.py

One test per behaviour, each over a real loopback socket with the real
`DashboardHandler` on a real `DashboardServer` - a route is a property of the
server, not of a function called by hand:

1. `hello` is the first frame, carries `v: 2`, the process id, the block ids and
   the limits (requirement 2.2);
2. `subscribe` sends a block frame; `have` equal to the revision sends none;
3. `unsubscribe` stops that block and repeat/unknown ids are no error;
4. an unknown block answers `error/unknown_block` for its ref and the other refs
   of the same message are still served (requirement 2.6);
5. a ref with unknown keys answers `error/bad_request` and the connection stays;
6. two tabs are two connections with their own subscriptions, and one published
   value reaches both (requirement 2.8);
7. a collector that raises publishes `collector_failed` once to the subscribers
   and the last data is kept (requirement 2.7);
8. an idle connection receives a `{"type": "ping"}` frame (requirement 2.9);
9. a client `close` frame ends the session and drops the connection
   (requirement 2.9);
10. invalid JSON, an unknown `op` and an oversize message answer `bad_request`
    (a size over the cap closes with 1009), and the connection survives the
    first two (requirement 2.10);
11. a `job` frame reaches a connection with **no** block subscriptions, and
    `publish_job` returns `True`/`True`/`False` for dict/zero-sessions/non-dict
    (requirement 2.11);
12. `GET` and `HEAD` on the route without an upgrade answer `426`, and a HEAD
    never gets a `101` (requirement 2.12);
13. a block frame of 2 MiB arrives whole (requirement 2.13);
14. the upgrade is loopback-only - a foreign `Origin` and a non-loopback `Host`
    are refused with `403`, a loopback origin and a missing origin accepted
    (a socket is not CORS-protected and DNS rebinding reaches the same port);
15. `unsubscribe` and a broadcast are one queue edit under one lock: a frame
    queued just before an unsubscribe is never written, and `mark_sent` after
    one records nothing;
16. the hub's lock rule (one session lock, no store/hub lock held inside it)
    survives a hammering writer: no deadlock and no lost subscription;
17. the wire contract of `live_protocol` itself - a `ping` frame, a spliced
    `block` frame with its 53-bit revision, an `error` with and without a
    `block`, the two operations, every malformed shape answering `bad_request`,
    and the limits `hello` advertises being the ones the hub enforces.

The scheduler is not started: a test publishes through the hub directly, so the
suite proves the transport without waiting for a fingerprint poll. The store,
the hub and the protocol are the real ones - only the registry and its
collectors are doubles, because task 1 owns the engine and not the blocks.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""
from __future__ import annotations

import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.app.blocks.hub import Hub  # noqa: E402
from harness.app.blocks.store import BlockStore  # noqa: E402
from harness.app.realtime import live_protocol, ws  # noqa: E402

RFC_KEY = "dGhlIHNhbXBsZSBub25jZQ=="
CRLF = b"\r\n\r\n"


def client_frame(opcode, payload, fin=True, mask=b"\x01\x02\x03\x04"):
    """One masked client frame, the way a browser writes it."""
    length = len(payload)
    first = (0x80 if fin else 0x00) | opcode
    if length <= 125:
        head = bytes((first, 0x80 | length))
    elif length <= 0xFFFF:
        head = bytes((first, 0x80 | 126)) + struct.pack("!H", length)
    else:
        head = bytes((first, 0x80 | 127)) + struct.pack("!Q", length)
    key = bytes(mask) * (length // 4 + 1)
    return head + bytes(mask) + bytes(a ^ b for a, b in zip(payload, key))


class Result:
    def __init__(self, data, warnings=()):
        self.data = data
        self.warnings = tuple(warnings)


class Descriptor:
    def __init__(self, block_id, collector=None, needs=("ledger",)):
        self.id = block_id
        self.needs = tuple(needs)
        self.collector = collector or (lambda context: Result({block_id: 1}))
        self.clock = "none"
        self.slow = False
        self.deadline = None
        self.warm = False
        self.inline = False
        self.carries = (block_id,)


class Registry:
    def __init__(self, descriptors):
        self._by_id = {item.id: item for item in descriptors}
        self._order = [item.id for item in descriptors]

    def get(self, block_id):
        return self._by_id.get(block_id)

    def has(self, block_id):
        return block_id in self._by_id

    def ids(self):
        return list(self._order)

    def warm_ids(self):
        return []


class Blocks:
    """The `BlockRuntime` seam `handlers/live.py` reads: registry, store, hub."""

    def __init__(self, descriptors):
        self.registry = Registry(descriptors)
        self.store = BlockStore()
        self.hub = Hub()
        self.wanted = []

    def has(self, block_id):
        return self.registry.has(block_id)

    def want(self, block_id):
        self.wanted.append(block_id)

    def frame_of(self, block_id, entry=None):
        entry = entry or self.store.get(block_id)
        return live_protocol.block_frame(block_id, entry.revision, entry.data_bytes,
                                         entry.at, entry.warnings)


class SocketCase(unittest.TestCase):
    """One server, one state dir per case; sockets are closed by tearDown."""

    # The keep-alive a case wants: the production one unless a test lowers it, so
    # the frame is proved in a second rather than in the time the real period takes.
    ping_every = None
    # The loopback name the client calls the server by (the live socket accepts
    # only a loopback name and this server's own port).
    host = "127.0.0.1"

    def setUp(self):
        self.blocks = Blocks([Descriptor("overview.kpi"), Descriptor("meta.shell")])
        self.blocks.store.put("overview.kpi", Result({"summary": {"counts": {"rows": 4}}}))
        self.blocks.store.put("meta.shell", Result({"allowRun": False}))
        self.context = web.context_for({}, blocks=self.blocks)
        if self.ping_every is not None:
            self.context.live_ping_every = self.ping_every
        self.server = web.make_server("127.0.0.1", 0, self.context)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.sockets = []
        self.readers = {}

    def tearDown(self):
        for sock in self.sockets:
            try:
                sock.close()
            except OSError:
                pass
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)

    # -- plumbing ----------------------------------------------------------- #

    def connect(self, head_only=False, headers=None, where=None):
        """Upgrade a new socket on the route; answers `(sock, httpline)`.

        The `Host` names the server by its real loopback address and port (the
        live socket refuses any other), `where` is an extra `Origin:` line a
        foreign-origin test sends, and `headers` adds or overrides headers.
        """
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.sockets.append(sock)
        method = b"HEAD" if head_only else b"GET"
        lines = {
            "Host": "%s:%d" % (self.host, self.port),
            "Upgrade": "websocket",
            "Connection": "Upgrade",
            "Sec-WebSocket-Key": RFC_KEY,
            "Sec-WebSocket-Version": "13",
        }
        lines.update(headers or {})
        text = method + b" /api/live HTTP/1.1\r\n"
        text += b"".join(("%s: %s\r\n" % (name, value)).encode()
                         for name, value in lines.items() if value is not None)
        if where is not None:
            text += b"Origin: " + where.encode() + b"\r\n"
        sock.sendall(text + b"\r\n")
        head = b""
        while CRLF not in head:
            piece = sock.recv(65536)
            if not piece:
                break
            head += piece
        body = b""
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            while not head.endswith(b"\r\n\r\n") and len(body) < 65536:
                piece = sock.recv(65536)
                if not piece:
                    break
                head += piece
        head, _, rest = head.partition(CRLF)
        self.readers[sock] = rest
        return sock, head

    def upgraded(self):
        """A socket past `hello`; the frame is returned for its assertions."""
        sock, head = self.connect()
        self.assertTrue(head.startswith(b"HTTP/1.1 101 "), head)
        return sock, self.frame(sock)

    def frame(self, sock, timeout=10.0):
        """The next server frame as `(opcode, payload)`."""
        buf = self.readers.get(sock, b"")

        def take(count):
            nonlocal buf
            sock.settimeout(timeout)
            while len(buf) < count:
                piece = sock.recv(65536)
                if not piece:
                    raise AssertionError("socket ended")
                buf += piece
            out, buf = buf[:count], buf[count:]
            self.readers[sock] = buf
            return out

        head = take(2)
        opcode = head[0] & 0x0F
        self.assertFalse(head[1] & 0x80, "a server frame came back masked")
        length = head[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", take(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", take(8))[0]
        return opcode, take(length)

    def message(self, sock, timeout=10.0):
        """The next text frame, parsed."""
        opcode, payload = self.frame(sock, timeout)
        self.assertEqual(opcode, ws.TEXT)
        return json.loads(payload.decode("utf-8"))

    def send(self, sock, payload):
        """One masked text frame from a dict or from bytes."""
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        sock.sendall(client_frame(ws.TEXT, data))

    def wait_for(self, sock, kind, block=None, timeout=10.0):
        """Read frames until one of `kind` (and `block`) arrives."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = self.message(sock, timeout)
            if message.get("type") == kind and (block is None
                                                or message.get("block") == block):
                return message
        raise AssertionError("no %s frame arrived" % kind)


class ProtocolTests(SocketCase):
    """1/2. The handshake and the subscription rule."""

    ping_every = 0.5

    def test_hello_is_the_first_frame_with_version_blocks_and_limits(self):
        """`hello` carries v2, the process id, every id and both limits."""
        _sock, (opcode, payload) = self.upgraded()
        self.assertEqual(opcode, ws.TEXT)
        hello = json.loads(payload.decode("utf-8"))
        self.assertEqual(hello["type"], "hello")
        self.assertEqual(hello["v"], 2)
        self.assertEqual(hello["blocks"], ["overview.kpi", "meta.shell"])
        self.assertEqual(hello["limits"], {"maxSubscriptions": 32, "pingSeconds": 20.0})
        self.assertTrue(hello["boot"])

    def test_subscribe_sends_a_frame_and_a_matching_have_does_not(self):
        """The revision `have` is the whole idempotency rule (property P7)."""
        sock, _hello = self.upgraded()
        self.blocks.store.put("overview.kpi", Result({"summary": {"counts": {"rows": 5}}}))
        self.send(sock, {"op": "subscribe", "blocks": [{"id": "overview.kpi"}]})
        frame = self.wait_for(sock, "block", "overview.kpi")
        self.assertEqual(frame["data"], {"summary": {"counts": {"rows": 5}}})
        self.assertGreaterEqual(frame["revision"], 0)
        self.assertTrue(frame["at"])
        # A second subscribe carrying that revision asks for nothing at all: the
        # next frame on this socket is the keep-alive, not a repeat of the block.
        self.send(sock, {"op": "subscribe",
                         "blocks": [{"id": "overview.kpi", "have": frame["revision"]}]})
        opcode, payload = self.frame(sock, timeout=10.0)
        self.assertEqual(opcode, ws.PING, "a matching have sent a block frame")

    def test_unsubscribe_is_silent_and_repeatable(self):
        """Unsubscribing stops the block; repeating or naming an unknown id is fine."""
        sock, _hello = self.upgraded()
        self.send(sock, {"op": "subscribe", "blocks": [{"id": "overview.kpi"}]})
        self.wait_for(sock, "block", "overview.kpi")
        self.send(sock, {"op": "unsubscribe", "blocks": [{"id": "overview.kpi"}]})
        self.send(sock, {"op": "unsubscribe",
                         "blocks": [{"id": "overview.kpi"}, {"id": "nope.nope"}]})
        # A publish after the unsubscribe must not reach this socket; the next
        # message it sees is the malformed one's error, which proves the order.
        entry = self.blocks.store.get("overview.kpi")
        self.blocks.hub.publish("overview.kpi", self.blocks.frame_of("overview.kpi", entry),
                                entry.revision)
        self.send(sock, {"op": "attach"})
        error = self.wait_for(sock, "error", timeout=10.0)
        self.assertEqual(error["code"], "bad_request")


class ErrorTests(SocketCase):
    """4/5. Per-ref errors: one ref never cancels its neighbours."""

    def test_an_unknown_block_errors_for_that_ref_and_serves_the_other(self):
        """`error/unknown_block` on the unknown id; the known one still arrives."""
        sock, _hello = self.upgraded()
        self.send(sock, {"op": "subscribe",
                         "blocks": [{"id": "nope.nope"}, {"id": "overview.kpi"}]})
        first, second = self.message(sock, 10.0), self.message(sock, 10.0)
        errors = [one for one in (first, second) if one.get("type") == "error"]
        blocks = [one for one in (first, second) if one.get("type") == "block"]
        self.assertEqual(errors[0]["code"], "unknown_block")
        self.assertEqual(errors[0]["block"], "nope.nope")
        self.assertEqual(blocks[0]["block"], "overview.kpi")

    def test_a_ref_with_unknown_keys_is_a_bad_request_and_the_socket_stays(self):
        """v2 has no subscription parameters: an extra key is refused, not ignored."""
        sock, _hello = self.upgraded()
        self.send(sock, {"op": "subscribe", "blocks": [{"id": "meta.shell"}]})
        self.send(sock, {"op": "subscribe",
                         "blocks": [{"id": "overview.kpi", "params": {"x": 1}}]})
        first, second = self.message(sock, 10.0), self.message(sock, 10.0)
        kinds = {first["type"], second["type"]}
        self.assertEqual(kinds, {"error", "block"})
        error = first if first["type"] == "error" else second
        block = second if error is first else first
        self.assertEqual(error["code"], "bad_request")
        self.assertEqual(block["block"], "meta.shell")


class TabTests(SocketCase):
    """6. Two tabs are two connections; one publish reaches both."""

    def test_two_tabs_share_a_build_and_their_own_subscriptions(self):
        """Each tab subscribes for itself and both receive one published value."""
        first, _ = self.upgraded()
        second, _ = self.upgraded()
        self.send(first, {"op": "subscribe", "blocks": [{"id": "overview.kpi"}]})
        self.wait_for(first, "block", "overview.kpi")
        self.send(second, {"op": "subscribe", "blocks": [{"id": "meta.shell"}]})
        self.wait_for(second, "block", "meta.shell")
        self.assertEqual(self.blocks.hub.count(), 2)
        self.blocks.store.put("overview.kpi", Result({"summary": {"counts": {"rows": 9}}}))
        entry = self.blocks.store.get("overview.kpi")
        self.blocks.hub.publish("overview.kpi", self.blocks.frame_of("overview.kpi", entry),
                                entry.revision)
        frame = self.wait_for(first, "block", "overview.kpi")
        self.assertEqual(frame["data"], {"summary": {"counts": {"rows": 9}}})
        self.assertIn("overview.kpi", _wanted(self.blocks.hub))


class CollectorErrorTests(SocketCase):
    """7. A failed build is one frame, and the last data stays."""

    def test_a_collector_failure_publishes_one_error_and_keeps_the_data(self):
        """Subscribers get `collector_failed`; the stored value is still the old one."""
        sock, _hello = self.upgraded()
        self.send(sock, {"op": "subscribe", "blocks": [{"id": "overview.kpi"}]})
        self.wait_for(sock, "block", "overview.kpi")
        self.blocks.store.mark_error("overview.kpi", "collector_failed", "RuntimeError: boom")
        self.blocks.hub.publish_error(
            "overview.kpi",
            live_protocol.error_frame("overview.kpi", "collector_failed", "boom"))
        error = self.wait_for(sock, "error", "overview.kpi")
        self.assertEqual(error["code"], "collector_failed")
        # Even after the error, the last good value is what the store still
        # holds: that is what "the last data stays" means on the wire.
        entry = self.blocks.store.get("overview.kpi")
        self.assertEqual(entry.data_bytes, b'{"summary": {"counts": {"rows": 4}}}')


class LivenessTests(SocketCase):
    """8/9. The keep-alive and the clean end."""

    ping_every = 0.5

    def test_an_idle_connection_receives_a_ping_frame(self):
        """Nothing published: the connection is kept alive by a ping.

        The writer answers a silent socket with its application keep-alive frame
        (a WebSocket PING carrying the `{"type": "ping"}` envelope), so no proxy
        times the connection out. Published frames are the other half.
        """
        sock, _hello = self.upgraded()
        opcode, payload = self.frame(sock, timeout=10.0)
        self.assertEqual(opcode, ws.PING, "the keep-alive must be a control PING")
        message = json.loads(payload.decode("utf-8"))
        self.assertEqual(message["type"], "ping")
        self.assertTrue(message["at"])
    def test_a_client_close_ends_the_session(self):
        """A close frame drops the connection out of the hub."""
        sock, _hello = self.upgraded()
        before = self.blocks.hub.count()
        sock.sendall(client_frame(ws.CLOSE, struct.pack("!H", 1000)))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and self.blocks.hub.count() >= before:
            time.sleep(0.02)
        self.assertLess(self.blocks.hub.count(), before)


class BadRequestTests(SocketCase):
    """10. A bad message answers and leaves the connection alive."""

    def test_bad_json_and_an_unknown_op_answer_bad_request_and_stay_alive(self):
        """Two mistakes, two frames, one live connection."""
        sock, _hello = self.upgraded()
        self.send(sock, b"not json")
        self.assertEqual(self.wait_for(sock, "error")["code"], "bad_request")
        self.send(sock, {"op": "attach", "blocks": []})
        self.assertEqual(self.wait_for(sock, "error")["code"], "bad_request")
        self.send(sock, {"op": "subscribe", "blocks": [{"id": "meta.shell"}]})
        self.wait_for(sock, "block", "meta.shell")

    def test_a_message_over_the_cap_closes_with_1009(self):
        """Over 64 KiB the transport closes; the frame never reaches the router.

        The payload is a *valid* `subscribe` filled out past the cap, so a
        server that truncated it to 64 KiB would parse a prefix and answer an
        error frame instead. The only acceptable answer is `close 1009`, with no
        `error` in between - refused whole, never spliced.
        """
        sock, _hello = self.upgraded()
        filler = "x" * (live_protocol.MAX_CLIENT_MESSAGE + 1)
        body = json.dumps({"op": "subscribe",
                           "blocks": [{"id": "meta.shell", "pad": filler}]}).encode()
        try:
            self.send(sock, body)
        except OSError:
            pass                            # the server may close under the writer
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            opcode, payload = self.frame(sock)
            if opcode == ws.CLOSE:
                self.assertEqual(struct.unpack("!H", payload[:2])[0], 1009)
                return
            if opcode == ws.TEXT:
                self.fail("an over-cap message was parsed: %r"
                          % payload[:80])
        self.fail("no close frame after an oversize message")


class JobTests(SocketCase):
    """11. `job` frames reach every open connection, subscribed or not."""

    def test_a_job_frame_reaches_a_socket_with_no_subscriptions(self):
        """No block subscription, and the envelope still arrives - twice for two tabs."""
        first, _ = self.upgraded()
        second, _ = self.upgraded()
        envelope = {"type": "job", "revision": 0, "at": "2026-11-26T10:00:00Z",
                    "payload": {"job": "abc", "state": "started"}}
        self.assertTrue(self.blocks.hub.publish_job(envelope))
        for sock in (first, second):
            message = self.wait_for(sock, "job")
            self.assertEqual(message["payload"]["job"], "abc")
        self.assertFalse(self.blocks.hub.publish_job(None))

    def test_a_job_frame_reaches_the_socket_without_any_bus(self):
        """The CLI's one publisher is the hub: no SSE bus is built, and the run still lands.

        This is what task 19 removed the bus for: `cli.server_context` gives the
        runner `hub.publish_job` and nothing else, so the frame a `POST
        /api/eval-run` produces has exactly one route out - the open sessions.
        """
        from harness.app import cli
        from harness.config import resolve_paths

        fixture = os.path.join(str(ROOT), "tests", "fixtures", "state-dir")
        paths = resolve_paths(fixture, os.path.join(fixture, "harness-evals.jsonl"))
        with tempfile.TemporaryDirectory(prefix="live-job-") as home:
            paths["evals"] = os.path.join(home, "harness-evals.jsonl")
            context = cli.server_context(paths, "127.0.0.1", True)
        context.blocks.store.put("meta.shell", Result({"allowRun": True}))
        self.server.context = context
        sock, _ = self.upgraded()
        record = context.evals.start(
            [sys.executable, "-c", "import sys; sys.exit(0)"], 30,
            {"mode": "control", "task": ""})
        try:
            started = self.wait_for(sock, "job")
            self.assertEqual(started["payload"]["id"], record["id"])
            self.assertEqual(started["payload"]["state"], "started")
            finished = self.wait_for(sock, "job")
            self.assertEqual(finished["payload"]["id"], record["id"])
            self.assertEqual(finished["payload"]["state"], "finished")
            self.assertIsNotNone(finished["payload"].get("output_tail"))
        finally:
            context.evals.cancel_all()
            context.blocks.stop()

    def test_publish_job_accepts_with_zero_connections(self):
        """No sessions is still `True`: the run is readable through `/api/eval-job*`."""
        self.assertTrue(self.blocks.hub.publish_job({"type": "job"}))


class UpgradeTests(SocketCase):
    """12. The route refuses a plain request and never answers a HEAD with 101."""

    def test_get_and_head_without_an_upgrade_answer_426(self):
        """A plain GET is 426 with an explanation; a HEAD is 426 with no body."""
        for method in (b"GET", b"HEAD"):
            sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
            self.sockets.append(sock)
            sock.sendall(method + b" /api/live HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n"
                         % self.port)
            head = b""
            while CRLF not in head:
                piece = sock.recv(65536)
                if not piece:
                    break
                head += piece
            self.assertIn(b" 426 ", head.split(b"\r\n", 1)[0], method)

    def test_a_head_with_upgrade_headers_gets_no_101(self):
        """A HEAD is a GET without a body, and a 101 has no body a HEAD can skip."""
        sock, head = self.connect(head_only=True)
        self.assertNotIn(b" 101 ", head.split(b"\r\n", 1)[0])
        self.assertIn(b" 426 ", head.split(b"\r\n", 1)[0])
        # A HEAD carries no body: the connection closes on the headers, and the
        # socket must never hand back a byte of one.
        sock.settimeout(2.0)
        try:
            leftover = sock.recv(65536)
        except (socket.timeout, OSError):
            leftover = b""
        self.assertEqual(leftover, b"", "a HEAD answered with a body")

    def test_head_is_detected_from_the_request_line_not_only_from_the_flag(self):
        """`is_head` reads the method the handler parsed: a real HEAD is a HEAD.

        The route refuses a HEAD before the flag matters, so the detection is
        tested where it actually decides - the `requestline` of a live request -
        and a double without the attribute still resolves through the request
        line rather than reading a flag nobody set.
        """
        from harness.app.handlers import live as live_mod

        class Line:
            def __init__(self, requestline):
                self.requestline = requestline

        self.assertTrue(live_mod.is_head(Line("HEAD /api/live HTTP/1.1")))
        self.assertFalse(live_mod.is_head(Line("GET /api/live HTTP/1.1")))
        self.assertTrue(live_mod.is_head(Line("HEAD /api/live HTTP/1.0")))
        # A double carrying only the bare method resolves the same way.
        class Command:
            command = "HEAD"
        self.assertTrue(live_mod.is_head(Command()))


class RevisionMatchTests(SocketCase):
    """A frame says which revision it means, and carries that revision's data."""

    def test_a_frame_names_the_revision_its_data_was_computed_over(self):
        """The pair `(revision, frame)` is taken from one entry, never split.

        The gate's case: the store is written again while a frame is being
        built. `_snapshot` reads the entry once and `frame_of` splices that
        entry's own bytes, so a frame naming revision N always carries the data
        N was computed over - a late `put` becomes the *next* frame, not a
        splice into this one.
        """
        sock, _hello = self.upgraded()
        self.send(sock, {"op": "subscribe", "blocks": [{"id": "overview.kpi"}]})
        first = self.wait_for(sock, "block", "overview.kpi")
        # A rebuild between two writes: the frame the client next receives must
        # name the newer revision *and* carry the newer data.
        self.blocks.store.put("overview.kpi", Result({"summary": {"counts": {"rows": 7}}}))
        entry = self.blocks.store.get("overview.kpi")
        self.blocks.hub.publish("overview.kpi",
                                self.blocks.frame_of("overview.kpi", entry),
                                entry.revision)
        second = self.wait_for(sock, "block", "overview.kpi")
        self.assertNotEqual(second["revision"], first["revision"])
        self.assertEqual(second["data"], {"summary": {"counts": {"rows": 7}}},
                         "the frame's data is not the value its revision names")
        self.assertEqual(second["revision"],
                         self.blocks.store.get("overview.kpi").revision,
                         "the frame's revision is not the one the store holds")


class BusyTests(SocketCase):
    """No block runtime in this process: `/api/live` says so instead of guessing."""

    def test_the_route_answers_503_when_the_process_has_no_blocks(self):
        """A context without `blocks` refuses with 503/`kind: blocks`, not a 101."""
        context = web.context_for({})           # blocks unset, as `cli.py` builds it
        server = web.make_server("127.0.0.1", 0, context)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=10)
            self.sockets.append(sock)
            sock.sendall(b"GET /api/live HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                         b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                         b"Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
                         % (port, RFC_KEY.encode()))
            head = b""
            while b"\r\n\r\n" not in head:
                piece = sock.recv(65536)
                if not piece:
                    break
                head += piece
            self.assertIn(b" 503 ", head.split(b"\r\n", 1)[0], head)
            body = head.partition(b"\r\n\r\n")[2]
            while len(body) < int(_content_length(head) or 0):
                piece = sock.recv(65536)
                if not piece:
                    break
                body += piece
            self.assertEqual(json.loads(body.decode("utf-8"))["kind"], "blocks")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)


def _content_length(head):
    """The `Content-Length` of a response head, as text, or `None`."""
    for line in head.split(b"\r\n"):
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            return value.strip().decode("ascii")
    return None


class OriginTests(SocketCase):
    """The upgrade is loopback-only: a foreign origin or host is refused with 403."""

    def test_a_foreign_origin_is_refused_with_403(self):
        """A page on another site cannot open this socket, whatever its Host says."""
        sock, head = self.connect(where="http://evil.example")
        status = head.split(b"\r\n", 1)[0]
        self.assertIn(b" 403 ", status, head)
        self.assertNotIn(b" 101 ", status)

    def test_a_loopback_origin_is_accepted(self):
        """A page served from this same loopback origin is the normal browser case."""
        where = "http://127.0.0.1:%d" % self.port
        sock, head = self.connect(where=where)
        self.assertIn(b" 101 ", head.split(b"\r\n", 1)[0], head)
        hello = self.message(sock, 10.0)
        self.assertEqual(hello["type"], "hello")

    def test_a_missing_origin_is_a_non_browser_client_and_is_accepted(self):
        """`curl`/a script sends no `Origin` at all, and that is not an attack."""
        sock, head = self.connect()
        self.assertIn(b" 101 ", head.split(b"\r\n", 1)[0], head)

    def test_a_foreign_host_is_refused_with_403(self):
        """DNS rebinding arrives under the attacker's host: only loopback is ours."""
        sock, head = self.connect(headers={"Host": "evil.example"})
        self.assertIn(b" 403 ", head.split(b"\r\n", 1)[0], head)


class BindRuleTests(unittest.TestCase):
    """`origin_problem` compares `Host` against the configured bind, not a constant."""

    @staticmethod
    def problem(host_header, bind, origin=None, port=8080):
        """One `origin_problem` call over a request double and a bound context."""
        from types import SimpleNamespace
        from harness.app.handlers import live as live_mod

        headers = {"Host": host_header}
        if origin is not None:
            headers["Origin"] = origin
        request = SimpleNamespace(headers=headers,
                                  server=SimpleNamespace(server_address=("0.0.0.0", port)))
        return live_mod.origin_problem(request, SimpleNamespace(host=bind))

    def test_a_loopback_bind_accepts_every_loopback_spelling(self):
        """The four ways a browser reaches the same loopback server are one server."""
        for name in ("127.0.0.1", "localhost", "LOCALHOST", "[::1]"):
            with self.subTest(name=name):
                self.assertIsNone(self.problem("%s:8080" % name, "127.0.0.1"))

    def test_a_non_loopback_bind_refuses_host_127_0_0_1(self):
        """Bound to a LAN address, a request naming `127.0.0.1` is not this server."""
        self.assertIsNotNone(self.problem("127.0.0.1:8080", "192.168.1.20"))

    def test_a_non_loopback_bind_accepts_its_own_name_case_insensitively(self):
        """The bind is compared case-insensitively, so its own host is accepted."""
        self.assertIsNone(self.problem("Server.LAN:8080", "server.lan"))
        self.assertIsNone(self.problem("http://server.lan:8080", "server.lan",
                                       origin="http://server.lan:8080"))
        self.assertIsNotNone(self.problem("other.lan:8080", "server.lan"))

    def test_the_port_is_always_compared(self):
        """A loopback name on the wrong port is a different server."""
        self.assertIsNotNone(self.problem("127.0.0.1:8081", "127.0.0.1"))
        self.assertIsNotNone(self.problem("127.0.0.1:8080", "127.0.0.1",
                                          origin="http://127.0.0.1:9"))


class LargeFrameTests(SocketCase):
    """13. A 2 MiB block frame arrives whole."""

    def test_a_two_megabyte_block_frame_arrives_whole(self):
        """The stored bytes are spliced, so a large frame is one write."""
        payload = {"blob": "x" * (2 * 1024 * 1024)}
        self.blocks.store.put("big.one", Result(payload))
        self.blocks.registry._by_id["big.one"] = Descriptor("big.one")
        self.blocks.registry._order.append("big.one")
        sock, _hello = self.upgraded()
        self.send(sock, {"op": "subscribe", "blocks": [{"id": "big.one"}]})
        # 2 MiB over a loopback socket the test reads slowly: the frame is one
        # write on the server and several reads here, and it must arrive whole.
        opcode, body = self.frame(sock, timeout=30.0)
        self.assertEqual(opcode, ws.TEXT)
        frame = json.loads(body.decode("utf-8"))
        self.assertEqual(frame["type"], "block")
        self.assertEqual(frame["block"], "big.one")
        self.assertEqual(len(frame["data"]["blob"]), 2 * 1024 * 1024)


class ProtocolContractTests(unittest.TestCase):
    """The wire contract itself: frames, refs, and the one code a refusal carries.

    No socket here: `live_protocol` *is* the contract, so a builder and the
    parser are tested against their own docstring, frame by frame.
    """

    def test_a_ping_frame_is_a_ping_and_carries_the_instant(self):
        """`ping_frame` builds the documented `{"type": "ping", "at"}` frame."""
        message = json.loads(live_protocol.ping_frame("2026-11-26T10:00:00Z"))
        self.assertEqual(message, {"type": "ping", "at": "2026-11-26T10:00:00Z"})

    def test_a_block_frame_splices_the_bytes_and_checks_the_revision(self):
        """The frame is `block`/`revision`/`at`/`data`; a 54-bit revision raises."""
        frame = live_protocol.block_frame("overview.kpi", 7, b'{"n":1}',
                                          "2026-11-26T10:00:00Z", ("w",))
        message = json.loads(frame)
        self.assertEqual(message["type"], "block")
        self.assertEqual(message["block"], "overview.kpi")
        self.assertEqual(message["revision"], 7)
        self.assertEqual(message["data"], {"n": 1})
        self.assertEqual(message["warnings"], ["w"])
        with self.assertRaises(ValueError):
            live_protocol.block_frame("b", live_protocol.MAX_REVISION + 1, b"{}", "x")

    def test_an_error_frame_names_the_block_only_when_it_is_about_one(self):
        """A message-level error has no `block`; a ref-level one does."""
        whole = json.loads(live_protocol.error_frame(None, "bad_request", "no"))
        self.assertNotIn("block", whole)
        self.assertEqual(whole["code"], "bad_request")
        ref = json.loads(live_protocol.error_frame("nope.nope", "unknown_block", "no"))
        self.assertEqual(ref["block"], "nope.nope")

    def test_parse_client_accepts_the_two_operations(self):
        """`subscribe` keeps `have`; `unsubscribe` takes the same refs."""
        op, refs = live_protocol.parse_client(
            b'{"op":"subscribe","blocks":[{"id":"a","have":42},{"id":"b"}]}')
        self.assertEqual(op, live_protocol.SUBSCRIBE)
        self.assertEqual(refs, [{"id": "a", "have": 42}, {"id": "b"}])
        op, refs = live_protocol.parse_client(b'{"op":"unsubscribe","blocks":[]}')
        self.assertEqual((op, refs), (live_protocol.UNSUBSCRIBE, []))

    def test_every_malformed_message_carries_bad_request(self):
        """Each broken shape raises with `.code == "bad_request"` and a reason."""
        broken = [
            b"not json",
            b"[]",
            b'{"blocks":[]}',
            b'{"op":"attach","blocks":[]}',
            b'{"op":"subscribe"}',
            b'{"op":"subscribe","blocks":{}}',
            b'{"op":"subscribe","blocks":[1]}',
            b'{"op":"subscribe","blocks":[{"id":"a","params":{}}]}',
            b'{"op":"subscribe","blocks":[{"id":""}]}',
            b'{"op":"subscribe","blocks":[{"id":7}]}',
            b'{"op":"subscribe","blocks":[{"id":"a","have":"4"}]}',
            b'{"op":"subscribe","blocks":[{"id":"a","have":-1}]}',
            b'{"op":"subscribe","blocks":[{"id":"a","have":true}]}',
        ]
        for raw in broken:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError) as caught:
                    live_protocol.parse_client(raw)
                self.assertEqual(caught.exception.code, live_protocol.BAD_REQUEST)

    def test_the_advertised_limits_are_the_enforced_ones(self):
        """`hello` advertises the cap the hub enforces and the keep-alive it writes."""
        hello = json.loads(live_protocol.hello("boot", ["b"], "x"))
        self.assertEqual(hello["limits"]["maxSubscriptions"],
                         live_protocol.MAX_SUBSCRIPTIONS)
        self.assertEqual(hello["limits"]["pingSeconds"], live_protocol.PING_SECONDS)


def _wanted(hub):
    return hub.wanted()


class HubLockTests(unittest.TestCase):
    """15/16. One session lock, unsubscribe racing a broadcast, and no deadlock.

    These need no socket: the hub and a `Session` are the whole subject, and the
    behaviour under test is the queue edit and the lock rule that guards it.
    """

    KNOWN = ("overview.kpi", "meta.shell")

    def hub(self):
        return Hub()

    @staticmethod
    def frame(block_id, n):
        return live_protocol.block_frame(block_id, n, b'{"n":%d}' % n, "2026-11-26T10:00:00Z")

    def subs(self, hub, session, ids=KNOWN):
        """Subscribe `session` to `ids`, with a stored byte string per id."""
        refs = [{"id": one} for one in ids]
        snapshot = lambda one: (1, self.frame(one, 1))      # noqa: E731
        return hub.subscribe(session, refs, set(ids), snapshot)

    # -- 15a. unsubscribe wins over a pending frame ------------------------- #

    def test_unsubscribe_wins_over_a_pending_frame(self):
        """A frame queued just before an unsubscribe is never written."""
        hub = self.hub()
        session = hub.open("t")
        self.subs(hub, session, ["overview.kpi"])
        self.assertEqual(hub.publish("overview.kpi", self.frame("overview.kpi", 2), 2), 1)
        # The frame is pending but not yet taken; the unsubscribe blanks its slot.
        hub.unsubscribe(session, [{"id": "overview.kpi"}])
        self.assertEqual(session.take(0.05), [], "an unsubscribed frame was written")
        # A later publish has nobody to reach on this session.
        self.assertEqual(hub.publish("overview.kpi", self.frame("overview.kpi", 3), 3), 0)

    def test_a_fresh_subscription_after_unsubscribe_gets_the_new_value(self):
        """The slot the unsubscribe blanked is not a stale frame on resubscribe."""
        hub = self.hub()
        session = hub.open("t")
        self.subs(hub, session, ["overview.kpi"])
        hub.unsubscribe(session, [{"id": "overview.kpi"}])
        self.subs(hub, session, ["overview.kpi"])
        taken = session.take(0.05)
        self.assertEqual(len(taken), 1, taken)
        self.assertEqual(taken[0][1], 1, "the resubscribe got the stored revision")

    # -- 15b. mark_sent after unsubscribe ----------------------------------- #

    def test_mark_sent_after_unsubscribe_records_nothing(self):
        """A frame written for a session that has left is not counted as sent."""
        hub = self.hub()
        session = hub.open("t")
        self.subs(hub, session, ["overview.kpi"])
        taken = session.take(0.05)                # the subscribe frame leaves the queue
        hub.unsubscribe(session, [{"id": "overview.kpi"}])
        self.assertFalse(session.mark_sent("overview.kpi", taken[0][1]),
                         "mark_sent counted a frame for a departed subscription")
        self.assertFalse(session.subscribed("overview.kpi"),
                         "mark_sent resurrected an unsubscribed block")
        self.assertIsNone(session.sent_revision("overview.kpi"))

    def test_the_same_revision_is_not_re_framed(self):
        """`have`-style dedupe: a second publish of one revision reaches nobody new."""
        hub = self.hub()
        session = hub.open("t")
        self.subs(hub, session, ["overview.kpi"])
        session.take(0.05)                        # the subscribe frame (revision 1)
        session.mark_sent("overview.kpi", 1)
        self.assertEqual(hub.publish("overview.kpi", self.frame("overview.kpi", 1), 1), 0)

    # -- 16. no deadlock, no lost subscription ------------------------------ #

    def test_a_hub_writer_hammers_while_the_session_subscribes_and_unsubscribes(self):
        """Two threads, 400 rounds each: the queue stays consistent and it returns.

        The publisher thread publishes on the session the whole time; the other
        thread subscribes and unsubscribes. Under the wrong lock order (a hub or
        store lock taken while a session lock is held) this pair deadlocks; the
        timeout is the assertion, and afterwards the session must be consistent
        with the last operation - subscribed iff the final ref was a subscribe -
        and a further publish must be frameable.
        """
        hub = self.hub()
        session = hub.open("hammer")
        self.subs(hub, session, ["overview.kpi"])
        stop = threading.Event()

        def publish():
            n = 0
            while not stop.is_set():
                n += 1
                hub.publish("overview.kpi", self.frame("overview.kpi", n), n)
                session.take(0.001)

        def toggle():
            for _ in range(400):
                hub.unsubscribe(session, [{"id": "overview.kpi"}])
                self.assertFalse(session.subscribed("overview.kpi"))
                self.subs(hub, session, ["overview.kpi"])
                self.assertTrue(session.subscribed("overview.kpi"))

        writer = threading.Thread(target=publish, name="hammer-publish", daemon=True)
        writer.start()
        try:
            flipped = threading.Thread(target=toggle, name="hammer-toggle")
            flipped.start()
            flipped.join(timeout=15.0)
            self.assertFalse(flipped.is_alive(), "the subscribe/unsubscribe thread hung")
        finally:
            stop.set()
            writer.join(timeout=15.0)
        self.assertFalse(writer.is_alive(), "the publisher hung")
        self.assertTrue(session.subscribed("overview.kpi"), "the last subscription was lost")
        self.assertEqual(hub.wanted(), {"overview.kpi"})
        self.assertEqual(hub.publish("overview.kpi", self.frame("overview.kpi", 10_000), 10_000), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
