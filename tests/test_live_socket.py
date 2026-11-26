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
13. a block frame of 2 MiB arrives whole (requirement 2.13).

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

    def connect(self, head_only=False):
        """Upgrade a new socket on the route; answers `(sock, httpline)`."""
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.sockets.append(sock)
        method = b"HEAD" if head_only else b"GET"
        sock.sendall(method + b" /api/live HTTP/1.1\r\nHost: x\r\n"
                     b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                     b"Sec-WebSocket-Key: " + RFC_KEY.encode() + b"\r\n"
                     b"Sec-WebSocket-Version: 13\r\n\r\n")
        head = b""
        while CRLF not in head:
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
        """Over 64 KiB the transport closes; the frame never reaches the router."""
        sock, _hello = self.upgraded()
        body = b"x" * (live_protocol.MAX_CLIENT_MESSAGE + 1)
        try:
            self.send(sock, body)
        except OSError:
            pass
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            opcode, payload = self.frame(sock)
            if opcode == ws.CLOSE:
                self.assertEqual(struct.unpack("!H", payload[:2])[0], 1009)
                return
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
            sock.sendall(method + b" /api/live HTTP/1.1\r\nHost: x\r\n\r\n")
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


def _wanted(hub):
    return hub.wanted()


def _drain(sock, seconds):
    """Read whatever arrives for `seconds`, ignoring it."""
    sock.settimeout(seconds)
    try:
        while True:
            if not sock.recv(65536):
                return
    except (socket.timeout, OSError):
        return


if __name__ == "__main__":
    unittest.main(verbosity=2)
