"""The adapter contract every runtime implements, and the `envelope` fallback.

`docs/telemetry-plane.md` section 8.2 carries the contract verbatim; this module
is its one owner:

    class Adapter(Protocol):
        name: str
        capability: dict            # {"ttft": "direct|estimated|none", "tokens": ..., ...}
        def probe(self) -> Probe: ...            # available, root, version, reason
        def sessions(self, since: str | None) -> list[RawSession]: ...
        def spans(self, session: RawSession) -> list[Span]: ...

    REGISTRY: dict[str, Adapter] = {}

    def adapter(cls):                            # the registration decorator
        REGISTRY[cls.name] = cls()
        return cls

`RawSession` and `Span` themselves live in `records.py` - they are the data a
caller meets, not the contract, and the module budget wants three classes here
(`Probe`, `Adapter`) rather than five. They are re-exported below so a caller
imports one module.

Three decisions are made here rather than left to a caller:

* **`envelope()` is a function, not a registered adapter.** The design names
  `envelope` as the fifth implementation ("empty, for unknown runtimes", section
  8.2), but it is also what a runtime with *no* adapter gets (section 8.3) - so
  registering it under a name would put a runtime into `REGISTRY` that no runtime
  is. It stays a plain function: any `RawSession` goes in, a session record with
  `capability: "envelope"` and no spans comes out, and no exception escapes.
* **The records default everything but their identity to `None`.** The schema v2
  tables want ~30 fields (section 3.1); an adapter that knows three of them must
  not be forced to invent the other twenty-seven, and "unknown" is `null`, never
  a zero (P1).
* **A duplicate name is replaced, not ignored.** Two adapters with one `name` is
  a programming error a decorator cannot report usefully at import time; the
  later one wins, deterministically, and `tests/test_adapter_contract.py` states
  that as a decision instead of leaving it to be discovered.

Read-only by construction: nothing here opens a file or a connection.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol, runtime_checkable

from .records import (
    CAPABILITY_ENVELOPE,
    RawSession,
    Span,
)

# The `capability` dict of the floor: every metric reads "none", never 0 (P1),
# so the Agents screen prints "not in the runtime" for an unknown runtime.
ENVELOPE_CAPABILITY: dict = {
    "ttft": "none",
    "tokens": "none",
    "tools": "none",
}


@dataclass(frozen=True)
class Probe:
    """What `probe()` answers about one runtime's raw data on this machine.

    `available` is the question the collector asks first (section 8.3): when it
    is False, the runtime gets the envelope and the screen says which adapter is
    missing. `reason` carries *why* - a missing directory, an unreadable store, a
    runtime that keeps nothing on disk - and is non-empty exactly when the probe
    says no, so a UI never prints "unavailable" without a cause.
    """

    available: bool
    root: Optional[str] = None
    version: Optional[str] = None
    reason: Optional[str] = None


@runtime_checkable
class Adapter(Protocol):
    """The four members every adapter has, and nothing else.

    A protocol and not a base class: the `envelope` conversion is a function,
    an adapter is a stateless object registered by its `name`, and a runtime
    added tomorrow must not have to inherit from our package to be one.
    """

    name: str
    capability: dict

    def probe(self) -> Probe:
        """Whether this runtime's raw data is readable here, and why not."""
        ...

    def sessions(self, since: Optional[str]) -> list:
        """Sessions started at or after `since` (UTC ISO), or all when `None`."""
        ...

    def spans(self, session: RawSession) -> list:
        """The turn/tool/interaction spans of one session."""
        ...


# One live instance per `name`, populated by the `adapter` decorator. Import
# order decides which instance a duplicate name leaves behind; the test file
# pins that as a decision.
REGISTRY: dict[str, Adapter] = {}


def adapter(cls):
    """Register an adapter class and return it unchanged.

    The decorated class is instantiated once, at import time, so a registry
    entry is stateless and cheap. A repeated `name` replaces the earlier entry:
    the decorator cannot fail a package import without taking the whole process
    down, so the rule is "last registration wins" and the test names it.
    """

    REGISTRY[cls.name] = cls()
    return cls


def envelope(session: RawSession) -> dict:
    """The floor: any session becomes a record with `capability: "envelope"`.

    A runtime with no adapter - hermes today, whatever comes next (section 8.3)
    - still has a session: Orca launched it, or its directory is known. This
    turns what is known into the one record the Agents screen can always render,
    and it never raises: a caller may hand it a `RawSession` with nothing but an
    id, a bare object, or a mapping, and still gets a record back.

    The shape is the session-table row the design expects (section 3.1): the
    identity the caller passed is kept, `capability` is forced to `envelope`
    because no transcript was read, and everything unset stays `None` - the
    metric is "not in the runtime", never 0 (P1). `spans` is always empty.
    """

    record = {
        "id": _field_of(session, "id"),
        "runtime": _field_of(session, "runtime"),
        "origin": _field_of(session, "origin"),
        "started_at": _field_of(session, "started_at"),
        "capability": CAPABILITY_ENVELOPE,
    }
    for key in _ENVELOPE_FIELDS:
        record[key] = _field_of(session, key)
    record["spans"] = []
    return record


# Every optional `RawSession` field carried into the envelope unchanged, in the
# order the session table reads them. A tuple, not a dict, so the record's key
# order is the same for every caller and a golden can compare it.
_ENVELOPE_FIELDS = (
    "ended_at",
    "agent",
    "role",
    "model",
    "models",
    "repo",
    "task_key",
    "spec",
    "dispatch_id",
    "parent_id",
    "status",
    "liveness",
    "tokens_in",
    "tokens_out",
    "tokens_cache_read",
    "tokens_cache_write",
    "tokens_reasoning",
    "cost_rub",
    "cost_kind",
    "credits",
    "credit_kind",
    "join_kind",
    "join_confidence",
    "source_path",
    "source_offset",
    "attrs",
)


def _field_of(session: object, key: str):
    """`session.key` when present, else `None` (the envelope never raises).

    An adapter may hand `envelope()` a `RawSession` that defaults the field, a
    bare object with only an id, or a mapping - the three shapes a caller can
    plausibly have - and each yields the field or `None`, never `AttributeError`.

    A foreign object may fail in its own way while being read: a `get()` that
    raises `KeyError`, an `__getattr__` that raises something odd. Whatever an
    `Exception` it raises, the answer is `None`; only `BaseException` (a
    `KeyboardInterrupt`, a `SystemExit`) is allowed through.
    """
    if isinstance(session, dict):
        try:
            return session.get(key)
        except Exception:
            return None
    getter = getattr(session, "get", None)
    if callable(getter) and not hasattr(session, key):
        try:
            return getter(key)
        except Exception:
            return None
    try:
        return getattr(session, key, None)
    except Exception:
        return None
