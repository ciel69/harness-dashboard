"""`telemetry/ingest.py` - one collection pass, and the cursor that bounds it.

`.opencode/specs/telemetry-plane/tasks.md` task 5, requirements 7.5, 7.6, 2.2:
`harness-sync.ps1` calls a pass every fifteen minutes, and the pass must be
*idempotent* - running it twice over the same window leaves the same rows - and
must never raise, because a crash on a timer is how the plane silently stops.

Six decisions, and each is why this module is shaped the way it is:

* **The write plumbing is `journal_writer`'s** (`journal_writer/ingest_target.py`),
  injected as `journal` and never imported here. The ingest opens no connection
  and holds no SQL: one place owns the schema, and `test_readonly.py`'s `mode=ro`
  rule and `test_layering.py`'s `telemetry` row both hold. The app-level
  `harness/telemetry_wiring.py` supplies the three halves. The reconcile at the
  end of the pass goes through the same half (`journal.reconcile`), which owns
  the live-terminal lookup: this layer calls the writer, never `backfill`.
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
* **An available adapter is asked for its spans; the writer alone freezes
  them.** Every span the registry reads goes to `journal.write_spans`, but the
  table is frozen (`SPANS_WRITABLE`), so the writer returns 0 and the rows stay
  as found; flipping the switch writes what the pass read. The envelope path
  (no adapter, unavailable, throwing) has no spans and is not a failure.
* **The pass ends with the reconcile.** After the facts are written, the journal
  half runs one `backfill.reconcile` pass: a `running` dispatch whose task is
  `merged`/`closed`, or one older than an hour whose id is in no live terminal,
  becomes `unknown`. Without a readable terminal list the age rule is off and the
  task-based rules still settle. The counters go into the summary.

The store is read through `sources.sessions.read_session_facts`, whose own
store-open is already `mode=ro`; this module never opens the store.

The session an adapter's `spans(session)` is handed is built by the adapter's own
registry (`REGISTRY.raw_session(payload)`, an app-level helper), not here: the
`telemetry` layer may reach `sources.base` and nothing else of `sources`, so the
record classes never enter this module. A span is copied to the writer's dict by
attribute, which is the only shape this module needs to know.
"""
from __future__ import annotations

import os

from harness.util.timeutil import parse_ts

# The one `telemetry_meta` key the cursor lives under. The value is the newest
# `last_event_at` already written, as UTC ISO (`2026-11-22T10:00:00Z`); a first
# pass has no row and reads the window from the beginning.
CURSOR_KEY = "ingest.cursor"

# The `Span` fields the writer reads, by name. A field the record does not carry
# is `None`; the writer's `_SpanArgs` renames the few that differ
# (`tokens_cache_read` -> `cache_read`), so this copy is mechanical.
_SPAN_FIELDS = (
    "span_id", "session_id", "dispatch_id", "task_key", "repo", "spec", "runtime",
    "agent", "role", "model", "kind", "ordinal", "parent_span_id", "started_at",
    "ended_at", "duration_ms", "status", "error_class", "finish_reason",
    "tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write",
    "tokens_reasoning", "cost_rub", "credits", "ttft_ms", "ttft_kind", "tool_name",
    "tool_call_id", "tool_ok", "source_path", "source_offset", "join_kind",
    "join_confidence", "capability", "attrs",
)


def ingest(db_path, store=None, state_dir=None, now=None, since=None, journal=None,
           reader=None, registry=None):
    """One pass: read what is new since the cursor, write it, advance the cursor.

    Returns `{"sessions", "spans", "cursor", "reconciled", "reconcileReasons",
    "reconcileUnverifiable", "problems"}` and never raises. `since` overrides the
    stored cursor; production passes nothing and the cursor decides the window.
    `now` is the pass's clock: only written records advance the cursor, and `now`
    is what the reconcile's age rule reads. `spans` is 0 while the table is
    frozen; the three reconcile keys count what the pass settled, per rule, and
    the aged rows left `running` because no live-terminal list was readable.

    `journal` is the writer half, `reader` the store half, `registry` the
    adapters. All three are injected: `test_layering.py` keeps this layer off
    `journal_writer`, `sources.sessions` and `sources.runtimes`, and
    `harness/telemetry_wiring.py` is the one place that may reach them. A pass
    without them returns an `ingest-unwired` problem instead of guessing.
    """
    problems = []
    try:
        return _pass(db_path, store, state_dir, now, since, journal, reader,
                     registry, problems)
    except Exception as exc:  # noqa: BLE001 - a timer's pass never crashes it
        problems.append("ingest-failed: %s: %s" % (type(exc).__name__, exc))
        return _summary(None, problems)


def _pass(db_path, store, state_dir, now, since, journal, reader, registry, problems):
    """The body of one pass; every failure below is recorded, never raised."""
    if journal is None or reader is None:
        problems.append("ingest-unwired: journal and reader must be passed in")
        return _summary(None, problems)
    if not db_path or not os.path.isfile(db_path):
        problems.append("db-missing: no journal at %s" % (db_path,))
        return _summary(None, problems)
    registry = _registry(reader, registry, store, state_dir)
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
        failed = _spans(conn, fresh, registry, journal, problems, counts)
        # A session whose spans did not all land holds the cursor back: an event
        # the cursor stepped over is never read again. While the table is frozen
        # the writer accepted every span (counted 0), so nothing is held.
        safe = fresh[:failed] if failed is not None else fresh
        advanced = _newest([fact.get("last_event_at") for fact in safe], cursor)
        if advanced and advanced != cursor:
            journal.write_cursor(conn, CURSOR_KEY, advanced, problems)
        # The reconcile is the pass's last act: it reads the dispatches and tasks
        # the facts just wrote and settles the `running` rows nobody owns. It goes
        # through the journal half the pass was given, so this layer never reaches
        # `backfill` or `terminals`, and reads the pass's `now` like a replay would.
        reconciled = journal.reconcile(conn, now, problems)
        return _summary(advanced, problems, counts, reconciled)
    finally:
        journal.close(conn)


def _spans(conn, fresh, registry, journal, problems, counts):
    """Hand every span of every session an available adapter covers to the writer.

    The `spans` table is frozen by one switch, not two: the spans are read here
    and handed to `journal.write_spans`, which returns 0 while
    `journal_writer.ingest_target.SPANS_WRITABLE` is false. That is the *only*
    mechanism keeping the table untouched - a removed call would leave the
    freeze holding with the switch flipped, which is two switches and a freeze
    nobody pins. The read half stays, so `counts["spans"]` is 0 while the switch
    is off and the real count when it is on.

    A span the writer could not store (0 with the switch on) is a
    `spans-failed` problem and the cursor stops before that session; with the
    switch off every span returns 0 by design, so nothing is held. Returns the
    held session's index, or `None` when every span landed or is frozen.
    """
    failed = None
    for index, fact in enumerate(fresh):
        instance = _covered(fact, registry)
        if instance is None:
            continue
        recorded = _read_spans(instance, registry, fact, problems)
        written, rejected = 0, 0
        for span in recorded:
            try:
                wrote = journal.write_spans(conn, _span_json(span), problems) or 0
            except Exception as exc:  # noqa: BLE001 - one bad row never stops the pass
                problems.append("span-unwritable: %s: %s"
                                % (getattr(span, "span_id", None),
                                   "%s: %s" % (type(exc).__name__, exc)))
                wrote = 0
            if wrote:
                written += 1
            else:
                rejected += 1
        counts["spans"] += written
        if rejected and _writable(journal):
            problems.append("spans-failed: %s: %d of %d spans were not written"
                            % (fact.get("id"), rejected, len(recorded)))
            failed = index
            break
    return failed


def _writable(journal):
    """True when the writer's `spans` switch is on, so a 0 really is a failure.

    A frozen writer returns 0 for a healthy span by design; naming that as
    `spans-failed` would turn every frozen pass into a problem. The switch is
    read from the journal half the pass was given, never from a second one.
    """
    return bool(getattr(journal, "SPANS_WRITABLE", False))


def _covered(fact, registry):
    """The available adapter for a fact's runtime, or None (the envelope path).

    An absent adapter, an unavailable probe or a probe that throws is "nothing
    reads this runtime": the fact keeps its envelope floor, writes no spans, and
    that is not a failure. The same test `_enrich` makes, so a session row and
    its spans never disagree about whether the runtime was readable.
    """
    if not registry or not hasattr(registry, "get"):
        return None
    instance = registry.get(fact.get("runtime"))
    if instance is None or not callable(getattr(instance, "spans", None)):
        return None
    try:
        if not instance.probe().available:
            return None
    except Exception:  # noqa: BLE001 - a probe that throws means "not available"
        return None
    return instance


def _read_spans(adapter, registry, fact, problems):
    """The adapter's spans for one session, and whether the adapter threw.

    The adapter is handed the session it just read, built by the registry that
    owns the record classes (`registry.raw_session`). The adapter contract says a
    session it cannot read gives `[]` rather than an exception - but a live store
    can throw for a reason of its own, so a throw is recorded and the session
    keeps its envelope row: the envelope path is not a failure and the timer goes
    on.
    """
    try:
        recorded = adapter.spans(_session_of(adapter, registry, fact))
    except Exception as exc:  # noqa: BLE001 - one unreadable session never stops the pass
        problems.append("spans-unreadable: %s: %s"
                        % (fact.get("id"), "%s: %s" % (type(exc).__name__, exc)))
        return []
    return [span for span in (recorded or []) if span is not None]


def _session_of(adapter, registry, fact):
    """The session record an adapter's `spans()` is asked with.

    The record classes live in `sources/runtimes`, which this layer may not
    import. The registry that owns the adapter builds it (`raw_session`); a
    registry without that helper - a test's own mapping - gets the attribute bag
    in `_SESSION`.
    """
    build = getattr(registry, "raw_session", None)
    if callable(build):
        try:
            return build(fact)
        except Exception:  # noqa: BLE001 - a builder that throws gets the attribute bag
            pass
    return _SESSION(fact)


class _SESSION:
    """The identity of one session, for an adapter whose registry cannot build a record.

    `spans(session)` reads `id` and the placement it needs and nothing else, and
    the adapter's own record class lives in `sources/runtimes`, which this layer
    may not import - so a plain attribute bag stands in. The shipped registry
    builds the real record; this is the last resort, and it is enough for an
    adapter that only needs to name its rows.
    """

    def __init__(self, fact):
        key = fact.get("id") if isinstance(fact.get("id"), str) else ""
        self.id = fact.get("session_id") or key.partition(":")[2] or None
        self.runtime = fact.get("runtime")
        self.origin = fact.get("origin") or "interactive"
        self.started_at = fact.get("started_at") or ""
        self.capability = fact.get("capability") or "envelope"
        for name in ("ended_at", "agent", "role", "model", "models", "repo",
                     "task_key", "spec", "dispatch_id", "status", "liveness",
                     "join_kind", "join_confidence", "source_path", "source_offset",
                     "attrs"):
            setattr(self, name, fact.get(name))


def _span_json(span):
    """One span record as the writer's span dict.

    A dict is copied as it is, so a writer handed a line-shaped span keeps it.
    Anything else (a `Span` record from an adapter) is read field by field; the
    writer keys the row on `span_id` and attaches it to `session_id`, both of
    which the record already carries.
    """
    if isinstance(span, dict):
        return dict(span)
    return {field: getattr(span, field, None) for field in _SPAN_FIELDS}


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


def _summary(cursor, problems, counts=None, reconciled=None):
    """The one dict a pass returns; `problems` is always a list, never `None`.

    A pass that never reached the reconcile (a missing db, an unwired half)
    reports zeros, so a caller reads the same keys every time.
    """
    counts = counts or {"sessions": 0, "spans": 0}
    reconciled = reconciled or {}
    return {"sessions": counts["sessions"], "spans": counts["spans"],
            "cursor": cursor,
            "reconciled": reconciled.get("settled", 0),
            "reconcileReasons": dict(reconciled.get("byReason") or {}),
            "reconcileUnverifiable": reconciled.get("unverifiable", 0),
            "problems": list(problems)}


def _registry(reader, registry, store, state_dir):
    """The registry to ask, with its adapters pointed at the store this pass reads.

    A registry passed in wins. The reader's own registry (`REGISTRY`, the one an
    adapter registers itself into) is the fallback, so a caller that wires only
    the two halves still gets spans from a runtime the shipped adapters cover -
    and an adapter that knows its store only from `store` / `state_dir` is
    pointed at the same copy the facts were read from, never at the live one.
    A plain `dict` is left as it is (a test's own mapping), and the record it
    builds for an adapter is the shipped one, looked up only to know the type.
    """
    if registry is not None:
        bind = getattr(registry, "bind", None)
        return bind(store=store, state_dir=state_dir) if callable(bind) else registry
    fallback = getattr(reader, "REGISTRY", None)
    if fallback is None:
        return None
    bind = getattr(fallback, "bind", None)
    if not callable(bind):
        return fallback
    # Facts with no explicit store come from `resolve_store`'s chain: the
    # override variable, a store in the state dir, the live file. The adapter
    # must be pointed at the same answer, so ask the reader itself.
    target = store or _store_of(reader, state_dir)
    return bind(store=target, state_dir=state_dir)


def _store_of(reader, state_dir):
    """The store the reader resolves with no explicit path, or None when it says so."""
    resolve = getattr(reader, "resolve_store", None)
    if not callable(resolve):
        return None
    try:
        return resolve(None, state_dir)
    except Exception:  # noqa: BLE001 - an unresolvable store is no store
        return None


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
