"""The event half of the Kiro adapter: reading `messages.jsonl` and picking it apart.

`sources/runtimes/kiro.py` is the adapter a caller meets; this module is the
reading below it, split out only to keep both under the package's 400-line module
budget (`tests/test_module_budget.py`). Nothing here knows about `Span` or the
registry - it turns a session directory into events, payloads, moments and the
session's credit figure.

Three decisions live here:

* **A malformed line is reported, not dropped.** ``read_stream`` returns one tuple
  per non-blank line and sets exactly one of `(record, error)`, so the list length
  is always the number of non-blank lines; a truncated tail is a named problem that
  ``problems`` reports, while the rest of the session still parses.
* **The event kind is `payload.type`.** Kiro never writes it on the top level;
  every reader here goes through ``kind()`` rather than guessing a field name.
* **Credits are the figure Kiro reports.** ``credits()`` returns the *last*
  ``creditSplit.main`` - a monotonic running total Kiro itself keeps - marked
  `measured`; only a session without one falls back to the sum of its
  ``usage_summary`` events, also marked `measured` because that sum is still
  Kiro's own events naming the figure.

Read-only by construction: one ``open(..., "r")`` per stream and nothing else.
"""
from __future__ import annotations

import json
import os

from harness.util.timeutil import parse_ts

# The session file and the stream, relative to a session directory.
SESSION_FILE, MESSAGES_FILE = "session.json", "messages.jsonl"

# The `payload.type` values that matter to the credit figure.
USAGE, METADATA = "usage_summary", "session_metadata"

# The `payload.type` values that become spans (section 3.1), beside the kinds they
# are read as: the event vocabulary belongs to the module that decodes the stream.
TURN_START, TURN_END = "turn_start", "turn_end"
TOOL_CALL, TOOL_RESULT = "tool_call", "tool_result"
PENDING, RESOLVED = "pending_interaction", "interaction_resolved"
ASSISTANT = "assistant"

# The metadata key whose value is Kiro's own running credit total for the session.
CREDIT_SPLIT = "creditSplit"

# `credit_kind`: Kiro's own figure. The four sorts are closed by
# `docs/money-rules.md`, and a sum of the provider's own events is still the
# provider naming the figure - so both credit paths are `measured`. Which path
# produced it lives in `credit_source` (`"creditSplit"` or `"usageSummary"`),
# which every credit row must carry.
CREDIT_MEASURED = "measured"


def text(value):
    """A string stripped, or None when it is not one (never `""` for unknown)."""
    return value.strip() or None if isinstance(value, str) else None


def listdir(directory):
    """`sorted(os.listdir(directory))`, or `[]` when it cannot be read."""
    try:
        return sorted(os.listdir(directory))
    except OSError:
        return []


def read_stream(directory):
    """`[(record, error)]` per non-blank line of one `messages.jsonl`, in order.

    Exactly one of the two is set per line, so the length is always the number of
    non-blank lines - a test counting lines and a caller counting events agree.
    """
    try:
        handle = open(os.path.join(directory, MESSAGES_FILE), "r",
                      encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    with handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except ValueError:
                record = None
            ok = isinstance(record, dict)
            out.append((record if ok else None, None if ok else line_number))
    return out


def events(directory):
    """The decoded events of one session directory, in stream order."""
    return [record for record, error in read_stream(directory) if record]


def payload(record):
    """The `payload` mapping of one event, or an empty dict when it is not one."""
    value = record.get("payload")
    return value if isinstance(value, dict) else {}


def kind(record):
    """The event kind: `payload.type`, the only place Kiro writes it."""
    return payload(record).get("type")


def stamp(record):
    """The event's `timestamp` as an aware datetime, or None."""
    return parse_ts(record.get("timestamp"))


def millis(start, end):
    """`end - start` in whole milliseconds, or None when either end is missing."""
    return None if start is None or end is None \
        else int(round((end - start).total_seconds() * 1000))


def of_kind(records, wanted):
    """Every `(record, payload)` of one kind, in stream order."""
    return [(record, payload(record)) for record in records if kind(record) == wanted]


def by_id(records, key):
    """`{payload[key]: record}` of the first event carrying each id - `key` explicit.

    `turn_end` keys on `turnId`, `tool_result` on `toolCallId`: separate
    namespaces, so an event carrying both is not found under the wrong one.
    """
    found = {}
    for record in records:
        identity = text(payload(record).get(key))
        if identity and identity not in found:
            found[identity] = record
    return found


def turn_key(payload_value):
    """A turn's identity: its `turnId`, else its `executionId` (they may differ)."""
    return text(payload_value.get("turnId")) or text(payload_value.get("executionId"))


def credits(records):
    """`(credits, credit_kind, source)`: Kiro's running total, else the sum.

    The running total is the **last** `creditSplit` value: its `main` bucket is
    monotonic within a session, so the last event already sums every execution and
    the number is Kiro's own. Without one the value is the sum of the session's
    `usage_summary` entries; `credit_kind` is `measured` either way, because a sum
    of the provider's own events is still the provider naming the figure, and
    `source` (`"creditSplit"` / `"usageSummary"`) is what tells the two apart.

    The honest limit of the sum path: a session with no `usage_summary` for some
    execution (an interrupted run) yields a lower bound that is still called
    `measured`, because its executions' credits are what the owner ruled the
    session's truthful credit figure. No figure is `(None, None, None)`.
    """
    last_split = None
    total = 0.0
    seen_usage = False
    for record in records:
        body = payload(record)
        if kind(record) == METADATA and body.get("key") == CREDIT_SPLIT:
            value = body.get("value")
            main = value.get("main") if isinstance(value, dict) else None
            if isinstance(main, (int, float)) and not isinstance(main, bool):
                last_split = float(main)
        elif kind(record) == USAGE:
            seen_usage = True
            for summary in body.get("promptTurnSummaries") or ():
                usage = summary.get("usage") if isinstance(summary, dict) else None
                if isinstance(usage, (int, float)) and not isinstance(usage, bool):
                    total += float(usage)
    if last_split is not None:
        return last_split, CREDIT_MEASURED, "creditSplit"
    if seen_usage:
        return total, CREDIT_MEASURED, "usageSummary"
    return None, None, None


def session_row(directory):
    """`session.json` of one session directory as a dict, or an empty dict."""
    try:
        with open(os.path.join(directory, SESSION_FILE), "r", encoding="utf-8") as handle:
            row = json.load(handle)
    except (OSError, ValueError):
        return {}
    return row if isinstance(row, dict) else {}


def workspace(row):
    """The session's first workspace path, the directory the join ladder reads."""
    paths = row.get("workspacePaths") or row.get("rootPaths") or []
    return paths[0] if isinstance(paths, list) and paths else None
