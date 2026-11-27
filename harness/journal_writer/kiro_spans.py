"""`journal_writer/kiro_spans.py` - the `spans` rows one read Kiro session becomes.

`.opencode/specs/metrics-kiro-ingest` task 3, `design.md` «Спаны», Requirement 2.
The adapter (`sources/runtimes/kiro.py`) already cuts the stream into `Span`
records; this module only turns them into rows, and every decision it makes is a
clause of Requirement 2:

* **one row per span, keyed by the adapter's `span_id`.** The id is stable by
  construction (`span_id(session, kind, *identity)`), so a repeated pass lands on
  the same row and no duplicate is possible (2.4).
* **`runtime` is written, not inherited.** The "last turn" read filters on
  `runtime='kiro'` and `kind='turn'`, never on an id prefix, so the writer states
  the column itself (2.5).
* **a tool span without `tool_name` creates no row** (2.3): the event is what the
  requirement asks the row to carry, and a row without it says nothing.
* **a session with no `turn_start` is `kiro-spans-empty:<n>`** (2.1) - a fact about
  the session, not an error, so any tool or interaction spans it does have are
  still written; **a turn count that differs from the stream's own `turn_start`
  count is `kiro-spans-mismatch:<id>`** (2.2). One read of the stream is the
  evidence for both, so a builder that dropped a turn is visible instead of
  silent.

A span row is written whole and never merged: an adapter's span *is* its row, and a
missing `tool_ok` on a re-read means "no result yet", not "keep the old verdict".
"""
from __future__ import annotations

import json

# The runtime name every span row states (Requirement 2.5).
KIRO_RUNTIME = "kiro"

# The two warnings of Requirement 2, as prefixes; the count or the session id is
# appended where each is raised.
SPANS_EMPTY = "kiro-spans-empty"
SPANS_MISMATCH = "kiro-spans-mismatch"


def span_row(span, source):
    """One `spans` row of an adapter `Span`; `source` is the session it was read from.

    `session_id` is the namespaced record id (`kiro:<id>`, the join to
    `sessions.id`), and every other field is carried by name from the record, so
    the writer invents none. The session's own placement (`dispatch_id`,
    `task_key`, `repo`, `model`) fills what a span leaves empty.
    """
    return {
        "span_id": span.span_id,
        "session_id": span.session_id,
        "dispatch_id": span.dispatch_id or source.dispatch_id,
        "task_key": span.task_key or source.task_key,
        "repo": span.repo or source.repo,
        "runtime": span.runtime or KIRO_RUNTIME,
        "model": span.model or source.model,
        "kind": span.kind,
        "parent_span_id": span.parent_span_id,
        "started_at": span.started_at,
        "ended_at": span.ended_at,
        "duration_ms": span.duration_ms,
        "status": span.status,
        "error_class": span.error_class,
        "finish_reason": span.finish_reason,
        "ttft_ms": span.ttft_ms,
        "ttft_kind": "estimated" if span.ttft_ms is not None else None,
        "tool_name": span.tool_name,
        "tool_call_id": span.tool_call_id,
        "tool_ok": span.tool_ok,
        "join_kind": span.join_kind,
        "join_confidence": span.join_confidence,
        "capability": span.capability,
        "attrs_json": (json.dumps(span.attrs, ensure_ascii=False, sort_keys=True)
                       if span.attrs else None),
    }


def rows_of(source, spans, turn_starts, warnings):
    """`(span rows, turn spans)` of one read session; the per-session fact appended.

    `turn_starts` is the stream's own `turn_start` count, or `None` when nothing
    read that stream in this pass (a session an earlier pass already read) - an
    unknown count proves no mismatch, so none is claimed. A session with no turn is
    counted by the caller, which names all of them in one `kiro-spans-empty:<n>`
    rather than one line per session (`Requirement 2.1` names a count).
    """
    rows, turns = [], 0
    for span in spans:
        if span.kind == "tool" and not span.tool_name:
            continue
        rows.append(span_row(span, source))
        turns += span.kind == "turn"
    if turns and turn_starts is not None and turns != turn_starts:
        warnings.append("%s:%s" % (SPANS_MISMATCH, source.id))
    return rows, turns


def read(adapter, source):
    """`(spans, turn_starts)` of one `sessions()` record, from the adapter that read it.

    `session_spans()` is the adapter's own read: it opens the stream once and hands
    back the same builders' output `spans()` gives, beside the stream's
    `turn_start` count. An adapter without that read proves no count - `(its
    spans(), None)` - so nothing is claimed about a mismatch it cannot see.
    """
    detailed = getattr(adapter, "session_spans", None)
    if callable(detailed):
        return detailed(source)
    spans = getattr(adapter, "spans", None)
    return (list(spans(source) or []) if callable(spans) else [], None)
