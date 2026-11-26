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

Round two (rt-6) adds the transport's limits and its read side, one test each:

11. a frame whose declared length exceeds `MAX_FRAME` is refused with a `1009`
    close *without* the payload being read;
12. three continuation frames that together exceed `MAX_MESSAGE` are refused;
13. a first frame with `fin=0` and then silence ends at the message deadline
    rather than hanging the reader;
14. an idle socket (a timeout before any byte) answers `None`; a closed peer
    raises;
15. the endpoint answers a client `ping` with a `pong` carrying the same
    payload - over a real socket, not a unit stub;
16. `HEAD /api/events` with upgrade headers answers no `101`.

Round three splits the one read timeout into two, and each half gets its owner:

17. two header bytes and then silence is a `ConnectionError` out of `recv` -
    the first byte of a frame may time out, any later byte may not;
18. a `_Reader` over such a connection drops its subscriber and leaves no thread
    alive - the silent death the split timeout used to cause;
19. fragments 300 ms apart but inside the message deadline are reassembled
    intact, with a small `idle_timeout` and a generous `message_deadline`;
20. a message that outlives its deadline raises `ConnectionError`;
21. a 1 MiB frame dribbled in past the deadline is refused - the per-read
    recompute, not a per-frame one.

The socket that answers `/api/live` shares `Connection` with `/api/events`, and
two threads write it (the handler's writer and the reader answering a `pong`),
so one more owner test pins the rule that keeps those writes whole:

22. every write takes `_send_lock`: two threads sending a thousand frames each
    through one `Connection` without a single interleaved byte, and the `pong`
    a `recv` answers taking the same lock rather than writing around it.

The waits are short by construction: `recv` takes the two deadlines explicitly,
and every endpoint assertion reads with a deadline rather than sleeping.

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
from harness.app.handlers import events as handler_events  # noqa: E402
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
                answer = self.connection.recv(idle_timeout=5.0, message_deadline=30.0)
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
        answer = self.connection.recv(idle_timeout=5.0, message_deadline=30.0)
        self.assertEqual(answer, (ws.TEXT, b"masked payload"))

    def test_an_unmasked_client_frame_raises(self):
        """RFC 6455 section 5.1: an unmasked client frame is a protocol error."""
        self.send(ws.TEXT, b"unmasked", mask=None)
        with self.assertRaises(ConnectionError):
            self.connection.recv(idle_timeout=5.0, message_deadline=30.0)

    # -- 5. fragmentation --------------------------------------------------- #

    def test_a_message_split_over_three_frames_arrives_whole(self):
        """TEXT (not FIN), CONTINUATION, CONTINUATION (FIN) - one message out."""
        self.send(ws.TEXT, b"one ", fin=False)
        self.send(ws.CONTINUATION, b"two ", fin=False)
        self.send(ws.CONTINUATION, b"three", fin=True)
        self.assertEqual(self.connection.recv(idle_timeout=5.0, message_deadline=30.0), (ws.TEXT, b"one two three"))

    def test_a_ping_between_fragments_is_answered_and_the_message_continues(self):
        """A control frame may interleave with the fragments; it does not eat them."""
        self.send(ws.TEXT, b"half ", fin=False)
        self.send(ws.PING, b"mid")
        self.send(ws.CONTINUATION, b"and half", fin=True)
        # One `recv` drains the whole split message and answers the ping on the
        # way, so the pong is on the client's end by the time it returns.
        self.assertEqual(self.connection.recv(idle_timeout=5.0, message_deadline=30.0),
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
        self.assertEqual(self.connection.recv(idle_timeout=5.0, message_deadline=30.0), (ws.TEXT, b"after"))
        opcode, payload = read_server_frame(self.client_end)
        self.assertEqual((opcode, payload), (ws.PONG, b"beat"))

    # -- 7. close is the clean end ------------------------------------------ #

    def test_a_received_close_is_echoed_with_its_code_and_ends_the_loop(self):
        """A close frame is answered with its code; `recv` answers it, never raises."""
        self.send(ws.CLOSE, struct.pack("!H", 1001) + b"bye")
        opcode, payload = self.connection.recv(idle_timeout=5.0, message_deadline=30.0)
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

    # -- 11. MAX_FRAME is refused before the payload is read ---------------- #

    def test_a_frame_over_max_frame_is_refused_without_reading_it(self):
        """A header claiming more than `MAX_FRAME` is a `1009` close, unread.

        The header promises `MAX_FRAME + 1` bytes; the payload is never sent, so
        a server that read it would block waiting for bytes that never come.
        `recv` returning without that block is the proof it refused first.
        """
        claimed = ws.MAX_FRAME + 1
        head = bytes((0x80 | ws.TEXT, 0x80 | 127)) + struct.pack("!Q", claimed)
        self.client_end.sendall(head + b"\x01\x02\x03\x04")     # header, no body
        with self.assertRaises(ConnectionError):
            self.connection.recv(idle_timeout=2.0, message_deadline=30.0)
        opcode, payload = read_server_frame(self.client_end)
        self.assertEqual(opcode, ws.CLOSE)
        self.assertEqual(struct.unpack("!H", payload[:2])[0], 1009)

    # -- 12. MAX_MESSAGE caps the reassembled message ----------------------- #

    def test_three_frames_over_max_message_are_refused(self):
        """Continuations summing over `MAX_MESSAGE` are a `1009` close.

        Each frame is under `MAX_FRAME` (the reassembled ceiling is the one
        crossed), so the refusal has to happen on reassembly rather than on a
        header. The frames go in from a writer thread and the reader refuses
        early: the sender is told when the socket closes under it.
        """
        chunk = min(ws.MAX_FRAME // 2, 512 * 1024)
        filler = b"x" * chunk
        needed = ws.MAX_MESSAGE // chunk + 2       # enough to pass the ceiling

        def send_all():
            try:
                self.send(ws.TEXT, filler, fin=False)
                for _ in range(needed):
                    self.send(ws.CONTINUATION, filler, fin=False)
                self.send(ws.CONTINUATION, b"tail", fin=True)
            except OSError:
                pass                               # the server refused and closed

        writer = threading.Thread(target=send_all, daemon=True)
        writer.start()
        with self.assertRaises(ConnectionError):
            self.connection.recv(idle_timeout=10.0, message_deadline=30.0)
        writer.join(timeout=10)
        self.assertEqual(self.connection.close_code, 1009, "no 1009 was sent")

    # -- 13. one deadline for the whole message ----------------------------- #

    def test_a_fin_zero_frame_then_silence_ends_at_the_deadline(self):
        """`fin=0` and nothing else ends `recv` at its message deadline, not never."""
        self.send(ws.TEXT, b"start", fin=False)   # and then the client goes silent
        started = time.monotonic()
        with self.assertRaises(ConnectionError):
            self.connection.recv(idle_timeout=5.0, message_deadline=0.3)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 3.0, "the reader did not honour the deadline")
        self.assertGreaterEqual(elapsed, 0.2, "the deadline fired too early")

    def test_an_idle_socket_is_none_and_a_closed_one_raises(self):
        """`_read_exact`: a timeout before any byte is idle; a closed peer raises.

        These are the two halves of the distinction the transport depends on -
        an idle stream must not look like a dead one, and a dead one must not
        look idle.
        """
        # Nothing sent: the wait expires with no byte at all -> idle.
        self.assertIsNone(self.connection.recv(idle_timeout=0.2))
        # The peer goes away: the wait for the first byte is a broken socket.
        self.client_end.close()
        with self.assertRaises(ConnectionError):
            self.connection.recv(idle_timeout=2.0)

    # -- 17/20. the first byte may time out, a started frame may not -------- #

    def test_two_header_bytes_then_silence_is_a_broken_connection(self):
        """A frame that stops after its first two bytes is dead, not idle.

        The first byte may time out - that is an idle stream - but a frame the
        client has begun and abandoned is half-open, so `recv` must raise, not
        answer `None` (which a loop would re-read forever, leaving the
        subscriber in the bus and the writer sending into nothing). The message
        deadline is short so the test costs a fraction of a second.
        """
        self.client_end.sendall(bytes((0x81, 0x80)))   # a TEXT frame's two header bytes
        with self.assertRaises(ConnectionError):
            self.connection.recv(idle_timeout=5.0, message_deadline=0.3)

    def test_a_message_that_outlives_its_deadline_raises(self):
        """The deadline is absolute: a `fin=0` start and no continuation is a drop."""
        self.send(ws.TEXT, b"start", fin=False)          # the message never finishes
        started = time.monotonic()
        with self.assertRaises(ConnectionError):
            self.connection.recv(idle_timeout=5.0, message_deadline=0.3)
        self.assertLess(time.monotonic() - started, 3.0)

    # -- 19. a slow message inside the deadline still arrives whole --------- #

    def test_fragments_inside_the_deadline_are_reassembled_though_slow(self):
        """Idle timeout 0.1 s, deadline 5 s, fragments 0.3 s apart: one message.

        The reader polls every `sse.POLL_SECONDS`, so a message whose parts take
        a third of a second cannot be judged by the poll - it must be judged by
        the message deadline. This is the live client the old single number
        disconnected for network jitter alone.
        """
        def deliver():
            self.send(ws.TEXT, b"one ", fin=False)
            time.sleep(0.3)
            self.send(ws.CONTINUATION, b"two ", fin=False)
            time.sleep(0.3)
            self.send(ws.CONTINUATION, b"three", fin=True)

        sender = threading.Thread(target=deliver, daemon=True)
        sender.start()
        answer = self.connection.recv(idle_timeout=0.1, message_deadline=5.0)
        sender.join(timeout=5)
        self.assertEqual(answer, (ws.TEXT, b"one two three"))

    # -- 22. a timeout past the first header byte is a disconnect ----------- #

    def test_a_timeout_after_the_first_header_byte_is_a_disconnect(self):
        """One header byte, then silence: the frame has begun, so it is not idle.

        `_read_exact(started=False)` answers idle by raising `_Timeout`; reading
        the second header byte without `started` therefore reported "nothing to
        read" for a client that died mid-header, and `_Timeout` is not a
        `ConnectionError`, so `_Reader` died without dropping its subscriber.
        """
        self.client_end.sendall(bytes((0x80 | ws.TEXT,)))
        started = time.monotonic()
        with self.assertRaises(ConnectionError):
            self.connection.recv(idle_timeout=5.0, message_deadline=0.3)
        self.assertLess(time.monotonic() - started, 3.0)

    def test_a_control_frame_then_silence_is_idle_not_a_disconnect(self):
        """A ping is a whole message; the wait for the next one may simply expire.

        The opposite error: after answering a control frame the connection is
        between messages, so an expiring idle wait is `None`. Turning every
        timeout into a disconnect would kill a client that only pings.
        """
        self.send(ws.PING, b"")
        answer = self.connection.recv(idle_timeout=0.2, message_deadline=5.0)
        self.assertIsNone(answer, "an idle wait after a control frame is not an error")

    # -- 21. the deadline holds *inside* a frame ---------------------------- #

    def test_a_frame_dribbled_past_the_deadline_is_refused(self):
        """A 1 MiB frame dribbled in ends at the deadline, not at its last byte.

        `settimeout` once per frame would let the payload arrive for as long as
        the socket's own timeout allows on every read; the remaining budget is
        recomputed before each read, so the frame is refused at the deadline
        even though every individual read arrived in time.
        """
        length = ws.MAX_FRAME
        head = (bytes((0x80 | ws.BINARY, 0x80 | 127)) + struct.pack("!Q", length)
                + b"\x01\x02\x03\x04")
        self.client_end.sendall(head + b"pad\x00")        # head, then some payload

        def dribble():
            # A chunk each 50 ms: every read succeeds well inside any one read's
            # timeout, but the whole frame outlives a 0.4 s deadline for minutes.
            try:
                for _ in range(200):
                    self.client_end.sendall(b"pad\x00" * 128)
                    time.sleep(0.05)
            except OSError:
                pass                                   # the server gave up

        sender = threading.Thread(target=dribble, daemon=True)
        sender.start()
        started = time.monotonic()
        with self.assertRaises(ConnectionError):
            self.connection.recv(idle_timeout=5.0, message_deadline=0.4)
        self.assertLess(time.monotonic() - started, 3.0,
                        "the per-read recompute did not hold")
        sender.join(timeout=5)

    # -- 23. a write is not bounded by the read timeout --------------------- #

    def test_the_write_deadline_bounds_sendall_and_survives_a_later_read_timeout(self):
        """`sendall` is bounded by `WRITE_TIMEOUT` on its own descriptor.

        `recv` moves the read timeout on `Connection.sock` before every read; the
        write half is a separate descriptor (`sock.dup()`) whose 10 s deadline is
        what bounds a send. A read timeout therefore cannot become a write
        deadline, and a `sendall` that fails on it answers `False` instead of
        reporting a half-written frame as sent.
        """
        self.assertIsNone(self.connection.recv(idle_timeout=0.05))  # moves the read timeout
        self.assertLess(self.connection.sock.gettimeout(), 1.0,
                        "the read timeout did not move")
        self.assertIsNot(self.connection._wsock, self.connection.sock,
                         "the write half shares the read descriptor")
        self.assertEqual(self.connection._wsock.gettimeout(), ws.WRITE_TIMEOUT)
        # A write after the peer left is a broken connection, and it says so.
        self.client_end.close()
        for _ in range(4):
            if not self.connection.send_bytes(b"x" * 4096):
                return
            time.sleep(0.02)
        self.assertTrue(self.connection.closed, "a dead peer never failed the write")


class WriteLockTests(unittest.TestCase):
    """22. Every write of one connection takes the send lock.

    Two threads write the same socket on `/api/live`: the handler's writer sends
    block frames, and the reader thread answers a `pong` inside `recv`. A write
    that bypasses `_send_lock` interleaves with the other and puts half of each
    frame on the wire, which no peer can parse.
    """

    def setUp(self):
        self.server_end, self.client_end = socket.socketpair()
        self.connection = ws.Connection(self.server_end)

    def tearDown(self):
        self.connection.close()
        try:
            self.client_end.close()
        except OSError:
            pass

    def test_two_threads_writes_never_interleave(self):
        """1000 frames from each of two threads arrive as 2000 whole frames."""
        rounds, per = 1000, 200
        sent = []
        errors = []

        def writer(tag):
            try:
                for index in range(rounds):
                    sent.append(self.connection.send_bytes(
                        b"%s:%05d" % (tag, index)))
            except Exception as exc:          # noqa: BLE001 - a failure is the assertion
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(tag,), daemon=True)
                   for tag in (b"A", b"B")]
        for thread in threads:
            thread.start()
        received = []
        deadline = time.time() + 10
        while len(received) < 2 * rounds and time.time() < deadline:
            opcode, payload = read_server_frame(self.client_end)
            self.assertEqual(opcode, ws.BINARY)
            received.append(payload)
        for thread in threads:
            thread.join(timeout=10)
        self.assertFalse(errors, errors)
        self.assertEqual(len(received), 2 * rounds, "a frame was lost")
        # Every frame is exactly one `tag:index` token: an interleave would
        # splice two of them together or truncate one.
        self.assertEqual(len({len(one) for one in received}), 1,
                         "a frame's length varied: frames interleaved")
        for one in received:
            tag, _, index = one.partition(b":")
            self.assertEqual(tag, one[:1])
            self.assertEqual(len(index), 5, one)

    def test_a_pong_answered_inside_recv_takes_the_send_lock(self):
        """A ping answered by the reader waits for a write already in flight.

        The lock is held by the test's own thread when a ping arrives; `recv`
        must block on it (the pong cannot be sent around it) and answer once it
        is released. A write that bypassed the lock would land immediately.
        """
        self.client_end.sendall(client_frame(ws.PING, b"probe"))
        self.connection._send_lock.acquire()
        try:
            reader = threading.Thread(
                target=lambda: self.connection.recv(idle_timeout=5.0,
                                                    message_deadline=5.0),
                name="pong-holder", daemon=True)
            reader.start()
            time.sleep(0.2)                   # let the reader reach the ping
            self.client_end.settimeout(0.2)
            with self.assertRaises(socket.timeout,
                                   msg="a pong bypassed the send lock"):
                read_server_frame(self.client_end)
        finally:
            self.connection._send_lock.release()
            self.client_end.settimeout(5.0)
        opcode, payload = read_server_frame(self.client_end)
        self.assertEqual((opcode, payload), (ws.PONG, b"probe"))
        reader.join(timeout=5)
        self.assertFalse(reader.is_alive())


class CloseOnceTests(unittest.TestCase):
    """`close` is idempotent: one frame and one close per descriptor, whoever calls."""

    def setUp(self):
        self.server_end, self.client_end = socket.socketpair()
        self.connection = ws.Connection(self.server_end)

    def tearDown(self):
        self.connection.close()
        try:
            self.client_end.close()
        except OSError:
            pass

    def test_a_second_close_sends_no_second_frame_and_shuts_nothing_again(self):
        """Three closers, one close frame on the wire and one `_shut`."""
        shuts = []
        original = type(self.connection)._shut
        self.connection._shut = lambda: shuts.append(True) or original(self.connection)
        self.connection.close(code=1000)
        self.assertEqual(shuts, [True], "_shut did not run exactly once")
        opcode, payload = read_server_frame(self.client_end, timeout=2.0)
        self.assertEqual(opcode, ws.CLOSE)
        self.assertEqual(struct.unpack("!H", payload[:2])[0], 1000)
        # The later closers find a closed connection: no frame, no second `_shut`.
        self.connection.close(code=1001)
        self.connection.close()
        self.assertEqual(shuts, [True], "_shut ran %d times" % len(shuts))
        self.assertTrue(self.connection._closed)


class ReaderJoinTests(unittest.TestCase):
    """`LiveReader` drops its session exactly once on every exit path."""

    def test_every_exit_path_leaves_the_session_dropped_once(self):
        """A broken socket, a client close and a halt all end in one `drop`."""
        from harness.app.handlers import live as live_mod

        for reason in ("broken", "close", "halt"):
            with self.subTest(reason=reason):
                server_end, client_end = socket.socketpair()
                hub = _CountingHub()
                session = hub.open("t")
                connection = ws.Connection(server_end)
                reader = live_mod.LiveReader(connection, hub, session, _NoBlocks())
                reader.start()
                if reason == "broken":
                    client_end.close()            # the peer goes away mid-read
                elif reason == "close":
                    client_end.sendall(client_frame(ws.CLOSE, struct.pack("!H", 1000)))
                else:
                    reader.stop()                 # the writer ended first
                    connection.close()
                reader.join(2.0)
                self.assertFalse(reader.is_alive(), "the reader never returned")
                self.assertEqual(hub.drops, 1, "the session was dropped %d times"
                                 % hub.drops)
                connection.close()
                try:
                    client_end.close()
                except OSError:
                    pass


class _CountingHub:
    """The two hub calls a reader makes, counted."""

    def __init__(self):
        self.drops = 0
        self._sessions = {}

    def open(self, label=""):
        session = _Session("s1")
        self._sessions[session.sid] = session
        return session

    def drop(self, session):
        if session.sid in self._sessions:
            self.drops += 1
            del self._sessions[session.sid]
        session.gone = True

    def unsubscribe(self, session, refs):
        pass


class _Session:
    """The session surface a reader touches: `sid`, `gone`, `say`."""

    def __init__(self, sid):
        self.sid, self.gone, self.said = sid, False, []

    def say(self, frame):
        self.said.append(frame)


class _NoBlocks:
    """A block runtime the reader never needs (it only subscribes/unsubscribes)."""

    def has(self, block_id):
        return False

    def want(self, block_id):
        pass


class ReaderTests(unittest.TestCase):

    def test_a_reader_over_a_stalled_frame_drops_its_subscriber(self):
        """A frame of two header bytes and then silence ends the reader, not the bus.

        This is the failure the split timeout exists to prevent: a `_Timeout`
        escaping `recv` would kill the thread silently, the subscriber would stay
        in the bus and the writer would keep sending to a peer that is gone.
        """
        server_end, client_end = socket.socketpair()
        bus = Bus()
        connection = ws.Connection(server_end)
        subscriber = bus.subscribe(label="ws-stalled")
        reader = handler_events._Reader(connection, bus, subscriber, message_deadline=0.3)
        try:
            reader.start()
            client_end.sendall(bytes((0x81, 0x80)))   # a TEXT frame's header, no more
            self.assertEqual(bus.count(), 1)
            deadline = time.time() + 5
            while bus.count() and time.time() < deadline:
                time.sleep(0.02)
            self.assertEqual(bus.count(), 0, "the reader left its subscriber in the bus")
            reader.join(timeout=5)
            self.assertFalse(reader.is_alive(), "the reader thread never returned")
        finally:
            connection.close()
            try:
                client_end.close()
            except OSError:
                pass
            bus.close()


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

    # -- 15. the endpoint reads the client: a ping is answered -------------- #

    def test_the_endpoint_answers_a_client_ping_with_its_payload(self):
        """A client `ping` sent to the live socket comes back as a `pong`.

        This is the reader thread doing its job over a real socket: without it
        the frame would sit unread until the connection died, and a browser's
        liveness probe would never be answered.
        """
        sock, head = self.upgrade()
        self.assertTrue(head.startswith(b"HTTP/1.1 101 "), head)
        self._frame(sock)                                    # hello
        sock.sendall(client_frame(ws.PING, b"probe"))
        payload = b""
        deadline = time.time() + 10
        while time.time() < deadline:
            opcode, body = self._frame(sock)
            if opcode == ws.PONG and body == b"probe":
                payload = body
                break
        self.assertEqual(payload, b"probe", "a client ping was never answered")

    def test_a_client_close_ends_the_stream_and_drops_the_subscriber(self):
        """A `close` frame is echoed and the subscriber leaves the bus."""
        sock, _ = self.upgrade()
        self._frame(sock)                                    # hello
        before = self.bus.count()
        self.assertGreaterEqual(before, 1, "the upgrade did not subscribe")
        sock.sendall(client_frame(ws.CLOSE, struct.pack("!H", 1000)))
        deadline = time.time() + 10
        while time.time() < deadline and self.bus.count() >= before:
            time.sleep(0.05)
        self.assertEqual(self.bus.count(), before - 1, "the close left a subscriber")

    # -- 16. a HEAD never gets a 101 ---------------------------------------- #

    def test_head_with_upgrade_headers_answers_no_101(self):
        """`HEAD /api/events` with upgrade headers answers SSE headers, no `101`."""
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.sockets.append(sock)
        sock.sendall(
            b"HEAD /api/events HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Key: " + RFC_KEY.encode() + b"\r\n"
            b"Sec-WebSocket-Version: 13\r\n\r\n")
        head = b""
        while b"\r\n\r\n" not in head:
            piece = sock.recv(65536)
            if not piece:
                break
            head += piece
        status = head.split(b"\r\n", 1)[0]
        self.assertNotIn(b"101", status, "a HEAD was answered with 101")
        self.assertEqual(int(status.split()[1]), 200, status)
        self.assertIn(b"Content-Type: text/event-stream", head)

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
