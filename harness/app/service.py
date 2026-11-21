"""`app/service.py` - `StateService`: the memo, the mutex and the revision (W4).

`SnapshotBuilder` is the reading half and it deliberately has no memory: each
`build` is a fresh read of every source. A page request, a `?sections=` poll and
a second browser tab all want the same snapshot inside a few seconds, so the
service is the one place that remembers a build - and the one place that makes
two concurrent callers share it instead of paying for the read twice.

Three properties, and they are the whole class:

* **memo** - within `ttl_sec` of the last build, `snapshot()` hands back the
  same `(snapshot, revision)` tuple without touching the builder; after the TTL
  it rebuilds exactly once.
* **mutex** - `snapshot()` holds one `threading.Lock` across the whole
  check-build-remember sequence, so two threads that arrive together produce
  **one** build; the second waits and reads the memoised result.
* **revision** - a stable non-negative integer that changes exactly when the
  snapshot's content changes: the snapshot is canonicalised (sets sorted at
  every depth), `json.dumps` of it with `sort_keys=True, default=str`, then a
  hash truncated to an int. Two snapshots with identical content carry the same
  revision; any changed value moves it.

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
import threading
import time

# The revision hash is 64 bits of a SHA-256 digest: plenty to make a collision an
# accident nobody hits, and small enough to spell as a plain integer on a wire.
_REVISION_BITS = 64


def _canonical(value):
    """`value` with every unordered container turned into an ordered one.

    `json.dumps(..., default=str)` renders a `set` as its `repr`, and a set's
    iteration order depends on the interpreter's hash seed - so two processes
    holding equal content spelled the revision differently. The rule here is
    applied at every depth: the value is rebuilt from its parts, and a
    `set`/`frozenset` becomes a list sorted by the canonical form of its members,
    a `dict` keeps its keys (the encoder sorts them), a `list`/`tuple` keeps its
    order. A dataclass is walked as a `dict` of its fields, so a set stored on
    the snapshot is reached too - the payload lives in the dataclass's fields,
    and `problem_lists[].data` is `load_orca_task_keys`' own set. Anything else
    is left for `default=str`, which is deterministic for a datetime.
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


def revision_of(snapshot):
    """The content hash of a `Snapshot`, as a non-negative int.

    The dataclass is serialized with `sort_keys=True` so two snapshots whose
    dicts were assembled in a different order still hash the same, and the value
    is passed through `_canonical` first so a set anywhere inside it (a set
    inside a list inside a dict included) is ordered by content rather than by
    the process's hash seed. Two processes that read the same content therefore
    print the same number, which is what a revision has to mean across a CLI run
    and a server process. `default=str` still covers a value the encoder has no
    native form for (a datetime), and it is only reached for values `_canonical`
    deliberately leaves alone. Equal content gives one number; any changed value
    gives another. `generated_at` is part of the snapshot, so a rebuild under a
    different clock carries a different stamp and therefore a different revision
    - which is the honest answer, because the content did change. A rebuild of
    the same files under the same frozen clock is identical content and keeps its
    revision.
    """
    payload = json.dumps(_canonical(snapshot), sort_keys=True, default=str)
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    return int.from_bytes(digest[: _REVISION_BITS // 8], "big")


class StateService:
    """One memoised `(Snapshot, revision)` behind a lock and a TTL.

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
        self._revision = 0

    # -- the read ----------------------------------------------------------- #

    def snapshot(self):
        """`(Snapshot, revision)` - memoised inside `ttl_sec`, built once after it.

        The lock spans the freshness check and the build, which is what makes
        two concurrent callers pay for one build: the second one enters the
        critical section after the first has already stored `_built_at`, sees a
        fresh memo and returns it without calling the builder.
        """
        with self._lock:
            if self._snapshot is not None and self._is_fresh():
                return self._snapshot, self._revision
            built = self.builder.build(self.paths, self.cache)
            self._snapshot = built
            self._revision = revision_of(built)
            self._built_at = self._clock()
            return self._snapshot, self._revision

    def revision(self):
        """The current revision without rebuilding.

        Before the first build the service has read nothing, so the revision is
        the revision of "no snapshot yet": 0, never a number that pretends a
        build happened.
        """
        with self._lock:
            return self._revision

    # -- freshness ---------------------------------------------------------- #

    def _is_fresh(self):
        """True when the memoised build is still inside its TTL."""
        if self._built_at is None:
            return False
        return (self._clock() - self._built_at) < self.ttl_sec
