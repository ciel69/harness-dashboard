"""`app/blocks/scheduler.py` - fingerprints, clock buckets, two pools (live-dashboard 1).

There is no "tick". A block is rebuilt when one of **two** things happens and
neither is a timer of its own:

* a fingerprint of one of its `needs` labels moved (a file's `(mtime_ns, size)`,
  the journal's `MAX(events.id)`, a directory listing) - polled every `poll`
  seconds while a connection is open and every `idle_poll` seconds while none is,
  with each label's fingerprint computed once per pass however many blocks want
  it;
* the block's clock bucket changed (`clock="day"` - the calendar day,
  `clock="minute"` - the minute), which *launches* a rebuild and nothing more.

A rebuild produces a frame only when the revision of the **masked** data changed
(`BlockStore.put` is the one place that decides): a minute passing over unchanged
files is one rebuild and zero frames - requirements 3.4 and 9.4.

**One build per block at a time, changes merged.** A block being built is in
flight; a change seen while it builds sets `dirty` and gets exactly one more build
after it ends (property P3). A block in flight is never re-queued.

**Two lanes.** Collectors run on `fast_workers` threads or on `slow_workers`; a
`slow=True` collector never occupies a fast worker, so the fast queue is never
behind a 7-second read (requirement 3.3). A build past its deadline (30 s fast,
120 s slow) is reported as `error/timeout` once and kept running in its thread -
Python cannot kill it, and its late result is accepted when it lands.

**Failures retry.** A collector that raised (or a guarded read that refused -
`UndeclaredRead`) records `error/collector_failed` once and is retried on the
next fingerprint change or after 15, 30, 60, 120 s (requirement 3.8).

`tick()` is the whole pass, synchronous and thread-free, so a test drives the
scheduler with no sleeping at all; `start()` adds the two pools and a daemon
thread that calls `tick()`.
"""
from __future__ import annotations

import datetime as dt
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from harness.app.realtime import live_protocol

# The design's poll periods, deadlines and pool sizes.
POLL_SECONDS = 0.05
IDLE_POLL_SECONDS = 1.0

# How long a fingerprint may be reused before the label is read again. The loop
# runs at POLL_SECONDS; a disk fingerprint is a directory walk, and walking it
# 20 times a second is the core this constant exists to stop burning.
FINGERPRINT_SECONDS = 2.0
FAST_WORKERS = 3
SLOW_WORKERS = 1
FAST_DEADLINE = 30.0
SLOW_DEADLINE = 120.0

# The retry ladder for a failed build, in seconds (requirement 3.8).
RETRY_SECONDS = (15.0, 30.0, 60.0, 120.0)

# The error codes a scheduler (rather than a collector) can report.
COLLECTOR_FAILED = "collector_failed"
TIMEOUT = "timeout"


def bucket(kind, at):
    """The clock bucket of a descriptor: `None` for "none", a day, a minute."""
    if kind == "day":
        return at.date()
    if kind == "minute":
        return (at.year, at.month, at.day, at.hour, at.minute)
    return None


class Scheduler:
    """Fingerprint polling, clock buckets, the two pools and the frame decision.

    `registry` answers `ids()`, `warm_ids()` and `get(id)`; `reads` answers
    `fingerprint(label)`; `store` is a `BlockStore`; `hub` offers `count()`,
    `wanted()` and `publish*`. `clock` is the wall clock the buckets read and
    `now` a `time.monotonic()` reading for the deadlines - both seams, so a test
    moves a day without waiting for one.
    """

    def __init__(self, registry, reads, store, hub, *, clock, poll=POLL_SECONDS,
                 idle_poll=IDLE_POLL_SECONDS, fingerprint_every=FINGERPRINT_SECONDS,
                 fast_workers=FAST_WORKERS, slow_workers=SLOW_WORKERS, now=None,
                 context_of=None):
        self.registry = registry
        self.reads = reads
        self.store = store
        self.hub = hub
        self.clock = clock
        self.poll = poll
        self.idle_poll = idle_poll
        # A label's fingerprint is a disk walk; one is reused for this long.
        # The price of that reuse is the freshness bound: a changed file is
        # picked up within `fingerprint_every`, not within one poll.
        self.fingerprint_every = fingerprint_every
        self.fast_workers = fast_workers
        self.slow_workers = slow_workers
        self._now = now or time.monotonic
        self.context_of = context_of or (lambda descriptor, at: None)
        self._lock = threading.Lock()
        self._state = {}
        self._inflight = {}
        # `label -> (fingerprint, at_monotonic)`, read and written by `tick()`
        # only - that is the one `block-scheduler` thread - so it needs no lock.
        self._fingerprinted = {}
        self._stop = threading.Event()
        self._thread = None
        self._pools = None
        # Observable facts for the numbers and for a test.
        self.ticks = 0
        self.probes = 0
        self.built = []

    # -- lifecycle ---------------------------------------------------------- #

    def start(self):
        """Start the two pools and the `block-scheduler` thread (daemon)."""
        if self._thread is not None:
            return
        fast = ThreadPoolExecutor(max_workers=self.fast_workers,
                                  thread_name_prefix="block-fast")
        slow = ThreadPoolExecutor(max_workers=self.slow_workers,
                                  thread_name_prefix="block-slow")
        self._pools = (fast, slow)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="block-scheduler",
                                        daemon=True)
        self._thread.start()

    def stop(self):
        """Stop the thread and drain the pools; safe when nothing was started."""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=5)
        pools, self._pools = self._pools, None
        for pool in pools or ():
            pool.shutdown(wait=False)

    def _run(self):
        while not self._stop.is_set():
            started = self._now()
            try:
                self.tick()
                self.check_deadlines()
            except Exception:  # noqa: BLE001 - the loop must survive one bad pass
                traceback.print_exc()
            wait = self.poll if self.hub.count() else self.idle_poll
            self._stop.wait(max(0.0, wait - (self._now() - started)))

    # -- the pass ----------------------------------------------------------- #

    def tick(self):
        """One pass: every wanted label's fingerprint once, every moved block queued."""
        self.ticks += 1
        at = self.clock()
        seen = {}
        for block_id in self._wanted():
            descriptor = self.registry.get(block_id)
            if descriptor is None:
                continue
            clock_kind = getattr(descriptor, "clock", "none")
            state = self._state.get(block_id)
            due = bool(state and state.get("retry_at") is not None
                       and self._now() >= state["retry_at"])
            if state and state.get("retry_at") is not None and not due:
                continue        # the ladder is timing this failure; ask again later
            fingerprint = self._fingerprint(descriptor, seen)
            current = bucket(clock_kind, at)
            with self._lock:
                mine = self._state.setdefault(block_id, {})
                first = "fingerprint" not in mine
                moved = not first and mine.get("fingerprint") != fingerprint
                clocked = not first and mine.get("bucket") != current
                mine["fingerprint"], mine["bucket"] = fingerprint, current
            if first or moved or clocked or due:
                self._request(block_id, descriptor)

    def _wanted(self):
        """`hub.wanted() ∪ warm ids`, filtered to what the registry knows."""
        ids = set(self.hub.wanted() or ()) | set(self.registry.warm_ids())
        return [one for one in self.registry.ids() if one in ids]

    def _fingerprint(self, descriptor, seen):
        """The block's fingerprint: one value per `needs` label, reused for a while.

        `seen` dedupes within one pass; `_fingerprinted` dedupes across passes,
        so a label is computed once per `fingerprint_every` seconds however many
        blocks want it and however often the loop spins. `probes` counts real
        computations only, never a reuse.
        """
        parts = []
        at = self._now()
        for label in getattr(descriptor, "needs", ()):
            if label not in seen:
                cached = self._fingerprinted.get(label)
                if cached is not None and at - cached[1] < self.fingerprint_every:
                    seen[label] = cached[0]
                else:
                    seen[label] = self.reads.fingerprint(label)
                    self._fingerprinted[label] = (seen[label], at)
                    self.probes += 1
            parts.append(seen[label])
        return tuple(parts)

    # -- wanting ------------------------------------------------------------ #

    def want(self, block_id, descriptor=None):
        """A subscription asked for `block_id`: build it now if nothing is stored.

        `descriptor` is the one the caller already looked up; `None` means this
        method resolves it from the registry. It is a parameter so a caller that
        has just read `registry.get(id)` never races a registry that loads its
        blocks lazily.
        """
        descriptor = descriptor or self.registry.get(block_id)
        if descriptor is None or self.store.get(block_id) is not None:
            return
        with self._lock:
            self._state.setdefault(block_id, {})["fingerprint"] = None
        self._request(block_id, descriptor)

    def _request(self, block_id, descriptor):
        """Queue one build, unless one is in flight (then mark it dirty).

        A failed block waits for its next rung: `retry_at` is the ladder's gate
        and nothing else opens it, so a re-read inside the window is one `tick()`
        that queues nothing.
        """
        with self._lock:
            state = self._state.setdefault(block_id, {})
            if block_id in self._inflight:
                state["dirty"] = True
                return
            retry_at = state.get("retry_at")
            if retry_at is not None and self._now() < retry_at:
                return
            state["dirty"] = False
            state["retry_at"] = None
            self._inflight[block_id] = {"since": self._now(),
                                        "deadline": self._deadline(descriptor),
                                        "fired": False}
        pools = self._pools
        if pools is None:
            self._build(block_id, descriptor)
            return
        fast, slow = pools
        (slow if getattr(descriptor, "slow", False) else fast).submit(
            self._build, block_id, descriptor)

    @staticmethod
    def _deadline(descriptor):
        """The build's budget: the descriptor's own, else the lane's."""
        own = getattr(descriptor, "deadline", None)
        if own:
            return float(own)
        return SLOW_DEADLINE if getattr(descriptor, "slow", False) else FAST_DEADLINE

    # -- building ----------------------------------------------------------- #

    def _build(self, block_id, descriptor, context=None):
        """Run one collector and commit it, or name the failure. Never raises."""
        at = self.clock()
        try:
            result = descriptor.collector(
                context if context is not None else self.context_of(descriptor, at))
        except Exception as error:  # noqa: BLE001 - a block's failure is its own
            self._failed(block_id, error)
            return
        changed = self.store.put(block_id, result)
        self.built.append(block_id)
        with self._lock:
            state = self._state.setdefault(block_id, {})
            state["error"] = state["backoff"] = None
            self._inflight.pop(block_id, None)
            again = state.pop("dirty", False)
        if changed:
            entry = self.store.get(block_id)
            if entry is not None:
                self.hub.publish(block_id, self._block_frame(block_id, entry),
                                 entry.revision)
        if again:
            self._request(block_id, descriptor)

    def _failed(self, block_id, error):
        """Record one failure: `error/collector_failed` once, then the retry ladder."""
        code = getattr(error, "code", None) or COLLECTOR_FAILED
        message = "%s: %s" % (type(error).__name__, error)
        if self.store.mark_error(block_id, code, message):
            self.hub.publish_error(
                block_id, live_protocol.error_frame(block_id, code, message))
        with self._lock:
            state = self._state.setdefault(block_id, {})
            attempt = (state.get("backoff") or 0) % len(RETRY_SECONDS)
            state["backoff"] = attempt + 1
            state["error"] = code
            state["retry_at"] = self._now() + RETRY_SECONDS[attempt]
            self._inflight.pop(block_id, None)
            again = state.pop("dirty", False)

    def _block_frame(self, block_id, entry):
        """The frame for one stored entry: its bytes are spliced, never re-encoded."""
        return live_protocol.block_frame(block_id, entry.revision, entry.data_bytes,
                                         entry.at, entry.warnings)

    # -- deadlines ---------------------------------------------------------- #

    def check_deadlines(self):
        """One `error/timeout` for each build past its deadline; the build goes on.

        Called by the thread each pass and by a test directly. The thread is not
        interrupted (it cannot be in Python) and a late result is accepted by
        `_build` exactly as a prompt one.
        """
        now = self._now()
        for block_id, flight in list(self._inflight.items()):
            if flight["fired"] or now - flight["since"] < flight["deadline"]:
                continue
            flight["fired"] = True
            message = "block %s over its %.0f s deadline" % (block_id, flight["deadline"])
            if self.store.mark_error(block_id, TIMEOUT, message):
                self.hub.publish_error(
                    block_id, live_protocol.error_frame(block_id, TIMEOUT, message))
