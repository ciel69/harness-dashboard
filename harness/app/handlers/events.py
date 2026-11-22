"""`GET /api/events` - the live stream: one `hello`, then notices until the socket closes (realtime tasks 3 and 6).

Two transports answer this one route with one protocol. `app/realtime/sse.py`
owns the *order* and the SSE *framing*; `app/realtime/ws.py` owns the WebSocket
handshake and RFC 6455 framing; this module answers a request by picking the
transport, and hands the loop to `sse.hold` either way. What is decided here
and nowhere else:

* **the route** - `GET /api/events`, registered in `app/server.py` alongside the
  others. `HEAD` reaches it and gets the headers with no body: a stream has no
  body a HEAD can measure, and answering the headers keeps `curl -I` honest;
* **the connection's two objects** - the process's `Watcher` and `Bus`
  (`ServerContext.watcher` / `.bus`). Both may be absent: a context built by a
  test that only exercises JSON routes has no realtime stack, and then the
  endpoint answers 503 instead of inventing one. The endpoint never builds a
  watcher of its own - a second watcher means a second revision;
* **the transport** - an `Upgrade: websocket` request is answered with the
  `101` and then streamed over the socket, a request that is not an upgrade
  stays the SSE answer it has always been. A request that asks to upgrade but
  is not a valid upgrade (a missing key, a version this server does not speak)
  is answered `400`: opening a socket it cannot frame would be a client waiting
  for frames that never parse;
* **`Cache-Control: no-cache`** and the media type, then the `hello` - the
  first frame, before anything else, per requirement 1.1. The loop itself is
  `sse.hold`, whose `finish` drops the subscriber when the socket ends. The
  keep-alive period comes from `ctx.ping_every` - `realtime.sse.PING_SECONDS`
  in a process, lower in a test so twenty seconds is not the price of the check.

* **A HEAD never gets a `101`.** A `HEAD` is a `GET` whose body is dropped, and
  a dropped body is a dropped upgrade: the `_head_only` check comes *before*
  the handshake, so a HEAD with upgrade headers answers the SSE headers it
  always has (`200 text/event-stream`) and no `101`. Answering `101` and then
  stopping was a status line the client could not even read as a body.

**One loop, two writers.** `sse.hold` takes a `stream` with `write(bytes)` and
answers `False` on a broken connection; a WebSocket wants framed messages, not
JSON drafts with a blank line. `ws_writer` is the adapter: `write()` hands the
bytes `protocol.wire` produced to `Connection.send_bytes(TEXT)`, so the same
`hello`/`invalidate`/`reload` dicts leave as the same JSON bytes on either
transport - which is what "transport is swappable" means and the reason the loop
is not written twice.

**The socket is read, on its own thread.** A WebSocket that is only written to
never learns that its client is gone, never answers a `ping`, and never sees a
`close`. `_Reader` runs `Connection.recv` off the loop that writes: a `ping` is
answered by `Connection` itself, a `close` ends the stream cleanly, and a
`ConnectionError` (a broken socket or a protocol error) is turned into a
`bus.drop` of this connection's subscriber - which wakes the writer through the
`CLOSED` sentinel - and one `Connection.close`. `sse.hold` still owns the
`hello`/`invalidate`/`reload`/idle-`ping` order; the reader only ends it.

**Two clocks on the read, not one.** The reader's wait for the *start* of a
message is the poll interval (`sse.POLL_SECONDS`, 0.25 s), so `stop()` is noticed
between frames and a quiet socket keeps a subscriber without being dropped. That
same number is not a message's deadline: a client legitimately slow - jitter, a
sleeping laptop, a big frame - may take longer to finish a message it has
already started, and disconnecting it at a quarter of a second would cut live
clients off for no fault of theirs. So the read carries two: `idle_timeout` is
the poll (expiry is `None`, the loop ticks again) and `message_deadline` is
`MESSAGE_SECONDS`, an absolute budget for one message from its first byte, so a
half-open frame cannot hang the thread forever. A message over the budget is a
`ConnectionError` and the subscriber is dropped.

Read-only by construction: the request reads `watcher` and `bus`, and the loop
does the same. Nothing here writes a file or builds a payload.
"""
from __future__ import annotations

import socket
import threading

from harness.app.realtime import protocol, sse, ws

# The route this module answers.
ROUTE = "/api/events"

# The response when the process has no realtime stack to stream from: the
# route exists, the context it is asked of cannot serve it.
NO_STACK = ("this process was started without the realtime watcher; "
            "GET %s needs it" % ROUTE)

# The response when a request asks to upgrade and cannot be honoured.
BAD_UPGRADE = "the WebSocket upgrade on GET %s is not a valid RFC 6455 request" % ROUTE

# How long one client *message* may take once its first byte has arrived, in
# seconds: every fragment and every byte of every frame. Not the poll interval -
# a client may be slow (network jitter, a sleeping laptop, a large frame over a
# thin link) and must not be cut off mid-message for it - but it may not take
# forever either: a half-open frame would otherwise pin this reader thread to a
# socket that will never finish, and the subscriber with it. Thirty seconds is
# two orders above the sub-millisecond a real envelope needs and well under the
# 45-minute window a livelock would cost.
MESSAGE_SECONDS = 30.0


def handles(route):
    """True when `route` is this module's."""
    return route == ROUTE


def stack(ctx):
    """`(watcher, bus, stamp)` from the context, or `None` when there is no stack.

    `stamp` is the context's clock seam (`ctx.now`), read here so the frames are
    deterministic in a test and real in a process - the same seam
    `/api/state` builds through.
    """
    watcher = getattr(ctx, "watcher", None)
    bus = getattr(ctx, "bus", None)
    if watcher is None or bus is None:
        return None
    return watcher, bus, getattr(ctx, "now", None)


def wants_upgrade(request):
    """True when the request asked for a WebSocket, however complete it is."""
    try:
        return "websocket" in str(request.headers.get("Upgrade") or "").lower()
    except AttributeError:
        return False


def handle(request, ctx):
    """Answer `GET /api/events`: the stream over the transport that asked for it."""
    realtime = stack(ctx)
    if realtime is None:
        request.send_json(503, {"error": NO_STACK, "kind": "realtime"})
        return
    if wants_upgrade(request):
        handle_upgrade(request, ctx, realtime)
        return
    handle_sse(request, ctx, realtime)


def handle_sse(request, ctx, realtime):
    """The `text/event-stream` answer `GET /api/events` has always given."""
    watcher, bus, stamp = realtime
    # The status line and headers by hand: `send_response` is how a route keys
    # the one exception boundary, and a stream that then fails to start would
    # put a second status line on the wire. `send_body` is not used either - it
    # writes a `Content-Length`, and a stream has none. Every frame after this
    # is flushed by `sse.write`, which is what makes a proxy pass it through.
    request.send_response_only(200)
    request.send_header("Content-Type", sse.CONTENT_TYPE)
    for name, value in sse.HEADERS.items():
        request.send_header(name, value)
    request.end_headers()
    if getattr(request, "_head_only", False):
        return                              # a HEAD measures headers, never a body
    subscriber = bus.subscribe(label="sse")
    try:
        # One tick for both the `hello` frame and the state the first comparison
        # reads: ticking twice would move the revision for a connection that
        # changed nothing, which is the one thing `hello` must not do.
        state = watcher.tick()
        sse.hold(request.wfile, subscriber, watcher.tick,
                 sse.hello_of(state, stamp), stamp=stamp,
                 ping_every=ctx.ping_every,
                 stop=_stop_for(request.connection))
    finally:
        sse.finish(bus, subscriber)


def handle_upgrade(request, ctx, realtime):
    """The `101` and then the same loop over a WebSocket.

    The handshake bytes are written raw on the connection, because
    `BaseHTTPRequestHandler` has already read the request and a `101` is the
    last thing HTTP says on this socket: everything after it is RFC 6455. A
    connection that cannot be upgraded is a `400` through the normal
    `send_json`, and nothing is streamed.

    A `HEAD` is answered before the handshake: it is a `GET` whose body is
    dropped, so it gets the SSE headers and never a `101` - a stream has no
    body a HEAD could measure, and a `101` on a HEAD is a status line whose
    body was promised and never sent.
    """
    watcher, bus, stamp = realtime
    if getattr(request, "_head_only", False):
        handle_sse(request, ctx, realtime)
        return
    answer = ws.handshake_response(request.headers)
    if answer is None:
        request.send_json(400, {"error": BAD_UPGRADE, "kind": "realtime"})
        return
    try:
        request.connection.sendall(answer)
    except OSError:
        return
    # The server handed this socket to the handler for this one request, and
    # `close_connection` stops `BaseHTTPRequestHandler` from reading a next
    # request line off a socket that now speaks RFC 6455.
    request.close_connection = True
    connection = ws.Connection(request.connection)
    subscriber = bus.subscribe(label="websocket")
    reader = _Reader(connection, bus, subscriber)
    reader.start()
    try:
        state = watcher.tick()
        # The envelope dicts are the SSE ones; `writer` is the only difference
        # between the two transports, so the loop and its order are shared. The
        # writer drops the subscriber the moment a frame fails, so the reader's
        # own cleanup is a no-op if it lost the race.
        sse.hold(request.connection, subscriber, watcher.tick, sse.hello_of(state, stamp),
                 stamp=stamp, ping_every=ctx.ping_every,
                 writer=_DroppingWriter(bus, subscriber, ws_writer(connection)))
    finally:
        reader.stop()
        sse.finish(bus, subscriber)
        connection.close()


class _Reader(threading.Thread):
    """Reads client frames off the socket while the loop writes to it.

    A `ping` is answered by `Connection._control` itself (its payload comes back
    as a `pong`) and a `close` is echoed and ends the loop, so this thread only
    has to watch for the two ways the read ends: a received `close` (a clean end)
    and a `ConnectionError` (a broken socket or a protocol error). Either way the
    subscriber is dropped through `sse.finish` - the same path SSE uses - which
    is what ends `sse.hold`, and the socket is closed (`close()` is idempotent,
    and `handle_upgrade`'s `finally` closes it too).
    """

    def __init__(self, connection, bus, subscriber, message_deadline=MESSAGE_SECONDS):
        super().__init__(name="ws-reader", daemon=True)
        self.connection = connection
        self.bus = bus
        self.subscriber = subscriber
        # The per-message budget is a parameter so a test can hold one open
        # without waiting out the production thirty seconds; the number itself
        # is one constant, `MESSAGE_SECONDS`.
        self.message_deadline = message_deadline
        self._halt = threading.Event()

    def run(self):
        """Read until the client closes, the socket breaks or the loop ended."""
        while not self._halt.is_set():
            try:
                # The poll is the *idle* wait, not the message's deadline: a
                # short wait lets `stop()` interrupt a quiet socket, and a
                # message that started but has not finished is judged by its
                # own budget, not by the poll interval.
                message = self.connection.recv(idle_timeout=sse.POLL_SECONDS,
                                               message_deadline=self.message_deadline)
            except ConnectionError:
                self._drop()
                return
            except OSError:
                self._drop()
                return
            if message is None:
                continue
            opcode, _ = message
            if opcode == ws.CLOSE:
                self._drop()
                return

    def stop(self):
        """Ask the thread to return; the caller closes the socket under it."""
        self._halt.set()

    def _drop(self):
        """End the stream for this connection: one `finish`, safe to repeat."""
        try:
            sse.finish(self.bus, self.subscriber)
            self.connection.close()
        except Exception:  # noqa: BLE001 - a reader thread must not raise
            pass


class _DroppingWriter:
    """`sse.hold`'s `writer`: drop the subscriber the moment a frame fails.

    A dead socket is the loop's normal end, but the loop alone would leave the
    subscriber queued until `finally`; dropping it here is what makes the count
    fall at the moment of failure instead of at cleanup, and `finish` makes the
    repeat a no-op.
    """

    __slots__ = ("bus", "subscriber", "writer")

    def __init__(self, bus, subscriber, writer):
        self.bus = bus
        self.subscriber = subscriber
        self.writer = writer

    def __call__(self, stream, message):
        sent = self.writer(stream, message)
        if not sent:
            sse.finish(self.bus, self.subscriber)
        return sent


class _FrameWriter:
    """A `Connection` in the shape `sse.hold(writer=...)` wants.

    The loop hands every envelope dict it would have framed for SSE; this sends
    the very bytes `protocol.wire` produces as one RFC 6455 text frame, and
    answers `False` on a dead socket so the loop ends exactly as it does for a
    dead pipe. A `socket` parameter is accepted and unused: `hold` passes its
    `stream` through, and the connection already owns the socket.
    """

    __slots__ = ("connection",)

    def __init__(self, connection):
        self.connection = connection

    def __call__(self, _stream, message):
        return self.connection.send_bytes(protocol.wire(message), ws.TEXT)


def ws_writer(connection):
    """The `writer` `sse.hold` streams its envelopes through for a WebSocket."""
    return _FrameWriter(connection)


def _stop_for(socket):
    """The caller's deadline: a client that sends more, or one that went away.

    A client that closed its tab fails the next write (`sse.write` -> `False`),
    and `bus.close()` wakes a shut-down stream. This predicate covers the window
    between two writes: any byte readable on a connection that is never read
    from is either a pipelined request nobody will answer (a client that is done
    with this HTTP/1.x connection) or EOF, and either one ends the stream rather
    than holding a subscriber for a socket no one is listening on.

    The WebSocket transport does not use it: every byte a client sends there is
    an RFC 6455 frame the connection loop is meant to read, and a `close` frame
    is how a socket stream ends - the sink answering `False` is its end.
    """
    import select

    def stop():
        try:
            return bool(select.select([socket], [], [], 0)[0])
        except (OSError, ValueError):
            return True

    return stop