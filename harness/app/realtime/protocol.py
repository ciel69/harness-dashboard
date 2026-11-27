"""`app/realtime/protocol.py` - the message shape, and nothing else (realtime task 2).

One `Envelope`, four kinds of notice, one size limit. The socket carries the
fact of a change; the payload it carries is a list of section names, never a
rendered block (design A9/A10, `docs/backend-architecture.md` section 4.2):

    hello       the connection is open: the current revision and whether the
                journal is readable - the `journal` half of requirement 2.3.
    invalidate  something changed: the revision it changed to, and which
                sections answer differently now.
    job         a run started, finished or was cancelled: which one, and its
                outcome. Not a state-file change, so it never moves a revision.
    ping        liveness: an idle connection must not be dropped by a proxy.
    reload      a subscriber fell too far behind: read everything again.

**The sizes are the protocol, not a detail.** A quarter of a megabyte of scope
ids is not a notice, it is the payload the socket exists to *avoid* carrying, so
an envelope is measured against `MAX_BYTES` (4096) on the way out and is refused
above it. A scope the frame cannot carry is moved into a `reload` - "what I have
is stale" is the same instruction and it is one message - so a scope list the
client cannot read still reports the truth. `reload.reason` says which happened:
`behind` (a slow subscriber, the bus's decision) or `oversize` (this one).

**The shape.** `Envelope` is a dict, because a JSON frame is a dict and a second
representation would need a second serializer:

    {"v": 1, "type": "hello", "revision": 4711, "at": "...", "payload": {...}}

`v` and `type` are always there; `revision` and `at` are always there, `None`
included - the frame has one shape, not four, so a client reads a field it can
find in every message (the brief's `Envelope = {"type", "revision", "at",
"payload"}`). The per-type payload holds the rest: `{"journal": bool}` for
`hello`, `{"sections": [...]}` for `invalidate`, `{"reason": "..."}` for
`reload`, `{}` for `ping`.

`sections` names **document paths** - the paths a block's `carries` owns
(`summary.spend`, `ledger`) - so an `invalidate` still says what answers
differently, and it can be handed to a client as the keys that moved. Two frames
assemble the list, and only these two:

* `hello_envelope(revision, journal, ...)` - one message for a new connection;
* `invalidate_envelope(revision, sections, ...)` - one message for a change.

A caller with a long list of changed sources (`watcher`'s `stamps`) turns it
into document paths through `sections_for`, which reads the block registry
(`app/blocks/registry.py`) rather than a copy of it: a block's `needs` are the
read labels it declares, so a source a block does not need can never name one of
its paths.

A producer's own vocabulary is not this module's: `sections_for` matches a
block's `needs` entry by equality *and* by prefix, so a source name a block
labels `journal` is found by the producer's `journal.events`, and a label the
producer spells `evals.runs` is found by a block's `evals`. The maps are
otherwise someone else's contract, and guessing at them here would duplicate it.

**The clock.** `at` is an ISO-8601 UTC stamp, `stamp()`'s `...Z` spelling, passed
in by the caller: this module reads no clock of its own, so a test can pin the
frame and the `hello` a connection sends is the instant that connection is
opened, not the instant the module was imported.

Read-only by construction and import-free: nothing here opens a file, reads a
source or knows a transport. `sse.py` and `ws.py` frame the same dict, and
`bus.py` publishes it - which is the whole reason the protocol is a module and
not a method on either.
"""
from __future__ import annotations

import json

from harness.app.blocks import registry as block_registry

# The one version this module writes. A client that reads `v` is told which
# dialect it is being spoken to in; changing a field's meaning is version 2.
PROTOCOL_VERSION = 1

# Requirement 1.2: an envelope stays smaller than 4 KB. Measured on the frame
# as it goes on the wire - the UTF-8 bytes of `wire()`, which is what a
# `Content-Length` or a WebSocket frame would carry.
MAX_BYTES = 4096

HELLO = "hello"
INVALIDATE = "invalidate"
JOB = "job"
PING = "ping"
RELOAD = "reload"

# Every type this module assembles. `job` (realtime task 7) is the fifth: a
# run's lifecycle reaches a client here, before the panel that draws it exists,
# so the client half has a fixed target to build against.
ENVELOPE_TYPES = (HELLO, INVALIDATE, JOB, PING, RELOAD)

# The three states a job event reports. `started` has no outcome yet, so its
# `exitCode` and `ok` are `None`; `finished` carries the real ones; `cancelled`
# is a stop the human asked for, which is never a success.
JOB_STARTED = "started"
JOB_FINISHED = "finished"
JOB_CANCELLED = "cancelled"
JOB_STATES = (JOB_STARTED, JOB_FINISHED, JOB_CANCELLED)

# Why a subscriber was told to read everything again. `behind` is the bus's
# overflow (requirement 4.2 - or a break, which is the same instruction), and
# `oversize` is a scope list too long for one frame.
BEHIND = "behind"
OVERSIZE = "oversize"


class EnvelopeTooLarge(ValueError):
    """A message that would not fit in `MAX_BYTES`.

    Raised by `envelope()` when a frame is bigger than the limit and cannot be
    narrowed; `invalidate_envelope` never raises it - it collapses to `reload`
    instead, because the client still has to be told that it is stale.
    """


def wire(message):
    """The UTF-8 JSON frame of one envelope: what actually goes on the wire.

    Compact separators and no ASCII escaping, so the measurement is the bytes a
    transport writes and not a debug rendering of them.
    """
    return json.dumps(message, ensure_ascii=False, separators=(",", ":"),
                      sort_keys=False).encode("utf-8")


def size(message):
    """The byte length of an envelope on the wire (see `wire`)."""
    return len(wire(message))


def envelope(kind, revision=None, at=None, payload=None):
    """One frame in the protocol's shape, refused above `MAX_BYTES`.

    `kind` is one of `ENVELOPE_TYPES`; an unknown one is a `ValueError`, because
    a type no client handles is a message that silently does nothing. `payload`
    defaults to `{}` and is expected to hold ids, scopes and flags - a rendered
    block belongs on `GET`, and the size limit is what makes that a rule.
    """
    if kind not in ENVELOPE_TYPES:
        raise ValueError("unknown envelope type: %r (known: %s)"
                         % (kind, ", ".join(ENVELOPE_TYPES)))
    message = {
        "v": PROTOCOL_VERSION,
        "type": kind,
        "revision": revision,
        "at": at,
        "payload": {} if payload is None else dict(payload),
    }
    if size(message) >= MAX_BYTES:
        raise EnvelopeTooLarge(
            "%s envelope is %d bytes (limit %d)" % (kind, size(message), MAX_BYTES))
    return message


def hello_envelope(revision, journal, at):
    """`hello`: the revision a new connection starts from, and the journal's health.

    The first message of every connection (requirement 1.1) and the answer a
    reconnect reads instead of downloading what it already has (1.5). `journal`
    is `False` on the ticks the watcher could not read the database (2.3).
    """
    return envelope(HELLO, revision=revision, at=at, payload={"journal": bool(journal)})


def invalidate_envelope(revision, sections, at):
    """`invalidate`: the revision moved, and these sections answer differently.

    Kept as a list in the order it was given - it is the order the caller
    derived, and a set would make two frames of the same change differ. An
    empty list is legal and means "something moved, no section I can name": the
    client compares its `revision` on the next `GET` (requirement 1.3).

    A scope list that does not fit in one frame becomes a `reload` with reason
    `oversize` rather than a frame the client cannot read.
    """
    names = [str(name) for name in sections or ()]
    try:
        return envelope(INVALIDATE, revision=revision, at=at,
                        payload={"sections": names})
    except EnvelopeTooLarge:
        return reload_envelope(revision, OVERSIZE, at)


def job_frame(revision, job_id, state, at, exit_code=None, ok=None,
              output_tail=None):
    """The `job` frame **without** the size check: `job_envelope` minus `envelope()`.

    Same shape, same keys, same casting as `job_envelope` - one owner of the
    payload, so a caller that has to measure a candidate before committing to it
    (a tail being shrunk to the wire's budget, `harness/app/jobs.py`) measures
    the real frame instead of a copy of it. It returns the dict unmeasured: it
    does not raise `EnvelopeTooLarge`, the caller that wants the guarantee asks
    `job_envelope` or compares `size()` itself.
    """
    if state not in JOB_STATES:
        raise ValueError("unknown job state: %r (known: %s)"
                         % (state, ", ".join(JOB_STATES)))
    payload = {
        "id": str(job_id),
        "state": state,
        "exitCode": None if exit_code is None else int(exit_code),
        "ok": None if ok is None else bool(ok),
    }
    if state != JOB_STARTED:
        payload["output_tail"] = "" if output_tail is None else str(output_tail)
    return {
        "v": PROTOCOL_VERSION,
        "type": JOB,
        "revision": revision,
        "at": at,
        "payload": payload,
    }


def job_envelope(revision, job_id, state, at, exit_code=None, ok=None,
                 output_tail=None):
    """`job`: one run started, finished or was cancelled.

    `state` is one of `JOB_STATES`. `started` speaks before the run has an
    outcome, so `exitCode` and `ok` are `None` there; `finished` carries the
    process's own code and whether it counted as success; `cancelled` is the
    human stopping it, and a stopped run is never `ok`.

    `output_tail` is the run's output and belongs to a terminal frame only: a
    terminal state carries the key (an empty string when the run printed
    nothing), and `started` carries no such key at all - absent, not `None`,
    so a client that checks for output never draws an outcome that has not
    happened. The frame is refused above `MAX_BYTES` like every other one: the
    tail fills a **serialized** budget, which escaping (`\n`, `\x1b`, `"`)
    inflates far past the raw text, so a producer that cuts its tail in raw
    bytes shrinks it until `size(job_frame(...))` fits (`harness/app/jobs.py`).
    `job_frame` is this function's frame without that refusal, for that
    measurement.

    `revision` is the watcher revision the sender was at, or `0` with none: a
    job event is not a state change and never moves a revision, it only lets a
    client tell which snapshot the outcome follows.
    """
    return envelope(JOB, revision=revision, at=at,
                    payload=job_frame(revision, job_id, state, at,
                                      exit_code=exit_code, ok=ok,
                                      output_tail=output_tail)["payload"])


def ping_envelope(revision, at):
    """`ping`: liveness, carrying the revision the sender is at (requirement 1.4)."""
    return envelope(PING, revision=revision, at=at, payload={})


def reload_envelope(revision, reason=BEHIND, at=None, journal=None):
    """`reload`: read everything again - the one message an overflow collapses to.

    `reason` is `behind` or `oversize`. `journal` is `None` unless the sender
    knows it; a `reload` that knows the journal is unreadable says so, exactly
    as `hello` does, so a client never has to guess why its data is stale.
    """
    payload = {"reason": reason}
    if journal is not None:
        payload["journal"] = bool(journal)
    return envelope(RELOAD, revision=revision, at=at, payload=payload)


def sections_for(names):
    """The document paths a producer's changed-source names reach.

    `names` is whatever the producer names its inputs - the keys of the
    watcher's `stamps` map are the `WATCHED_FILES` labels (`ledger`, `overhead`,
    `journal` behind `harness.db`, ...). The answer is a sorted list of the
    `carries` paths of every block whose `needs` reach a changed name, so an
    `invalidate` names what actually answers differently and nothing else.

    A block matches when one of its `needs` equals a changed name or starts with
    it followed by a dot (`journal` reaches a producer's `journal.events`), and
    the same in the other direction (a block that needs `ledger` is reached by a
    producer's `ledger.rows`). The result is sorted so two calls with the same
    names in a different order produce one frame, not two.

    `None` - or an empty set - changes nothing and answers `[]`: the caller with
    nothing to say sends nothing, rather than an `invalidate` naming no section
    and waking every client for no reason.
    """
    changed = {str(name) for name in (names or ()) if str(name)}
    if not changed:
        return []
    found = set()
    for descriptor in block_registry.all().values():
        for label in descriptor.needs:
            label = str(label)
            if (label in changed
                    or any(label.startswith(name + ".") for name in changed)
                    or any(name.startswith(label + ".") for name in changed)):
                found.update(descriptor.carries)
                break
    return sorted(found)


def is_valid(message):
    """True when `message` has the protocol's shape and fits in one frame.

    A read-side check for a transport that is handed a dict from somewhere else
    (a queue that accepts arbitrary objects, a test). It reads, it does not
    raise: an incoming frame is judged, never trusted into an exception.
    """
    if not isinstance(message, dict):
        return False
    if not isinstance(message.get("v"), int):
        return False
    if message.get("type") not in ENVELOPE_TYPES:
        return False
    for field in ("revision", "at", "payload"):
        if field not in message:
            return False
    if not isinstance(message.get("payload"), dict):
        return False
    return size(message) < MAX_BYTES
