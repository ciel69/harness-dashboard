"""`GET /api/live` - the block socket: `hello`, subscriptions, frames (live-dashboard 1).

One request, one upgraded socket, two threads and a fixed division of labour:

* the **writer** is the handler's own thread. It takes frames from the session
  (`Session.take`) and writes them with `Connection`, which writes through its
  own descriptor with the 10 s write budget - a client that stops reading loses
  its connection there, not by a half-written frame. After `PING_SECONDS` with
  nothing sent it writes one `{"type": "ping"}` frame, which is the only
  keep-alive: a client that misses it reconnects on its own watchdog.
* the **reader** is `LiveReader`, a daemon thread, because `Connection.recv`
  blocks. It parses with `live_protocol.parse_client`, answers a bad message
  with `error/bad_request` and leaves the connection alive (requirement 2.10),
  and ends the session on a close frame or a broken socket. A message over
  `MAX_CLIENT_MESSAGE` is answered with `close 1009` - the size is the transport's
  rule, so it closes, exactly like `ws.py`'s frame limits.

The route answers **426** to every request without a valid upgrade, `GET` and
`HEAD` alike, and a `HEAD` gets the headers only: a `101` on a `HEAD` is a body
promised and never sent, so a `HEAD` with upgrade headers is refused as a plain
one (requirement 2.12). A request that *asked* to upgrade and cannot be honoured
is a `400`.

**A socket is not CORS-protected, so the route checks where the request came
from.** A browser sends `Origin` on a WebSocket open and will happily open one to
this server from any page; a DNS-rebinding attack reaches the same loopback
endpoint under an attacker-controlled `Host`. Before answering `101` the request
must therefore name this server: its `Host` header must be a loopback name
(`127.0.0.1`, `localhost`, `[::1]`) with the port this server actually listens
on, and its `Origin`, when present, must resolve to the same loopback host and
port. An absent `Origin` is a non-browser client and is accepted on `Host`
alone. Anything else is a `403` with a body that says which header named what.

`*_errors` become frames on the write side and never raise into the handler: one
subscription mistake must not take the connection down.
"""
from __future__ import annotations

import threading
from urllib.parse import urlsplit

from harness.app.realtime import live_protocol, ws

# The route this module answers.
ROUTE = "/api/live"

# What a request without a valid upgrade is told: the route exists, it is not a GET.
NO_SWITCH = "GET /api/live is a WebSocket endpoint; this response is the 426 a plain request gets"

# The one frame a `HEAD` never gets: the status line, no body.
SWITCHING = "Switching Protocols"

# The names a request is allowed to call this server by: all loopback spellings.
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def handles(route):
    """True when `route` is this module's."""
    return route == ROUTE


def wants_upgrade(request):
    """True when the request asked for a WebSocket, however complete it is."""
    try:
        return "websocket" in str(request.headers.get("Upgrade") or "").lower()
    except AttributeError:
        return False


def handle(request, ctx):
    """Answer `GET`/`HEAD /api/live`: 426, 403, 400, or one upgraded socket."""
    blocks = getattr(ctx, "blocks", None)
    if blocks is None:
        request.send_json(503, {"error": "this process was started without the "
                                         "block runtime; GET /api/live needs it",
                                "kind": "blocks"})
        return
    if getattr(request, "_head_only", False):
        # A HEAD is a GET without a body, and a `101` has a body it cannot skip:
        # the route refuses a HEAD outright, upgrade headers or not (2.12).
        _refuse_426(request)
        return
    if not wants_upgrade(request):
        _refuse_426(request)
        return
    answer = ws.handshake_response(request.headers)
    if answer is None:
        _refuse(request, 400, "the WebSocket upgrade on GET /api/live "
                              "is not a valid RFC 6455 request")
        return
    problem = origin_problem(request, ctx)
    if problem is not None:
        _refuse(request, 403, problem)
        return
    _serve(request, ctx, blocks, answer)


def _refuse_426(request):
    """A plain GET or a HEAD: the route only speaks RFC 6455."""
    request.send_body(426, NO_SWITCH + "\n", "text/plain; charset=utf-8",
                      {"Upgrade": "websocket"})


def _refuse(request, status, why):
    """A refused upgrade: the status, and the one sentence that says why."""
    request.send_body(status, why + "\n", "text/plain; charset=utf-8")


def origin_problem(request, ctx):
    """Why this upgrade must not be answered `101`, or `None` when it may.

    `Host` must name a loopback address with this server's port (a DNS-rebinding
    request carries the attacker's host and is refused here), and `Origin`, when
    a browser sent one, must name the same loopback host and port. An absent
    `Origin` is a non-browser client and is judged by `Host` alone.
    """
    port = server_port(request, ctx)
    host = _host_header(request)
    if not _is_loopback(host, port):
        return ("refused: Host %r is not %s on this server's port %s - a browser "
                "talking to this socket must name it by its loopback address"
                % (host, "/".join(LOOPBACK_HOSTS), port))
    if not _has_header(request, "Origin"):
        return None                     # a non-browser client: no origin to check
    origin = _header(request, "Origin")
    if not _is_loopback(origin, port):
        return ("refused: Origin %r is not %s on this server's port %s - a page "
                "from another origin may not open this socket"
                % (origin, "/".join(LOOPBACK_HOSTS), port))
    return None


def server_port(request, ctx):
    """The port this server listens on, as the `Host`/`Origin` checks compare it.

    The handler's own server is the truth (`server_address[1]`); `ctx.port` is a
    context-level override a test can set when it builds no real server.
    """
    server = getattr(request, "server", None)
    address = getattr(server, "server_address", None)
    if address:
        return address[1]
    return getattr(ctx, "port", None)


def _header(request, name):
    """One request header by case-insensitive name, or `None`."""
    return ws._header(getattr(request, "headers", None) or {}, name)


def _has_header(request, name):
    """True when the request carried `name` at all (even empty)."""
    return _header(request, name) is not None


def _host_header(request):
    """The authority part of `Host` (never a path: `Host` is not a URL)."""
    value = _header(request, "Host")
    return None if value is None else str(value).strip()


def _is_loopback(authority, port):
    """True when `authority` (`host[:port]`, or a URL) names loopback:`port`."""
    if not authority:
        return False
    text = str(authority).strip()
    if "://" in text:
        parts = urlsplit(text)
        host, given = parts.hostname, parts.port
    else:
        host, given = _split_authority(text)
    if not host or host.lower() not in LOOPBACK_HOSTS:
        return False
    if port is None:
        return True                     # a context without a bound server: host only
    return given == int(port)


def _split_authority(text):
    """`host[:port]` -> `(host, port-or-None)`, understanding a bracketed `[::1]`."""
    if text.startswith("["):
        host, _, rest = text[1:].partition("]")
        return (host, int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit()
                else None)
    host, sep, given = text.partition(":")
    return (host, int(given) if sep and given.isdigit() else None)


def _serve(request, ctx, blocks, answer):
    """Upgrade the socket and run the two threads until either ends."""
    try:
        request.connection.sendall(answer)
    except OSError:
        return
    # The handler owns this socket for this one request: no next request line.
    request.close_connection = True
    hub = blocks.hub
    session = hub.open(label="live")
    if session is None:
        _busy(request.connection)
        return
    connection = ws.Connection(request.connection)
    reader = LiveReader(connection, hub, session, blocks)
    try:
        session.say(live_protocol.hello(live_protocol.BOOT_ID,
                                        list(blocks.registry.ids()), _stamp()))
        reader.start()
        _write_loop(connection, session,
                    getattr(ctx, "live_ping_every", live_protocol.PING_SECONDS))
    finally:
        reader.stop()
        hub.drop(session)
        connection.close()


def _write_loop(connection, session, period=None):
    """Write what the session has; a PING when it has been quiet too long.

    `period` is the context's keep-alive (`ServerContext.live_ping_every`, read
    from `live_protocol.PING_SECONDS` in a process), so a test proves the frame in
    a second instead of waiting out the production twenty.
    """
    period = live_protocol.PING_SECONDS if period is None else float(period)
    while not connection.closed and not session.gone:
        frames = session.take(period)
        if not frames:
            if session.idle_for() >= period:
                if not connection.ping(live_protocol.ping_frame(_stamp())):
                    return
                session.touch()
            continue
        for block_id, revision, body in frames:
            if not connection.send_bytes(body, ws.TEXT):
                return
            if block_id is not None:
                session.mark_sent(block_id, revision)
            else:
                session.touch()


def _busy(request_connection):
    """Seventeenth connection: `close 1013` ("try again later") and nothing else."""
    connection = ws.Connection(request_connection)
    try:
        connection.close(code=1013, payload=b"too many connections")
    except Exception:  # noqa: BLE001 - never let a courtesy close raise
        pass


class LiveReader(threading.Thread):
    """Client frames off the socket: subscribe, unsubscribe, close, nothing else.

    A message it cannot parse answers `error/bad_request` through the session and
    the loop continues - a first mistake never closes a connection. A close frame
    or a `ConnectionError` drops the session, which wakes the writer out of
    `take` and ends the handler; a message over the size cap is a `1009` close.
    """

    def __init__(self, connection, hub, session, blocks):
        super().__init__(name="live-reader", daemon=True)
        self.connection = connection
        self.hub = hub
        self.session = session
        self.blocks = blocks
        self._halt = threading.Event()

    def run(self):
        """Read until the client leaves, the socket breaks or the writer ended."""
        while not self._halt.is_set() and not self.session.gone:
            try:
                message = self.connection.recv(idle_timeout=0.25, message_deadline=30.0)
            except (ConnectionError, OSError):
                self._drop()
                return
            if message is None:
                continue
            opcode, payload = message
            if opcode == ws.CLOSE:
                self._drop()
                return
            if len(payload) > live_protocol.MAX_CLIENT_MESSAGE:
                self.connection.close(code=ws.TOO_BIG,
                                      payload=b"client message over 64 KiB")
                self._drop()
                return
            try:
                op, refs = live_protocol.parse_client(payload)
            except ValueError as error:
                self.session.say(live_protocol.error_frame(
                    None, getattr(error, "code", "bad_request"), str(error)))
                continue
            self._apply(op, refs)

    def _apply(self, op, refs):
        """One parsed message: subscribe (with its per-ref errors) or unsubscribe."""
        if op == live_protocol.UNSUBSCRIBE:
            self.hub.unsubscribe(self.session, refs)
            return
        errors = self.hub.subscribe(self.session, refs, self.blocks.has,
                                    self._snapshot)
        for frame in errors:
            self.session.say(frame)
        # A new subscription asks the scheduler to build what nobody built yet.
        for ref in refs:
            self.blocks.want(ref["id"])

    def _snapshot(self, block_id):
        """`(revision, frame)` for a subscribed block, or `(0, None)` when absent."""
        entry = self.blocks.store.get(block_id)
        if entry is None or entry.data_bytes is None:
            return 0, None
        if entry.error is not None and not entry.data_bytes:
            return entry.revision, live_protocol.error_frame(
                block_id, entry.error["code"], entry.error["message"])
        return entry.revision, self.blocks.frame_of(block_id, entry)

    def stop(self):
        """Ask the thread to return; the caller closes the socket under it."""
        self._halt.set()

    def _drop(self):
        """End this connection once; safe to call from any thread."""
        try:
            self.hub.drop(self.session)
            self.connection.close()
        except Exception:  # noqa: BLE001 - a reader thread must not raise
            pass


def _stamp():
    """The frame's `at`: UTC ISO with a `Z`, seconds precision."""
    import datetime as dt
    return dt.datetime.now(dt.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")
