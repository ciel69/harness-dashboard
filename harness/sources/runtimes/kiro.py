"""`sources/runtimes/kiro.py` - the Kiro adapter: its own event stream, cut into spans.

`docs/telemetry-plane.md` sections 1.2 and 8.2, `.opencode/specs/telemetry-plane`
task 8. Kiro keeps a session as a directory:

    ~/.kiro/sessions/<workspace-hash>/<sess_id>/session.json     the session row
    ~/.kiro/sessions/<workspace-hash>/<sess_id>/messages.jsonl   the event stream

`messages.jsonl` is newline-delimited JSON of ``{"id", "timestamp", "payload"}``;
the event kind is ``payload.type``, never a top-level field. Each kind becomes one
span (section 3.1): `turn_start`/`turn_end` -> a `turn`; `tool_call`/`tool_result`
-> a `tool`; `pending_interaction` -> an `interaction`; `usage_summary` -> no span,
it is the session's credit figure.

The reading half (decoding lines, payloads, moments, the credit figure) lives in
`_kiro_events.py` - split out only to keep both files under the package's 400-line
budget. Four decisions are made here:

* **Credits are the figure Kiro reports, not a sum we compute.** The owner ruled on
  21.11.2026 that a session's usage is the sum of its executions, and Kiro keeps
  that sum itself: `session_metadata` with ``key: "creditSplit"`` carries
  ``{main, delegated, auxiliary}`` as a **monotonically increasing running
  total**, so the *last* such event is the final figure. It goes to ``credits``
  with ``credit_kind: "measured"``. Measured 22.11.2026 on all 64 sessions holding
  both: the last ``creditSplit.main`` equals the sum of their ``usage_summary``
  exactly - the number is Kiro's, a sum would only recompute it.
  ``creditSplit.auxiliary`` (measured: ~0.006 credits, a near-constant background
  overhead) is **not** added: it is not the session's execution cost, and
  ``usage_summary`` - Kiro's own per-execution record - does not include it.
* **A session with no running total still gets a number, and it is `measured`.**
  342 of the 406 sessions holding a ``usage_summary`` predate ``creditSplit``;
  there the credits are the sum of those values, and that sum is still the
  provider's own events naming the figure, so ``credit_kind`` stays
  ``"measured"`` - the four sorts are closed by ``docs/money-rules.md``.
  ``attrs["credit_source"]`` (``"creditSplit"`` or ``"usageSummary"``) is the
  provenance and the only distinguisher, mandatory on every credit row. No
  figure is ``None``, never a zero (P1).
* **`ttft` is `"estimated"`.** No event carries a time-to-first-token, so the gap
  from a turn's ``turn_start`` to its first `assistant` event is an estimate;
  ``capability["ttft"]`` says ``estimated`` and a turn without an assistant event
  leaves ``ttft_ms`` at ``None`` rather than 0.
* **A malformed line is reported, not fatal.** A truncated tail is a real property
  of a live stream: one unparseable line becomes a problem that ``problems()``
  names, and the rest of the session still parses.
* **A span's ``session_id`` is the *record* id, not the directory's own id.** A
  span joins to ``sessions.id`` = ``runtime:session_id``; under the bare id it
  joins to nothing. ``_base`` namespaces it where the span is built, so a session
  not yet ingested already carries the id its later write will have.

The stream carries no token counters (design: Kiro's token column reads "—"), so
every token field stays ``None`` and ``capability["tokens"]`` is ``"none"``.
Read-only by construction: every file is opened ``"r"``.
"""
from __future__ import annotations

import hashlib
import os
from typing import Optional

from harness.util.timeutil import parse_ts
from ._kiro_events import (
    MESSAGES_FILE,
    by_id,
    credits,
    events,
    listdir,
    millis,
    of_kind,
    payload,
    read_stream,
    session_row,
    stamp,
    text,
    turn_key as _turn_key,
    workspace,
)
from .base import Probe, RawSession, adapter
from .join import join_of
from .records import CAPABILITY_TRANSCRIPT, Span

# The runtime's own name, the one value the registry keys on.
NAME = "kiro"

# Section 4: turns, tools and interactions are the stream's own events; TTFT is an
# estimate from the turn's clocks; the stream carries no token counters at all.
CAPABILITY = {"ttft": "estimated", "tokens": "none", "tools": "direct"}

# The three span kinds this adapter produces (section 3.1).
TURN, TOOL, INTERACTION = "turn", "tool", "interaction"

# The `payload.type` values that become spans.
TURN_START, TURN_END = "turn_start", "turn_end"
TOOL_CALL, TOOL_RESULT = "tool_call", "tool_result"
PENDING, RESOLVED = "pending_interaction", "interaction_resolved"
ASSISTANT = "assistant"

# The status vocabulary of section 3.1, and the class of a failed tool call.
STATUS_OK, STATUS_ERROR, ERROR_CLASS_TOOL = "ok", "error", "tool-error"


def _digest(*parts) -> str:
    """A short, stable hex id of `parts` - the hash behind a deterministic span id."""
    text_value = "\x1f".join("" if part is None else str(part) for part in parts)
    return hashlib.sha1(text_value.encode("utf-8")).hexdigest()[:20]


def _form(span_id):
    """The **record** form of a span id: the `session` half namespaced (`runtime:`).

    A `Span.session_id` joins to `sessions.id`, which is `runtime:session_id`,
    while a `RawSession` here carries the directory's own id. The span id is
    stored text that already begins with the runtime, so the record form repeats
    that one segment - `kiro:kiro:sess_x:turn:<hash>` - and rewriting rows
    already written is a prefix substitution. Idempotent: never doubled twice.
    """
    prefix = NAME + ":"
    return span_id if span_id.startswith(prefix + prefix) else prefix + span_id


def span_id(session_id, kind_name, *identity_parts) -> str:
    """The stable raw id of one span: `<runtime>:<session>:<kind>:<hash>` (section 3.1).

    No ordinal exists, so the identity is the event's own id (a `turnId`, a
    `toolCallId`) hashed: a re-ingest of one stream upserts to the same id and
    cannot duplicate a span. `_base` converts the result to record form.
    """
    return "%s:%s:%s:%s" % (NAME, session_id, kind_name, _digest(*identity_parts))


def _base(session, joined, span_id_value, kind_name, parent=None):
    """The `Span` fields every span of one session shares, in record form.

    `span_id_value` may be raw or already formed (`_turn_spans` hands in
    `parent_span_id`s); `_form` is idempotent, so both are right.
    """
    return dict(
        span_id=_form(span_id_value), session_id=_form(session.id), kind=kind_name,
        capability=CAPABILITY_TRANSCRIPT, parent_span_id=parent,
        origin=session.origin, dispatch_id=session.dispatch_id,
        task_key=session.task_key, repo=session.repo, runtime=NAME,
        model=session.model, join_kind=joined["join_kind"],
        join_confidence=joined["join_confidence"],
    )


def _ttft(start_at, assistants, key):
    """Estimate: the turn-start to first-`assistant` gap, or None when either is absent.

    An estimate, not a measurement - the first token arrived somewhere inside that
    gap - so the span and `capability` both say `estimated` (P1: never a 0).
    """
    for record, body in assistants:
        if start_at is not None and _turn_key(body) == key:
            return millis(start_at, stamp(record))
    return None


def _turn_spans(session, records, joined):
    """One `turn` span per `turn_start`, ended by its `turn_end` of the same id."""
    ends = by_id([record for record, _ in of_kind(records, TURN_END)], "turnId")
    assistants = of_kind(records, ASSISTANT)
    spans = []
    for record, body in of_kind(records, TURN_START):
        key = _turn_key(body) or text(record.get("id"))
        if not key:
            continue
        start_at = stamp(record)
        end_record = ends.get(key)
        end_at = stamp(end_record) if end_record is not None else None
        # An unfinished turn (live or aborted) keeps a start and no end; a negative
        # span is a clock anomaly, so it becomes "no end", not a value.
        if end_at is not None and start_at is not None and end_at < start_at:
            end_at = None
        spans.append(Span(**_base(session, joined, span_id(session.id, TURN, key), TURN),
                          started_at=text(record.get("timestamp")),
                          ended_at=text(end_record.get("timestamp")) if end_record else None,
                          duration_ms=millis(start_at, end_at), status=STATUS_OK,
                          finish_reason=(text(payload(end_record).get("stopReason"))
                                         if end_record else None),
                          ttft_ms=_ttft(start_at, assistants, key)))
    return spans


def _tool_spans(session, records, turns, joined):
    """One `tool` span per `tool_call`, its outcome from the matching `tool_result`."""
    results = by_id([record for record, _ in of_kind(records, TOOL_RESULT)], "toolCallId")
    spans = []
    for record, body in of_kind(records, TOOL_CALL):
        call_id = text(body.get("toolCallId"))
        if not call_id:
            continue
        result = results.get(call_id)
        outcome = payload(result) if result else {}
        # `success` is the stream's own verdict; a call with no result yet is
        # neither ok nor failed, so it stays None rather than a guessed True.
        success = outcome.get("success")
        failed = success is False
        duration = outcome.get("durationMs")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            # Most results carry no `durationMs`; the call-to-result gap is the
            # honest fallback, and None without a result.
            duration = millis(stamp(record), stamp(result) if result else None)
        key = _turn_key(body)
        spans.append(Span(
            **_base(session, joined, span_id(session.id, TOOL, call_id), TOOL,
                    turns.get(key) if key else None),
            started_at=text(record.get("timestamp")),
            ended_at=text(result.get("timestamp")) if result else None,
            duration_ms=int(duration) if duration is not None else None,
            status=STATUS_ERROR if failed else (STATUS_OK if success is True else None),
            error_class=ERROR_CLASS_TOOL if failed else None,
            tool_name=text(body.get("toolName")), tool_call_id=call_id,
            tool_ok=(failed is False) if success is not None else None))
    return spans


def _interaction_spans(session, records, turns, joined):
    """One `interaction` span per `pending_interaction`, linked to its turn."""
    resolutions = by_id([record for record, _ in of_kind(records, RESOLVED)], "toolCallId")
    spans = []
    for record, body in of_kind(records, PENDING):
        call_id = text(body.get("toolCallId")) or text(record.get("id"))
        if not call_id:
            continue
        resolved = resolutions.get(text(body.get("toolCallId")))
        key = _turn_key(body)
        spans.append(Span(
            **_base(session, joined, span_id(session.id, INTERACTION, call_id), INTERACTION,
                    turns.get(key) if key else None),
            started_at=text(record.get("timestamp")),
            ended_at=text(resolved.get("timestamp")) if resolved else None,
            status=STATUS_OK, tool_call_id=text(body.get("toolCallId")),
            attrs={"interaction_type": text(body.get("interactionType")),
                   "question": text(body.get("question")),
                   "selected_option": (text(payload(resolved).get("selectedOption"))
                                       if resolved else None)}))
    return spans


def _raw_session(directory):
    """One `RawSession` from a session directory and its `session.json` row."""
    row = session_row(directory)
    area = workspace(row)
    joined = join_of(area)
    credit_value, credit_kind, source = credits(events(directory))
    return RawSession(
        id=text(row.get("id")) or os.path.basename(str(directory)),
        runtime=NAME,
        origin="dispatch" if joined["dispatch_id"] else "interactive",
        started_at=text(row.get("createdAt")) or "",
        capability=CAPABILITY_TRANSCRIPT,
        ended_at=text(row.get("lastModifiedAt")),
        agent=text(row.get("agentMode")),
        model=text(row.get("modelId")),
        repo=joined["repo"],
        title=text(row.get("title")),
        task_key=joined["task_key"],
        dispatch_id=joined["dispatch_id"],
        credits=credit_value,
        credit_kind=credit_kind,
        join_kind=joined["join_kind"],
        join_confidence=joined["join_confidence"],
        source_path=os.path.join(str(directory), MESSAGES_FILE).replace("\\", "/"),
        attrs={"credit_source": source, "workspace": area},
    )


def _session_dir(session):
    """The directory a `RawSession` points at, from its `source_path`."""
    source = getattr(session, "source_path", None)
    return os.path.dirname(str(source)) if source else None


@adapter
class KiroAdapter:
    """Kiro's event stream as an adapter: sessions from directories, spans from kinds."""

    name = NAME
    capability = dict(CAPABILITY)

    def __init__(self, root=None):
        """Where the streams are: a `~/.kiro/sessions`-shaped directory or a fixture.

        Nothing is read here; `root=None` means `~/.kiro/sessions`, resolved on
        every call so the live store is never captured at import time.
        """
        self.root = root

    def rebuilt(self, store=None, state_dir=None):
        """A sibling adapter pointed at another sessions root, for a fixture or a copy.

        `store` is not this adapter's channel (its raw data is a directory tree),
        so it is ignored: a caller that rebinds for a store copy still asks the
        runtime whose data is on disk. `state_dir` is not the Kiro root either;
        `root` remains the one override.
        """
        return type(self)(root=self.root)

    def _root(self):
        """The sessions root: the override, else `~/.kiro/sessions`."""
        if self.root:
            return str(self.root)
        return os.path.join(os.path.expanduser("~"), ".kiro", "sessions")

    def session_dirs(self):
        """Every session directory holding a `messages.jsonl`, sorted.

        The live store is `<root>/<hash>/<sess_id>/`, but a copy or a fixture may
        keep the sessions one level up. Both are read: a directory that itself
        holds a `messages.jsonl` is a session and is not descended into.
        """
        found = []
        root = self._root()
        for name in listdir(root):
            top = os.path.join(root, name)
            if not os.path.isdir(top):
                continue
            if os.path.isfile(os.path.join(top, MESSAGES_FILE)):
                found.append(top)
                continue
            found.extend(os.path.join(top, child) for child in listdir(top)
                         if os.path.isfile(os.path.join(top, child, MESSAGES_FILE)))
        return found

    def probe(self) -> Probe:
        """The sessions root is there, with the session directories it holds."""
        root = self._root()
        if not os.path.isdir(root):
            return Probe(available=False, root=root,
                         reason="kiro session store not found (~/.kiro/sessions)")
        try:
            os.listdir(root)
        except OSError as exc:
            return Probe(available=False, root=root,
                         reason="kiro session store unreadable: %s" % exc)
        return Probe(available=True, root=root,
                     version="sessions=%d" % len(self.session_dirs()))

    def sessions(self, since: Optional[str] = None) -> list:
        """Every session started at or after `since` (UTC ISO), as `RawSession`s."""
        cutoff = parse_ts(since) if since else None
        out = []
        for directory in self.session_dirs():
            session = _raw_session(directory)
            started = parse_ts(session.started_at)
            if cutoff is not None and (started is None or started < cutoff):
                continue
            out.append(session)
        out.sort(key=lambda item: (item.started_at, item.id))
        return out

    def problems(self, session) -> list:
        """Malformed `messages.jsonl` lines of one session, as reportable strings.

        A live stream can end mid-write; the adapter parses every other line and
        this is where the skipped ones are named, so a caller reports them instead
        of the session silently losing events.
        """
        directory = _session_dir(session)
        if not directory:
            return []
        return ["%s:%d: unparseable line" % (os.path.basename(directory), line)
                for record, line in read_stream(directory) if record is None]

    def spans(self, session: RawSession) -> list:
        """The turn, tool and interaction spans of one session, in stream order.

        A session whose directory is gone or empty gives `[]`, never an exception.
        A `span_id` seen twice in one session is kept once.
        """
        directory = _session_dir(session)
        records = events(directory) if directory else []
        if not records:
            return []
        joined = join_of(workspace(session_row(directory)))
        turns = _turn_spans(session, records, joined)
        by_key = {}
        for record, body in of_kind(records, TURN_START):
            key = _turn_key(body)
            if not key:
                continue
            identity = _form(span_id(session.id, TURN, key))
            # A tool or interaction names its turn by `turnId` or by `executionId`;
            # both ids point at the one turn span.
            for alias in (text(body.get("turnId")), text(body.get("executionId"))):
                if alias:
                    by_key[alias] = identity
        spans, seen = [], set()
        ordered = (turns + _tool_spans(session, records, by_key, joined)
                   + _interaction_spans(session, records, by_key, joined))
        for span in ordered:
            if span.span_id not in seen:
                seen.add(span.span_id)
                spans.append(span)
        spans.sort(key=lambda span: (span.started_at or "", span.kind, span.span_id))
        return spans
