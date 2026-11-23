"""`app/realtime/sse.py` - one envelope, one flushed frame, and the loop that holds a stream (realtime task 3).

The bus carries an envelope dict (`bus.py`) and the protocol gives it its shape
(`protocol.py`); this module is the one thing between that dict and a live
`text/event-stream`, and it is deliberately small:

    data: {"v":1,"type":"ping",...}\n\n

Three decisions, each one a way this endpoint is usually broken:

* **The blank line is the frame, the flush is the delivery.** An SSE client
  dispatches nothing until it reads the empty line that ends an event, so
  `frame()` always ends in `\\n\\n`; and a frame written into a buffered stream
  that is never flushed is a frame the client never sees. `write()` flushes after
  every frame because an SSE response has no `Content-Length` and no end, so
  there is no later boundary at which a buffer would drain on its own - a
  flushed-per-frame stream is the only one that arrives in time. That is the
  failure the brief names as the most common one, so it is the property this
  module exists to hold rather than a hope at the call site.

* **No framing of its own.** `data:` is the only SSE field written: a named
  event, an `id:` or a `retry:` would be a second protocol on top of the one
  `protocol.py` defines, and a client that reads `e.data` as JSON ignores all
  three. The envelope's type lives *inside* the JSON, never in the SSE field, so
  SSE and WebSocket talk one protocol (`design.md`, "transport is swappable"). A
  JSON frame is one line by construction (`protocol.wire` uses no indent), and a
  value that somehow carried a newline becomes several `data:` lines rather than
  a broken stream.

* **Slow or gone does not raise.** `write()` answers `False` on a broken pipe
  instead of letting the socket error out of the connection loop: a client that
  went away is the transport's normal end, and the caller's next move is
  `bus.drop()`, not a 500.

`hold()` is the endpoint's loop and the order is requirement 1.1-1.4:

1. **`hello` first**, carrying the current revision and whether the journal is
   readable - before any other frame, so a client that connects learns the state
   before any change and a reconnecting one learns what it already has;
2. **one `invalidate` per change**, naming the section keys the change reaches -
   and nothing at all on a tick that reports no change (requirement 2.4: a
   wake-up is not a change);
3. **one `ping` per idle period** (20 s), so a proxy or a sleeping laptop does
   not silently drop a stream with nothing to say;
4. **the bus's `reload` goes out untouched.** A subscriber that fell behind
   already has one queued with the reason and revision the bus chose; re-sending
   individual events on top would be the growing backlog requirement 4.2
   prevents.

The loop reads `watcher` and `bus` and nothing else - never a source, never a
file, and it writes nothing (`watcher.tick` is `SELECT MAX(id)` plus one `stat`
per file). `finish()` is the whole cleanup: it drops this connection's
subscriber, so the count returns to zero (requirement 4.3) whichever way the
loop ended.
"""
from __future__ import annotations

import datetime as dt

from harness.app.realtime import protocol
from harness.app.realtime.bus import CLOSED

# Requirement 1.4: a `ping` at least this often - a proxy with a 30 s idle
# timeout stays alive, and a stream that heard nothing for a minute still has a
# second chance before the browser gives up on it.
PING_SECONDS = 20.0

# How long one blocking wait on the subscriber lasts before the loop re-checks
# the clock. Short enough that a `ping` lands on time whatever the bus is doing
# (a publish that never comes cannot hold the ping back), long enough that an
# idle stream costs four wake-ups a second at worst.
POLL_SECONDS = 0.25

DATA = "data: "

# The SSE media type of `GET /api/events` (requirement 4.1). Nothing is appended:
# `text/event-stream` is UTF-8 by definition, and a charset parameter is a
# client's speed bump rather than information.
CONTENT_TYPE = "text/event-stream"

# The headers that make a response a stream: nothing cached, nothing buffered by
# a proxy in front of it, and no content sniffing. `Connection` is left to
# `http.server`, which knows whether this is HTTP/1.0 or 1.1.
HEADERS = {
    "Cache-Control": "no-cache, no-store",
    "X-Accel-Buffering": "no",
    "X-Content-Type-Options": "nosniff",
}

# The longest single wait between two checks of the clock: a short wait is what
# lets the ping fire on time even when no publish ever arrives, and it also
# bounds how late a `stop()` (a client that left) is noticed.
def _wait(poll, ping_every):
    return min(poll, ping_every) if ping_every > 0 else poll


def frame(message):
    """The SSE text of one envelope: `data: <json>` lines, then a blank line."""
    text = protocol.wire(message).decode("utf-8")
    return "".join(DATA + line + "\n" for line in text.split("\n")) + "\n"


def write(stream, message):
    """Write one frame and flush it; `False` when the connection is gone.

    `stream` is the response's binary writer (`self.wfile`). A broken pipe, a
    reset or a closed socket is answered as `False` rather than raised - the
    transport turns that into `bus.drop()`, which is the cleanup requirement 4.3
    asks for, and a client that left is not this module's error.
    """
    body = frame(message).encode("utf-8")
    try:
        stream.write(body)
        stream.flush()
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
        return False
    return True


def now_iso(stamp=None):
    """A protocol `at`: the `...Z` UTC spelling, second precision.

    `stamp` is the clock seam (the context's `now`); `None` is the wall clock.
    `isoformat()` ends an aware UTC stamp in `+00:00`, which is rewritten to the
    `Z` spelling `protocol.py` names.
    """
    moment = stamp() if callable(stamp) else stamp
    if not isinstance(moment, dt.datetime):
        moment = dt.datetime.now(dt.timezone.utc)
    text = moment.isoformat(timespec="seconds")
    return text[:-6] + "Z" if text.endswith("+00:00") else text


def hello_of(state, stamp=None):
    """The `hello` envelope for a tick: `revision` and `journal` as it said them."""
    return protocol.hello_envelope(state.get("revision") or 0,
                                   state.get("journal", False), now_iso(stamp))


def change_of(state, stamp=None, seen=None):
    """The `invalidate` for a tick that reported a change, or `None`.

    `protocol.sections_for` owns the map from a producer's file name to the
    registry's section keys. A tick that reports no change *for this reader*
    sends nothing (requirement 2.4), and so does a change that names no section:
    an `invalidate` with an empty list is a wake-up the client cannot act on, and
    a first tick over unchanged state is exactly that case.

    `seen` is the revision this reader has already been told about (its own
    `last_revision`, requirement 10.2). When the tick's `revision` is not above
    it, the tick is not a change for this reader and nothing is sent - the shared
    `changed` flag is deliberately not read here: the first subscriber to poll
    clears it and the second would then miss the tick.
    """
    revision = state.get("revision") or 0
    if seen is not None and revision <= seen:
        return None
    if seen is None and not state.get("changed"):
        return None
    sections = protocol.sections_for(state.get("stamps") or {})
    if not sections:
        return None
    return protocol.invalidate_envelope(revision, sections, now_iso(stamp))


def ping_of(state, stamp=None):
    """The `ping` envelope, carrying the revision the stream is at."""
    return protocol.ping_envelope(state.get("revision") or 0, now_iso(stamp))


def hold(stream, subscriber, watch, first, stamp=None, clock=None,
         ping_every=PING_SECONDS, poll=POLL_SECONDS, stop=None, writer=None):
    """Serve one connection until it ends; `True` unless `stop()` ended it.

    `stream` is the response's binary writer, `subscriber` this connection's bus
    queue, `watch()` one watcher tick, and `first` the `hello` frame built from
    the tick this connection opened on (`handlers/events.py` ticks once and builds
    `hello` from it, so the client's first frame and the first comparison speak of
    one instant). The loop awaits its own pulses: the subscriber queue is the
    primary source (every `invalidate` and the bus's `reload` arrive on it), and
    an idle poll reads one tick so a change that reached no publisher is still
    announced - this stream holds its own watcher, and a change must not have to
    wait for a publisher in another thread. A change the tick already covered is
    remembered by revision and scope list, so the next poll does not repeat it.

    `stop()` is the caller's own deadline; `None` means the connection decides.
    `writer(stream, message)` is the one seam a second transport needs: `None`
    is `write` (SSE), and a WebSocket passes a function that turns the same
    envelope dict into an RFC 6455 text frame (`ws_writer` in
    `handlers/events.py`). Nothing else in this loop knows the transport, so one
    loop serves both and they cannot drift apart. Cleanup is not this function's:
    call `finish(bus, subscriber)` in a `finally`.

    **Every subscriber sees every change (requirement 10.2).** The loop keeps its
    own `last_revision`, seeded from the `hello` tick the caller already made
    (`first` carries the revision this stream opened at), and a tick is a change
    *for this stream* exactly when `state["revision"]` is greater than it. The
    shared `changed` flag is never read here: the first stream to poll clears it,
    and a second stream would then never see that tick. After an `invalidate` is
    written, `last_revision` folds forward to that tick's revision - and only once
    the frame is out, because the ordering is what makes the sent revision mean
    "delivered", not merely "attempted". A failed write ends the stream (this
    function returns `True`), so nothing is re-sent inside this loop; a stream
    that is opened later starts from its own `hello` revision, not from where this
    one stopped.
    """
    sending = writer or write
    clock = clock or dt.datetime.now
    if not sending(stream, first):
        return True
    last_revision = first.get("revision") or 0
    announced = set()
    last_ping = clock()
    while True:
        if stop is not None and stop():
            return False
        # Short enough that a starved queue or an idle stretch cannot hold the
        # keep-alive back, and short enough that a client that left is noticed.
        message = subscriber.get_next(_wait(poll, ping_every))
        if message is CLOSED:
            return True                       # closed: `close()` wrote the sentinel
        if message is not None:
            if not sending(stream, message):
                return True
            continue
        # Idle: read one tick. A change the publisher never published (no other
        # tick runs a watcher, so the bus alone cannot see everything) is
        # announced here once and remembered, so the next poll does not repeat
        # it; then liveness, which the same tick stamps with its revision.
        state = watch()
        change = change_of(state, stamp, seen=last_revision)
        if change is not None and _key(change) not in announced:
            announced.add(_key(change))
            if not sending(stream, change):
                return True
            last_revision = max(last_revision, state.get("revision") or 0)
        if _due(last_ping, clock(), ping_every):
            if not sending(stream, ping_of(state, stamp)):
                return True
            last_ping = clock()


def _key(change):
    """The identity of an announcement: its revision and its scope list."""
    payload = change.get("payload") or {}
    return (change.get("revision"), tuple(payload.get("sections") or ()))


def _due(last_ping, now, ping_every):
    """True when an idle period has elapsed since `last_ping`."""
    return (now - last_ping).total_seconds() >= ping_every


def finish(bus, subscriber):
    """Remove this connection's subscriber; `count()` falls by one (requirement 4.3)."""
    return bus.drop(subscriber)
