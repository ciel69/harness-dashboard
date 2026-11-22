"""`telemetry/ingest.py` - one collection pass, and the cursor that bounds it.

`.opencode/specs/telemetry-plane/tasks.md` task 5, requirements 7.5, 7.6, 2.2:
`harness-sync.ps1` calls a pass every fifteen minutes, and the pass must be
*idempotent* - running it twice over the same window leaves the same rows - and
must never raise, because a crash on a timer is how the plane silently stops.

Four decisions, and each is why this module is shaped the way it is:

* **The write plumbing is `journal_writer`'s** (`journal_writer/ingest_target.py`),
  injected as `journal` and never imported here. The ingest opens no connection
  and holds no SQL: one place owns the schema, and `test_readonly.py`'s `mode=ro`
  rule and `test_layering.py`'s `telemetry` row both hold. The app-level
  `harness/telemetry_wiring.py` is the one place that supplies the three halves.
* **The cursor is one `telemetry_meta` row** under `CURSOR_KEY`, holding the
  newest `last_event_at` (UTC ISO) already written. A pass reads only what is
  newer than it and advances it to the newest record it actually wrote - never
  to `now`, or a record that landed mid-pass would be skipped forever.
* **Idempotency is the acceptance.** A session is keyed `runtime:session_id` and
  the writer upserts, so a second pass over the same window rewrites the same
  row instead of adding one; a span is keyed by its own `span_id`.
* **A runtime is data.** The reader supplies the `envelope` floor for every
  session; the injected registry may only *raise* a fact (a readable adapter is
  stronger than an envelope), and an absent, unavailable or throwing adapter
  leaves it alone. The pass never names a concrete runtime.

The store is read through `sources.sessions.read_session_facts`, whose own
store-open is already `mode=ro`; this module never opens the store.
"""
from __future__ import annotations

import os

from harness.util.timeutil import parse_ts

# The one `telemetry_meta` key the cursor lives under. The value is the newest
# `last_event_at` already written, as UTC ISO (`2026-11-22T10:00:00Z`); a first
# pass has no row and reads the window from the beginning.
CURSOR_KEY = "ingest.cursor"


def ingest(db_path, store=None, state_dir=None, now=None, since=None, journal=None,
           reader=None, registry=None):
    """One pass: read what is new since the cursor, write it, advance the cursor.

    Returns `{"sessions": n, "spans": n, "cursor": ..., "problems": [...]}` and
    never raises. `since` overrides the stored cursor (a test or a backfill); the
    production caller passes nothing and the cursor in `telemetry_meta` decides
    the window. `now` is the pass's clock and never advances the cursor - only
    the newest record actually written does.

    `journal` is the writer half, `reader` the store half and `registry` the
    adapter registry. All three are injected by the caller: `test_layering.py`
    keeps this layer off `journal_writer`, `sources.sessions` and
    `sources.runtimes`, and the app-level entry point (`scripts/harness-ingest.py`,
    through `harness/telemetry_wiring.py`) is the one place that may reach them.
    A pass without them returns an `ingest-unwired` problem instead of guessing.
    """
    problems = []
    try:
        return _pass(db_path, store, state_dir, since, journal, reader, registry,
                     problems)
    except Exception as exc:  # noqa: BLE001 - a timer's pass never crashes it
        problems.append("ingest-failed: %s: %s" % (type(exc).__name__, exc))
        return _summary(None, problems)


def _pass(db_path, store, state_dir, since, journal, reader, registry, problems):
    """The body of one pass; every failure below is recorded, never raised."""
    if journal is None or reader is None:
        problems.append("ingest-unwired: journal and reader must be passed in")
        return _summary(None, problems)
    if not db_path or not os.path.isfile(db_path):
        problems.append("db-missing: no journal at %s" % (db_path,))
        return _summary(None, problems)
    conn = journal.connect(db_path, problems)
    if conn is None:
        return _summary(None, problems)
    try:
        cursor = journal.read_cursor(conn, CURSOR_KEY)
        bound = since if since is not None else cursor
        facts = _facts(reader, store, state_dir, problems)
        facts = [_enrich(fact, registry) for fact in facts]
        fresh = [fact for fact in facts if _is_newer(fact.get("last_event_at"), bound)]
        counts = journal.write_facts(conn, fresh, problems)
        advanced = _newest([fact.get("last_event_at") for fact in fresh], cursor)
        if advanced and advanced != cursor:
            journal.write_cursor(conn, CURSOR_KEY, advanced, problems)
        return _summary(advanced, problems, counts)
    finally:
        journal.close(conn)


def _enrich(fact, registry):
    """The fact as the adapter for its runtime would record it, or unchanged.

    The reader already produces the envelope floor for every session, so a fact
    is never invented here - an available adapter may only *raise* its
    capability (a transcript read is stronger than an envelope) and supply the
    fields the envelope leaves `None`. An unavailable adapter, an absent adapter
    or an adapter that raises leaves the fact exactly as the reader gave it: the
    floor is the answer for a runtime nothing can read.
    """
    if not registry:
        return fact
    instance = registry.get(fact.get("runtime"))
    if instance is None:
        return fact
    try:
        if not instance.probe().available:
            return fact
    except Exception:  # noqa: BLE001 - a probe that throws means "not available"
        return fact
    upgraded = dict(fact)
    # An available adapter read something stronger than the store's envelope:
    # that is the whole reason to ask. The value is the adapter's own capability
    # string when it names one, else the transcript floor the design gives a
    # readable runtime.
    upgraded["capability"] = getattr(instance, "capability_name", None) or "transcript"
    for key in ("models", "model", "tokens_in", "tokens_out", "cost_rub", "agent",
                "role", "provider"):
        if upgraded.get(key) is None and getattr(instance, key, None) is not None:
            upgraded[key] = getattr(instance, key)
    return upgraded


def _summary(cursor, problems, counts=None):
    """The one dict a pass returns; `problems` is always a list, never `None`."""
    counts = counts or {"sessions": 0, "spans": 0}
    return {"sessions": counts["sessions"], "spans": counts["spans"],
            "cursor": cursor, "problems": list(problems)}


def _facts(reader, store, state_dir, problems):
    """The session facts, or `[]` with a problem named when none can be read."""
    result = reader.read_session_facts(store=store, state_dir=state_dir)
    if reader.UNAVAILABLE in (result.get("warnings") or []):
        problems.append("store-unavailable: no readable session store")
    return result.get("sessions") or []


def _is_newer(stamp, bound):
    """True when ISO `stamp` is strictly newer than the `bound` (None admits all)."""
    moment = parse_ts(stamp)
    if moment is None:
        return False
    limit = parse_ts(bound) if bound else None
    return limit is None or moment > limit


def _newest(stamps, current=None):
    """The newest of `stamps` and `current`, as its original text; `current` wins ties."""
    best, best_moment = current, parse_ts(current) if current else None
    for stamp in stamps:
        moment = parse_ts(stamp)
        if moment is not None and (best_moment is None or moment > best_moment):
            best, best_moment = stamp, moment
    return best


__all__ = ["CURSOR_KEY", "ingest"]
