"""`app/realtime/` - the watcher, the revision and the transports (realtime spec).

`watcher.py` answers "has anything changed?" with one fingerprint and one
revision; later tasks add the envelope (`protocol.py`), the subscriber bus
(`bus.py`), SSE (`sse.py`) and WebSocket (`ws.py`) on top of it. Nothing here
builds a payload: the socket carries the fact of a change, `GET` carries the
data (design A9/A10).
"""
