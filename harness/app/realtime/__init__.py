"""`app/realtime/` - the WebSocket transport and the job frame (live-dashboard).

Two modules remain. `ws.py` is the RFC 6455 framing both sockets share, and
`live_protocol.py` is the `/api/live` block vocabulary (v2). `protocol.py`
carries the one envelope still spoken to both: the `job` frame a run publishes.

The SSE channel - `sse.py`, `bus.py`, `watcher.py`, `handlers/events.py` and the
`/api/events` route - was deleted by live-dashboard 19: `job` frames travel over
`/api/live` through `blocks/hub.py`, and a source change reaches the page as a
new block revision. Nothing here builds a payload: the socket carries the fact
of a change, `GET` carries the data (design A9/A10).
"""
