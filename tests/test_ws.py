#!/usr/bin/env python3
"""Owner test for the WebSocket transport: `app/realtime/ws.py` and its route.

`.opencode/specs/realtime/requirements.md`, realtime task 6:

    py -3 tests/test_ws.py

The RFC 6455 rules are tested at two levels, and both are needed:

* at the frame level, over a `socket.socketpair` - the two ends of one loopback
  connection with no server, no port and no `BaseHTTPRequestHandler` in the way.
  A `Client` helper writes what a browser writes (a *masked* frame) and reads
  what the server wrote (an *unmasked* one), so the bytes on the wire are the
  assertion and the framing is not shared with the code under test;
* at the endpoint level, with the real `DashboardHandler` bound to a real
  `DashboardServer` over a loopback socket the OS picked - the same driver
  `test_realtime.py` uses for SSE - because "the upgrade landed on `/api/events`"
  and "the same JSON came out of the socket" are properties of the route.

Behaviours, one test each (an owner per behaviour, no second file):

1. the accept key of RFC 6455 section 1.3;
2. a handshake refused for each invalid input: no `Upgrade`, no `Connection:
   Upgrade`, no key, a version this server does not speak;
3. payloads of 125, 126, 65535 and 70000 bytes both directions - the 7-bit,
   16-bit and 64-bit length forms;
4. a masked client frame is unmasked correctly, an unmasked one raises;
5. a message split over three continuation frames arrives whole;
6. a `ping` is answered with a `pong` carrying its payload;
7. a received close is echoed with its code, and the loop ends;
8. the endpoint: `101` and the accept header, then `hello` over the socket;
9. the endpoint: a change produces an `invalidate` - and the envelope the
   socket carried is byte-identical to what the SSE writer frames for it.

A tenth asserts what the transport must *not* do: a non-upgrade request on the
same path is still served as SSE, so the new route did not replace the old one.

The waits are short by construction: `recv` takes a `timeout`, and every
endpoint assertion reads with a deadline rather than sleeping a fixed period.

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
from harness.app.realtime import protocol, sse, ws  # noqa: E402
from harness.app.realtime.bus import Bus  # noqa: E402
from harness.app.realtime.watcher import Watcher, watched  # noqa: E402
from harness.config import resolve_paths  # noqa: E402

# The key and the accept value of RFC 6455 section 1.3, verbatim: the one sample
# the RFC pins, so the arithmetic is checked against the document rather than
# against a second copy of itself.
RFC_KEY = "dGhlIHNhbXBsZSBub25jZQ=="
RFC_ACCEPT = "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="

CRLF = b"\r\n\r\n"


def client_frame(opcode, payload, fin=True, mask=b"\x01\x02\x03\x04"):
    """One client frame as a browser writes it: masked, with the right length form.

    `mask=None` writes it *unmasked* - the malformed frame RFC 6455 section 5.1
    forbids, which the server must refuse.
    """
    length = len(payload)
    first = (0x80 if fin else 0x00) | opcode
    mask_bit = 0x80 if mask else 0x00
    if length <= 125:
        head = bytes((first, mask_bit | length))
    elif length <= 0xFFFF:
        head = bytes((first, mask_bit | 126)) + struct.pack("!H", length)
    else:
        head = bytes((first, mask_bit | 127)) + struct.pack("!Q", length)
    if not mask:
        return head + payload
    key = bytes(mask) * (length // 4 + 1)
    return head + bytes(mask) + bytes(a ^ b for a, b in zip(payload, key))


def read_server_frame(sock, timeout=5.0):
    """The next unmasked frame the server sent, as `(opcode, payload)`."""
    sock.settimeout(timeout)
    head = _exact(sock, 2)
    opcode = head[0] & 0x0F
    assert not head[1] & 0x80, "a server frame came back masked"
    length = head[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", _exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _exact(sock, 8))[0]
    return opcode, _exact(sock, length)


def _exact(sock, count):
    pieces = b""
    while len(pieces) < count:
        piece = sock.recv(count - len(pieces))
        if not piece:
            raise AssertionError("socket ended with %d of %d bytes"
                                 % (len(pieces), count))
        pieces += piece
    return pieces


class _Buffered:
    """A socket plus the bytes read with the `101` head, so no frame is lost.

    The `101` and the first frame can arrive in one `recv`; this hands back
    every byte in order rather than dropping the ones the header read kept.
    """

    def __init__(self, sock, pending=b""):
        self.sock = sock
        self.buffer = pending

    def take(self, count, timeout=5.0):
        self.sock.settimeout(timeout)
        while len(self.buffer) < count:
            piece = self.sock.recv(65536)
            if not piece:
                raise AssertionError("socket ended with %d of %d bytes"
                                     % (len(self.buffer), count))
            self.buffer += piece
        out, self.buffer = self.buffer[:count], self.buffer[count:]
        return out

    def frame(self, timeout=5.0):
        """One unmasked server frame as `(opcode, payload)`."""
        head = self.take(2, timeout)
        opcode = head[0] & 0x0F
        assert not head[1] & 0x80, "a server frame came back masked"
        length = head[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", self.take(2, timeout))[0]
        elif length == 127:
            length = struct.unpack("!Q", self.take(8, timeout))[0]
        return opcode, self.take(length, timeout)


class FrameTests(unittest.TestCase):
    """One `socketpair` per test: `Connection` at one end, `Client` at the other."""

    def setUp(self):
        self.server_end, self.client_end = socket.socketpair()
        self.connection = ws.Connection(self.server_end)

    def tearDown(self):
        self.connection.close()
        try:
            self.client_end.close()
        except OSError:
            pass

    def send(self, opcode, payload, fin=True, mask=b"\x01\x02\x03\x04"):
        self.client_end.sendall(client_frame(opcode, payload, fin=fin, mask=mask))

    # -- 1. the accept key -------------------------------------------------- #

    def test_accept_key_is_the_rfc_sample(self):
        """RFC 6455 section 1.3: the sample key maps to the sample accept value."""
        self.assertEqual(ws.accept_key(RFC_KEY), RFC_ACCEPT)
        self.assertEqual(len(ws.accept_key("x")), 28, "base64 of a 20-byte digest")

    # -- 2. the handshake refuses what it cannot honour --------------------- #

    def test_handshake_refused_for_each_invalid_input(self):
        """A missing or wrong header is `None`, never a guessed `101`."""
        valid = {
            "Upgrade": "websocket",
            "Connection": "Upgrade",
            "Sec-WebSocket-Key": RFC_KEY,
            "Sec-WebSocket-Version": "13",
        }
        self.assertIsNotNone(ws.handshake_response(dict(valid)), "the valid case failed")
        broken = [
            ("no Upgrade", {k: v for k, v in valid.items() if k != "Upgrade"}),
            ("no Connection", {k: v for k, v in valid.items() if k != "Connection"}),
            ("no key", {k: v for k, v in valid.items() if k != "Sec-WebSocket-Key"}),
            ("version 8", dict(valid, **{"Sec-WebSocket-Version": "8"})),
            ("no version", {k: v for k, v in valid.items()
                            if k != "Sec-WebSocket-Version"}),
        ]
        for label, headers in broken:
            self.assertIsNone(ws.handshake_response(headers), label)

    def test_handshake_response_carries_the_accept_header(self):
        """The `101` is a real HTTP answer, with the accept value it computed."""
        answer = ws.handshake_response({
            "Upgrade": "websocket",
            "Connection": "keep-alive, Upgrade",
            "Sec-WebSocket-Key": RFC_KEY,
            "Sec-WebSocket-Version": "13",
        })
        self.assertTrue(answer.startswith(b"HTTP/1.1 101 Switching Protocols\r\n"))
        self.assertIn(b"Sec-WebSocket-Accept: " + RFC_ACCEPT.encode() + b"\r\n", answer)
        self.assertTrue(answer.endswith(CRLF))

    # -- 3. every length form, both directions ------------------------------ #

    def test_payloads_of_every_length_form_round_trip(self):
        """125/126/65535/70000 bytes out and back: 7-bit, 16-bit and 64-bit."""
        for size in (125, 126, 65535, 70000):
            with self.subTest(size=size):
                data = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
                self.assertTrue(self.connection.send_bytes(data), "server send failed")
                opcode, payload = read_server_frame(self.client_end)
                self.assertEqual(opcode, ws.BINARY)
                self.assertEqual(payload, data, "server-to-client %d bytes" % size)

                self.send(ws.TEXT, data)
                answer = self.connection.recv(timeout=5.0)
                self.assertIsNotNone(answer, "client-to-server %d bytes" % size)
                self.assertEqual(answer[0], ws.TEXT)
                self.assertEqual(answer[1], data, "client-to-server %d bytes" % size)

    def test_send_text_is_utf8_text(self):
        """`send_text` frames a `str` as one FIN text frame, UTF-8 on the wire."""
        self.assertTrue(self.connection.send_text('{"тип":"hello"}'))
        opcode, payload = read_server_frame(self.client_end)
        self.assertEqual(opcode, ws.TEXT)
        self.assertEqual(payload.decode("utf-8"), '{"тип":"hello"}')

    # -- 4. masking is a rule ----------------------------------------------- #

    def test_a_masked_client_frame_is_unmasked(self):
        """A masked frame is the normal case; the payload arrives intact."""
        self.send(ws.TEXT, b"masked payload")
        answer = self.connection.recv(timeout=5.0)
        self.assertEqual(answer, (ws.TEXT, b"masked payload"))

    def test_an_unmasked_client_frame_raises(self):
        """RFC 6455 section 5.1: an unmasked client frame is a protocol error."""
        self.send(ws.TEXT, b"unmasked", mask=None)
        with self.assertRaises(ConnectionError):
            self.connection.recv(timeout=5.0)

    # -- 5. fragmentation --------------------------------------------------- #

    def test_a_message_split_over_three_frames_arrives_whole(self):
        """TEXT (not FIN), CONTINUATION, CONTINUATION (FIN) - one message out."""
        self.send(ws.TEXT, b"one ", fin=False)
        self.send(ws.CONTINUATION, b"two ", fin=False)
        self.send(ws.CONTINUATION, b"three", fin=True)
        self.assertEqual(self.connection.recv(timeout=5.0), (ws.TEXT, b"one two three"))

    def test_a_ping_between_fragments_is_answered_and_the_message_continues(self):
        """A control frame may interleave with the fragments; it does not eat them."""
        self.send(ws.TEXT, b"half ", fin=False)
        self.send(ws.PING, b"mid")
        self.send(ws.CONTINUATION, b"and half", fin=True)
        # One `recv` drains the whole split message and answers the ping on the
        # way, so the pong is on the client's end by the time it returns.
        self.assertEqual(self.connection.recv(timeout=5.0),
                         (ws.TEXT, b"half and half"))
        opcode, payload = read_server_frame(self.client_end)
        self.assertEqual((opcode, payload), (ws.PONG, b"mid"))

    # -- 6. ping and pong --------------------------------------------------- #

    def test_ping_is_answered_with_a_pong_carrying_its_payload(self):
        """`recv` answers a ping itself: the caller never sees one."""
        self.send(ws.PING, b"beat")
        self.send(ws.TEXT, b"after")
        # The ping is answered inside `recv` and is not the answer it returns:
        # the next message is what the caller reads.
        self.assertEqual(self.connection.recv(timeout=5.0), (ws.TEXT, b"after"))
        opcode, payload = read_server_frame(self.client_end)
        self.assertEqual((opcode, payload), (ws.PONG, b"beat"))

    # -- 7. close is the clean end ------------------------------------------ #

    def test_a_received_close_is_echoed_with_its_code_and_ends_the_loop(self):
        """A close frame is answered with its code; `recv` answers it, never raises."""
        self.send(ws.CLOSE, struct.pack("!H", 1001) + b"bye")
        opcode, payload = self.connection.recv(timeout=5.0)
        self.assertEqual(opcode, ws.CLOSE)
        self.assertEqual(struct.unpack("!H", payload[:2])[0], 1001)
        echoed, body = read_server_frame(self.client_end)
        self.assertEqual(echoed, ws.CLOSE)
        self.assertEqual(struct.unpack("!H", body[:2])[0], 1001)
        self.assertEqual(self.connection.close_code, 1001)

    def test_close_sends_a_frame_with_the_code(self):
        """The server's own `close()` writes one close frame, then closes."""
        self.connection.close(code=1000)
        opcode, payload = read_server_frame(self.client_end)
        self.assertEqual(opcode, ws.CLOSE)
        self.assertEqual(struct.unpack("!H", payload[:2])[0], 1000)
        self.assertTrue(self.connection.closed)


class EndpointTests(unittest.TestCase):
    """The real handler over a loopback socket: the RFC rules reach the route."""

    def setUp(self):
        self.dir = make_state()
        self.paths = resolve_paths(self.dir, os.path.join(self.dir, "evals.jsonl"))
        self.bus = Bus()
        self.watcher = Watcher(self.paths["db"], watched(self.dir))
        self.context = web.context_for(self.paths, allow_run=False,
                                       watcher=self.watcher, bus=self.bus)
        self.server = web.make_server("127.0.0.1", 0, self.context)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.sockets = []
        self.pending = b""
        self.stream = None

    def tearDown(self):
        for sock in self.sockets:
            try:
                sock.close()
            except OSError:
                pass
        self.bus.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def upgrade(self):
        """A socket upgraded to RFC 6455 on `/api/events`; returns it and the head."""
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.sockets.append(sock)
        sock.sendall(
            b"GET /api/events HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Key: " + RFC_KEY.encode() + b"\r\n"
            b"Sec-WebSocket-Version: 13\r\n\r\n")
        head = b""
        while CRLF not in head:
            piece = sock.recv(65536)
            if not piece:
                break
            head += piece
        head, _, rest = head.partition(CRLF)
        self.pending = rest
        return sock, head

    # -- 8. the endpoint answers the upgrade -------------------------------- #

    def test_the_endpoint_completes_the_handshake_and_sends_hello(self):
        """`101` with the accept value, then `hello` as the first socket frame."""
        sock, head = self.upgrade()
        self.assertTrue(head.startswith(b"HTTP/1.1 101 "), head)
        self.assertIn(b"Sec-WebSocket-Accept: " + RFC_ACCEPT.encode(), head)
        opcode, payload = self._frame(sock)
        self.assertEqual(opcode, ws.TEXT)
        hello = json.loads(payload.decode("utf-8"))
        self.assertEqual(hello["type"], protocol.HELLO)
        self.assertTrue(protocol.is_valid(hello))
        self.assertGreater(hello["revision"], 0)

    # -- 9. a change, and the same bytes as SSE ----------------------------- #

    def test_a_change_produces_an_invalidate_byte_identical_to_sse(self):
        """Requirement 2.4's change reaches the socket as the SSE writer frames it."""
        sock, _ = self.upgrade()
        self._frame(sock)                                    # hello
        touch(self.paths["ledger"])
        change = None
        deadline = time.time() + 10
        while time.time() < deadline:
            opcode, payload = self._frame(sock)
            message = json.loads(payload.decode("utf-8"))
            if message["type"] == protocol.INVALIDATE:
                change = message
                break
        self.assertIsNotNone(change, "a changed file produced no invalidate")
        self.assertIn("ledger", change["payload"]["sections"])
        # "Byte-identical to what the SSE writer frames" is checked on the very
        # dict that arrived: the SSE text is `data: <json>`, so its payload line
        # compared with the frame here is the one comparison that proves both
        # transports speak one protocol.
        sse_text = sse.frame(change)
        sse_body = sse_text[len("data: "):].split("\n\n", 1)[0]
        self.assertEqual(payload.decode("utf-8"), sse_body,
                         "the WebSocket frame and the SSE line disagree")

    # -- the second transport did not replace the first --------------------- #

    def test_a_non_upgrade_request_stays_the_sse_answer(self):
        """The same path without `Upgrade` is still `text/event-stream`, status 200."""
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.sockets.append(sock)
        sock.sendall(b"GET /api/events HTTP/1.1\r\nHost: x\r\nConnection: keep-alive\r\n\r\n")
        head = b""
        while CRLF not in head:
            piece = sock.recv(65536)
            if not piece:
                break
            head += piece
        status = int(head.split(b"\r\n", 1)[0].split()[1])
        self.assertEqual(status, 200)
        self.assertIn(b"Content-Type: text/event-stream", head)

    def test_an_invalid_upgrade_is_answered_400(self):
        """A request that asks to upgrade and cannot be honoured is a 400."""
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.sockets.append(sock)
        sock.sendall(b"GET /api/events HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\n"
                     b"Connection: Upgrade\r\nSec-WebSocket-Version: 8\r\n\r\n")
        head = b""
        while b"\r\n\r\n" not in head:
            piece = sock.recv(65536)
            if not piece:
                break
            head += piece
        self.assertEqual(int(head.split(b"\r\n", 1)[0].split()[1]), 400)

    # -- reading a frame the endpoint sent ---------------------------------- #

    def _frame(self, sock):
        """The next server frame, reading through any bytes that came with the head."""
        if self.stream is None:
            self.stream = _Buffered(sock, self.pending)
        return self.stream.frame()


def make_state():
    """A throwaway state dir with a ledger line and a journal the real writer made."""
    directory = tempfile.mkdtemp(prefix="realtime-ws-")
    with open(os.path.join(directory, "harness-ledger.jsonl"), "w", encoding="utf-8") as fh:
        fh.write('{"outcome": "green"}\n')
    env = dict(os.environ)
    env["HARNESS_DB_STATE_DIR"] = directory
    import subprocess
    subprocess.run([sys.executable, str(ROOT / "scripts" / "harness-db.py"),
                    "--db", os.path.join(directory, "harness.db"), "init"],
                   capture_output=True, text=True, check=True, env=env)
    return directory


def touch(path):
    """Move `(mtime_ns, size)` past FS granularity - the same change the watcher sees."""
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))


if __name__ == "__main__":
    unittest.main(verbosity=2)
