"""`telemetry/live.py` - the live layer's reader: a spool of plugin lines, by offset.

`.opencode/specs/telemetry-plane/tasks.md` task 7 (requirements 8.1-8.5), design
P1g: the OpenCode plugin appends one JSON line per event to
`<state>/harness-spans.jsonl`, and this module turns that spool into the spans
the journal writer already knows how to store.

Five decisions, and each is why the module is shaped the way it is:

* **The offset is byte, and it is a `telemetry_meta` row.** `OFFSET_KEY` sits
  beside the ingest cursor (`ingest.CURSOR_KEY`) and is read and written through
  the same injected journal half, so the spool has exactly one watermark and
  nothing here holds SQL. A second call in the same tick reads zero lines.
* **Only complete lines are consumed.** A plugin append may be one `write` of a
  whole line plus `\\n`, but a reader can still catch a file mid-append - so the
  last line is trusted only when a newline closes it. A half-written tail is
  left *behind* the offset and re-read on the next pass, never parsed as
  garbage and never skipped.
* **A malformed line is counted, not raised.** `problems` carries one entry per
  bad line (`spool-line:<n>`), the pass goes on, and the offset still moves past
  it: a line that will never parse must not pin the watermark forever.
* **A missing, unreadable or truncated spool is an empty result.** No file, no
  spans; a file that shrank below the stored offset (rotated, recreated) is read
  from the beginning rather than from a byte that no longer exists.
* **One `kind` per event, and a stable span id.** Each line names an event; the
  mapping to `session|turn|tool|interaction` is `EVENT_KINDS`, and the id is
  `<runtime>:<session>:<kind>:<identity>` (requirement 8.5), so the writer's
  `span_id` upsert makes a repeated event rewrite one row. A tool's progress and
  its completion carry the same `tool_call_id` and therefore the same id.
* **An unmatched `permission.asked` stays open, never silently closed.** Its
  `status` is `"open"` until the matching `replied` line lands, so a screen can
  tell a live prompt from a resolved one; the `timeout` close is the plugin's
  own duty (requirement 8.3) and is written as a line, not invented here.

The pass never raises: a caller is a fifteen-minute timer, and a reader that
throws on a race with a live writer would stop the plane.
"""
from __future__ import annotations

import json
import os

# The one `telemetry_meta` key the byte offset lives under. The value is a
# decimal byte count (`"4096"`); a first pass has no row and reads from zero.
OFFSET_KEY = "spans.offset"

# The spool file's name inside the state dir. The plugin writes it, this reads.
# Read by name rather than by number, here and in `harness/telemetry/gates.py`
# (`--check-proof` hashes the archive copy of this file), so the two cannot drift.
SPOOL_FILE = "harness-spans.jsonl"

# The event each line was written for -> the span `kind` it becomes. The live
# layer supplies tools and interactions (requirement 8.2/8.3); a session event
# closes what it sees and never creates a phantom span.
EVENT_KINDS = {
    "session.next.tool.called": "tool",
    "session.next.tool.progress": "tool",
    "session.next.tool.result": "tool",
    "message.updated": "tool",       # only with `part.type == "tool"`
    "permission.asked": "interaction",
    "permission.replied": "interaction",
    "question.asked": "interaction",
    "question.replied": "interaction",
    "question.rejected": "interaction",
    "session.idle": "session",
}

# The statuses that mean "this span is not finished yet".
OPEN_STATUSES = frozenset({"open", "pending", "asked", "running"})


def spool_path(state_dir):
    """The spool's path inside `state_dir`, or None when neither is given."""
    if not state_dir:
        return None
    return os.path.join(str(state_dir), SPOOL_FILE)


def read(state_dir, offset=0, spool=None):
    """Every complete line after byte `offset`; never raises.

    `spool` names the file outright; otherwise it is `<state_dir>/harness-spans
    .jsonl`, the plugin's place. Returns `{"spans": [...], "offset": n,
    "count": n, "bad": n, "problems": [...]}`. The offset returned is the byte
    position after the last complete line consumed, so the caller advances
    exactly as far as it parsed. `spans` are the reader's own dicts (see
    `span_of`) in file order; the id is stable, so a repeated event upserts
    rather than duplicates downstream.
    """
    problems = []
    path = spool or spool_path(state_dir)
    try:
        return _pass(path, _floor(offset), problems)
    except Exception as exc:  # noqa: BLE001 - a timer's pass never crashes it
        problems.append("spool-read-failed: %s: %s" % (type(exc).__name__, exc))
        return {"spans": [], "offset": _floor(offset), "count": 0, "bad": 0,
                "problems": problems}


def ingest_spans(db_path, state_dir=None, journal=None, since=None, spool=None):
    """One live pass: read the spool from the stored offset, write the spans.

    This is the same shape as `ingest.py`'s pass and uses the same writer half
    (`journal.write_spans` / `journal.write_cursor`), so the live layer and the
    transcript layer land in one `spans` table through one path. The offset only
    moves after the spans were handed to the writer, so a writer that reports a
    bad span does not lose the event: the watermark stops *before* the first
    line the writer could not store, and the next pass retries from there.

    `spool` overrides the file (`<state_dir>/harness-spans.jsonl` is the
    plugin's place); production passes nothing. `since` overrides the stored
    offset (a test or a backfill); production passes nothing and `OFFSET_KEY`
    decides. Never raises.
    """
    problems = []
    if journal is None:
        problems.append("spans-unwired: the journal half must be passed in")
        return _summary(0, 0, None, problems)
    if not db_path or not os.path.isfile(db_path):
        problems.append("db-missing: no journal at %s" % (db_path,))
        return _summary(0, 0, None, problems)
    conn = journal.connect(db_path, problems)
    if conn is None:
        return _summary(0, 0, None, problems)
    try:
        stored = journal.read_cursor(conn, OFFSET_KEY)
        offset = _floor(since if since is not None else stored)
        read_out = read(state_dir, offset, spool=spool)
        problems.extend(read_out["problems"])
        spans = read_out["spans"]
        written, rejected = _write(conn, spans, journal, problems)
        # The watermark stops before the first line the writer could not store.
        landed = read_out["offset"] if not rejected else _offset_of(read_out, rejected)
        if landed is not None and landed != _floor(stored):
            journal.write_cursor(conn, OFFSET_KEY, str(landed), problems)
        return _summary(written, read_out["bad"], landed, problems, read_out["count"])
    finally:
        journal.close(conn)


def span_of(line, line_no=0):
    """One spool line as a span dict, or None when it names no span.

    The mapping is data: `EVENT_KINDS` decides the `kind`, an unknown event is
    None (a spool line this build does not interpret is not an error), and a
    `message.updated` that is not a tool part is None too. Ids, names, statuses
    and durations are copied; never a body or a header (requirement 8: no
    secrets), because the plugin does not write them and this does not read them.
    """
    if not isinstance(line, dict):
        return None
    event = line.get("event")
    kind = EVENT_KINDS.get(event)
    if kind is None:
        return None
    part = line.get("part") if isinstance(line.get("part"), dict) else {}
    if event == "message.updated" and part:
        # A part-shaped line is a tool's identity too; a line without one is not.
        if part.get("type") != "tool":
            return None
        call_id = _text(part.get("call_id")) or _text(part.get("id"))
        if not call_id:
            return None
    session_id = _text(line.get("session_id"))
    if not session_id:
        return None
    kind = _kind_of(kind, line, part)
    identity = _identity(event, line, part)
    # The runtime is data, as in the ingest pass: it comes from the line, and a
    # line that names none gets the one word the contract uses for "unnamed"
    # rather than a runtime name this module is not allowed to know.
    runtime = _text(line.get("runtime")) or "unknown"
    tool_call_id = _text(line.get("tool_call_id")) or _text(part.get("call_id"))
    mcp = line.get("mcp") if isinstance(line.get("mcp"), dict) else {}
    status = _status_of(line, part, kind)
    return {
        "span_id": "%s:%s:%s:%s" % (runtime, session_id, kind, identity),
        "session_id": session_id,
        "kind": kind,
        "capability": "hook",
        "runtime": runtime,
        "dispatch_id": _text(line.get("dispatch_id")),
        "task_key": _text(line.get("task_key")),
        "repo": _text(line.get("repo")),
        "spec": _text(line.get("spec")),
        "agent": _text(line.get("agent")),
        "model": _text(line.get("model")),
        "parent_span_id": _text(line.get("parent_span_id")),
        "started_at": _text(line.get("started_at")),
        "ended_at": _text(line.get("ended_at")),
        "duration_ms": _int(line.get("duration_ms")),
        "status": status,
        "error_class": _text(line.get("error_class")),
        "tool_name": _text(line.get("tool_name")) or _text(part.get("tool")),
        "tool_call_id": tool_call_id,
        "tool_ok": _ok_of(line),
        "source_path": _text(line.get("source_path")),
        "source_offset": _int(line.get("source_offset")),
        "ordinal": _int(line.get("ordinal")) if _int(line.get("ordinal")) is not None
                   else line_no,
        "attrs": _attrs(line, mcp, kind),
    }


# --- the pass ---------------------------------------------------------------


def _pass(path, offset, problems):
    """The body of one read: complete lines after `offset`, and the new offset."""
    if path is None or not os.path.isfile(path):
        return {"spans": [], "offset": offset, "count": 0, "bad": 0,
                "problems": problems}
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        start = offset if offset <= size else 0  # a shrunk file is read afresh
        handle.seek(start)
        chunk = handle.read()
    end = chunk.rfind(b"\n")
    if end < 0:
        # Nothing in this chunk is closed: the whole tail waits for the next pass.
        return {"spans": [], "offset": start, "count": 0, "bad": 0,
                "problems": problems}
    spans, bad = [], 0
    position = start
    for raw in chunk[: end + 1].split(b"\n")[:-1]:
        line_no = position
        position += len(raw) + 1
        line, failed = _decode(raw)
        if failed:
            bad += 1
            problems.append("spool-line:%d: not JSON" % line_no)
            continue
        span = span_of(line, line_no)
        if span is None:
            # A line this build does not interpret: skipped, and not a problem.
            continue
        span["source_path"] = path
        span["source_offset"] = line_no
        spans.append(span)
    return {"spans": spans, "offset": position, "count": len(spans), "bad": bad,
            "problems": problems}


def _write(conn, spans, journal, problems):
    """Hand `spans` to the writer half; return `(written, [rejected span ids])`.

    `journal.write_spans(conn, fact, problems)` takes a fact-shaped dict, and a
    span dict is one: it carries `session_id` and `span_id`, which is what the
    command upserts on. A writer that raises for one span is recorded and the
    line is left for a retry, rather than swallowing the event.
    """
    written, rejected = 0, []
    for span in spans:
        try:
            # `write_spans` returns a count and never raises; a row it could not
            # store is 0 and arrives in `problems`, which is what leaves the
            # watermark before that line for the next pass to retry.
            wrote = journal.write_spans(conn, span, problems) or 0
            written += wrote
            if not wrote:
                rejected.append(span)
        except Exception as exc:  # noqa: BLE001 - one bad row never stops the pass
            problems.append("span-unwritable: %s: %s"
                            % (span.get("span_id"), "%s: %s" % (type(exc).__name__, exc)))
            rejected.append(span)
    return written, rejected


def _offset_of(read_out, rejected):
    """The offset just before the first rejected span, or the read offset."""
    if not rejected:
        return read_out["offset"]
    return min(span.get("source_offset") or 0 for span in rejected)


def _summary(written, bad, offset, problems, read_count=0):
    """The one dict a pass returns; `problems` is always a list, never None."""
    return {"spans": written, "read": read_count, "bad": bad,
            "offset": offset, "problems": list(problems)}


# --- one line ---------------------------------------------------------------

def _floor(value):
    """An offset as a non-negative int; anything unreadable is zero."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _decode(raw):
    """`(line, failed)`: one UTF-8 JSON object, or `(None, True)` when it is not."""
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        return None, True
    if not text:
        return None, False  # a blank line between appends is not a malformed one
    try:
        value = json.loads(text)
    except ValueError:
        return None, True
    return value, not isinstance(value, dict)


def _kind_of(kind, line, part):
    """The line's read `kind`; a `session.idle` names no span of its own."""
    if kind != "session":
        return kind
    return "interaction" if part else "session"


def _identity(event, line, part):
    """The stable identity inside a span id: the event's own subject.

    A tool is its `tool_call_id`; an interaction is its request id; a session
    event is its closing word (`idle`), so a second `session.idle` rewrites one
    row and the id reads `<runtime>:<session>:session:idle`.
    """
    for key in ("tool_call_id", "call_id", "request_id", "id"):
        value = _text(line.get(key)) or _text(part.get(key))
        if value:
            return value
    return event.rsplit(".", 1)[-1] or event


def _status_of(line, part, kind):
    """The span's status: `ok`/`error` when the line says, else asked vs open.

    Requirement 8.3: an `asked` with no `replied` is `open`. The plugin writes
    `timeout` itself when its window closes; this reader never invents a close.
    """
    status = _text(line.get("status"))
    if status:
        return status
    state = part.get("state") if isinstance(part.get("state"), dict) else {}
    state_status = _text(state.get("status"))
    if state_status:
        return state_status
    if kind == "interaction":
        event = _text(line.get("event")) or ""
        return "replied" if event.endswith(".replied") or event.endswith(".rejected") \
            else "open"
    return None


def _ok_of(line):
    """`1`/`0` for a finished tool, None while it is not finished."""
    for key in ("ok", "success"):
        if isinstance(line.get(key), bool):
            return 1 if line[key] else 0
    status = _text(line.get("status"))
    if status == "ok":
        return 1
    if status == "error":
        return 0
    return None


def _attrs(line, mcp, kind):
    """The extra facts a line carries as `attrs`: MCP's server and tool apart.

    Requirement 8.2: an MCP call names `mcp.server` and `mcp.tool` as two fields,
    never one dotted string, so a query can group by server without splitting
    text. `attrs` is the schema's own free-form column (`attrs_json`).
    """
    attrs = dict(line.get("attrs")) if isinstance(line.get("attrs"), dict) else {}
    server = _text(mcp.get("server")) or _text(line.get("mcp_server"))
    tool = _text(mcp.get("tool")) or _text(line.get("mcp_tool"))
    if server:
        attrs["mcp.server"] = server
    if tool:
        attrs["mcp.tool"] = tool
    if kind == "retriever":
        for key in ("top_k", "returned", "score_max"):
            value = line.get("retriever." + key)
            if value is not None:
                attrs["retriever." + key] = value
    return attrs or None


def _text(value):
    """A str, or None: an empty string is "not given", as the writer reads it."""
    return value if isinstance(value, str) and value else None


def _int(value):
    """An int, or None; a numeric string is accepted, a bool is not."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


__all__ = ["EVENT_KINDS", "OFFSET_KEY", "SPOOL_FILE", "ingest_spans", "read",
           "span_of", "spool_path"]
