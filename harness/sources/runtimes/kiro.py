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
from . import _kiro_spans
from ._kiro_events import (
    MESSAGES_FILE, TURN_START,
    credits, events, listdir, of_kind, read_stream,
    session_row, text, turn_key as _turn_key, workspace,
)
from .base import Probe, RawSession, adapter
from .join import join_of
from .records import CAPABILITY_TRANSCRIPT

# The runtime's own name, the one value the registry keys on.
NAME = "kiro"

# Section 4: turns, tools and interactions are the stream's own events; TTFT is an
# estimate from the turn's clocks; the stream carries no token counters at all.
CAPABILITY = {"ttft": "estimated", "tokens": "none", "tools": "direct"}

# The three span kinds this adapter produces (section 3.1), and the status
# vocabulary with the class of a failed tool call - re-exported from the builder
# half so a caller of this module still names them here.
TURN, TOOL, INTERACTION = _kiro_spans.TURN, _kiro_spans.TOOL, _kiro_spans.INTERACTION
STATUS_OK, STATUS_ERROR = _kiro_spans.STATUS_OK, _kiro_spans.STATUS_ERROR
ERROR_CLASS_TOOL = _kiro_spans.ERROR_CLASS_TOOL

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


# The span builders live in `_kiro_spans.py` (the module budget): they are the
# same reading this file does, called from `spans()` and `session_spans()` below,
# so one stream gives one set of spans whichever door it is read through. These
# names are kept for a caller that reaches them through the adapter module.
_turn_spans, _tool_spans, _interaction_spans = (
    _kiro_spans.turn_spans, _kiro_spans.tool_spans, _kiro_spans.interaction_spans)
_ttft = _kiro_spans._ttft


def _attribution(row, joined):
    """`(agent, role, agent_source, run, repo)`: the marker's name, else `agentMode`.
    Only a launcher marker keeps a profile and a role; the mode never becomes one.
    """
    marker = joined.get("marker") or {}
    repo = text(joined.get("repo"))
    if not joined["dispatch_id"]:
        return (text(row.get("agentMode")), None, AGENT_FROM_MODE,
                "chat:" + (text(row.get("id")) or ""), repo)
    named = text(marker.get("agent"))
    if not named:
        # A marker that names no agent proves no profile: the mode names the agent
        # and the role stays empty, so a mode is never dressed as a profile + role.
        return (text(row.get("agentMode")), None, AGENT_FROM_MODE,
                text(marker.get("run")) or "dispatch:" + joined["dispatch_id"], repo)
    return (named, text(marker.get("role")), AGENT_FROM_MARKER,
            text(marker.get("run")) or "dispatch:" + joined["dispatch_id"], repo)


def _raw_session(directory, stored=None):
    """One `RawSession` from a session directory and its `session.json` row.

    `stored` is the `attrs` the journal holds. When its `kiroModifiedAt` equals the
    file's `lastModifiedAt`, an earlier pass read the stream and it has not moved:
    `messages.jsonl` is **not opened again**, the credit half is restated from those
    attrs, and the session is marked `unchanged` so no row is written for it.

    The stream a read session needs is read **once** here and carried on the record
    (`_stream`): the credit figure, the span rows and the stream's own `turn_start`
    count are three answers from one open of `messages.jsonl`, so the writer never
    opens the file a second time for its spans (`metrics-kiro-ingest` 3).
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
        stream = []
    else:
        stream = events(directory)
        credit_value, credit_kind, source = credits(stream)
        credit = (credit_value, credit_kind)
        # `usage_summary` never enters a `creditSplit` total (`design.md`,
        # «Кредиты»): the sum path's share is kept beside the figure, so a skipped
        # pass states the same numbers a re-read would.
        remainder = float(credit_value) if source == "usageSummary" else 0.0
    agent, role, agent_source, run, repo = _attribution(row, joined)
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
        repo=repo,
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
        stream=stream,
    )


def _stream_of(session):
    """The events one `sessions()` record already holds, reading them only if absent.

    `_raw_session` reads a moved stream once and carries it on the record; a record
    built by a caller (`registry.raw_session(fact)`, a test's own `RawSession`) has
    no `stream`, so the directory is read then. A record whose `unchanged` flag is
    set carries none, and its stream is not read either.
    """
    held = getattr(session, "stream", None)
    if held is not None:
        return held
    directory = _session_dir(session)
    return events(directory) if directory and not getattr(session, "unchanged", False) else []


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
        return list(self.iter_sessions(since, stored))

    def iter_sessions(self, since: Optional[str] = None, stored=None):
        """The same records, one at a time - the writer's own read.

        `sessions()` materialises the list, and each record carries the events its
        stream decoded (`RawSession.stream`). A pass over 465 sessions and ~70 MB of
        `messages.jsonl` would hold every decoded event at once; the writer walks
        this iterator instead and drops each stream after planning one session, so
        the pass's memory is one session, not the store (`metrics-kiro-ingest` 3).
        """
        lookup = stored if isinstance(stored, dict) else {}
        cutoff = parse_ts(since) if since else None
        # Order is decided from `session.json` alone - the stream is not needed to
        # place a session - so nothing is decoded until the caller asks for a record.
        found = []
        for directory in self.session_dirs():
            row = session_row(directory)
            found.append((text(row.get("createdAt")) or "",
                          text(row.get("id")) or os.path.basename(str(directory).rstrip("/\\")),
                          directory))
        found.sort()
        for started, _session_id, directory in found:
            moment = parse_ts(started)
            if cutoff is not None and (moment is None or moment < cutoff):
                continue
            yield _raw_session(directory, lookup.get(_dir_session_id(directory)))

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
        a duplicate `span_id` is kept once. The read is `session_spans()`'s own, so
        one stream gives one set of spans whichever entry point is used.
        """
        return self.session_spans(session)[0]

    def session_spans(self, session: RawSession) -> tuple:
        """`(spans, turn_starts)` of one `sessions()` record - the ingest's read.

        The record already carries what `session.json` and the marker say, so the
        pass re-reads neither: the join is restated from the record
        (`_join_of_record`), and the stream is opened once, here, by the same
        builders `spans()` returns. The builders live in one place; this method
        only names the record's own fields, which is what keeps a written span
        identical to the one the adapter's `spans()` produces.

        `turn_starts` is what the stream itself proves - a `turn_start` carrying a
        turn identity, the event a turn span is made of - so the writer compares
        the two counts without reading the stream a second time
        (`kiro-spans-mismatch`). A session an earlier pass already read
        (`unchanged`) gives `([], None)`: nothing was opened, so nothing is
        claimed about it.
        """
        directory = _session_dir(session)
        if not directory:
            return [], None
        if getattr(session, "unchanged", False):
            return [], None
        # `_stream_of` hands back the events `_raw_session` already decoded for this
        # session, so credits and spans come from **one** open of the stream; it
        # reads the directory only for a record built elsewhere (a test, a caller's
        # own `RawSession`).
        records = _stream_of(session)
        starts = _kiro_spans.turn_start_count(records)
        if not records:
            return [], starts
        return _spans_of(session, records, _join_of_record(session)), starts


def _join_of_record(session):
    """The join a `sessions()` record was made with, restated from its own fields.

    `_raw_session` asked `join_of` once and kept the answer on the record. The
    marker is only believed when a dispatch id is there, which is the same
    condition `_attribution` makes, so a session joined by neither path carries
    no invented agent.
    """
    joined = {"repo": getattr(session, "repo", None),
              "task_key": getattr(session, "task_key", None),
              "dispatch_id": getattr(session, "dispatch_id", None),
              "join_kind": getattr(session, "join_kind", None),
              "join_confidence": getattr(session, "join_confidence", None), "marker": {}}
    if joined["dispatch_id"]:
        joined["marker"] = {"agent": getattr(session, "agent", None),
                            "role": getattr(session, "role", None),
                            "run": (getattr(session, "attrs", None) or {}).get("run")}
    return joined


def _spans_of(session, records, joined):
    """Every span of one already-decoded stream, from the builder half (`_kiro_spans`)."""
    return _kiro_spans.spans_of(session, records, joined)
