"""`views/logs.py` - the `summary.logs` block: what went wrong in the runtime logs.

`.opencode/specs/telemetry-plane` task 19 and requirement 10.1: the screen
answers "which class dominates" and "where", from the report
`sources/logs.collect` already counted. Three decisions, each so a zero cannot
be mistaken for a gap:

* **Every class is a row, zero included.** `classes` always lists the six
  classes and `unknown` in the table's own order, with `count: 0` where the log
  has none. `provider-5xx: 0` beside `mcp: 45062` is the point of the
  classification (45 062 MCP failures were correctly kept out of the provider
  count); a row that disappeared at zero would hide exactly that.
* **"Without a session" is a row of its own**, never spread over the sessions by
  guessing from the timestamp. It is left out of `sessions` and carried as
  `withoutSession`, so the two never add up twice.
* **The block states what it counted.** `lines`, `malformed` and the span of the
  kept events are in it, and `spanComplete` is false when the event list hit its
  cap, because a span read off a truncated list is a lower bound, not the window.

An absent log is `present: false` with every count zero: an empty state, not an
error. The block opens no file; the report arrives off the `Snapshot`.
"""
from __future__ import annotations

from harness.util.numbers import round1
from harness.views.state import ERROR_CLASSES, ERROR_CLASS_UNKNOWN, WITHOUT_SESSION

# The rows the screen shows: the table's order, then `unknown`.
CLASS_ORDER = tuple(ERROR_CLASSES) + (ERROR_CLASS_UNKNOWN,)
# The per-session list is a screen, not the log: the heaviest addresses only.
MAX_SESSIONS = 10


def _count(value):
    """A counter as an int; a gap is zero here because the log was read and counted."""
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _classes(counts, errors):
    """One row per class, in table order, with its share of all errors."""
    names = list(CLASS_ORDER) + sorted(name for name in counts if name not in CLASS_ORDER)
    return [{"class": name, "count": _count(counts.get(name)),
             "share": round1(100.0 * _count(counts.get(name)) / errors) if errors else None}
            for name in names]


def _sessions(addresses):
    """The heaviest addresses, `without-session` excluded, ties by name."""
    rows = [{"session": address, "total": sum(_count(n) for n in bucket.values()),
             "counts": {name: _count(n) for name, n in sorted(bucket.items())}}
            for address, bucket in (addresses or {}).items() if address != WITHOUT_SESSION]
    rows.sort(key=lambda row: (-row["total"], row["session"]))
    return rows[:MAX_SESSIONS], len(rows)


def _span(events):
    """`(first, last)` day of the kept events, or `(None, None)` when none has a stamp."""
    days = sorted(str(event["timestamp"])[:10] for event in events or ()
                  if event.get("timestamp"))
    return (days[0], days[-1]) if days else (None, None)


def build_logs_block(report):
    """The `summary.logs` dict for one merged report (`None` is an absent log)."""
    report = report or {}
    errors = _count(report.get("errors"))
    classes = _classes(report.get("counts") or {}, errors)
    top = max(classes, key=lambda row: row["count"]) if errors else None
    sessions, total = _sessions(report.get("sessions"))
    first, last = _span(report.get("events"))
    return {
        "present": bool(report.get("present")),
        "lines": _count(report.get("lines")),
        "malformed": _count(report.get("malformed")),
        "errors": errors,
        "retries": _count(report.get("retries")),
        "classes": classes,
        "dominant": top["class"] if top else None,
        "withoutSession": {"errors": _count(report.get("without_session")),
                           "retries": _count(report.get("retries_without_session"))},
        "sessions": sessions,
        "sessionsTotal": total,
        "from": first, "to": last,
        "spanComplete": not report.get("events_truncated"),
    }
