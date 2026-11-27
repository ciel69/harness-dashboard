"""`app/realtime/` - the live-socket protocol and RFC 6455 transport.

`live_protocol.py` is the block socket's frame shape; `protocol.py` is the
`job` envelope a run publishes; `ws.py` is the handshake and framing under them.
Nothing here builds a payload: the socket carries the fact of a change, the
frame carries the block (design A9/A10).

The watcher, the subscriber bus and the SSE transport are gone (live-dashboard
19): `/api/events` had one reader and the live socket replaced it.
"""
