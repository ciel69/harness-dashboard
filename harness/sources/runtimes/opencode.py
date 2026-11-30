"""`sources/runtimes/opencode.py` - the one adapter with raw data on this machine.

`docs/telemetry-plane.md` section 1.4 makes this the cheapest real adapter there
is: the store already holds the session row (agent, model, five token counters,
`idle_outcome`), so the adapter only has to turn messages into spans. Section 13
(P1) asks for exactly that: `>= 95 %` of sessions with `turn` spans, and a span
token sum that **equals** the store's own counters - a difference is an adapter
defect, not a data one.

What it reads and where the shape comes from:

    probe()          the store file (`sessions.resolve_store`) is there, and its
                     size and mtime are the version half of the answer
    sessions(since)  session_v2 + session_message, through `session_facts`,
                     never a second connection with SQL of its own
    spans(session)   one `turn` per assistant message, one `tool` per tool part
Three decisions are made here rather than left to a caller:

* **`capability` says `ttft: "direct"` and names the mechanism.** The store
  stamps `time.firstToken` on every assistant message, so `firstToken - created`
  is arithmetic over two stamps of **one** record - an observation by the client,
  not a report from the provider. `direct` means "read from the runtime's own
  record" in the adapter vocabulary (`docs/telemetry-plane.md` section 8.2).
  The number is published once, by the probe's artifact
  (`scripts/otel-ttft-probe.py`), so a span keeps `ttft_ms` empty and the
  recorded payload does not grow a second owner.
* **A `turn` span's token means "what this turn added to the session".** The
  store keeps `tokens.cache.read` on every assistant message as a **running
  total** (measured: message `n` reports the same cache sum as messages `1..n`),
  while `tokens.input`/`output` are per-message. Summing the raw counters would
  multiply the cache read by the turn count, so the adapter writes the
  *difference* from the previous message for every counter the store reports
  cumulatively. That makes the turn sum equal `session_v2`'s own
  `tokens_*` columns by construction, which is the property section 1.4 asks for.
* **A `turn` span's identity is a hash of (session, message id)**, not an
  ordinal: `session_message.id` is the store's own key, so a re-ingest of the
  same row upserts to the same `span_id` and a second run cannot duplicate a
  turn. A `tool` span hashes (session, message id, part id) for the same reason.
* **A repeated span id is dropped inside `spans()`.** A store that was written
  twice (or a fixture with a duplicated row) yields each turn once, because the
  caller writing into `spans` upserts on `span_id` and two spans with one id
  would race to be last.
* **A span's `session_id` is the *record* id, not the store's raw id.** The span
  table joins to `sessions` on `sessions.id`, which is `runtime:session_id`
  (`telemetry/ingest.py`, `journal_writer`), so a span written under the store's
  bare id joins to nothing: 4 701 rows of the live journal did exactly that. A
  `RawSession` read by `sessions()` here still carries the raw id (the transcript
  read keys on it); `_form` namespaces it at the one place the span is built, and
  a session the store has never ingested gets the id a later write will use, so
  the join closes retroactively. `span_id` is stored text, so `_form` doubles the
  same runtime segment inside it and the raw->record rewrite is a prefix
  substitution.

Turn and tool counts are the store's own: `session_facts` already counts an
assistant message as a turn and its `tool` parts as calls, and this adapter
produces exactly one span of each kind per those units, so the two agree by
construction. The session-level fields (`origin`, `repo`, `task_key`,
`dispatch_id`) come from `join.py`'s ladder; a marker read once per session is
what raises the join to 1.0 (section 3.2).

Read-only by construction: `session_facts.read_transcript` opens the store
`mode=ro`, and the only other file this adapter opens is the marker (`"r"`).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from typing import Optional

from harness.sources.sessions import resolve_store
from harness.sources.transcript import (
    TRANSCRIPT_MESSAGE_COLUMNS,
    message_model,
    message_parts,
    message_times,
    per_turn_counters,
    read_transcript,
)
from .base import Probe, RawSession, adapter
from .join import join_of
from .records import CAPABILITY_TRANSCRIPT, Span

# The runtime's own name, the one value the registry keys on.
NAME = "opencode"

# Section 4, honest half: turns and tools are the store's own counters, and TTFT
# is read from the same record's `firstToken` stamp - published by the probe's
# artifact, never written into a span (see the module docstring).
CAPABILITY = {"ttft": "direct", "tokens": "direct", "tools": "direct"}

# The span kinds this adapter produces (section 3.1). `interaction` is the
# store's permission prompt, which `session_message` does not carry as its own
# row, so it is not produced rather than guessed from a text part.
TURN = "turn"
TOOL = "tool"

ASSISTANT = "assistant"

# The status vocabulary of section 3.1.
STATUS_OK = "ok"
STATUS_ERROR = "error"

# A tool part's `state.status` that means the call failed.
TOOL_ERROR_STATUS = "error"

# The `error_class` of an error whose type the store did not name (section 3.1).
ERROR_CLASS_UNKNOWN = "unknown"

# The positions of the message tuple `session_facts` hands back.
ID, SESSION, KIND, CREATED, DATA = range(len(TRANSCRIPT_MESSAGE_COLUMNS))

# The marker's own path inside a worktree, used as the span's `source_path`.
MARKER = os.path.join(".harness", "dispatch.json")


def _digest(*parts) -> str:
    """A short, stable hex id of `parts` - the hash behind a deterministic span id."""
    text = "\x1f".join("" if part is None else str(part) for part in parts)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:20]


def _form(span_id):
    """The **record** form of a span id: the `session` half namespaced (`runtime:`).

    A span belongs to a session record, whose `id` is `runtime:session_id`
    (`telemetry/ingest.py`, `journal_writer`), while a `RawSession` an adapter
    reads carries the store's raw id. The span id is stored text and already
    carries the runtime as its first segment, so the record form is the same
    string with that one segment doubled - `opencode:opencode:ses_a:turn:<hash>`
    - and the raw->record rewrite is a prefix substitution the repair can apply
    to rows already written. A leading `runtime:` is not doubled twice, so the
    function is idempotent.
    """
    prefix = NAME + ":"
    return span_id if span_id.startswith(prefix + prefix) else prefix + span_id


def span_id(session_id, kind, *identity_parts) -> str:
    """The stable raw `span_id` of one span: `<runtime>:<session>:<kind>:<hash>`.

    Section 3.1 spells the id `<runtime>:<session>:<kind>:<ordinal>`; this adapter
    has no ordinal of its own and uses the store's row identity instead, so the
    id is a hash of the message (or message + part) id. Section 3.1 asks for
    "стабилен, идемпотентен" - the hash gives exactly that, even for a store that
    renumbers `seq` between reads. `session_id` here is the store's raw id; the
    stored rows go through `_form` (see the module docstring).
    """
    return "%s:%s:%s:%s" % (NAME, session_id, kind, _digest(*identity_parts))


def _entry(data):
    """One message's `data` column decoded, or None when it is not a JSON object."""
    try:
        entry = json.loads(data) if isinstance(data, (str, bytes, bytearray)) else data
    except (TypeError, ValueError):
        return None
    return entry if isinstance(entry, dict) else None


def _iso(milliseconds):
    """`2026-11-20T10:00:00.123Z` for a store stamp, or None when there is none."""
    if isinstance(milliseconds, bool) or not isinstance(milliseconds, (int, float)) \
            or milliseconds <= 0:
        return None
    moment = dt.datetime.fromtimestamp(milliseconds / 1000.0, tz=dt.timezone.utc)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _ordered_turns(rows):
    """`[(row, entry, tokens)]` of a session's assistant rows, ordered as written.

    `transcript.per_turn_counters` owns the order (the row's own `time_created`)
    and the counters, and this adapter keeps the decoded entry every span needs,
    so one parse serves the turn and its tools.
    """
    return list(per_turn_counters(rows))


def _status_of(entry):
    """`(status, error_class)` of an assistant row: `error` when the store recorded one."""
    error = entry.get("error")
    if isinstance(error, dict):
        kind = error.get("type")
        return STATUS_ERROR, (str(kind).strip() or ERROR_CLASS_UNKNOWN
                              if kind else ERROR_CLASS_UNKNOWN)
    return STATUS_OK, None


def _text(value):
    """A string stripped, or None when it is not one (never `""` for unknown)."""
    return value.strip() or None if isinstance(value, str) else None


def _millis(since):
    """`since` (UTC ISO or an epoch number) as milliseconds, or None for everything."""
    if since is None:
        return None
    if isinstance(since, (int, float)) and not isinstance(since, bool):
        return int(since)
    text = str(since).strip()
    if not text:
        return None
    try:
        moment = dt.datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z")
                                           else text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return int(moment.timestamp() * 1000)


def _turn_span(session, row, entry, tokens, joined):
    """The `turn` span of one assistant message and its folded token counters."""
    created, completed, _first = message_times(entry)
    status, error_class = _status_of(entry)
    return Span(
        span_id=_form(span_id(session.id, TURN, row[ID])),
        session_id=_form(session.id),
        kind=TURN,
        capability=CAPABILITY_TRANSCRIPT,
        origin=session.origin,
        dispatch_id=session.dispatch_id,
        task_key=session.task_key,
        repo=session.repo,
        runtime=NAME,
        model=message_model(entry),
        started_at=_iso(created),
        ended_at=_iso(completed),
        duration_ms=(completed - created) if created and completed else None,
        status=status,
        error_class=error_class,
        finish_reason=_text(entry.get("finish")),
        tokens_in=tokens.get("input"),
        tokens_out=tokens.get("output"),
        tokens_cache_read=tokens.get("cache_read"),
        tokens_cache_write=tokens.get("cache_write"),
        tokens_reasoning=tokens.get("reasoning"),
        source_offset=row[CREATED],
        join_kind=joined["join_kind"],
        join_confidence=joined["join_confidence"],
    )


def _tool_spans(session, row, entry, turn, joined):
    """One `tool` span per tool part of an assistant message, linked to its turn."""
    created, completed, _first = message_times(entry)
    spans = []
    for part in message_parts(entry):
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        call_id = _text(part.get("id"))
        failed = state.get("status") == TOOL_ERROR_STATUS
        spans.append(Span(
            span_id=_form(span_id(session.id, TOOL, row[ID], call_id)),
            session_id=_form(session.id),
            kind=TOOL,
            capability=CAPABILITY_TRANSCRIPT,
            parent_span_id=turn.span_id,
            origin=session.origin,
            dispatch_id=session.dispatch_id,
            task_key=session.task_key,
            repo=session.repo,
            runtime=NAME,
            model=turn.model,
            started_at=_iso(created),
            ended_at=_iso(completed),
            status=STATUS_ERROR if failed else STATUS_OK,
            error_class=ERROR_CLASS_UNKNOWN if failed else None,
            tool_name=_text(part.get("name")),
            tool_call_id=call_id,
            tool_ok=not failed,
            source_offset=row[CREATED],
            join_kind=joined["join_kind"],
            join_confidence=joined["join_confidence"],
        ))
    return spans


def _block_model(value):
    """The model id of a `session_v2.model` column, JSON text or a decoded block."""
    block = _entry(value)
    return message_model(block) if block is not None else None


def _raw_session(session_id, record):
    """One `RawSession` from a store session row and its joined placement."""
    row = record["session"]
    joined = join_of(row.get("directory"))
    model = _block_model(row.get("model"))
    return RawSession(
        id=session_id,
        runtime=NAME,
        origin="dispatch" if joined["dispatch_id"] else "interactive",
        started_at=_iso(row.get("time_created")) or "",
        capability=CAPABILITY_TRANSCRIPT,
        ended_at=_iso(row.get("time_updated")),
        model=model,
        repo=joined["repo"],
        task_key=joined["task_key"],
        dispatch_id=joined["dispatch_id"],
        join_kind=joined["join_kind"],
        join_confidence=joined["join_confidence"],
        source_path=(os.path.join(str(row.get("directory")), MARKER)
                     if joined["marker"] else None),
    )


@adapter
class OpenCodeAdapter:
    """The OpenCode store as an adapter: sessions from `session_v2`, spans from messages."""

    name = NAME
    capability = dict(CAPABILITY)

    def __init__(self, store=None, state_dir=None):
        """Where the store is, resolved on every call rather than captured.

        `store` is the fixture path or the live database; `state_dir` is the
        directory whose `opencode.db` a fixture names. Nothing is read here -
        `probe()` and the two data methods resolve through
        `sessions.resolve_store`, the one rule for where the store lives, so a
        caller may point the adapter at a copy without a second config channel.
        """
        self.store = store
        self.state_dir = state_dir

    def rebuilt(self, store=None, state_dir=None):
        """A sibling adapter pointed at another store, for a pass that reads a copy.

        The ingest reads its facts from one store and then asks the same runtime
        for spans: a bound copy keeps the two reads on one file, so a fixture or
        a database copy never mixes its spans with the live store's. Nothing is
        read here.
        """
        return type(self)(store=store, state_dir=state_dir)

    def probe(self) -> Probe:
        """The store file is there, with its size and mtime as the version."""
        path = resolve_store(self.store, self.state_dir)
        if not path or not os.path.isfile(path):
            return Probe(available=False, reason="opencode store not found (opencode.db)")
        try:
            stat = os.stat(path)
        except OSError as exc:
            return Probe(available=False, root=path,
                         reason="opencode store unreadable: %s" % exc)
        return Probe(available=True, root=path,
                     version="%d-%d" % (stat.st_size, stat.st_mtime_ns))

    def sessions(self, since: Optional[str] = None) -> list:
        """Every session started at or after `since` (UTC ISO), as `RawSession`s."""
        transcript = read_transcript(self.store, self.state_dir, since_ms=_millis(since))
        out = [_raw_session(session_id, record)
               for session_id, record in transcript["sessions"].items()]
        out.sort(key=lambda item: (item.started_at, item.id))
        return out

    def spans(self, session: RawSession, transcript: Optional[dict] = None) -> list:
        """The turn and tool spans of one session, in the store's message order.

        `read_transcript` is given the session id, so it reads that session's
        rows and nothing else - the adapter running over 2 387 sessions must not
        re-read the whole 15 GB store per session. A session the store does not
        have gives `[]`, never an exception - a collector probing every adapter
        must not need to know which ones have data. A `span_id` seen twice in one
        session is kept once: the caller writes into `spans` upserting on it.

        `transcript` is an **optional pre-read of the store** (`read_transcript`
        output). A reconciliation that also sums the same session's rows passes
        its one read here, so the spans and the row sum are built from the same
        snapshot and can be compared exactly - no tolerance for a write landing
        between two reads. The contract still calls `spans(session)` and a
        missing `transcript` reads the store itself.
        """
        if transcript is None:
            transcript = read_transcript(self.store, self.state_dir,
                                         session_id=session.id)
        record = (transcript.get("sessions") or {}).get(session.id)
        if record is None:
            return []
        joined = join_of(record["session"].get("directory"))
        assistant = [row for row in record["messages"] if row[KIND] == ASSISTANT]
        spans, seen = [], set()
        for row, entry, tokens in _ordered_turns(assistant):
            turn = _turn_span(session, row, entry, tokens, joined)
            for span in [turn] + _tool_spans(session, row, entry, turn, joined):
                if span.span_id in seen:
                    continue
                seen.add(span.span_id)
                spans.append(span)
        return spans
