"""`app/blocks/hub.py` - connections, their subscriptions, and the job fan-out (live-dashboard 1).

A connection is a `Session`; the hub is the table of them. Three decisions are
its own and none of them belongs to a transport:

* **There is no frame queue per block.** A session keeps *one pending value per
  subscribed block*, keyed by block id, in an ordered ready queue. A publisher
  that finds the block already pending replaces the bytes in place; a slow
  client therefore receives the current value next time it writes, never a
  backlog (design decision 5, property P4). Memory per session is bounded by its
  subscriptions plus eight job frames, not by how far behind it is.
* **`job` frames go to every open session**, subscribed to nothing or not - that
  is what keeps `subscribeJobs` meaningful once SSE is gone. The queue is bounded
  at eight frames per session with the oldest evicted, and `publish_job` never
  raises: it answers `True` when the envelope was accepted for fan-out (zero
  sessions too - the run is still readable through `GET /api/eval-job*`) and
  `False` only for something that is not a dict, which is the contract
  `EvalJobs._publish_job` needs.
* **Errors are published as frames, once per change.** `publish_error` puts an
  `error` frame in the block's slot; the store's `mark_error` decides "changed",
  so ten failed builds of one block are one frame.

The legacy SSE bus is reachable through `legacy_job_sink` until task 19: the same
envelope is also handed to `bus.publish`, so the old `/api/events` stream keeps
noticing a run while `EvalJobs` publishes through this hub.

Nothing here writes a socket: `take` hands `(block, revision, bytes)` triples to
the handler's writer, which records the revision it actually sent and is where a
dead connection is noticed. That separation is why the fan-out cannot block on a
client and why the hub has no thread of its own.
"""
from __future__ import annotations

import itertools
import json
import threading
import time

from harness.app.realtime import live_protocol

# The design's limits: sixteen connections, thirty-two block subscriptions each.
MAX_CONNECTIONS = 16
MAX_SUBSCRIPTIONS = live_protocol.MAX_SUBSCRIPTIONS

# The `job` queue per session: eight frames, the oldest evicted (design).
JOB_QUEUE = 8


class Session:
    """One open connection: subscriptions, one pending frame per block, job queue.

    `_pending` maps a block id to its slot in `_ready`, so "the block already has
    an unsent frame" is a dictionary lookup and the newer bytes win without
    appending a second truth. A said frame (`hello`, `ping`, an operation error)
    has no block to key on: it goes straight into the ready queue in order.
    """

    def __init__(self, sid, label="", clock=None):
        self.sid = sid
        self.label = label
        self.subscriptions = {}             # block id -> last revision sent
        self.gone = False
        self._ready = []                    # [(block, revision, frame)] in order
        self._pending = {}                  # block id -> index into `_ready`
        self._jobs = []                     # [(None, None, frame)], max JOB_QUEUE
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._last_write = self._clock()

    # -- writes ------------------------------------------------------------- #

    def push(self, block_id, frame, revision=None):
        """Set the pending frame for `block_id`; a newer frame replaces it whole."""
        with self._lock:
            if self.gone:
                return False
            slot = self._pending.get(block_id)
            triple = (block_id, revision, frame)
            if slot is None:
                self._pending[block_id] = len(self._ready)
                self._ready.append(triple)
            else:
                self._ready[slot] = triple
            self._wake.notify_all()
            return True

    def say(self, frame):
        """Queue one frame that has no block (`hello`, `ping`, an operation error)."""
        with self._lock:
            if self.gone:
                return False
            self._ready.append((None, None, frame))
            self._wake.notify_all()
            return True

    def push_job(self, frame):
        """Queue one `job` frame; the oldest goes when the queue is full."""
        with self._lock:
            if self.gone:
                return False
            self._jobs.append((None, None, frame))
            if len(self._jobs) > JOB_QUEUE:
                del self._jobs[0]
            self._wake.notify_all()
            return True

    def touch(self):
        """Record a successful write; the keep-alive is measured from it."""
        with self._lock:
            self._last_write = self._clock()

    def idle_for(self):
        """Seconds since the last frame actually went out."""
        return self._clock() - self._last_write

    def take(self, timeout):
        """The frames ready to write, as `(block, revision, bytes)` triples.

        Blocks `timeout` seconds for the first frame; `[]` after the wait is the
        writer's cue to send a keep-alive, not an error. Block frames come in the
        order they were first queued, `job` frames last; the caller records each
        block's revision with `mark_sent` once it has written the bytes.
        """
        deadline = self._clock() + timeout
        with self._lock:
            while not self.gone and not (self._ready or self._jobs):
                left = deadline - self._clock()
                if left <= 0:
                    return []
                self._wake.wait(min(left, 0.25))
            if self.gone:
                return []
            out = self._ready + self._jobs
            self._ready, self._jobs = [], []
            self._pending.clear()
            return out

    def mark_sent(self, block_id, revision):
        """Record that `revision` of `block_id` went on the wire (the `have` rule)."""
        if block_id is not None:
            self.subscriptions[block_id] = revision
            self._last_write = self._clock()

    def close(self):
        """Drop the connection: no further frame is accepted, a waiting writer wakes."""
        with self._lock:
            self.gone = True
            self._ready, self._jobs = [], []
            self._pending.clear()
            self._wake.notify_all()


def _knows(known, block_id):
    """`known` may be a container of ids or a predicate - both mean the same."""
    if callable(known):
        return bool(known(block_id))
    return block_id in known


class Hub:
    """The table of open sessions, their subscriptions and the `job` fan-out."""

    MAX_CONNECTIONS = MAX_CONNECTIONS
    MAX_SUBSCRIPTIONS = MAX_SUBSCRIPTIONS

    def __init__(self, legacy_job_sink=None, clock=None):
        self.legacy_job_sink = legacy_job_sink
        self._sessions = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._clock = clock or time.monotonic

    # -- connections -------------------------------------------------------- #

    def open(self, label=""):
        """One new session, or `None` when the connection limit is reached."""
        with self._lock:
            if len(self._sessions) >= MAX_CONNECTIONS:
                return None
            session = Session("s%d" % next(self._ids), label=label, clock=self._clock)
            self._sessions[session.sid] = session
            return session

    def drop(self, session):
        """Remove `session`; idempotent, so a reader and a writer may both call it."""
        if session is None:
            return
        with self._lock:
            self._sessions.pop(session.sid, None)
        session.close()

    def count(self):
        """How many connections are open."""
        with self._lock:
            return len(self._sessions)

    def sessions(self):
        """A snapshot of the open sessions (publishers walk this, not the table)."""
        with self._lock:
            return list(self._sessions.values())

    def wanted(self):
        """Every block at least one session is subscribed to."""
        with self._lock:
            wanted = set()
            for session in self._sessions.values():
                wanted.update(session.subscriptions)
            return wanted

    # -- subscriptions ------------------------------------------------------ #

    def subscribe(self, session, refs, known, snapshot):
        """Subscribe `session` to `refs`; answers the error frames, by ref.

        `known` answers "is this a block id?" and `snapshot(block_id)` returns
        `(revision, frame_or_None)`. For each ref, in the client's order:

        * an unknown id answers `error/unknown_block` for that ref only;
        * a known id over the session's limit answers `error/limit`;
        * otherwise the id is subscribed (idempotently) and, when the ref's `have`
          is absent or differs from the stored revision, the stored frame is
          queued - property P7: same revision, no frame.

        The other refs of a message are always served: one bad ref never cancels
        its neighbours.
        """
        errors = []
        for ref in refs:
            block_id = ref["id"]
            if not _knows(known, block_id):
                errors.append(live_protocol.error_frame(
                    block_id, "unknown_block", "unknown block: %s" % block_id))
                continue
            if (block_id not in session.subscriptions
                    and len(session.subscriptions) >= MAX_SUBSCRIPTIONS):
                errors.append(live_protocol.error_frame(
                    block_id, "limit",
                    "subscription limit reached: %d" % MAX_SUBSCRIPTIONS))
                continue
            session.subscriptions.setdefault(block_id, None)
            revision, frame = snapshot(block_id)
            have = ref.get("have")
            if frame is not None and (have is None or have != revision):
                session.push(block_id, frame, revision)
        return errors

    def unsubscribe(self, session, refs):
        """Remove `refs`' ids from `session`; repeat and unknown ids are no-ops."""
        for ref in refs:
            block_id = ref["id"]
            session.subscriptions.pop(block_id, None)
            with session._lock:
                slot = session._pending.pop(block_id, None)
                if slot is not None:
                    session._ready[slot] = None

    # -- publishing --------------------------------------------------------- #

    def publish(self, block_id, frame, revision=None):
        """Put `frame` in the slot of every session subscribed to `block_id`.

        Answers how many sessions took it. A session whose recorded revision is
        already this one is skipped: it already has that state on the wire.
        """
        sent = 0
        for session in self.sessions():
            if block_id not in session.subscriptions:
                continue
            if revision is not None and session.subscriptions.get(block_id) == revision:
                continue
            if session.push(block_id, frame, revision):
                sent += 1
        return sent

    def publish_error(self, block_id, frame):
        """Put one `error` frame in the slot of every session subscribed to it."""
        sent = 0
        for session in self.sessions():
            if block_id not in session.subscriptions:
                continue
            if session.push(block_id, frame):
                sent += 1
        return sent

    def publish_job(self, envelope, frame=None):
        """Fan one `job` envelope out to **every** open session; nothing raises.

        The envelope is forwarded to `legacy_job_sink` (the SSE bus) when one was
        given, before the fan-out - the old stream keeps noticing a run while
        `EvalJobs` publishes here. `frame` is the envelope's wire bytes when the
        caller has them; otherwise the envelope is serialized once here.

        `True` when accepted for fan-out (also with zero sessions, and also when
        the legacy sink itself failed - the `job` path is this hub's); `False`
        only for a payload that is not a dict.
        """
        if not isinstance(envelope, dict):
            return False
        if self.legacy_job_sink is not None:
            try:
                self.legacy_job_sink(envelope)
            except Exception:  # noqa: BLE001 - a broken stream is not a failed run
                pass
        if frame is None:
            try:
                frame = json.dumps(envelope, ensure_ascii=False,
                                   separators=(",", ":"), default=str).encode("utf-8")
            except (TypeError, ValueError):
                return True                 # accepted as an envelope, unframeable
        for session in self.sessions():
            session.push_job(frame)
        return True
