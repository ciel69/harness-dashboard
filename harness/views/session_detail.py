"""`views/session_detail.py` - the rows behind the session drill-down (telemetry-plane 15).

`summary.sessions.detail` carries, for the newest `ITEM_CAP` sessions, everything
the `#/session/<id>` screen prints: the fact, the `turn -> tool` tree built from
the journal's `spans`, the tool errors, the `interaction` spans and the claim the
agent made. The client renders it and computes nothing, so every number here is
a span's or a fact's own column, copied as it is: a column that is NULL stays
`None`, and the screen says "not recorded" - it never prints a zero for it.

Three decisions the shape enforces:

* **A kind that is absent is named.** `absent_kinds` lists the span kinds
  (`turn`, `tool`, `interaction`) this session has no row of, so an empty
  section is never drawn as if it were a fact.
* **Tool errors are `None` without tool spans**, not `0`: no tool span is "not
  measured", which is a different sentence from "no tool failed".
* **The tree is bounded**: `TURN_CAP` turns per session (with `turns_total`
  beside them) and `ITEM_CAP` sessions, so a busy store costs a bounded payload
  and the screen can say "shown N of M".

Reads no source: the facts, spans and dispatches arrive as plain lists.
"""
from __future__ import annotations

ITEM_CAP = 100
TURN_CAP = 60
KINDS = ("turn", "tool", "interaction")

FACT_FIELDS = ("id", "runtime", "origin", "repo", "agent", "purpose", "models", "started_at",
               "last_event_at", "liveness", "liveness_age_minutes", "join_kind",
               "join_confidence", "parent_session_id", "capability", "dispatch_id",
               "task_key", "turn_count", "tool_calls", "tool_errors", "cost_rub", "cost_kind")
SPAN_FIELDS = ("span_id", "parent_span_id", "kind", "ordinal", "model", "status", "error_class", "finish_reason",
               "duration_ms", "tokens_in", "tokens_out", "cache_read", "reasoning_tokens",
               "ttft_ms", "ttft_kind", "tool_name", "tool_ok", "started_at")


def _order(row):
    ordinal = row.get("ordinal")
    return (ordinal is None, ordinal if ordinal is not None else 0, str(row.get("span_id") or ""))


def _failed(span):
    """True when a tool span says it failed: `tool_ok` false or an `error` status."""
    return span.get("tool_ok") in (0, False) or span.get("status") == "error"


def _tool_errors(tools):
    """`{count, names}` over every tool span, or `count: None` when there are none."""
    if not tools:
        return {"count": None, "names": []}
    names = {}
    for span in tools:
        if _failed(span):
            name = span.get("tool_name") or "?"
            names[name] = names.get(name, 0) + 1
    return {"count": sum(names.values()), "names": [
        {"tool_name": name, "count": names[name]} for name in sorted(names)]}


def _tree(spans):
    """`(turns, loose_tools, interactions, kinds)` of one session's span rows."""
    by_kind = {kind: sorted((s for s in spans if s.get("kind") == kind), key=_order)
               for kind in KINDS}
    turn_ids = {s.get("span_id") for s in by_kind["turn"]}
    nested = {}
    loose = []
    for tool in by_kind["tool"]:
        parent = tool.get("parent_span_id")
        if parent in turn_ids:
            nested.setdefault(parent, []).append(tool)
        else:
            loose.append(tool)
    turns = [dict({field: turn.get(field) for field in SPAN_FIELDS},
                  tools=[{f: t.get(f) for f in SPAN_FIELDS} for t in nested.get(turn.get("span_id"), [])])
             for turn in by_kind["turn"][:TURN_CAP]]
    return (turns, [{f: t.get(f) for f in SPAN_FIELDS} for t in loose],
            [{f: i.get(f) for f in SPAN_FIELDS} for i in by_kind["interaction"]], by_kind)


def _item(fact, spans, dispatch):
    turns, loose, interactions, by_kind = _tree(spans)
    claim = (dispatch or {}).get("claim")
    state = ("claimed" if isinstance(claim, dict) and claim.get("capability") == "claimed"
             else "no-claim" if dispatch else "no-dispatch" if not fact.get("dispatch_id")
             else "dispatch-unknown")
    item = {field: fact.get(field) for field in FACT_FIELDS}
    item.update({
        "span_kinds": {kind: len(rows) for kind, rows in by_kind.items() if rows},
        "absent_kinds": [kind for kind in KINDS if not by_kind[kind]],
        "tool_errors_spans": _tool_errors(by_kind["tool"]),
        "turns": turns, "turns_total": len(by_kind["turn"]),
        "loose_tools": loose, "interactions": interactions,
        "claim_state": state,
        "claimed": claim if state == "claimed" else None,
        # The plane observes none of the claim's keys (`files_changed`,
        # `tests_*`) yet, so there is nothing to compare: `None`, never a ratio.
        "accuracy": None,
    })
    return item


def from_snapshot(snapshot):
    """`build_detail` over a `Snapshot`: facts, the journal's spans, the dispatches."""
    facts = (snapshot.session_facts or {}).get("sessions") or []
    spans = (snapshot.journal or {}).get("spans") or []
    return build_detail(facts, spans, snapshot.dispatches or [])


def shipped(facts, cap=ITEM_CAP):
    """The newest `cap` session facts: the ones whose drill-down the payload carries."""
    return sorted(facts, key=lambda f: str(f.get("started_at") or ""), reverse=True)[:cap]


def build_detail(facts, spans, dispatches, cap=ITEM_CAP):
    """`{items, total, cap}`: the newest `cap` sessions with their trees and claims."""
    by_session = {}
    for span in spans or ():
        by_session.setdefault(span.get("session_id"), []).append(span)
    by_dispatch = {row["id"]: row for row in dispatches or () if row.get("id")}
    return {"items": [_item(f, by_session.get(f.get("id"), []),
                            by_dispatch.get(f.get("dispatch_id"))) for f in shipped(facts, cap)],
            "total": len(facts), "cap": cap}
