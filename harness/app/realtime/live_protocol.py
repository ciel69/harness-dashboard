"""`app/realtime/live_protocol.py` - the `/api/live` frame vocabulary, v2 (live-dashboard 1).

**This module is the public contract.** The server and the page speak v2 and
nothing else, so the whole of v2 is written down here and nowhere else: the
frame types below, the one message shape the client may send, and the one error
code a refused message carries. A behaviour missing from this docstring is
missing from the protocol.

Server frames (JSON text, one WebSocket text frame each, no trailing newline):

    hello   {"type": "hello", "v": 2, "boot": "<process id>", "blocks": [...],
             "limits": {"maxSubscriptions": 32, "pingSeconds": 20}}
    block   {"type": "block", "block", "revision", "at", "data", "warnings"?}
    error   {"type": "error", "block"?, "code", "message"}
    ping    {"type": "ping", "at"}

`hello` is the first frame of every connection and carries every block id the
server knows and both limits, so a client reads 32/20 s from the frame instead
of carrying a copy. `block` is one block's current value; `revision` is a 53-bit
integer (`0 <= r < 2**53`) and the client's `have` compares against it. `error`
names a block when the error is about one ref (`unknown_block`, `limit`) and
carries no `block` when it is about the whole message (`bad_request`). `ping` is
the application keep-alive, written after `PING_SECONDS` of silence; the client
answers nothing and only resets its own watchdog on any frame.

A `job` frame is not built here: it is `realtime/protocol.py:job_envelope`, the
SSE envelope, unchanged (requirement 2.11 says the format does not move), and
the hub forwards its own bytes.

Client messages (one WebSocket text frame, UTF-8 JSON, at most
`MAX_CLIENT_MESSAGE` bytes):

    {"op": "subscribe",   "blocks": [{"id": "overview.kpi", "have": 42}, {"id": "tasks.rows"}]}
    {"op": "unsubscribe", "blocks": [{"id": "overview.kpi"}]}

`parse_client` answers `(op, refs)` and raises a `ValueError` carrying
`.code == "bad_request"` with a message that says exactly which rule broke:

    * not valid UTF-8, or not JSON            -> "client message is not JSON: ..."
    * not a JSON object                       -> "client message is not an object"
    * no `op`, or an `op` other than the two  -> "unknown op: ..."
    * `blocks` absent or not a list           -> "blocks must be a list"
    * a ref that is not an object             -> "each block ref must be an object"
    * a ref with a key other than id/have     -> "unknown keys in a block ref: ..."
    * a ref with no string `id`, or `""`      -> "each block ref needs a string id"
    * a `have` that is not a non-negative int -> "have must be a non-negative integer"

**A refused message keeps the connection and answers one `error/bad_request`.**
The size cap is the caller's and is a transport rule, not a message rule: a
client message over `MAX_CLIENT_MESSAGE` is answered with `close 1009` before it
is parsed (`handlers/live.py`), because one 2 MiB paste is not a protocol error
to reason about but a frame the server will not buffer.

**The block frame splices pre-serialized data.** `block_frame` takes the block's
`data` as *bytes* already serialized once by the store, so the writer does no
serialization per subscriber and a 2 MiB frame is one `sendall` of three pieces
(properties P10/P4: memory is bounded by the subscriptions, not by a backlog).
The owner's contract is the three keys `block`, `revision`, `data`; `type`,
`at` and `warnings` are the additions of v2, and `revision` is validated into
`0 <= r < 2**53` everywhere.

**No subscription parameters.** v2 has no `params`; a ref carrying any key but
`id`/`have` is `bad_request`, because silently ignoring it would let a client
believe it subscribed to something the server never sent.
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

# The one error code a refused client message carries, and the transport code a
# frame too big for the socket is closed with (RFC 6455 1009).
BAD_REQUEST = "bad_request"
TOO_BIG_CLOSE = 1009


def _dumps(value):
    """One wire text: compact, UTF-8, no ASCII escaping (the data decides)."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                      default=str)


def _revision(value):
    """`revision` as the wire's 53-bit integer (a float or a string would not compare)."""
    number = int(value)
    if not 0 <= number <= MAX_REVISION:
        raise ValueError("revision %r is outside 0 <= r < 2**53" % (value,))
    return number


def hello(boot, ids, at):
    """The first frame: the protocol version, the process, the blocks, the limits.

    `at` is accepted for symmetry with the other builders and is not on the wire:
    `hello` describes the process, not an instant, and a client must not age it.
    """
    return _dumps({"type": "hello", "v": PROTOCOL_VERSION, "boot": boot,
                   "blocks": list(ids),
                   "limits": {"maxSubscriptions": MAX_SUBSCRIPTIONS,
                              "pingSeconds": PING_SECONDS}}).encode("utf-8")


def block_frame(block, revision, data_bytes, at, warnings=()):
    """One block frame; `data_bytes` is the block's already-serialized `data`.

    The pieces are joined, never re-serialized: a frame's size is its prefix plus
    the stored bytes, which is what makes "4 MiB reaches a slow peer" a property
    of the store rather than of this function. `revision` is checked to be a
    53-bit integer (design: the number is a safe integer everywhere).
    """
    prefix = ('{"type":"block","block":%s,"revision":%d,"at":%s,"data":'
              % (_dumps(block), _revision(revision), _dumps(at)))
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
    block an error is about. `have` is normalised to an `int` when present and is
    never tolerated as a string: a string compare would silently miss every
    reconnect and re-send every block. The message-level rules are the module
    docstring's list; the only code carried is `BAD_REQUEST`.
    """
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        message = json.loads(text)
    except (UnicodeDecodeError, ValueError, TypeError) as exc:
        raise _bad("client message is not JSON: %s" % exc) from exc
    if not isinstance(message, dict):
        raise _bad("client message is not an object")
    op = message.get("op")
    if op not in _OPERATIONS:
        raise _bad("unknown op: %r" % (op,))
    blocks = message.get("blocks")
    if not isinstance(blocks, list):
        raise _bad("blocks must be a list")
    refs = [parse_ref(ref) for ref in blocks]
    return op, refs


def parse_ref(ref):
    """One normalised block ref `{"id": str, "have"?: int}`, or `ValueError`."""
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
        # `bool` is an `int` in Python and `True` is not a revision.
        if isinstance(have, bool) or not isinstance(have, int) or have < 0:
            raise _bad("have must be a non-negative integer")
        clean["have"] = have
    return clean


def _bad(message):
    """A `ValueError` that carries the protocol's only error code."""
    error = ValueError(message)
    error.code = BAD_REQUEST
    return error
