"""`app/blocks/store.py` - the last built value of every block (live-dashboard 1).

The store is the one place a block's value exists between builds, so it is also
the one place that has to answer the three questions the socket asks:

* **What do I send?** `BlockEntry.data_bytes` is the block's `data` already
  serialized (`revision.canonical_bytes`), so a frame is a fixed prefix, these
  bytes and a suffix - a subscriber never waits for a serializer, and two
  subscribers never serialize twice (property P10's premise).
* **Did it change?** `put` recomputes the revision over the *masked* data and
  answers `True` only when the number moved; that answer is the only thing that
  may cause a frame (design decision 3, requirements 3.4/9.4). A rebuild whose
  revision is unchanged is stored (the `at` and the bytes may have moved) and
  framed by nobody.
* **How much may it keep?** `MAX_TOTAL_BYTES` (64 MiB) caps the sum; a frame over
  `MAX_FRAME_BYTES` (4 MiB) is refused as `too_big` and the previous value stays;
  a block nobody watches and that is not warm is evicted after 600 s
  (`evict_idle`). The scheduler calls `evict_idle`; the store never runs a timer.

**An error is a state, not a value.** `mark_error` records `{"code", "message"}`
beside the entry and tells the caller whether the state changed, so one failing
build publishes one `error` frame to the subscribers and the last good data
stays where it is. A later `put` clears it. The frame path lives in the hub; the
store only remembers.

**Inline is a copy, not a build.** `inline` assembles the boot block out of the
bytes already stored, in the order the ids are given, up to 512 KiB, and marks a
block `stale` when it was built more than 300 s ago. An empty store is a boot
block with no blocks and `stale: true` - the page then lives on the socket.

Read-only by construction beyond its own memory: this module opens no file.
"""
from __future__ import annotations

import json
import time

from harness.app.blocks.revision import block_revision, canonical_bytes

# The whole store's budget, and the largest single frame it will accept.
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_FRAME_BYTES = 4 * 1024 * 1024

# The boot block's own budget and the age at which one block is called stale.
INLINE_MAX_BYTES = 512 * 1024
INLINE_STALE_SECONDS = 300.0

# A block with no subscriber and not warm is dropped after this much idleness.
EVICT_SECONDS = 600.0

# The two error codes the store can produce without a collector running.
TOO_BIG = "too_big"


class BlockEntry:
    """One block's last value: its revision, its bytes, and whether it errored.

    `built_at` is a `time.monotonic()` reading (idleness is a duration and must
    not obey a wall clock that jumps); `at` is the ISO stamp the frame carries
    and is what a client compares against. `seq` orders invalidation: the store
    bumps it on every change, so a reader can tell "the same value" from "a new
    one that happens to hash the same".
    """

    __slots__ = ("revision", "data_bytes", "warnings", "built_at", "at", "error", "seq")

    def __init__(self, revision, data_bytes, warnings=(), built_at=None, at="", seq=0):
        self.revision = revision
        self.data_bytes = data_bytes
        self.warnings = tuple(warnings or ())
        self.built_at = time.monotonic() if built_at is None else built_at
        self.at = at
        self.error = None
        self.seq = seq

    def __repr__(self):  # a test failure prints something readable
        return "BlockEntry(rev=%d, %d bytes, error=%r)" % (
            self.revision, len(self.data_bytes), self.error)

    @property
    def size(self):
        """This entry's share of the store's budget."""
        return len(self.data_bytes)


class BlockStore:
    """The last value per block, its budget, its eviction and its boot block.

    Not thread-safe by accident: the scheduler runs builders on pool threads and
    `put`s from them, the handlers `get` from their own threads, so one lock
    covers the table and every entry's replacement. `put` builds the bytes
    *before* taking the lock (serializing 4 MiB under the lock would serialize
    the whole engine), then commits in one step.
    """

    def __init__(self, max_bytes=MAX_TOTAL_BYTES, clock=None):
        self._entries = {}
        self._max_bytes = int(max_bytes)
        self._seq = 0
        self._clock = clock or time.monotonic
        import threading
        self._lock = threading.Lock()

    # -- reading ------------------------------------------------------------ #

    def get(self, block_id):
        """The entry for `block_id`, or `None` when it was never built/dropped."""
        with self._lock:
            return self._entries.get(block_id)

    def ids(self):
        """Every block this store currently holds, in insertion order."""
        with self._lock:
            return list(self._entries)

    @property
    def total_bytes(self):
        """The sum of the stored `data_bytes` - what `max_bytes` bounds."""
        with self._lock:
            return sum(entry.size for entry in self._entries.values())

    # -- writing ------------------------------------------------------------ #

    def put(self, block_id, result, at=None, *, stamp=True):
        """Store one built block; `True` when its revision changed.

        `result` is a descriptor's `BlockResult` (`data`, `warnings`). The
        revision is taken over the masked data (requirements 2.3/3.4) and is the
        only thing that decides the answer, so a clock bucket that rebuilt an
        unchanged block produces `False` and no frame (property P11). A value over
        `MAX_FRAME_BYTES` is refused as `too_big`: the previous value stays and
        the answer is `False` - the scheduler turns that into an error frame.

        `at` is the clock reading that becomes `built_at` (default: now), and
        `stamp=False` stores no ISO `at` - a test that only wants the content
        says so instead of building a datetime to satisfy the seam.
        """
        data = getattr(result, "data", result)
        warnings = tuple(getattr(result, "warnings", ()) or ())
        body = canonical_bytes(data)
        revision = block_revision(data)
        if len(body) > MAX_FRAME_BYTES:
            self.mark_error(block_id, TOO_BIG,
                            "block frame over %d bytes" % MAX_FRAME_BYTES)
            return False
        built_at = self._clock() if at is None else at
        with self._lock:
            previous = self._entries.get(block_id)
            changed = previous is None or previous.revision != revision
            self._seq += 1
            entry = BlockEntry(revision, body, warnings, built_at=built_at,
                               at=_iso_now() if stamp else "", seq=self._seq)
            self._entries[block_id] = entry
            if changed:
                self._make_room(block_id)
        return changed

    def mark_error(self, block_id, code, message):
        """Record `{code, message}` on a block; `True` when the state changed.

        A block never built has no value to keep, so an error on it still stores
        an entry (empty bytes, revision 0) - a late subscriber then gets the
        error and no data rather than silence. Repeating the same error answers
        `False` (one frame per change of state, requirement 2.7).
        """
        error = {"code": str(code), "message": str(message)}
        with self._lock:
            entry = self._entries.get(block_id)
            if entry is not None and entry.error == error:
                return False
            self._seq += 1
            if entry is None:
                entry = BlockEntry(0, b"", (), at="", seq=self._seq)
                self._entries[block_id] = entry
            else:
                entry = self._copy(entry)
                self._entries[block_id] = entry
            entry.error = error
            entry.seq = self._seq
            return True

    def _copy(self, entry):
        """A mutable clone of a stored entry (entries are replaced, not mutated)."""
        clone = BlockEntry(entry.revision, entry.data_bytes, entry.warnings,
                           built_at=entry.built_at, at=entry.at, seq=entry.seq)
        clone.error = entry.error
        return clone

    def _make_room(self, keep_id):
        """Drop the oldest subscriber-less blocks until the budget fits again.

        The block just stored is never dropped, and warm blocks are dropped
        last: they are the ones boot depends on, so the cold tail goes first.
        A single block larger than the budget is still stored - it is under the
        frame limit, and refusing it would hide data that is legal to send.
        """
        total = sum(entry.size for entry in self._entries.values())
        if total <= self._max_bytes:
            return
        order = sorted((entry.seq, name) for name, entry in self._entries.items()
                       if name != keep_id)
        for _, name in order:
            if total <= self._max_bytes:
                break
            total -= self._entries[name].size
            del self._entries[name]

    # -- eviction ----------------------------------------------------------- #

    def evict_idle(self, now, keep=()):
        """Drop blocks idle for `EVICT_SECONDS` that are neither warm nor watched.

        `keep` is the set the caller must not lose (warm ids, this moment's
        subscribers). `now` is a `time.monotonic()` reading; the answer is how
        many entries went, which is what a test asserts on.
        """
        keep = set(keep or ())
        dropped = 0
        with self._lock:
            for name, entry in list(self._entries.items()):
                if name in keep:
                    continue
                if (now - entry.built_at) < EVICT_SECONDS:
                    continue
                del self._entries[name]
                dropped += 1
        return dropped

    # -- the boot block ------------------------------------------------------ #

    def inline(self, ids, now, max_bytes=INLINE_MAX_BYTES, built_at=None):
        """The boot block over `ids`, in that order, from stored bytes only.

        The shape is the design's: `{"v", "builtAt", "stale", "blocks"}` with one
        `{"revision", "at", "data", "stale", "warnings"?}` per block. Blocks are
        added in the order given while the serialized size stays under
        `max_bytes`; a block older than 300 s carries `stale: true`, and a block
        that is missing or errored is left out. An empty store gives
        `blocks: {}` and `stale: true`, which is the "process just started" boot
        block (requirements 4.2/4.3).

        `now` is the build's `time.monotonic()` reading (for the stale test),
        `built_at` the ISO stamp to print - both default to the current instant.
        Nothing is built here: a `GET /` never waits for a collector.

        The size test is on the *serialized* data bytes (the store's own
        measure), not on a re-encoding of the assembled boot block - `json.dumps`
        escapes differently from `ensure_ascii=False` and the two would disagree
        by up to a factor of six on this payload.
        """
        moment = self._clock() if now is None else now
        stamp = _iso_now() if built_at is None else built_at
        out = {}
        size = 0
        any_stale = False
        for block_id in ids or ():
            entry = self.get(block_id)
            if entry is None or entry.error is not None:
                continue
            stale = (moment - entry.built_at) > INLINE_STALE_SECONDS
            if out and size + entry.size > max_bytes:
                break
            item = {"revision": entry.revision, "at": entry.at,
                    "data": json.loads(entry.data_bytes.decode("utf-8")),
                    "stale": stale}
            if entry.warnings:
                item["warnings"] = list(entry.warnings)
            out[block_id] = item
            size += entry.size
            any_stale = any_stale or stale
        return {"v": 1, "builtAt": stamp,
                "stale": bool(any_stale or not out), "blocks": out}


def _iso_now():
    """The `builtAt` stamp in the payload's shape: UTC ISO with a `Z`."""
    import datetime as dt
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
