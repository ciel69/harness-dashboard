"""`app/realtime/live_protocol.py` - the `/api/live` frame vocabulary, v2 (live-dashboard 1).

One connection per tab, one subscription per block, and four frames that answer
it. The bytes are built here and nowhere else, so the hub, the handler and a
test all speak one spelling:

    hello   {"type": "hello", "v": 2, "boot": "<process id>", "blocks": [...],
             "limits": {"maxSubscriptions": 32, "pingSeconds": 20}}
    block   {"type": "block", "block", "revision", "at", "data", "warnings"?}
    error   {"type": "error", "block"?, "code", "message"}
    ping    {"type": "ping", "at"}

A `job` frame is not built here: it is `realtime/protocol.py:job_envelope`, the
SSE envelope, unchanged (requirement 2.11 says the format does not move), and
the hub forwards its own bytes.

**The block frame splices pre-serialized data.** `block_frame` takes the block's
`data` as *bytes* already serialized once by the store, so the writer does no
serialization per subscriber and a 2 MiB frame is one `sendall` of three pieces
(properties P10/P4: memory is bounded by the subscriptions, not by a backlog).
The owner's contract is the three keys `block`, `revision`, `data`; `type`,
`at` and `warnings` are the additions of v2, and `revision` is `0 <= r < 2^53`
everywhere.

**Client messages are parsed, not trusted.** `parse_client` answers
`(op, refs)` for a valid `subscribe`/`unsubscribe` and raises `ValueError` with a
`.code` (`bad_request`) for anything else: not JSON, not an object, no `op`, an
unknown `op`, `blocks` not a list, a ref that is not an object or has no `id`,
or a `have` that is not a non-negative integer. **Unknown keys in a ref are a
`bad_request`**: v2 has no subscription parameters, and silently ignoring one
would let a client believe it subscribed to something the server never sent. The
size cap is the caller's: a message over `MAX_CLIENT_MESSAGE` is a close 1009
before it is even parsed.
"""
from __future__ import annotations

import json
import uuid

# The protocol this server speaks. v1 was the SSE envelope; v2 is blocks.
PROTOCOL_VERSION = 2

# The largest client message accepted, in bytes; bigger is close 1009.
MAX_CLIENT_MESSAGE = 64 * 1024

# The application keep-alive: one `ping` frame after this long with nothing sent.
PING_SECONDS = 20.0

# The subscription cap the hub enforces, advertised in `hello` so a client reads
# the limit from the frame instead of carrying a copy of it.
MAX_SUBSCRIPTIONS = 32

# The only operations v2 knows.
SUBSCRIBE = "subscribe"
UNSUBSCRIBE = "unsubscribe"
_OPERATIONS = (SUBSCRIBE, UNSUBSCRIBE)

# The ref keys v2 accepts. Anything else is a `bad_request` (no `params` in v2).
_REF_KEYS = ("id", "have")

# The process id every connection's `hello` names, decided once per import.
BOOT_ID = uuid.uuid4().hex[:12]

# The revision range: `Number.MAX_SAFE_INTEGER` in JS, spelled once here.
MAX_REVISION = (1 << 53) - 1


def _dumps(value):
    """One wire text: compact, UTF-8, no ASCII escaping (the data decides)."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                      default=str)


def hello(boot, ids, at):
    """The first frame: the protocol version, the process, the blocks, the limits."""
    return _dumps({"type": "hello", "v": PROTOCOL_VERSION, "boot": boot,
                   "blocks": list(ids),
                   "limits": {"maxSubscriptions": MAX_SUBSCRIPTIONS,
                              "pingSeconds": PING_SECONDS}}).encode("utf-8")


def block_frame(block, revision, data_bytes, at, warnings=()):
    """One block frame; `data_bytes` is the block's already-serialized `data`.

    The three pieces are joined, never re-serialized: a frame's size is its
    prefix plus the stored bytes, which is what makes "4 MiB reaches a slow
    peer" a property of the store rather than of this function.
    """
    prefix = ('{"type":"block","block":%s,"revision":%d,"at":%s,"data":'
              % (_dumps(block), int(revision), _dumps(at)))
    tail = ""
    if warnings:
        tail = ',"warnings":' + _dumps(list(warnings))
    return prefix.encode("utf-8") + data_bytes + (tail + "}").encode("utf-8")


def error_frame(block, code, message):
    """One error frame, for a whole message or for a single subscription ref."""
    payload = {"type": "error", "code": str(code), "message": str(message)}
    if block is not None:
        payload["block"] = block
    return _dumps(payload).encode("utf-8")


def ping_frame(at):
    """The application keep-alive frame."""
    return _dumps({"type": "ping", "at": at}).encode("utf-8")


def parse_client(raw):
    """`(op, refs)` out of one client message, or `ValueError` with `.code`.

    `refs` keeps the client's order and each ref's keys, so the hub can name the
    block an error is about. `have` is normalised to an `int` when present and
    is never tolerated as a string: a string compare would silently miss every
    reconnect and re-send every block.
    """
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        message = json.loads(text)
    except (UnicodeDecodeError, ValueError) as exc:
        raise _bad("client message is not JSON: %s" % exc) from exc
    if not isinstance(message, dict):
        raise _bad("client message is not an object")
    op = message.get("op")
    if op not in _OPERATIONS:
        raise _bad("unknown op: %r" % (op,))
    blocks = message.get("blocks")
    if not isinstance(blocks, list):
        raise _bad("blocks must be a list")
    refs = []
    for ref in blocks:
        if not isinstance(ref, dict):
            raise _bad("each block ref must be an object")
        extra = set(ref) - set(_REF_KEYS)
        if extra:
            raise _bad("unknown keys in a block ref: %s" % ", ".join(sorted(extra)))
        block_id = ref.get("id")
        if not isinstance(block_id, str) or not block_id:
            raise _bad("each block ref needs a string id")
        clean = {"id": block_id}
        if "have" in ref:
            have = ref["have"]
            if isinstance(have, bool) or not isinstance(have, int) or have < 0:
                raise _bad("have must be a non-negative integer")
            clean["have"] = have
        refs.append(clean)
    return op, refs


def _bad(message):
    """A `ValueError` that carries the protocol's error code."""
    error = ValueError(message)
    error.code = "bad_request"
    return error
