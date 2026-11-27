"""`app/realtime/protocol.py` - the one frame left: `job` (live-dashboard 19).

`/api/live` has its own vocabulary in `live_protocol.py`. What both the block
socket and the eval runner still share is the `job` envelope: a run started,
finished or was cancelled. This module is that envelope and its size limit, and
nothing else - the last survivor of the SSE protocol, which task 19 deleted
together with the bus, the watcher, `sse.py` and the `/api/events` route.

    {"v": 1, "type": "job", "revision": 0, "at": "...", "payload": {...}}

`payload` is `id`, `state`, `exitCode`, `ok`, and - on a terminal state only -
`output_tail`. `revision` is `0` with no revision to name: a job event is not a
state change and never moves one, it only says which snapshot an outcome
follows.

**The size is the protocol.** `MAX_BYTES` (4096) is measured on the wire, not on
the raw text: escaping (`\n`, `\x1b`, `"`) inflates a tail far past its byte
count, so `harness/app/jobs.py` shrinks a tail until `size(job_frame(...))`
fits. A frame that does not fit is never published, which is why
`job_envelope` refuses above the limit instead of truncating.

Read-only by construction and import-free: nothing here opens a file, reads a
source or knows a transport.
"""
from __future__ import annotations

import json

# The one version this module writes. Changing a field's meaning is version 2.
PROTOCOL_VERSION = 1

# Requirement 1.2: an envelope stays smaller than 4 KB. Measured on the frame
# as it goes on the wire - the UTF-8 bytes of `wire()`, which is what a
# `Content-Length` or a WebSocket frame would carry.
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
    """A message that would not fit in `MAX_BYTES`."""


def wire(message):
    """The UTF-8 JSON frame of one envelope: what actually goes on the wire."""
    return json.dumps(message, ensure_ascii=False, separators=(",", ":"),
                      sort_keys=False).encode("utf-8")


def size(message):
    """The byte length of an envelope on the wire (see `wire`)."""
    return len(wire(message))


def envelope(kind, revision=None, at=None, payload=None):
    """One frame in the protocol's shape, refused at or above `MAX_BYTES`.

    Only `job` is built through this any more; the shape is kept because the
    runner's frames and the block socket's `job` frames are the same dict, and
    a second spelling of it would be a second contract.
    """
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


def job_frame(revision, job_id, state, at, exit_code=None, ok=None,
              output_tail=None):
    """The `job` frame **without** the size check: `job_envelope` minus `envelope()`.

    The caller that has to measure a candidate before committing to it (a tail
    being shrunk to the wire's budget, `harness/app/jobs.py`) measures the real
    frame instead of a copy of it. It returns the dict unmeasured: it does not
    raise `EnvelopeTooLarge`.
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

    `output_tail` belongs to a terminal frame only: a terminal state carries the
    key (an empty string when the run printed nothing), and `started` carries no
    such key at all - absent, not `None`, so a client that checks for output
    never draws an outcome that has not happened.
    """
    return envelope(JOB, revision=revision, at=at,
                    payload=job_frame(revision, job_id, state, at,
                                      exit_code=exit_code, ok=ok,
                                      output_tail=output_tail)["payload"])
