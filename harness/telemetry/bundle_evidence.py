"""The `evidence` part of the analyst bundle, and the ranking behind its rows.

`docs/telemetry-plane.md` 9.1 and `.opencode/specs/telemetry-plane` requirement
10.2 / task 17: `evidence` is the raw material an analyst reads - the worst
sessions, the tool errors, the retries at all three levels - and it is the only
part of the bundle that is trimmed to fit the token budget. It lives apart from
`bundle.py` because the module budget is 400 lines and because the question
"which spans are the evidence" is genuinely different from "how do the five
parts fit together".

Three decisions, each pinned to a requirement:

* **Names and statuses, never messages.** A tool error carries its tool name,
  its status and its `error_class`; a worst session carries its counts, its cost
  and its duration. No prompt, no answer, no tool output - requirement 10.4's
  rule stated for the whole bundle (only paths and hashes, only names).
* **Ordered least-informative-last.** `bundle.py` trims from the tail, so the
  three named kinds lead and the biggest rows sit last: what a trimmer drops is
  the longest work row, never the shape of the window.
* **Deterministic.** Every list is sorted by a stable key (session id, then
  ordinal, then span id), so reordering the input rows cannot change the file.

Read-only by construction: no file, no connection, no import beyond stdlib.
"""
from __future__ import annotations

# The retry levels requirement 10.1 names: dispatch, turn, provider.
RETRY_LEVELS = ("dispatch", "turn", "provider")

# The evidence kinds task 17 makes mandatory for a review agent's bundle.
EVIDENCE_KINDS = ("tool-errors", "retries", "worst-sessions")

# The worst sessions kept, and the two measures that can put one there.
WORST_SESSIONS = 10
WORST_BY = ("cost", "duration")

# The finish reasons and the status a retry is spelled with, per level.
TURN_RETRY_REASONS = ("retry", "error", "length")
PROVIDER_RETRY_STATUS = "retried"


def build_evidence(agent, scoped, spans):
    """The `evidence` part: three named kinds, plus one flat list to trim.

    `scoped` is the in-window session facts and `spans` the journal span rows.
    `items` is the surface `bundle.py` trims: the tool errors, then the retry
    spans, then the worst sessions, so a tail drop costs the least. `kinds`
    names which of the three the window produced, so "no tool errors" is never
    read as "the kind was dropped".
    """
    per_session = _per_session(spans)
    tool_errors = _tool_errors(per_session)
    retries = _retry_spans(per_session)
    worst = _worst_sessions(scoped, per_session)
    kinds = _kinds(tool_errors, retries, worst)
    items = [{"kind": "tool-errors", **row} for row in tool_errors]
    items += [{"kind": "retries", **row} for row in retries["rows"]]
    items += [{"kind": "worst-sessions", **row} for row in worst]
    return {
        "agent": agent,
        "kinds": kinds,
        "toolErrors": tool_errors,
        "retries": {"levels": {level: retries["levels"][level] for level in RETRY_LEVELS},
                    "rows": retries["rows"]},
        "worstSessions": worst,
        "items": items,
    }


def _per_session(spans):
    """`{session_id: [span, ...]}` with the spans of each session kept together."""
    grouped = {}
    for span in spans:
        grouped.setdefault(span.get("session_id"), []).append(span)
    return grouped


def _kinds(tool_errors, retries, worst):
    """Which of the three evidence kinds the window actually produced."""
    kinds = []
    if tool_errors:
        kinds.append("tool-errors")
    levels = retries["levels"]
    if any(levels[level] for level in RETRY_LEVELS):
        kinds.append("retries")
    if worst:
        kinds.append("worst-sessions")
    return kinds


def _span_order(span):
    """The stable sort key of one span inside its session."""
    return (span.get("kind") or "", span.get("ordinal") or 0, span.get("span_id") or "")


def _tool_errors(per_session):
    """Tool spans that failed, sorted by session then ordinal."""
    rows = []
    for session_id in sorted(per_session, key=str):
        for span in sorted(per_session[session_id], key=_span_order):
            if span.get("kind") != "tool" or span.get("tool_ok") not in (0, False):
                continue
            rows.append({
                "session": session_id,
                "tool": span.get("tool_name") or "unknown",
                "status": span.get("status"),
                "errorClass": span.get("error_class"),
                "durationMs": span.get("duration_ms"),
            })
    return rows


def _retry_spans(per_session):
    """Retries per level, and the spans that carry them."""
    levels = {level: 0 for level in RETRY_LEVELS}
    rows = []
    for session_id in sorted(per_session, key=str):
        for span in sorted(per_session[session_id], key=_span_order):
            level = _retry_level(span)
            if level is None:
                continue
            levels[level] += 1
            rows.append({"session": session_id, "level": level,
                         "kind": span.get("kind"),
                         "errorClass": span.get("error_class"),
                         "status": span.get("status")})
    return {"levels": levels, "rows": rows}


def _retry_level(span):
    """The retry level a span belongs to, or None when it is not a retry.

    The one classifier both `evidence` and `bundle.numbers` count with, so the
    two can never disagree about which retries exist. `dispatch` is a re-run of a
    dispatch (`retry_of` / `attempt` on the span), `turn` a turn the runtime
    repeated (`finish_reason`), and `provider` a request the provider asked to
    repeat (`status == "retried"`). A span with none of these is not a retry.
    """
    if span.get("retry_of") or span.get("attempt"):
        return "dispatch"
    if span.get("kind") == "turn" \
            and str(span.get("finish_reason") or "").lower() in TURN_RETRY_REASONS:
        return "turn"
    if str(span.get("status") or "").lower() == PROVIDER_RETRY_STATUS:
        return "provider"
    return None


def span_retry_levels(spans):
    """`{dispatch, turn, provider}` counted from the spans alone."""
    levels = {level: 0 for level in RETRY_LEVELS}
    for span in spans:
        level = _retry_level(span)
        if level is not None:
            levels[level] += 1
    return levels


def _worst_sessions(scoped, per_session):
    """The top ten sessions by cost or by duration, names and counts only."""
    rows = [_session_row(session, per_session.get(session.get("id"), []))
            for session in scoped]
    by_cost = sorted(rows, key=lambda r: (-r["costRub"], str(r["session"])))[:WORST_SESSIONS]
    by_duration = sorted(rows,
                         key=lambda r: (-r["durationMs"], str(r["session"])))[:WORST_SESSIONS]
    return _merge_worst(by_cost, by_duration)


def _session_row(session, spans):
    """One session's evidence row: its measures and counts, never its content."""
    return {
        "session": session.get("id"),
        "repo": _repo_name(session.get("repo")),
        "durationMs": _duration(spans),
        "costRub": _cost(session.get("cost_rub")),
        "turns": int(session.get("turn_count") or 0),
        "toolCalls": int(session.get("tool_calls") or 0),
        "toolErrors": _failed_tools(spans),
    }


def _duration(spans):
    """The sum of a session's span durations, missing counted as zero."""
    total = 0
    for span in spans:
        value = span.get("duration_ms")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += int(value)
    return total


def _cost(cost):
    """A session's cost rounded to six places; a non-number is zero."""
    if isinstance(cost, (int, float)) and not isinstance(cost, bool):
        return round(float(cost), 6)
    return 0.0


def _failed_tools(spans):
    """How many tool spans of a session failed."""
    return sum(1 for span in spans if span.get("kind") == "tool"
               and span.get("tool_ok") in (0, False))


def _repo_name(name):
    """A repo path as its last part, so no absolute path reaches the bundle."""
    if not name:
        return None
    text = str(name).replace("\\", "/").rstrip("/")
    return text.split("/")[-1] or text


def _merge_worst(by_cost, by_duration):
    """One list of the worst sessions, each tagged with the measures that ranked it."""
    chosen = {}
    for measure, rows in (("cost", by_cost), ("duration", by_duration)):
        for row in rows:
            key = row["session"]
            if key in chosen:
                chosen[key]["ranked"].append(measure)
            else:
                entry = dict(row)
                entry["ranked"] = [measure]
                chosen[key] = entry
    ordered = sorted(chosen.values(),
                     key=lambda r: (-r["costRub"], -r["durationMs"], str(r["session"])))
    for row in ordered:
        row["ranked"] = sorted(row["ranked"])
    return ordered


__all__ = ["EVIDENCE_KINDS", "RETRY_LEVELS", "WORST_BY", "WORST_SESSIONS",
           "build_evidence", "span_retry_levels"]
