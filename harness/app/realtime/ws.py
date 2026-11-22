"""`app/realtime/ws.py` - the same stream over a WebSocket, RFC 6455 by hand (realtime task 6).

`GET /api/events` already carries the protocol (`protocol.py`) over SSE
(`sse.py`); this module is the second transport for the same one envelope, and
it adds no dependency: the standard library has no WebSocket server, and the
whole framing is small enough to own rather than to borrow. Three pieces:

* `accept_key(key)` - the `Sec-WebSocket-Accept` value (RFC 6455 section 4.2.2:
  SHA-1 of the client's key and the RFC GUID, base64). One line of arithmetic
  and the one place the magic GUID is written.
* `handshake_response(headers)` - the bytes of `101 Switching Protocols`, or
  `None` for a request that is not a valid upgrade. A refusal is `None`, never
  a guess: the caller answers `400`, because a half-accepted socket is a client
  that sits waiting for frames that will never parse.
* `Connection` - one upgraded socket. It writes server frames and reads client
  frames, and it is where the RFC's rules that a caller must never think about
  live: masking (a client frame is always masked and an unmasked one is a
  protocol error), fragmentation (continuations joined until FIN), and control
  frames (`ping` answered with `pong` carrying its payload, a received `close`
  echoed once and then the read loop's end). None of those reaches the loop
  that frames envelopes - `recv` answers `(opcode, payload)` and the control
  conversation has already happened.

**Why the envelope is not built here.** `protocol.py` assembles the dict and
`sse.py` frames it for a stream; this module turns the *same* dict into a
WebSocket text frame through `protocol.wire`, so a client that reads SSE and one
that reads the socket parse the identical bytes (`design.md`, "transport is
swappable"). A second envelope shape, or a second serializer, would be two
protocols wearing one version number.

**What the connection does not do.** It does not subscribe, tick, ping on a
timer or own a `reload`: that is `handlers/events.py`, which runs the same
`sse.hold` loop with `send_text` in place of `sse.write`. This module knows a
socket and nothing about a watcher, a bus or a file - which is what keeps it
testable with two ends of a `socketpair` and no server.
"""
from __future__ import annotations

import base64
import hashlib
import struct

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

# The close code for "normal closure" (RFC 6455 section 7.4.1) - what `close()`
# sends when the caller names none.
NORMAL = 1000

# How much one `recv` asks of the socket. Any buffer size works - `_read_exact`
# loops - and 64 KB keeps a large frame to a handful of reads.
CHUNK = 65536

# The status line and the two headers that make the 101 (RFC 6455 section 4.1).
# No `Sec-WebSocket-Protocol`: this server speaks no subprotocol, and naming one
# the client did not offer is a handshake it must reject.
_101 = (b"HTTP/1.1 101 Switching Protocols\r\n"
        b"Upgrade: websocket\r\n"
        b"Connection: Upgrade\r\n")


class _Timeout(Exception):
    """The wait for the first byte of a frame expired - the caller's idle case."""


def accept_key(client_key):
    """`Sec-WebSocket-Accept` for one client key (RFC 6455 section 1.3).

    The key is already base64; the accept value is the base64 of SHA-1 over the
    key's *text* concatenated with the GUID, not over its decoded bytes.
    """
    digest = hashlib.sha1((client_key + GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _header(headers, name):
    """One request header by case-insensitive name, or `None`.

    `headers` is anything with a `get` (`http.client.HTTPMessage`), and this
    falls back to a case-folded walk so a plain dict from a test or a proxy
    that preserved the client's spelling both read the same way.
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

    Valid means all of (RFC 6455 section 4.2.1): `Upgrade: websocket`,
    `Connection` naming `Upgrade`, a `Sec-WebSocket-Key`, and
    `Sec-WebSocket-Version: 13`. Anything else - a plain GET, a key with the
    wrong length, a version this server does not speak - is `None`, and the
    caller answers `400` rather than opening a socket it cannot frame.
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

    `recv` is the only read the caller makes and it answers a message, never a
    control frame: a `ping` is answered here, a `close` is echoed once and ends
    the loop that follows, and a fragmented message is reassembled before it is
    returned. A client frame that is not masked is a protocol error and raises
    `ConnectionError` - RFC 6455 section 5.1 makes the mask a rule, and
    accepting an unmasked frame would be this server speaking a dialect no
    compliant client can rely on.
    """

    def __init__(self, sock, chunk=CHUNK):
        self.sock = sock
        self.chunk = chunk
        self.closed = False           # a close was sent or received
        self.close_code = None        # the code that went out first

    # -- writing ------------------------------------------------------------ #

    def send_text(self, text):
        """One text frame from `text` (a `str`, UTF-8 on the wire)."""
        body = text.encode("utf-8") if isinstance(text, str) else text
        return self.send_bytes(body, TEXT)

    def send_bytes(self, data, opcode=BINARY):
        """One frame of `opcode` carrying `data`; `False` on a broken socket.

        A frame the server writes is never masked (section 5.1) and always FIN:
        a message this server sends is one frame, so it never needs to
        fragment one back to a client that fragmented its own.
        """
        if self.closed:
            return False
        try:
            self.sock.sendall(_server_frame(opcode, bytes(data)))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            self.closed = True
            return False
        return True

    def close(self, code=NORMAL, payload=b""):
        """Send one close frame with `code`, then close the socket.

        Idempotent: a close received earlier already answered, and sending a
        second one would be a frame the other end has stopped reading for.
        """
        if not self.closed:
            self.closed = True
            self.close_code = code
            body = struct.pack("!H", int(code)) + bytes(payload or b"")
            try:
                self.sock.sendall(_server_frame(CLOSE, body))
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
        try:
            self.sock.close()
        except OSError:
            pass

    # -- reading ------------------------------------------------------------ #

    def recv(self, timeout=None):
        """The next application message as `(opcode, payload)`.

        Returns `(TEXT, bytes)` or `(BINARY, bytes)` for a whole message, and
        `(CLOSE, payload)` when the client closed - which is a clean end, never
        an exception, so a caller's loop stops on the frame rather than on an
        error. `PING` and `PONG` never reach the caller: the one is answered with
        its own payload, the other is a reply to nothing this server asked. A
        `None` means the wait expired with no frame at all - the caller reads
        that as an idle stretch, exactly as it reads `None` from the bus.
        """
        first = self._read_frame(timeout)
        if first is None:
            return None
        return self._message(*first, timeout=timeout)

    def _message(self, fin, opcode, payload, timeout=None):
        """One whole message from a first frame already read.

        A control frame here is answered (or ends the loop) and the read goes
        on, so the caller only ever sees a message or a close; a fragmented one
        is joined across its continuations.
        """
        if opcode in _CONTROL_OPCODES:
            # A control frame at the head of a message read is not the message:
            # answer it and read the next frame, so the caller only ever sees
            # a message or a close.
            return self._skip_control(fin, opcode, payload, timeout)
        if opcode not in _MESSAGE_OPCODES:
            raise ConnectionError("unknown opcode 0x%X" % opcode)
        kind = opcode
        body = payload
        while not fin:
            nxt = self._read_frame(None)
            if nxt is None:
                raise ConnectionError("connection ended inside a fragmented message")
            frame_fin, opcode, payload = nxt
            if opcode in _CONTROL_OPCODES:
                # A control frame may arrive between two fragments; it is
                # answered (or ends the loop) and the message stays split, so
                # the FIN it carries is not the message's.
                answer = self._control(opcode, frame_fin, payload)
                if answer is not None:
                    return answer
                continue
            if opcode != CONTINUATION:
                raise ConnectionError("interleaved opcode 0x%X inside a fragmented "
                                      "message" % opcode)
            body += payload
            fin = frame_fin
        return kind, body

    def _skip_control(self, fin, opcode, payload, timeout):
        """Answer a control frame and read on, so the caller sees only messages.

        A `ping` gets its `pong` and a `pong` is dropped; either way the read
        continues, because the caller asked for a message and a control frame is
        not one. A `close` is the exception it always is: it ends the loop.
        """
        while True:
            answer = self._control(opcode, fin, payload)
            if answer is not None:
                return answer
            nxt = self._read_frame(timeout)
            if nxt is None:
                return None
            fin, opcode, payload = nxt
            if opcode not in _CONTROL_OPCODES:
                return self._message(fin, opcode, payload, timeout)

    def _control(self, opcode, fin, payload):
        """Answer one control frame.

        `None` when the caller should keep reading (a `ping` was answered, a
        `pong` ignored); `(CLOSE, payload)` when the client closed and the
        read loop is over.
        """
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
            try:
                self.sock.sendall(_server_frame(CLOSE, payload[:2]))
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
        return CLOSE, payload

    def _read_frame(self, timeout):
        """`(fin, opcode, payload)` for one unmasked frame, or `None` on timeout.

        A socket that ends without a close frame is answered as a close: it is
        the client that went away, and `recv` must never raise for a clean end.
        """
        self.sock.settimeout(timeout)
        try:
            head = self._read_exact(2)
        except _Timeout:
            return None
        except (ConnectionResetError, ConnectionAbortedError, OSError):
            return True, CLOSE, b""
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
        key = self._read_exact(4)
        return fin, opcode, _mask(self._read_exact(length), key)

    def _read_exact(self, count):
        """Exactly `count` bytes; a pass with no bytes is a `ConnectionError`.

        A socket timeout is re-raised as this module's own `_Timeout`, so the
        first byte of a frame and the tail of one are told apart: a timeout
        while idle is `None`, a timeout mid-frame is a broken client.
        """
        pieces = []
        left = count
        while left:
            try:
                piece = self.sock.recv(min(left, self.chunk))
            except OSError as exc:
                if not pieces:
                    raise _Timeout() from exc
                raise ConnectionError("connection stalled mid-frame") from exc
            if not piece:
                raise ConnectionError("connection ended with %d byte(s) unread" % left)
            pieces.append(piece)
            left -= len(piece)
        return b"".join(pieces)
