"""`sources/runtimes/_kiro_spans.py` - the stream cut into `Span` records.

`sources/runtimes/kiro.py` is the adapter a caller meets; this is the half below
it that turns `messages.jsonl` into the canonical model, split out only to keep
both inside the package's 400-line module budget (`tests/test_module_budget.py`).
It is a part of the same reading - not a second parser and not a second span
builder: the adapter calls `spans_of` from both of its own entry points
(`spans()` and `session_spans()`), so one stream gives one set of spans whichever
door it is read through.

`.opencode/specs/metrics-kiro-ingest` task 3 (`design.md` «Спаны», Requirement 2)
is why there are two doors: the ingest reads a whole session record and asks for
the spans and the stream's own `turn_start` count in one pass
(`session_spans()`), while the adapter contract's `spans(session)` stays the
answer for a caller that only wants spans.
"""
from __future__ import annotations

from .records import CAPABILITY_TRANSCRIPT, Span
from ._kiro_events import (
    ASSISTANT, PENDING, RESOLVED, TOOL_CALL, TOOL_RESULT, TURN_END, TURN_START,
    by_id, millis, of_kind, payload, stamp, text, turn_key,
)

# The three span kinds this adapter produces (section 3.1).
TURN, TOOL, INTERACTION = "turn", "tool", "interaction"

# The status vocabulary of section 3.1, and the class of a failed tool call.
STATUS_OK, STATUS_ERROR, ERROR_CLASS_TOOL = "ok", "error", "tool-error"


def _base(session, joined, span_id_value, kind_name, parent=None):
    """The fields every span of one session shares, in record form (`_form` is idempotent)."""
    from .kiro import _form

    return dict(
        span_id=_form(span_id_value), session_id=_form(session.id), kind=kind_name,
        capability=CAPABILITY_TRANSCRIPT, parent_span_id=parent,
        origin=session.origin, dispatch_id=session.dispatch_id,
        task_key=session.task_key, repo=session.repo, runtime=session.runtime,
        model=session.model, join_kind=joined["join_kind"],
        join_confidence=joined["join_confidence"],
    )


def turn_spans(session, records, joined):
    """One `turn` span per `turn_start`, ended by its `turn_end` of the same id.

    An unfinished turn keeps a start and no end; a negative span is a clock anomaly,
    so it becomes "no end" rather than a value.
    """
    from .kiro import span_id

    ends = by_id([record for record, _ in of_kind(records, TURN_END)], "turnId")
    assistants = of_kind(records, ASSISTANT)
    spans = []
    for record, body in of_kind(records, TURN_START):
        key = turn_key(body) or text(record.get("id"))
        if not key:
            continue
        start_at = stamp(record)
        end_record = ends.get(key)
        end_at = stamp(end_record) if end_record is not None else None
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


def _ttft(start_at, assistants, key):
    """The turn-start to first-`assistant` gap, or None; `estimated`, never a 0 (P1)."""
    for record, body in assistants:
        if start_at is not None and turn_key(body) == key:
            return millis(start_at, stamp(record))
    return None


def tool_spans(session, records, turns, joined):
    """One `tool` span per `tool_call`, its outcome from the matching `tool_result`.

    `success` is the stream's own verdict (no result yet is neither ok nor failed,
    so None, not a guessed True); `durationMs`, else the call-to-result gap.
    """
    from .kiro import span_id

    results = by_id([record for record, _ in of_kind(records, TOOL_RESULT)], "toolCallId")
    spans = []
    for record, body in of_kind(records, TOOL_CALL):
        call_id = text(body.get("toolCallId"))
        if not call_id:
            continue
        result = results.get(call_id)
        outcome = payload(result) if result else {}
        success = outcome.get("success")
        failed = success is False
        duration = outcome.get("durationMs")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            duration = millis(stamp(record), stamp(result) if result else None)
        key = turn_key(body)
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


def interaction_spans(session, records, turns, joined):
    """One `interaction` span per `pending_interaction`, linked to its turn."""
    from .kiro import span_id

    resolutions = by_id([record for record, _ in of_kind(records, RESOLVED)], "toolCallId")
    spans = []
    for record, body in of_kind(records, PENDING):
        call_id = text(body.get("toolCallId")) or text(record.get("id"))
        if not call_id:
            continue
        resolved = resolutions.get(text(body.get("toolCallId")))
        key = turn_key(body)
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


def turn_start_count(records):
    """How many `turn_start` events the stream proves a turn span for.

    The identity is what a turn span is keyed on (`_turn_key`, else the event's own
    id), so this is exactly the population `turn_spans` walks - the count the
    writer compares against (`kiro-spans-mismatch`, Requirement 2.2).
    """
    return sum(1 for record, body in of_kind(records, TURN_START)
               if turn_key(body) or text(record.get("id")))


def spans_of(session, records, joined):
    """Every span of one already-decoded stream, deduplicated and in stream order."""
    from .kiro import span_id, _form

    turns = turn_spans(session, records, joined)
    by_key = {}
    for record, body in of_kind(records, TURN_START):
        key = turn_key(body)
        if not key:
            continue
        identity = _form(span_id(session.id, TURN, key))
        # A tool or interaction names its turn by `turnId` or by `executionId`;
        # both ids point at the one turn span.
        for alias in (text(body.get("turnId")), text(body.get("executionId"))):
            if alias:
                by_key[alias] = identity
    spans, seen = [], set()
    ordered = (turns + tool_spans(session, records, by_key, joined)
               + interaction_spans(session, records, by_key, joined))
    for span in ordered:
        if span.span_id not in seen:
            seen.add(span.span_id)
            spans.append(span)
    spans.sort(key=lambda span: (span.started_at or "", span.kind, span.span_id))
    return spans
