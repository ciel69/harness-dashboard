"""`app/realtime/protocol.py` - the `job` envelope and its size limit (realtime task 2).

The SSE notice channel is gone (live-dashboard 19): `hello`, `invalidate`,
`ping` and `reload` had one reader (`handlers/events.py`) and it was deleted, so
this module keeps only what a live socket still carries - the `job` frame a run
publishes through `Hub.publish_job`.

**The shape.** One envelope is a dict, because a JSON frame is a dict and a
second representation would need a second serializer:

    {"v": 1, "type": "job", "revision": 0, "at": "...", "payload": {...}}

`v`, `type`, `revision`, `at` and `payload` are always there - the frame has one
shape, not four, so a client reads a field it can find in every message.

**The size is the protocol, not a detail.** A run's output tail is escaped
(`\\n`, `\\x1b`, `"`) far past its raw length, so the budget is measured on the
**serialized** frame: `harness/app/jobs.py` shrinks its tail until
`size(job_frame(...))` fits `MAX_BYTES` (requirement 1.2).

**The clock.** `at` is an ISO-8601 UTC stamp passed in by the caller: this
module reads no clock of its own, so a test can pin the frame.

Read-only by construction and import-free: nothing here opens a file, reads a
source or knows a transport. `ws.py` frames the dict on `/api/live`.
"""
from __future__ import annotations

import json

# The one version this module writes. A client that reads `v` is told which
# dialect it is being spoken to in; changing a field's meaning is version 2.
PROTOCOL_VERSION = 1

# Requirement 1.2: an envelope stays smaller than 4 KB. Measured on the frame
# as it goes on the wire - the UTF-8 bytes of `wire()`, which is what a
# WebSocket frame would carry.
MAX_BYTES = 4096

JOB = "job"

# The three states a job event reports. `started` has no outcome yet, so its
# `exitCode` and `ok` are `None`; `finished` carries the real ones; `cancelled`
# is a stop the human asked for, which is never a success.
JOB_STARTED = "started"
JOB_FINISHED = "finished"
JOB_CANCELLED = "cancelled"
JOB_STATES = (JOB_STARTED, JOB_FINISHED, JOB_CANCELLED)


class EnvelopeTooLarge(ValueError):
    """A message that would not fit in `MAX_BYTES`.

    Raised by `job_envelope` when a frame is bigger than the limit; `job_frame`
    never raises it - it is the unmeasured candidate a caller sizes itself.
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


def job_frame(revision, job_id, state, at, exit_code=None, ok=None,
              output_tail=None):
    """The `job` frame **without** the size check: `job_envelope` minus the refusal.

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
    """`job`: one run started, finished or was cancelled, refused above `MAX_BYTES`.

    `state` is one of `JOB_STATES`. `started` speaks before the run has an
    outcome, so `exitCode` and `ok` are `None` there; `finished` carries the
    process's own code and whether it counted as success; `cancelled` is the
    human stopping it, and a stopped run is never `ok`.

    `output_tail` is the run's output and belongs to a terminal frame only: a
    terminal state carries the key (an empty string when the run printed
    nothing), and `started` carries no such key at all - absent, not `None`, so
    a client that checks for output never draws an outcome that has not
    happened. The frame is refused above `MAX_BYTES`; `job_frame` is this
    function's frame without that refusal, for that measurement.

    `revision` is the client's revision the sender was at, or `0` with none: a
    job event is not a state change and never moves a revision.
    """
    message = job_frame(revision, job_id, state, at, exit_code=exit_code, ok=ok,
                        output_tail=output_tail)
    if size(message) >= MAX_BYTES:
        raise EnvelopeTooLarge(
            "job envelope is %d bytes (limit %d)" % (size(message), MAX_BYTES))
    return message
