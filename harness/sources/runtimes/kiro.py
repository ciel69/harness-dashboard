"""`sources/runtimes/kiro.py` - the Kiro adapter: its own event stream, cut into spans.

`docs/telemetry-plane.md` sections 1.2 and 8.2, `.opencode/specs/telemetry-plane`
task 8. A session is a directory - `session.json` (the row) and `messages.jsonl`
(the stream) - under `~/.kiro/sessions/<workspace-hash>/<sess_id>/`. The stream is
newline-delimited JSON of ``{"id", "timestamp", "payload"}``, kinded by
``payload.type``: `turn_start`/`turn_end` -> `turn`; `tool_call`/`tool_result` ->
`tool`; `pending_interaction` -> `interaction`; `usage_summary` -> the credit figure.
Credits are Kiro's own figure: the last ``session_metadata`` `creditSplit` (running
total, ``measured``); without one, the sum of ``usage_summary`` is still the
provider's own events, still ``measured``, ``attrs["credit_source"]`` naming the path
(P1: never a zero). `ttft` is ``estimated``, a malformed line is reported, a span's
`session_id` is the record id. `agent`/`role` are the launcher's
`.harness/dispatch.json`, else `agentMode` and NULL."""
from __future__ import annotations

import hashlib
import os
from typing import Optional

from harness.util.timeutil import parse_ts
from ._kiro_events import (
    ASSISTANT, MESSAGES_FILE, PENDING, RESOLVED,
    TOOL_CALL, TOOL_RESULT, TURN_END, TURN_START,
    by_id, credits, events, listdir, millis, of_kind, payload, read_stream,
    session_row, stamp, text, turn_key as _turn_key, workspace,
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

# The status vocabulary of section 3.1, and the class of a failed tool call.
STATUS_OK, STATUS_ERROR, ERROR_CLASS_TOOL = "ok", "error", "tool-error"

# `attrs.agentSource`: which source named the agent (`metrics-kiro-ingest`).
# Only a dispatch marker keeps a role; `agentMode` is a mode, not a profile.
AGENT_FROM_MARKER, AGENT_FROM_MODE = "marker", "agentMode"

# The `attrs` key the incremental pass compares: the session's `lastModifiedAt` as
# the previous pass stored it. An unchanged file is not re-read.
MODIFIED_KEY = "kiroModifiedAt"


def _digest(*parts) -> str:
    """A short, stable hex id of `parts` - the hash behind a deterministic span id."""
    text_value = "\x1f".join("" if part is None else str(part) for part in parts)
    return hashlib.sha1(text_value.encode("utf-8")).hexdigest()[:20]


def _form(span_id):
    """The **record** form of a span id: `session` is namespaced twice-over, never thrice.

    A `Span.session_id` joins to `sessions.id` (`runtime:session_id`) while a
    `RawSession` carries the directory's id, so the stored form repeats the segment
    (`kiro:kiro:sess_x:...`).
    """
    prefix = NAME + ":"
    return span_id if span_id.startswith(prefix + prefix) else prefix + span_id


def span_id(session_id, kind_name, *identity_parts) -> str:
    """The stable raw id of one span: `<runtime>:<session>:<kind>:<hash>` (3.1).

    The identity is the event's own id (`turnId`, `toolCallId`) hashed, so a re-ingest
    upserts to the same id and cannot duplicate a span.
    """
    return "%s:%s:%s:%s" % (NAME, session_id, kind_name, _digest(*identity_parts))


def _base(session, joined, span_id_value, kind_name, parent=None):
    """The fields every span of one session shares, in record form (`_form` is idempotent)."""
    return dict(
        span_id=_form(span_id_value), session_id=_form(session.id), kind=kind_name,
        capability=CAPABILITY_TRANSCRIPT, parent_span_id=parent,
        origin=session.origin, dispatch_id=session.dispatch_id,
        task_key=session.task_key, repo=session.repo, runtime=NAME,
        model=session.model, join_kind=joined["join_kind"],
        join_confidence=joined["join_confidence"],
    )


def _ttft(start_at, assistants, key):
    """The turn-start to first-`assistant` gap, or None; `estimated`, never a 0 (P1)."""
    for record, body in assistants:
        if start_at is not None and _turn_key(body) == key:
            return millis(start_at, stamp(record))
    return None


def _turn_spans(session, records, joined):
    """One `turn` span per `turn_start`, ended by its `turn_end` of the same id.

    An unfinished turn keeps a start and no end; a negative span is a clock anomaly,
    so it becomes "no end" rather than a value.
    """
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
    """One `tool` span per `tool_call`, its outcome from the matching `tool_result`.

    `success` is the stream's own verdict (no result yet is neither ok nor failed,
    so None, not a guessed True); `durationMs`, else the call-to-result gap.
    """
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


def _attribution(row, joined):
    """`(agent, role, agent_source, run)`: the marker's name, else the `agentMode` mode.
    Only a launcher marker keeps a profile and a role; the mode never becomes one.
    """
    marker = joined.get("marker") or {}
    if not joined["dispatch_id"]:
        return (text(row.get("agentMode")), None, AGENT_FROM_MODE,
                "chat:" + (text(row.get("id")) or ""))
    named = text(marker.get("agent"))
    if not named:
        # A marker that names no agent proves no profile: the mode names the agent
        # and the role stays empty, so a mode is never dressed as a profile + role.
        return (text(row.get("agentMode")), None, AGENT_FROM_MODE,
                text(marker.get("run")) or "dispatch:" + joined["dispatch_id"])
    return (named, text(marker.get("role")), AGENT_FROM_MARKER,
            text(marker.get("run")) or "dispatch:" + joined["dispatch_id"])


def _raw_session(directory, stored=None):
    """One `RawSession` from a session directory and its `session.json` row.

    `stored` is the `attrs` the journal holds. When its `kiroModifiedAt` equals the
    file's `lastModifiedAt`, an earlier pass read the stream and it has not moved:
    `messages.jsonl` is **not opened again**, the credit half is restated from those
    attrs, and the session is marked `unchanged` so no row is written for it.
    """
    row = session_row(directory)
    area = workspace(row)
    joined = join_of(area)
    known = stored if isinstance(stored, dict) else {}
    modified = text(row.get("lastModifiedAt"))
    # A skip needs a stamp on both sides: `None == None` would read a session that
    # never carried `lastModifiedAt` as "already read" on its very first pass and
    # restate its credits as None. Only a real, equal stamp proves the stream did
    # not move.
    unchanged = modified is not None and known.get(MODIFIED_KEY) == modified
    if unchanged:
        credit = (known.get("credits"), known.get("creditKind"))
        source, remainder = known.get("credit_source"), known.get("creditRemainder")
    else:
        credit_value, credit_kind, source = credits(events(directory))
        credit = (credit_value, credit_kind)
        # `usage_summary` never enters a `creditSplit` total (`design.md`,
        # «Кредиты»): the sum path's share is kept beside the figure, so a skipped
        # pass states the same numbers a re-read would.
        remainder = float(credit_value) if source == "usageSummary" else 0.0
    agent, role, agent_source, run = _attribution(row, joined)
    attributes = {"credit_source": source, "workspace": area, "run": run,
                  "agentSource": agent_source, "credits": credit[0],
                  "creditKind": credit[1], "creditRemainder": remainder}
    # A re-read pass keeps what the stream cannot restate: a foreign key already
    # on the row, and the anchor the stored credits were reached by.
    for key, value in known.items():
        attributes.setdefault(key, value)
    return RawSession(
        id=text(row.get("id")) or os.path.basename(str(directory)),
        runtime=NAME,
        origin="dispatch" if joined["dispatch_id"] else "interactive",
        started_at=text(row.get("createdAt")) or "",
        capability=CAPABILITY_TRANSCRIPT,
        ended_at=modified,
        agent=agent,
        role=role,
        model=text(row.get("modelId")),
        repo=joined["repo"],
        title=text(row.get("title")),
        task_key=joined["task_key"],
        dispatch_id=joined["dispatch_id"],
        credits=credit[0],
        credit_kind=credit[1],
        join_kind=joined["join_kind"],
        join_confidence=joined["join_confidence"],
        source_path=os.path.join(str(directory), MESSAGES_FILE).replace("\\", "/"),
        attrs=attributes,
        unchanged=unchanged,
    )


def _session_dir(session):
    """The directory a `RawSession` points at, from its `source_path`."""
    source = getattr(session, "source_path", None)
    return os.path.dirname(str(source)) if source else None


def _dir_session_id(directory):
    """A session directory's id: `session.json`'s, else the folder's own name."""
    row = session_row(directory)
    return text(row.get("id")) or os.path.basename(str(directory).rstrip("/\\"))


@adapter
class KiroAdapter:
    """Kiro's event stream as an adapter: sessions from directories, spans from kinds."""

    name = NAME
    capability = dict(CAPABILITY)

    def __init__(self, root=None):
        """The sessions root: a `~/.kiro/sessions`-shaped directory or a fixture.

        Nothing is read here; `root=None` resolves to `~/.kiro/sessions` per call.
        """
        self.root = root

    def rebuilt(self, store=None, state_dir=None):
        """A sibling adapter on another root; `store` and `state_dir` are not its data.

        Its raw data is a directory tree: a caller rebinding for a store copy still
        asks the runtime whose data is on disk, so `root` stays the one override.
        """
        return type(self)(root=self.root)

    def _root(self):
        """The sessions root: the override, else `~/.kiro/sessions`."""
        if self.root:
            return str(self.root)
        return os.path.join(os.path.expanduser("~"), ".kiro", "sessions")

    def session_dirs(self):
        """Every session directory holding a `messages.jsonl`, sorted.

        The live store is `<root>/<hash>/<sess_id>/`, a copy or a fixture may keep
        the sessions one level up: a directory that itself holds a
        `messages.jsonl` is a session and is not descended into.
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

    def sessions(self, since: Optional[str] = None, stored=None) -> list:
        """Every session started at or after `since` (UTC ISO), as `RawSession`s.

        `stored` is the journal's `{session_id: attrs}`, the incrementality seam of
        `design.md` «Инкрементальность»: a session whose attrs carry the same
        `kiroModifiedAt` as its `session.json` is not re-read, so `messages.jsonl`
        is opened once per session, not once per pass. Without it every session is
        read, which is the first pass.
        """
        lookup = stored if isinstance(stored, dict) else {}
        cutoff = parse_ts(since) if since else None
        out = []
        for directory in self.session_dirs():
            session = _raw_session(directory, lookup.get(_dir_session_id(directory)))
            started = parse_ts(session.started_at)
            if cutoff is not None and (started is None or started < cutoff):
                continue
            out.append(session)
        out.sort(key=lambda item: (item.started_at, item.id))
        return out

    def problems(self, session) -> list:
        """Malformed `messages.jsonl` lines of one session, as reportable strings.

        A live stream can end mid-write: the skipped lines are named here rather
        than the session silently losing events.
        """
        directory = _session_dir(session)
        if not directory:
            return []
        return ["%s:%d: unparseable line" % (os.path.basename(directory), line)
                for record, line in read_stream(directory) if record is None]

    def spans(self, session: RawSession) -> list:
        """The turn, tool and interaction spans of one session, in stream order.

        A session whose directory is gone or empty gives `[]`, never an exception;
        a duplicate `span_id` is kept once.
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
