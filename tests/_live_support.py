#!/usr/bin/env python3
"""Shared loopback client and block doubles for the `/api/live` owner tests.

live-dashboard 19 deleted `/api/events`: the SSE owner tests (`test_realtime.py`,
`test_watcher.py`, `test_bus.py`) were rewritten to the socket contract, and
`test_ws.py` lost its endpoint half. Three of those files need the same two
things, so they live here instead of three times over:

* `serve(context)` / `Socket` - a real `DashboardServer` on a free loopback port
  and a client that speaks RFC 6455 the way a browser does (masked frames in,
  unmasked frames out), so "the frame arrived" is a property of the socket and
  not of a function called by hand;
* `Descriptor` / `Registry` / `Result` / `Blocks` - the `BlockRuntime` seam
  `handlers/live.py` reads (registry, store, hub), so a test can drive the real
  transport and the real hub without waiting for a real collector.

The store, the hub and both protocols are the production ones; only the registry
and its collectors are doubles, because these files own the transport path and
not the block engine.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""
from __future__ import annotations

import json
import socket
import struct
import threading
import time

from harness.app import server as web
from harness.app.blocks.hub import Hub
from harness.app.blocks.store import BlockStore
from harness.app.realtime import live_protocol, ws

# The key of RFC 6455 section 1.3 and the two bytes that end an HTTP head.
RFC_KEY = "dGhlIHNhbXBsZSBub25jZQ=="
CRLF = b"\r\n\r\n"
ROUTE = "/api/live"


def client_frame(opcode, payload, fin=True, mask=b"\x01\x02\x03\x04"):
    """One masked client frame, the way a browser writes it."""
    length = len(payload)
    first = (0x80 if fin else 0x00) | opcode
    if length <= 125:
        head = bytes((first, 0x80 | length))
    elif length <= 0xFFFF:
        head = bytes((first, 0x80 | 126)) + struct.pack("!H", length)
    else:
        head = bytes((first, 0x80 | 127)) + struct.pack("!Q", length)
    key = bytes(mask) * (length // 4 + 1)
    return head + bytes(mask) + bytes(a ^ b for a, b in zip(payload, key))


def serve(context):
    """A `DashboardServer` over `context` on a free loopback port.

    Answers `(server, port, stop)`; `stop()` shuts the thread down and is safe to
    call once. `127.0.0.1:0` lets the OS pick the port, which is what a test
    needs - the live socket accepts only a loopback name and this server's port.
    """
    server = web.make_server("127.0.0.1", 0, context)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)

    return server, server.server_address[1], stop


class Socket:
    """One upgraded `/api/live` connection: frames in, frames out.

    The `101` and the first frame can arrive in one `recv`, so the bytes read
    with the head are kept and handed out in order rather than dropped.
    """

    def __init__(self, port, path=ROUTE, head_only=False, headers=None):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.buffer = b""
        method = b"HEAD" if head_only else b"GET"
        lines = {
            "Host": "127.0.0.1:%d" % port,
            "Upgrade": "websocket",
            "Connection": "Upgrade",
            "Sec-WebSocket-Key": RFC_KEY,
            "Sec-WebSocket-Version": "13",
        }
        lines.update(headers or {})
        text = method + b" " + path.encode() + b" HTTP/1.1\r\n"
        text += b"".join(("%s: %s\r\n" % (name, value)).encode()
                         for name, value in lines.items() if value is not None)
        self.sock.sendall(text + b"\r\n")
        head = b""
        while CRLF not in head:
            piece = self.sock.recv(65536)
            if not piece:
                break
            head += piece
        self.head, _, self.buffer = head.partition(CRLF)

    @property
    def status(self):
        """The status code of the response head, as an int."""
        return int(self.head.split(b"\r\n", 1)[0].split()[1])

    def take(self, count, timeout=10.0):
        """Exactly `count` bytes, in order, through whatever the head already read."""
        self.sock.settimeout(timeout)
        while len(self.buffer) < count:
            piece = self.sock.recv(65536)
            if not piece:
                raise AssertionError("socket ended with %d of %d bytes"
                                     % (len(self.buffer), count))
            self.buffer += piece
        out, self.buffer = self.buffer[:count], self.buffer[count:]
        return out

    def frame(self, timeout=10.0):
        """The next server frame as `(opcode, payload)`."""
        head = self.take(2, timeout)
        opcode = head[0] & 0x0F
        assert not head[1] & 0x80, "a server frame came back masked"
        length = head[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", self.take(2, timeout))[0]
        elif length == 127:
            length = struct.unpack("!Q", self.take(8, timeout))[0]
        return opcode, self.take(length, timeout)

    def message(self, timeout=10.0):
        """The next text frame, parsed."""
        opcode, payload = self.frame(timeout)
        assert opcode == ws.TEXT, "expected a text frame, got opcode %d" % opcode
        return json.loads(payload.decode("utf-8"))

    def send(self, payload):
        """One masked text frame from a dict or from raw bytes."""
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.sock.sendall(client_frame(ws.TEXT, data))

    def wait_for(self, kind, block=None, timeout=10.0):
        """Read frames until one of `kind` (and `block`) arrives."""
        deadline = time.monotonic() + timeout
        while time.monotonic() <= deadline:
            message = self.message(timeout)
            if message.get("type") == kind and (block is None
                                                or message.get("block") == block):
                return message
        raise AssertionError("no %s frame arrived" % kind)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


class Result:
    """One collector's answer: the data and the warnings a frame carries."""

    def __init__(self, data, warnings=()):
        self.data = data
        self.warnings = tuple(warnings)


class Descriptor:
    """A block descriptor with the duck-typed surface the scheduler reads."""

    def __init__(self, block_id, collector=None, needs=("ledger",)):
        self.id = block_id
        self.needs = tuple(needs)
        self.collector = collector or (lambda context: Result({block_id: 1}))
        self.clock = "none"
        self.slow = False
        self.deadline = None
        self.warm = False
        self.inline = False
        self.carries = (block_id,)


class Registry:
    """`get`/`has`/`ids`/`warm_ids` over a fixed list of descriptors."""

    def __init__(self, descriptors):
        self._by_id = {item.id: item for item in descriptors}
        self._order = [item.id for item in descriptors]

    def get(self, block_id):
        return self._by_id.get(block_id)

    def has(self, block_id):
        return block_id in self._by_id

    def ids(self):
        return list(self._order)

    def warm_ids(self):
        return []


class Blocks:
    """The `BlockRuntime` seam `handlers/live.py` reads: registry, store, hub."""

    def __init__(self, descriptors):
        self.registry = Registry(descriptors)
        self.store = BlockStore()
        self.hub = Hub()
        self.wanted = []

    def has(self, block_id):
        return self.registry.has(block_id)

    def want(self, block_id):
        self.wanted.append(block_id)

    def frame_of(self, block_id, entry=None):
        entry = entry or self.store.get(block_id)
        return live_protocol.block_frame(block_id, entry.revision, entry.data_bytes,
                                         entry.at, entry.warnings)


def two_blocks():
    """The standard pair: one data block and the shell, both stored."""
    blocks = Blocks([Descriptor("overview.kpi"), Descriptor("meta.shell")])
    blocks.store.put("overview.kpi", Result({"summary": {"counts": {"rows": 4}}}))
    blocks.store.put("meta.shell", Result({"allowRun": False}))
    return blocks
