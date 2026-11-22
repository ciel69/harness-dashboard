"""`app/realtime/ws.py` - the same stream over a WebSocket, RFC 6455 by hand (realtime task 6).

`GET /api/events` already carries the protocol (`protocol.py`) over SSE
(`sse.py`); this module is the second transport for the same one envelope and
adds no dependency: the standard library has no WebSocket server, and the whole
framing is small enough to own rather than to borrow. `accept_key` and
`handshake_response` build the `101` (a refusal is `None`, never a guess - the
caller answers `400`, so a half-accepted socket never waits for frames that
cannot parse); `Connection` owns frame reading and writing, masking,
fragmentation and the control conversation, so none of that reaches the loop
that frames envelopes (`recv` answers `(opcode, payload)` and the ping/pong/close
talk has already happened).

**Bounded before allocation.** A peer's header is a stranger's word, so neither
size it can claim is taken on it. `MAX_FRAME` (1 MiB) caps one frame's declared
payload; `MAX_MESSAGE` (8 MiB) caps the reassembled message across its
continuations. Either exceeded is a protocol error: `close(1009)` and a
`ConnectionError`, sent *before* the payload is read - a 2 GB claim costs the
peer a parse, not this process an allocation. The numbers are far above the
under-4 KB an envelope is (`design.md`, "the protocol") and exist only so a
client cannot choose this server's memory. Control frames keep the RFC's own
125-byte ceiling.

**A timeout is idle, a broken socket is broken.** `_read_exact` tells them
apart: a timeout while *waiting for the first byte* is idle - `recv` answers
`None` and the loop takes its next tick; a timeout once the frame started, a
reset, an abort or EOF mid-frame raises `ConnectionError` - never "no data",
which a loop would hold forever.

**One deadline per message.** `recv(timeout=...)` is a deadline for the *whole*
message, not a fresh timer per frame: continuations read the same remaining
budget (`_Deadline`), so a client that sends `fin=0` and then goes silent is
dropped at the deadline rather than hanging the reader thread.

**The envelope is not built here.** `protocol.py` assembles the dict and
`sse.py` frames it for a stream; this module turns the *same* dict into a
WebSocket text frame through `protocol.wire`, so SSE and socket clients parse
identical bytes (`design.md`, "transport is swappable").

**What the connection does not do.** It does not subscribe, tick, ping on a
timer or own a `reload`: `handlers/events.py` runs the `sse.hold` loop with
`send_text` in place of `sse.write`. This module knows a socket and nothing else.
"""
from __future__ import annotations

import base64
import hashlib
import socket
import struct
import threading
import time

# The GUID of RFC 6455 section 1.3. It is not a secret and not a key: it exists
# so a proxy that does not understand WebSocket cannot produce the accept value
# by accident.
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# The only protocol version this server speaks (RFC 6455 section 4.4).
VERSION = "13"

# Opcodes (RFC 6455 section 5.2). `CONTINUATION` carries the tail of a message
# whose `TEXT`/`BINARY` first frame already arrived.
CONTINUATION = 0x0
TEXT = 0x1
BINARY = 0x2
CLOSE = 0x8
PING = 0x9
PONG = 0xA

# The two opcodes a client may send in a message body; `CONTINUATION` frames a
# split one and the control frames are a fifth thing entirely.
_MESSAGE_OPCODES = (TEXT, BINARY)
_CONTROL_OPCODES = (CLOSE, PING, PONG)

# "Normal closure" (RFC 6455 7.4.1): what `close()` sends when the caller names none.
NORMAL = 1000

# "Message too big" (RFC 6455 7.4.1): the answer to a frame or message over a limit.
TOO_BIG = 1009

# One frame's declared payload may not exceed this, one whole message (frame
# plus continuations) may not exceed `MAX_MESSAGE`; both are far above an
# envelope and the header is checked before a payload byte is read.
MAX_FRAME = 1024 * 1024
MAX_MESSAGE = 8 * 1024 * 1024

# How much one `recv` asks of the socket: 64 KB keeps a large frame to a handful.
CHUNK = 65536

# The status line and the two headers that make the 101 (RFC 6455 section 4.1).
# No `Sec-WebSocket-Protocol`: this server speaks no subprotocol, and naming one
# the client did not offer is a handshake it must reject.
_101 = (b"HTTP/1.1 101 Switching Protocols\r\n"
        b"Upgrade: websocket\r\n"
        b"Connection: Upgrade\r\n")


class _Timeout(Exception):
    """The wait for the first byte of a frame expired - the caller's idle case."""


class _Deadline:
    """One message's remaining budget, shared by every frame of the message."""

    __slots__ = ("at",)

    def __init__(self, timeout=None):
        self.at = None if timeout is None else time.monotonic() + float(timeout)

    def remaining(self):
        """Seconds left, or `None` when there is no deadline."""
        if self.at is None:
            return None
        return max(0.0, self.at - time.monotonic())


def accept_key(client_key):
    """`Sec-WebSocket-Accept`: base64 of SHA-1 over key+GUID (RFC 6455 1.3).

    The key is already base64; the digest is over the key's *text* with the
    GUID appended, not over its decoded bytes.
    """
    digest = hashlib.sha1((client_key + GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _header(headers, name):
    """One request header by case-insensitive name, or `None`.

    Accepts anything with `get` (`http.client.HTTPMessage`), falling back to a
    case-folded walk so a plain dict reads the same.
    """
    value = headers.get(name)
    if value is not None:
        return value
    lowered = name.lower()
    for key in getattr(headers, "keys", lambda: ())():
        if str(key).lower() == lowered:
            return headers[key]
    return None


def _has_token(value, token):
    """True when a comma-separated header value carries `token` (any case)."""
    if not value:
        return False
    return token.lower() in {part.strip().lower() for part in str(value).split(",")}


def handshake_response(headers):
    """The bytes of the `101` answer, or `None` when `headers` is not an upgrade.

    Valid (RFC 6455 4.2.1): `Upgrade: websocket`, `Connection` naming
    `Upgrade`, a `Sec-WebSocket-Key`, and `Sec-WebSocket-Version: 13`. Anything
    else is `None`, and the caller answers `400` rather than opening a socket it
    cannot frame.
    """
    if not _has_token(_header(headers, "Upgrade"), "websocket"):
        return None
    if not _has_token(_header(headers, "Connection"), "upgrade"):
        return None
    if _header(headers, "Sec-WebSocket-Version") != VERSION:
        return None
    key = _header(headers, "Sec-WebSocket-Key")
    if not key:
        return None
    return (_101
            + b"Sec-WebSocket-Accept: " + accept_key(key.strip()).encode("ascii")
            + b"\r\n\r\n")


def _mask(data, key):
    """`data` XOR `key` - the masking operation, applied the same way both ways."""
    if not data:
        return b""
    repeated = bytes(key) * (len(data) // len(key) + 1)
    return bytes(byte ^ mask for byte, mask in zip(data, repeated))


def _server_frame(opcode, payload):
    """One unmasked server frame with the right length form (section 5.2)."""
    length = len(payload)
    first = 0x80 | opcode            # FIN: a server message is one frame
    if length <= 125:
        return bytes((first, length)) + payload
    if length <= 0xFFFF:
        return bytes((first, 126)) + struct.pack("!H", length) + payload
    return bytes((first, 127)) + struct.pack("!Q", length) + payload


class Connection:
    """One upgraded socket: server frames out, client frames in, RFC applied.

    `recv` answers a message, never a control frame: a `ping` is answered with
    its payload, a `close` is echoed once and ends the loop, a fragmented message
    is reassembled first. An unmasked client frame is a protocol error
    (`ConnectionError`) - RFC 6455 5.1 makes the mask a rule.

    Reads and sends may run on different threads (`handlers/events.py` reads in
    a reader thread while the loop writes), so both hold one lock around
    `sendall`: interleaved sends would put half a frame on the wire.
    """

    def __init__(self, sock, chunk=CHUNK):
        self.sock = sock
        self.chunk = chunk
        self.closed = False           # a close was sent or received
        self.close_code = None        # the code that went out first
        self._send_lock = threading.Lock()

    # -- writing ------------------------------------------------------------ #

    def send_text(self, text):
        """One text frame from `text` (a `str`, UTF-8 on the wire)."""
        body = text.encode("utf-8") if isinstance(text, str) else text
        return self.send_bytes(body, TEXT)

    def send_bytes(self, data, opcode=BINARY):
        """One frame of `opcode`; `False` on a broken socket (unmasked, always FIN)."""
        if self.closed:
            return False
        body = _server_frame(opcode, bytes(data))
        with self._send_lock:
            try:
                self.sock.sendall(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                self.closed = True
                return False
        return True

    def close(self, code=NORMAL, payload=b""):
        """Send one close frame with `code`, then close the socket (idempotent).

        The write side is shut down first: closing with a peer's unread bytes
        still queued sends a reset instead of the frame, and the frame is the
        point.
        """
        if not self.closed:
            self.closed = True
            self.close_code = code
            body = struct.pack("!H", int(code)) + bytes(payload or b"")
            with self._send_lock:
                try:
                    self.sock.sendall(_server_frame(CLOSE, body))
                    self.sock.shutdown(socket.SHUT_WR)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
        try:
            self.sock.close()
        except OSError:
            pass

    # -- reading ------------------------------------------------------------ #

    def recv(self, timeout=None):
        """The next message as `(opcode, payload)`, `None` when idle.

        `(TEXT|BINARY, bytes)` for a whole message, `(CLOSE, payload)` for a
        client close (a clean end, never an exception); `PING`/`PONG` are
        answered inside the read and never surface. `None` is the wait expiring
        before any frame ("idle", as with the bus). A broken socket - reset,
        abort, EOF, or a message unfinished at `timeout` (the deadline for the
        *whole* message) - raises `ConnectionError`, never a quiet `None`.
        """
        deadline = _Deadline(timeout)
        first = self._read_frame(deadline)
        if first is None:
            return None
        return self._message(*first, deadline=deadline)

    def _message(self, fin, opcode, payload, deadline=None):
        """One whole message from a first frame: fragments joined, control answered."""
        deadline = deadline or _Deadline()
        if opcode in _CONTROL_OPCODES:
            return self._skip_control(fin, opcode, payload, deadline)
        if opcode not in _MESSAGE_OPCODES:
            raise ConnectionError("unknown opcode 0x%X" % opcode)
        kind = opcode
        body = payload
        if len(body) > MAX_MESSAGE:
            self._too_big("message over %d bytes" % MAX_MESSAGE)
        while not fin:
            # The continuations read against `recv`'s deadline, so a first
            # frame without FIN and then silence ends there, not never.
            nxt = self._read_frame(deadline)
            if nxt is None:
                raise ConnectionError("connection ended inside a fragmented message")
            frame_fin, opcode, payload = nxt
            if opcode in _CONTROL_OPCODES:
                # A control frame may interleave with fragments; its FIN is not
                # the message's, so it is answered and the join continues.
                answer = self._control(opcode, frame_fin, payload)
                if answer is not None:
                    return answer
                continue
            if opcode != CONTINUATION:
                raise ConnectionError("interleaved opcode 0x%X inside a fragmented "
                                      "message" % opcode)
            if len(body) + len(payload) > MAX_MESSAGE:
                self._too_big("message over %d bytes" % MAX_MESSAGE)
            body += payload
            fin = frame_fin
        return kind, body

    def _skip_control(self, fin, opcode, payload, deadline):
        """Answer a control frame and keep reading until a message or a close."""
        while True:
            answer = self._control(opcode, fin, payload)
            if answer is not None:
                return answer
            nxt = self._read_frame(deadline)
            if nxt is None:
                return None
            fin, opcode, payload = nxt
            if opcode not in _CONTROL_OPCODES:
                return self._message(fin, opcode, payload, deadline)

    def _control(self, opcode, fin, payload):
        """Answer one control frame: `None` to keep reading, `(CLOSE, payload)` to end."""
        if not fin or len(payload) > 125:
            raise ConnectionError("a control frame may not be fragmented or long")
        if opcode == PING:
            self.send_bytes(payload, PONG)      # transparent: the caller never sees it
            return None
        if opcode == PONG:
            return None                          # a reply to a ping nobody sent
        # CLOSE: echo the code once and let the caller's loop end on the frame.
        code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else NORMAL
        if not self.closed:
            self.closed = True
            self.close_code = code
            with self._send_lock:
                try:
                    self.sock.sendall(_server_frame(CLOSE, payload[:2]))
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
        return CLOSE, payload

    def _too_big(self, reason):
        """Refuse the frame or message: `close(1009)`, then raise `ConnectionError`."""
        self.close(code=TOO_BIG, payload=reason.encode("utf-8")[:123])
        raise ConnectionError(reason + " (RFC 6455 1009)")

    def _read_frame(self, deadline):
        """`(fin, opcode, payload)` for one unmasked frame, or `None` on idle.

        Only a timeout before the first byte is `None`; a reset, an abort or EOF
        is `ConnectionError` from `_read_exact`. Over-`MAX_FRAME` is refused
        *before* the payload is read, so a header claim never allocates.
        """
        self.sock.settimeout(deadline.remaining())
        try:
            head = self._read_exact(2)
        except _Timeout:
            return None
        first, second = head[0], head[1]
        fin = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._read_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._read_exact(8))[0]
        if not masked:
            raise ConnectionError("a client frame must be masked (RFC 6455 5.1)")
        # Before the payload: a header claim must not become an allocation. A
        # control frame is also under the RFC's 125-byte ceiling, so one check
        # covers both.
        if length > MAX_FRAME:
            self._too_big("frame over %d bytes" % MAX_FRAME)
        key = self._read_exact(4)
        return fin, opcode, _mask(self._read_exact(length), key)

    def _read_exact(self, count):
        """Exactly `count` bytes; a timeout before the first byte is `_Timeout`.

        A timeout with no byte yet is idle (`_Timeout`); a timeout after the read
        started, a reset, an abort or EOF is a broken connection and raises
        `ConnectionError` - never a quiet `None`.
        """
        pieces = []
        left = count
        while left:
            try:
                piece = self.sock.recv(min(left, self.chunk))
            except socket.timeout as exc:
                if not pieces:
                    raise _Timeout() from exc
                raise ConnectionError("connection stalled mid-frame") from exc
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as exc:
                raise ConnectionError("connection broken mid-frame") from exc
            except OSError as exc:
                raise ConnectionError("connection broken mid-frame: %s" % exc) from exc
            if not piece:
                raise ConnectionError("connection ended with %d byte(s) unread" % left)
            pieces.append(piece)
            left -= len(piece)
        return b"".join(pieces)
