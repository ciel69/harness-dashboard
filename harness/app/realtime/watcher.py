"""`app/realtime/watcher.py` - the fingerprint and the revision (realtime task 1).

The client asks "has anything changed?" once per second, and the honest answer is
one number. This module owns that number; it does not build a payload, does not
read a log and does not parse anything - the tick is one `SELECT MAX(events.id)`
and one `os.stat` per watched file, which is why a one-second period is
invisible.

    fingerprint = (MAX(events.id), {path: (mtime_ns, size)})

Two reads of the same data give the same fingerprint, and `revision` moves only
when the fingerprint moved: that is what lets a client skip a reload when
nothing happened. The `(mtime_ns, size)` half is `sources.base.file_fingerprint`
- the exact key the `SourceCache` re-reads on - so "the cache would re-read it"
and "the revision moved" are one decision instead of two that drift apart.

**Degradation.** A database that is missing, unreadable or half-written is not
an error: `journal` in the answer turns `False` and the revision is computed from
the mtimes alone. A watcher that dies because the producer damaged the journal is
worse than a watcher that reports a coarser revision. A file that disappears
does not crash a tick either - it gets no stamp, and the entry leaving the map
moves the fingerprint, so the change is still reported.

The watched files are data, not a rule: `watched` maps the canonical source
names to their file inside a state directory, and the `Watcher` takes whatever
map it is handed (a caller may watch fewer, or watch `resolve_paths`).
The one source it does name is the journal: `sources.journal.fingerprint` is
`MAX(events.id)`, and re-implementing the read here would be a second opening of
the database that could disagree with the source's own.

Read-only by construction: the only I/O is one read-only connection through
`sources.journal.open_db` (`file:...?mode=ro`) and `os.stat`; nothing here
writes a file or a row.
"""
from __future__ import annotations

import os
import threading

from harness.sources import journal as journal_source
from harness.sources.base import file_fingerprint

# The names `watched` fills in, one file each, in the order `fingerprint`
# lists them. They are the sources whichever of them exists is watched; a name
# whose file is absent is simply `None` in the map and never raises.
WATCHED_FILES = (
    ("ledger", "harness-ledger.jsonl"),
    ("overhead", "harness-overhead.jsonl"),
    ("rules", "harness-rules.jsonl"),
    ("pricing", "harness-credits-pricing.json"),
    ("account", "harness-account.jsonl"),
    ("orca", "orca-orch.json"),
    ("evals", "harness-evals.jsonl"),
)

# The journal's file name inside a state directory. `sources.journal.DB_FILE` is
# the owner; it is repeated here only so `watched` reads without importing
# the module for one constant.
DB_FILE = journal_source.DB_FILE


def watched(state_dir):
    """`{name: path}` for every watched file inside `state_dir`.

    The map is data: the caller may hand `Watcher` a subset, or a map of its own
    with the same `{name: path}` shape. A directory entry (the reviews folder) is
    not here - a directory is stamped by `directory_fingerprint`, not a file
    stat, and the file map the brief names is what a tick reads.
    """
    base = str(state_dir or "")
    return {name: os.path.join(base, filename) for name, filename in WATCHED_FILES}


def file_stamps(paths):
    """`{name: (mtime_ns, size)}` for every file that is there, `None` dropped.

    A missing or unreadable file contributes no entry: `file_fingerprint`
    returns `None` for both, and a file that vanished between two ticks is
    exactly the change the fingerprint has to show - its entry leaves the map.
    """
    stamps = {}
    for name, path in paths.items():
        stamp = file_fingerprint(path)
        if stamp is not None:
            stamps[name] = stamp
    return stamps


def journal_stamp(db_path):
    """`MAX(events.id)`, or `None` when the journal cannot be read.

    `None` is the degraded answer, not an error: a missing file and a damaged
    one both come back through `journal_source.fingerprint` without raising.
    """
    return journal_source.fingerprint(db_path)


def fingerprint(db_path, paths):
    """`(MAX(events.id), {name: (mtime_ns, size)})` over `paths`.

    The two halves are kept apart in the tuple so a caller can tell which moved:
    the journal id is `None` when the database is unreachable, and the stamp map
    holds only the files that exist. Both are compared by value, so two reads of
    the same data compare equal.
    """
    return (journal_stamp(db_path), file_stamps(paths))


class Watcher:
    """One fingerprint, one revision, one tick.

    `tick()` is the whole interface: it reads the fingerprint, compares it with
    the one it last saw, and answers `{"revision", "journal", ...}`. The first
    tick always counts as a change (there is nothing to compare against yet), so
    a client that connects before the first change still gets a number rather
    than a zero it cannot trust.

    `paths` is a `{name: path}` map (see `watched`); `db` is the journal
    file. `journal` in the answer is `False` on the tick the database could not
    be read - the revision then names the mtimes alone, and the caller says so.

    **Thread safety.** `tick()` runs from more than one handler thread - each
    open stream holds this watcher - so the two pieces of mutable state,
    `_revision` and `_fingerprint`, are under one lock. The lock covers the
    compare-and-move, so two concurrent ticks over the same state produce one
    revision, not two (`test_two_concurrent_ticks_move_the_revision_once`). The
    I/O - `SELECT MAX(events.id)` and the `stat`s - runs *outside* the lock: it
    is read-only and idempotent, and holding the lock across a filesystem call
    would serialise every stream's tick behind the slowest one. A tick that read
    its fingerprint before another tick moved the revision therefore compares
    against the newer `_fingerprint` under the lock and reports `changed` False,
    which is the truthful answer: the state it saw is the state the watcher
    already holds, and the client's next `GET` reads the same revision.

    **Torn stamps.** Each watched file is one `os.stat`, so its `(mtime_ns,
    size)` is one consistent pair; the pair can still be read while a producer
    is mid-write, so a tick may honestly report a change that is not the final
    state. That is not a torn *revision* - no revision is lost - and the next
    tick sees the producer's final `stat`, moves the revision again, and the
    client is told to read one more time. A torn read is therefore self-healing
    on the following tick rather than a special case to detect here.
    """

    def __init__(self, db, paths=(), revision=0):
        self.db = db
        self.paths = dict(paths) if paths else {}
        self._revision = int(revision or 0)
        self._fingerprint = None
        self._lock = threading.Lock()

    def tick(self):
        """Read the fingerprint, move the revision if it changed, answer.

        The answer carries `revision`, `journal` (`True`/`False`), `changed`
        (did this tick move the revision), the `fingerprint` it now holds and the
        `stamps` map that names the files and their `(mtime_ns, size)` - enough
        for a caller to log what moved without a second read. Safe from several
        threads at once: see the class's "Thread safety".

        `changed` is about the watcher, not about a reader: it says the revision
        moved on **this** tick, and a second caller polling after it will see
        `changed` False with the same revision. A stream must therefore compare
        the revision against its own (see `sse.hold`'s `last_revision`), never
        trust the shared flag - one reader clearing it must not hide the change
        from the next.
        """
        current = fingerprint(self.db, self.paths)
        with self._lock:
            changed = current != self._fingerprint
            if changed:
                self._fingerprint = current
                self._revision += 1
            revision = self._revision
        return {
            "revision": revision,
            "journal": current[0] is not None,
            "changed": changed,
            "fingerprint": current,
            "stamps": current[1],
        }

    @property
    def revision(self):
        """The current revision without a tick."""
        with self._lock:
            return self._revision

    @property
    def fingerprint_value(self):
        """The fingerprint the last tick saw, or `None` before the first one."""
        with self._lock:
            return self._fingerprint
