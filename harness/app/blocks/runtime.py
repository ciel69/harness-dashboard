"""`app/blocks/runtime.py` - the five engine parts as the one object a server holds.

`ServerContext.blocks` is what `handlers/live.py`, `inline.boot_for` and the
scheduler seam read, and it is deliberately **one** object: a registry, the reads
that feed it, the store that keeps the last value, the scheduler that decides
when a block is rebuilt and the hub that fans a frame out. Split into five
arguments on three call sites, a second store or a second hub is one typo away;
here the process builds them together once and hands the bundle over.

**What the transport reads.** `registry` (the ids `hello` lists), `store` (the
last value a subscriber gets), `hub` (the sessions and the `job` fan-out), plus
three methods that keep the handler out of the pieces:

* `has(block_id)` - "is this a block id?", the answer a subscription's
  `unknown_block` needs;
* `want(block_id)` - a subscription asked for a block nobody built, so build it
  now rather than on the next fingerprint pass;
* `frame_of(block_id, entry)` - the wire frame for a stored entry, bytes spliced
  rather than re-encoded (property P10).

**What the process reads.** `start()` and `stop()` are the scheduler's, and the
CLI is the only caller: a serving process starts it before `serve_forever` and
stops it in its `finally`. A runtime that was never started still answers
`/api/live` - a first subscription builds in the reader's thread - so a test can
drive the engine without a thread of its own.

**The legacy bus, until task 19.** `legacy_job_sink` is handed to the hub, so
`Hub.publish_job` forwards each envelope to `bus.publish` as well as to the live
sessions. After task 19 the argument (and the call site) is deleted; the one line
`evals.attach(runtime.hub.publish_job)` in the CLI does not change.

Read-only by construction: this module opens no file; the reads do.
"""
from __future__ import annotations

import datetime as dt

from harness.app.blocks import registry as registry_module
from harness.app.blocks.descriptor import BlockContext
from harness.app.blocks.guarded import GuardedReads
from harness.app.blocks.hub import Hub
from harness.app.blocks.reads import Reads
from harness.app.blocks.scheduler import Scheduler
from harness.app.blocks.store import BlockStore
from harness.app.realtime import live_protocol


def _wall_clock():
    """The clock a runtime reads when it was given none: aware UTC now."""
    return dt.datetime.now(dt.timezone.utc)


class BlockRuntime:
    """The block engine one server owns: registry, reads, store, scheduler, hub.

    `paths` is the resolved path map (`resolve_paths`); `allow_run` is the
    process's own decision and travels into every `BlockContext`. `clock` is a
    seam over the wall clock - the scheduler's buckets and `Reads.now` read it -
    so a test moves a day without waiting for one. `poll`/`idle_poll` are the
    scheduler's two periods, passed through for the same reason.

    One runtime is one process's truth: two of them over the same files would be
    two revisions, which is exactly why `ServerContext.blocks` defaults to
    `None` and the handler answers 503 instead of building a second one.
    """

    def __init__(self, paths, *, allow_run=False, legacy_job_sink=None, clock=None,
                 poll=None, idle_poll=None):
        self.paths = dict(paths or {})
        self.allow_run = bool(allow_run)
        self.clock = clock or _wall_clock
        self.registry = registry_module
        self.reads = Reads(self.paths, clock=self.clock)
        self.store = BlockStore()
        self.hub = Hub(legacy_job_sink=legacy_job_sink)
        settings = {}
        if poll is not None:
            settings["poll"] = poll
        if idle_poll is not None:
            settings["idle_poll"] = idle_poll
        self.scheduler = Scheduler(self.registry, self.reads, self.store, self.hub,
                                   clock=self.clock, context_of=self._context_of,
                                   **settings)

    # -- what a collector is handed ----------------------------------------- #

    def _context_of(self, descriptor, at):
        """One build's `BlockContext`: guarded reads of this block's closure only."""
        return BlockContext(reads=GuardedReads(self.reads, descriptor.needs),
                            now=at, paths=self.reads.resolved_paths(),
                            allow_run=self.allow_run)

    # -- the transport's three questions ------------------------------------- #

    def has(self, block_id):
        """True when the registry knows `block_id` (the `unknown_block` rule)."""
        return self.registry.get(block_id) is not None

    def want(self, block_id):
        """A subscription asked for `block_id`: build it now if nothing is stored."""
        self.scheduler.want(block_id)

    def frame_of(self, block_id, entry=None):
        """The wire frame for `block_id`'s stored entry (a `None` entry means look it up)."""
        entry = self.store.get(block_id) if entry is None else entry
        return live_protocol.block_frame(block_id, entry.revision, entry.data_bytes,
                                         entry.at, entry.warnings)

    # -- the process's lifecycle --------------------------------------------- #

    def start(self):
        """Start the scheduler's thread and pools (idempotent)."""
        self.scheduler.start()

    def stop(self):
        """Stop the scheduler; safe when it was never started."""
        self.scheduler.stop()
