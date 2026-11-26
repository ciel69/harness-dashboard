"""`app/realtime/ws.py` - a WebSocket, RFC 6455 by hand (realtime task 6).

`accept_key`/`handshake_response` build the `101` (a refusal is `None`, never a
guess); `Connection` owns framing, masking, fragmentation and the control talk,
so `recv` answers `(opcode, payload)` and the ping/pong/close conversation has
already happened.

**Bounded before allocation.** `MAX_FRAME` (1 MiB) caps one frame's declared
payload, `MAX_MESSAGE` (8 MiB) the reassembled message; either exceeded is
`close(1009)` and a `ConnectionError`, sent *before* the payload is read.

**Two waits.** `recv(idle_timeout, message_deadline)`: `idle_timeout` bounds the
wait for the first byte (expiring there is idle, `None`), `message_deadline`
bounds a message from that first byte onward (expiring inside it is a
`ConnectionError`). The budget is re-read before each read.

**Writing is not reading.** `__init__` writes through `self._wsock` - `sock.dup()`
with its own `WRITE_TIMEOUT`, because `recv` keeps moving the read `settimeout`,
and that timeout must not bound `sendall`. A double with no `dup` writes as itself.

**Every write takes the send lock.** One place puts a server frame on the wire:
`_write`, under `_send_lock`; `send_bytes`, `ping` and the `pong` that `recv`
answers use it, and `close` and its echo write inside their own locked section.
A reader answering a `pong` and a writer sending a block never interleave frames,
and `close` is idempotent: one frame, one close per descriptor (see `_shut`).
"""
from __future__ import annotations

import base64
import hashlib
import socket
import struct
import threading
import time

# The GUID of RFC 6455 section 1.3: not a secret and not a key, but a value no
# non-WebSocket proxy produces by accident.
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# The only protocol version this server speaks (RFC 6455 section 4.4).
VERSION = "13"

# Opcodes (RFC 6455 section 5.2); `CONTINUATION` carries the tail of a message.
CONTINUATION = 0x0
TEXT = 0x1
BINARY = 0x2
CLOSE = 0x8
PING = 0x9
PONG = 0xA

# The two opcodes a client may send in a message body, and the three controls.
_MESSAGE_OPCODES = (TEXT, BINARY)
_CONTROL_OPCODES = (CLOSE, PING, PONG)

# "Normal closure" (RFC 6455 7.4.1): what `close()` sends when the caller names none.
NORMAL = 1000

# "Message too big" (RFC 6455 7.4.1): the answer to a frame or message over a limit.
TOO_BIG = 1009

# One frame's payload may not exceed this, one whole message (frame plus
# continuations) may not exceed `MAX_MESSAGE`; the header is checked first.
MAX_FRAME = 1024 * 1024
MAX_MESSAGE = 8 * 1024 * 1024

# How much one `recv` asks of the socket (64 KB keeps a frame to a handful of
# reads), and how long one `sendall` may take before the peer is abandoned.
CHUNK = 65536
WRITE_TIMEOUT = 10.0

# The status line and the two headers that make the 101 (RFC 6455 section 4.1).
# No `Sec-WebSocket-Protocol`: this server speaks no subprotocol.
_101 = (b"HTTP/1.1 101 Switching Protocols\r\n"
        b"Upgrade: websocket\r\n"
        b"Connection: Upgrade\r\n")


class _Timeout(Exception):
    """The wait for the first byte of a frame expired - the caller's idle case."""


class _Deadline:
    """One message's remaining budget, shared by every frame of the message.

    A socket timeout of exactly 0 means *non-blocking* to `settimeout`; the
    floor keeps an expired deadline a `socket.timeout`, not a spinning read.
    """

    __slots__ = ("at",)
    FLOOR = 0.001

    def __init__(self, timeout=None):
        self.at = None if timeout is None else time.monotonic() + float(timeout)

    def remaining(self):
        """Seconds left, or `None` when there is no deadline."""
        return None if self.at is None else max(self.FLOOR, self.at - time.monotonic())


def accept_key(client_key):
    """`Sec-WebSocket-Accept`: base64 of SHA-1 over key+GUID (RFC 6455 1.3).

    The key is already base64; the digest is over the key's *text* plus the GUID.
    """
    digest = hashlib.sha1((client_key + GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _header(headers, name):
    """One request header by a case-insensitive name, or `None`.

    Accepts anything with `get` (`http.client.HTTPMessage`), with a case-folded
    walk as the fallback so a plain dict reads the same.
    """
    value = headers.get(name)
    if value is None:
        lowered = name.lower()
        for key in getattr(headers, "keys", lambda: ())():
            if str(key).lower() == lowered:
                return headers[key]
    return value


def _has_token(value, token):
    """True when a comma-separated header value carries `token` (any case)."""
    if not value:
        return False
    return token.lower() in {part.strip().lower() for part in str(value).split(",")}


def handshake_response(headers):
    """The bytes of the `101` answer, or `None` when `headers` is not an upgrade.

    Valid (RFC 6455 4.2.1): `Upgrade: websocket`, `Connection: Upgrade`, a
    `Sec-WebSocket-Key` and `Sec-WebSocket-Version: 13`. Anything else is `None`.
    """
    checks = ((_header(headers, "Upgrade"), "websocket"),
              (_header(headers, "Connection"), "upgrade"))
    if not all(_has_token(value, token) for value, token in checks):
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
    length, first = len(payload), 0x80 | opcode        # FIN: one frame per message
    if length <= 125:
        return bytes((first, length)) + payload
    if length <= 0xFFFF:
        return bytes((first, 126)) + struct.pack("!H", length) + payload
    return bytes((first, 127)) + struct.pack("!Q", length) + payload


class Connection:
    """One upgraded socket: server frames out, client frames in, RFC applied.

    `recv` answers a message, never a control frame: a `ping` is answered with
    its payload, a `close` is echoed once and ends the loop, fragments are
    reassembled first. An unmasked client frame is a `ConnectionError` (RFC 6455
    5.1). Reads and sends may run on different threads, so both hold one lock
    around `sendall`: interleaved sends would put half a frame on the wire.
    """

    def __init__(self, sock, chunk=CHUNK):
        self.sock = sock
        # The write half is its own descriptor: `recv` moves `sock`'s timeout on
        # every read, and that timeout would otherwise cut `sendall` mid-frame.
        self._wsock = sock.dup() if hasattr(sock, "dup") else sock
        try:
            self._wsock.settimeout(WRITE_TIMEOUT)
        except (OSError, ValueError, AttributeError):
            pass
        self.chunk, self.closed, self.close_code = chunk, False, None
        self._send_lock = threading.Lock()
        self._closed = False            # both descriptors gone; set by `_shut`

    # -- writing ------------------------------------------------------------ #

    def send_text(self, text):
        """One text frame from `text` (a `str`, UTF-8 on the wire)."""
        body = text.encode("utf-8") if isinstance(text, str) else text
        return self.send_bytes(body, TEXT)

    def send_bytes(self, data, opcode=BINARY):
        """One frame of `opcode`; `False` on a broken socket (unmasked, always FIN)."""
        return self._write(_server_frame(opcode, bytes(data)), alive=False)

    def _write(self, body, alive=False):
        """Put one whole frame on the wire under `_send_lock`: the only writer.

        `alive` is the closing frame the peer is owed after `closed` was set
        (`close`, the close echo); it goes inside the same locked section.
        """
        with self._send_lock:
            if self.closed and not alive:
                return False
            try:
                self._wsock.sendall(body)
                return True
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                self.closed = True
                return False

    def ping(self, payload=b""):
        """One PING control frame; `False` once the connection is gone."""
        return self.send_bytes(payload, PING)

    def close(self, code=NORMAL, payload=b""):
        """Send one close frame with `code`, then close both descriptors once.

        The frame and the shutdown run under `_send_lock` (the one write path);
        the write side goes down at once, because a close with the peer's bytes
        unread would reset instead of delivering the frame. Reader, writer and
        handler may each end it, but only the first sends a frame and shuts.
        """
        with self._send_lock:
            if self.closed or self._closed:
                return                  # already ended: no frame, no second shut
            self.closed, self.close_code = True, code
            body = struct.pack("!H", int(code)) + bytes(payload or b"")
            try:
                self._wsock.sendall(_server_frame(CLOSE, body))
                self._wsock.shutdown(socket.SHUT_WR)
            except OSError:
                pass                    # a dead socket is the normal end
        self._shut()

    def _shut(self):
        """Close each descriptor exactly once; `_closed` makes a repeat a no-op."""
        with self._send_lock:
            if self._closed:
                return
            self._closed, handles = True, (self._wsock, self.sock)
        for handle in {id(one): one for one in handles}.values():
            try:
                handle.close()
            except OSError:
                pass

    # -- reading ------------------------------------------------------------ #

    def recv(self, idle_timeout=None, message_deadline=None):
        """The next message as `(opcode, payload)`, `None` when idle.

        `(TEXT|BINARY, bytes)` for a whole message, `(CLOSE, payload)` for a
        client close; `PING`/`PONG` are answered inside and never surface.
        `idle_timeout` bounds the wait for the first byte (expiry is `None`);
        `message_deadline` bounds the message from that byte (`ConnectionError`).
        """
        deadline = _Deadline(message_deadline)
        try:
            # Only the first byte is an idle wait; after it `deadline` bounds.
            head = self._read_exact(1, _Deadline(idle_timeout))
        except _Timeout:
            return None
        try:
            body = head + self._read_exact(1, deadline, True)
            return self._message(*self._frame_from(body, deadline), deadline=deadline)
        except _Timeout as exc:
            # Nothing below may answer "idle" once a message has begun.
            raise ConnectionError("timeout inside a message") from exc

    def _message(self, fin, opcode, payload, deadline=None):
        """One whole message from a first frame: fragments joined, control answered."""
        deadline = deadline or _Deadline()
        if opcode in _CONTROL_OPCODES:
            return self._skip_control(fin, opcode, payload, deadline)
        if opcode not in _MESSAGE_OPCODES:
            raise ConnectionError("unknown opcode 0x%X" % opcode)
        kind, body = opcode, payload
        if len(body) > MAX_MESSAGE:
            self._too_big("message over %d bytes" % MAX_MESSAGE)
        while not fin:
            nxt = self._read_frame(deadline, started=True)   # same budget, begun
            if nxt is None:
                raise ConnectionError("connection ended inside a fragmented message")
            frame_fin, opcode, payload = nxt
            if opcode in _CONTROL_OPCODES:
                # A control frame may interleave; its FIN is not the message's.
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
            self.send_bytes(payload, PONG)     # transparent: the caller never sees it
            return None
        if opcode == PONG:
            return None                         # a reply to a ping nobody sent
        # CLOSE: one echo, inside the send lock, so the write cannot race a close.
        with self._send_lock:
            if not self.closed:
                code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else NORMAL
                self.closed, self.close_code = True, code
                try:
                    self._wsock.sendall(_server_frame(CLOSE, payload[:2]))
                except OSError:
                    pass                    # a dead socket is the normal end
        return CLOSE, payload

    def _too_big(self, reason):
        """Refuse the frame or message: `close(1009)`, then raise `ConnectionError`."""
        self.close(code=TOO_BIG, payload=reason.encode("utf-8")[:123])
        raise ConnectionError(reason + " (RFC 6455 1009)")

    def _read_frame(self, deadline, started=False):
        """`(fin, opcode, payload)` for one unmasked frame, or `None` on idle.

        Only a timeout before the frame's first byte is `None`; every later read
        is `started`, so a timeout inside the frame and a reset, abort or EOF is
        a `ConnectionError`. `deadline` is re-applied per read.
        """
        try:
            head = self._read_exact(2, deadline, started)
        except _Timeout:
            # `_read_exact` raises its idle answer; this turns it back to `None`.
            return None
        return self._frame_from(head, deadline)
    def _frame_from(self, head, deadline):
        """The rest of one frame from its two header bytes (the deadline applies)."""
        first, second = head[0], head[1]
        fin = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._read_exact(2, deadline, True))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._read_exact(8, deadline, True))[0]
        if not masked:
            raise ConnectionError("a client frame must be masked (RFC 6455 5.1)")
        key = self._read_exact(4, deadline, True)
        if length > MAX_FRAME:
            # One check covers the RFC's 125-byte control ceiling too.
            self._too_big("frame over %d bytes" % MAX_FRAME)
        return fin, opcode, _mask(self._read_exact(length, deadline, True), key)

    def _read_exact(self, count, deadline, started=False):
        """Exactly `count` bytes, or idle (`None`) when the wait expires before any byte.

        `started` says the frame's first byte arrived already, so a timeout is no
        longer idle and raises `ConnectionError`. The deadline is re-applied
        before every `recv`, so a slowly dribbled payload still ends at it.
        """
        pieces, left = [], count
        while left:
            self.sock.settimeout(deadline.remaining())
            try:
                piece = self.sock.recv(min(left, self.chunk))
            except socket.timeout as exc:
                if not pieces and not started:
                    raise _Timeout() from exc
                raise ConnectionError("connection stalled mid-frame") from exc
            except OSError as exc:
                raise ConnectionError("connection broken mid-frame: %s" % exc) from exc
            if not piece:
                raise ConnectionError("connection ended with %d byte(s) unread" % left)
            pieces.append(piece)
            left -= len(piece)
        return b"".join(pieces)
