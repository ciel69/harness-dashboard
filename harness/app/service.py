"""`app/service.py` - `StateService`: the memo, the mutex and the revision (W4).

`SnapshotBuilder` is the reading half and it deliberately has no memory: each
`build` is a fresh read of every source. A page request, a `?sections=` poll and
a second browser tab all want the same snapshot inside a few seconds, so the
service is the one place that remembers a build - and the one place that makes
two concurrent callers share it instead of paying for the read twice.

Two properties of the class, and one function it exports:

* **memo** - within `ttl_sec` of the last build, `snapshot()` hands back the
  same `Snapshot` without touching the builder; after the TTL it rebuilds
  exactly once.
* **mutex** - `snapshot()` holds one `threading.Lock` across the whole
  check-build-remember sequence, so two threads that arrive together produce
  **one** build; the second waits and reads the memoised result.

`revision_of(payload, root=None)` is what a **payload** hashes to, and it is a
function here rather than a property of the service: a revision describes what
the client is served, and only the carrier's `build_state` assembles that. The
service reads the sources and returns the `Snapshot`; it no longer computes a
number of its own, so there is no second revision that could drift from the one
in the payload.

What a revision covers is decided by the caller: `build_state` hashes
`views.volatile.normalize(payload)`, so a field the golden masks (a mtime, a
request stamp) does not move the number, and a fresh checkout of the same
commit prints the same revision as the worktree it was cloned from.

The service owns the memo, not the builder: `builder` is a `SnapshotBuilder`
the container has already bound to a clock, and the service calls `build` on it
with the paths it was constructed with. No globals live here - the container is
the only thing that assembles a service, and every caller gets its own.

Read-only by construction: the only I/O is the builder's, which opens every
source `mode=ro` or not at all. Nothing here writes, and this module imports no
`harness.sources` directly - it takes the builder, and `app` may import
anything, so the layer table is satisfied either way.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import threading
import time

from harness.config import DEFAULT_EVALS

# The revision hash is 64 bits of a SHA-256 digest: plenty to make a collision an
# accident nobody hits, and small enough to spell as a plain integer on a wire.
_REVISION_BITS = 64

# What every occurrence of the state-dir root becomes before the hash: one fixed
# string, so a revision names content instead of the directory it was read from.
_STATE_PLACEHOLDER = "<STATE>"

# The eval file the CLI reads by default. `--evals` is a flag, so this file's path
# is part of the payload whenever the caller names it, and a second checkout - or
# a copy of the fixture with `--evals` pointing at the original - would otherwise
# print a different revision for identical data. It is a file of this project, so
# it is folded like a root; `revision_of` appends it to the roots it is given.
EVALS_PATH = DEFAULT_EVALS


def _root_forms(root):
    """The ways one directory root is spelled inside the payload, longest first.

    Three spellings, because the hash input is a JSON document and each is a
    different byte sequence in it: the native form (`\\` on Windows), the
    forward-slash form the sources record when they normalise a POSIX path, and
    the JSON-escaped form (`C:\\\\Users\\\\...`) an embedded string carries inside
    the serialized document. `abspath` and `os.path.normcase` are deliberately
    not used: `normcase` lower-cases on Windows and would fold a path that
    differs in case into the same revision, and `abspath` would resolve a
    relative root the payload never contains.
    """
    root = str(root or "")
    if not root:
        return ()
    forms = {
        root,
        root.replace("\\", "/"),
        json.dumps(root)[1:-1],           # the form a JSON string carries
    }
    return tuple(sorted(forms, key=len, reverse=True))


def _canonical(value):
    """`value` with every unordered container turned into an ordered one.

    `json.dumps(..., default=str)` renders a `set` as its `repr`, and a set's
    iteration order depends on the interpreter's hash seed - so two processes
    holding equal content spelled the revision differently. The rule here is
    applied at every depth: the value is rebuilt from its parts, and a
    `set`/`frozenset` becomes a list sorted by the canonical form of its members,
    a `dict` keeps its keys (the encoder sorts them), a `list`/`tuple` keeps its
    order. A dataclass is walked as a `dict` of its fields, so a set stored on
    a value is reached too. Anything else is left for `default=str`, which is
    deterministic for a datetime.
    """
    if isinstance(value, (set, frozenset)):
        items = [_canonical(item) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True, default=str))
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: _canonical(getattr(value, field.name))
                for field in dataclasses.fields(value)}
    return value


def revision_of(payload, root=None):
    """The content hash of a payload, as a non-negative int.

    `payload` is the dict `build_state` serves, with the volatile paths already
    masked by `views.volatile.normalize`: the hash names what the client is
    handed, not the raw read, so a file mtime a fresh checkout rewrites does not
    move it. The function does not mask by itself - a caller that hands it a raw
    snapshot gets the hash of that snapshot, which is what the unit tests of the
    fold and the canonicalisation want.

    The payload is serialized with `sort_keys=True` so two dicts assembled in a
    different order still hash the same, and the value is passed through
    `_canonical` first so a set anywhere inside it (a set inside a list inside a
    dict included) is ordered by content rather than by the process's hash seed.
    Two processes that read the same content therefore print the same number.
    `default=str` still covers a value the encoder has no native form for (a
    datetime). Equal content gives one number; any changed value gives another.

    `root` is the directory the payload was read from, or several of them. A
    payload carries absolute paths - the repo roots resolved from
    `orca-orch.json`, the source paths, the journal's own `info.path` - and
    hashing them as they are would make the revision a property of the checkout
    rather than of the content: the same files in `E:\\my-projects\\...` and in
    `C:\\Users\\...\\...` would print two numbers, and a fresh clone would
    disagree with its golden. Every occurrence of every root, in each of the
    spellings `_root_forms` lists, is folded to `<STATE>` before the digest, so
    the revision travels with the content. The fold runs longest spelling first
    across all roots, so a payload carrying one directory inside another folds
    to one place however the roots were listed. A `root` of `None` (or an empty
    string) folds nothing and hashes the payload exactly as the paths stand.

    The two files the payload names by their own path are folded as well: the
    eval file (`sources.evals`, and the default `--evals` this project hands
    the CLI) and its directory. A caller whose `--evals` points at another
    checkout would otherwise print another revision for identical data, and
    those are files of this project, never a user's data, so folding them
    cannot hide a difference that matters.
    """
    text = json.dumps(_canonical(payload), sort_keys=True, default=str)
    evals = payload.get("sources", {}).get("evals") if isinstance(payload, dict) else None
    roots = list(_roots(root)) + [EVALS_PATH, evals]
    forms = {form for one in roots if one for form in _root_forms(one)}
    # The spec paths are folded in both forms of the separator, and so is the
    # step above each root: a path normalised to `/` is the same directory as
    # the native one, and a repository a state dir names can sit beside it (a
    # copy of the fixture) rather than under it (a worktree), where folding only
    # the named roots would leave the directory above them in the hash. A parent
    # that is a drive or filesystem root (`C:\`, `/`) is never folded - a
    # revision of the whole disk would name nothing.
    for separator in ("/", "\\"):
        for one in roots:
            if not one:
                continue
            typed = str(one).replace("/", separator).replace("\\", separator)
            parent = os.path.dirname(typed)
            if os.path.dirname(parent) != parent:
                forms.update(_root_forms(parent))
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, _STATE_PLACEHOLDER)
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return int.from_bytes(digest[: _REVISION_BITS // 8], "big")


def _roots(root):
    """`root` as a list of roots: one path (a `str` or a `Path`), or a sequence."""
    if root is None or isinstance(root, (str, os.PathLike)):
        return [root]
    return [one for one in root if one]


class StateService:
    """One memoised `Snapshot` behind a lock and a TTL.

    `builder` is a `SnapshotBuilder`; `paths` is the resolved path map the
    builder reads from (the map `resolve_paths` produces); `cache` is the
    `SourceCache` a request is already holding. `now` is only kept for a caller
    that wants it back - the builder already froze its clock when the container
    made it, so the service never re-reads the wall clock to decide freshness.

    `clock` is the TTL's clock (the monotonic one by default). It is separate
    from the snapshot's `now` on purpose: freshness is a duration, and a wall
    clock that jumps backwards must not keep a stale memo alive.
    """

    def __init__(self, builder, paths, cache=None, ttl_sec=2.0, now=None, clock=None):
        self.builder = builder
        self.paths = paths
        self.cache = cache
        self.ttl_sec = ttl_sec
        self.now = now
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._built_at = None      # the clock reading of the memoised build
        self._snapshot = None

    # -- the read ----------------------------------------------------------- #

    def snapshot(self):
        """The `Snapshot` - memoised inside `ttl_sec`, built once after it.

        The lock spans the freshness check and the build, which is what makes
        two concurrent callers pay for one build: the second one enters the
        critical section after the first has already stored `_built_at`, sees a
        fresh memo and returns it without calling the builder.
        """
        with self._lock:
            if self._snapshot is not None and self._is_fresh():
                return self._snapshot
            self._snapshot = self.builder.build(self.paths, self.cache)
            self._built_at = self._clock()
            return self._snapshot

    # -- freshness ---------------------------------------------------------- #

    def _is_fresh(self):
        """True when the memoised build is still inside its TTL."""
        if self._built_at is None:
            return False
        return (self._clock() - self._built_at) < self.ttl_sec
