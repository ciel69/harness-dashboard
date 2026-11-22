"""`GET /api/events` - the SSE stream: one `hello`, then notices until the socket closes (realtime task 3).

The handler owns the *route*, `app/realtime/sse.py` owns the *order* and the
*framing*: this module answers a request by opening the stream with the headers
that make it a stream, and hands the loop to `sse.hold`. What is decided here
and nowhere else:

* **the route** - `GET /api/events`, registered in `app/server.py` alongside the
  others. `HEAD` reaches it and gets the headers with no body: a stream has no
  body a HEAD can measure, and answering the headers keeps `curl -I` honest;
* **the connection's two objects** - the process's `Watcher` and `Bus`
  (`ServerContext.watcher` / `.bus`). Both may be absent: a context built by a
  test that only exercises JSON routes has no realtime stack, and then the
  endpoint answers 503 instead of inventing one. The endpoint never builds a
  watcher of its own - a second watcher means a second revision;
* **`Cache-Control: no-cache`** and the SSE media type, then the `hello` - the
  first frame, before anything else, per requirement 1.1. The loop itself is
  `sse.hold`, whose `finish` drops the subscriber when the socket ends. The
  keep-alive period comes from `ctx.ping_every` - `realtime.sse.PING_SECONDS`
  in a process, lower in a test so twenty seconds is not the price of the check.

Read-only by construction: the request reads `watcher` and `bus`, and the loop
does the same. Nothing here writes a file or builds a payload.
"""
from __future__ import annotations

from harness.app.realtime import sse

# The route this module answers.
ROUTE = "/api/events"

# The response when the process has no realtime stack to stream from: the
# route exists, the context it is asked of cannot serve it.
NO_STACK = ("this process was started without the realtime watcher; "
            "GET %s needs it" % ROUTE)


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


def handle(request, ctx):
    """Answer `GET /api/events`: the stream, or 503 when nothing can serve it."""
    realtime = stack(ctx)
    if realtime is None:
        request.send_json(503, {"error": NO_STACK, "kind": "realtime"})
        return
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


def _stop_for(socket):
    """The caller's deadline: a client that sends more, or one that went away.

    A client that closed its tab fails the next write (`sse.write` -> `False`),
    and `bus.close()` wakes a shut-down stream. This predicate covers the window
    between two writes: any byte readable on a connection that is never read
    from is either a pipelined request nobody will answer (a client that is done
    with this HTTP/1.x connection) or EOF, and either one ends the stream rather
    than holding a subscriber for a socket no one is listening on.
    """
    import select

    def stop():
        try:
            return bool(select.select([socket], [], [], 0)[0])
        except (OSError, ValueError):
            return True

    return stop