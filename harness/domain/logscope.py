"""`domain/logscope.py` - one rule for "the log's errors of this agent in this window".

`.opencode/specs/telemetry-plane` task 19: the logs panel filters by agent and by
window, and the analyst bundle (`telemetry/bundle.py`) carries the log's counts
for an agent and a window too. Two callers with two filters would print two
numbers for one pair, and the second number is the bug the task names - so both
call this module, and nothing else decides what a pair contains.

The rule, in three sentences:

* **A window is a range of days** (`since`, `until`, each inclusive and each
  optional), applied to the day of the log line itself. A line with no timestamp
  belongs to the whole log and to no dated window.
* **An agent owns the lines of its sessions.** A line is the agent's when its
  address is the id of one of that agent's session facts (the fact's id is
  `<runtime>:<native id>`, the log carries the native one). A line with no
  address, or one that names a run or a directory no session claims, belongs to
  nobody: it is counted under "every agent" and under no single agent - an
  address is never guessed from the timestamp.
* **Counts come from `report["days"]`, never from `report["events"]`.** The
  event list is capped for the screen; the day map is not, so a scoped count
  cannot silently stop at the cap.

Pure: it opens no file and reads only the dicts it is handed (`domain` may not
do I/O). The report is the one `sources/logs` builds; a report without the day
map (a hand-written one) can still be read unscoped, and is empty when scoped.
"""
from __future__ import annotations

from harness.util.timeutil import UNDATED_DAY

# The bucket a line with no address lands in (`sources/logclass.WITHOUT_SESSION`;
# `domain` cannot import `sources`, and the test that pins both keeps them equal).
WITHOUT_SESSION = "without-session"

# The class name of an error the report counted but never classified (`sources/logclass`).
ERROR_CLASS_UNKNOWN = "unknown"

# The day a report without a day map is placed on: a hand-written report is the
# whole log, so it falls inside the whole-log window and inside every dated one.
DATED_DAY = "0000-00-00"


def native_id(fact_id):
    """`ses_x` of `opencode:ses_x`: the id as the runtime's own log writes it."""
    text = str(fact_id or "")
    return text.split(":", 1)[1] if ":" in text else text


def session_index(session_facts):
    """`{native id: fact id}` of every session fact, the address-to-session lookup."""
    return {native_id(fact.get("id")): fact["id"]
            for fact in session_facts or () if isinstance(fact, dict) and fact.get("id")}


def addresses_of(session_facts, agent=None):
    """The addresses one agent owns; `None` (no agent asked) is every address.

    An agent that owns no session is an empty set, not `None`: asking for it must
    not widen into "everyone".
    """
    if agent is None:
        return None
    return {native_id(fact.get("id")) for fact in session_facts or ()
            if isinstance(fact, dict) and fact.get("id") and fact.get("agent") == agent}


def days_of(window):
    """`(since, until)` days of a `{"start", "end"}` or `{"from", "to"}` window.

    The bounds may be ISO stamps; only their day counts, because the log is
    counted by day. A missing bound is open on that side, and no window is
    `(None, None)`.
    """
    if not window:
        return None, None
    since = window.get("from") or window.get("start")
    until = window.get("to") or window.get("end")
    return (str(since)[:10] if since else None), (str(until)[:10] if until else None)


def _in_window(day, since, until):
    """True when `day` is inside `[since, until]`; an undated line is in no dated window."""
    if day == UNDATED_DAY:
        return since is None and until is None
    return (since is None or day >= since) and (until is None or day <= until)


def scope(report, addresses=None, since=None, until=None):
    """The log's counts for `addresses` (`None` = all) over `[since, until]`.

    Returns `{errors, retries, counts, sessions, withoutSession, from, to}`:
    `counts` is `{class: n}` for the classes that occurred, `sessions` is
    `{address: {class: n}}` without the unaddressed bucket, which is carried
    apart in `withoutSession` so the two never add up twice. `from`/`to` are the
    first and last dated day that has a count in scope. An absent or empty
    report is the same shape with zeros, never an exception.

    One pass, one shape: an unscoped read is this same read with no filter, so a
    report counted whole and the same report counted by scope cannot differ by a
    factor of two (`day_index` explains the double count that made them).
    """
    report = report or {}
    out = {"errors": 0, "retries": 0, "counts": {}, "sessions": {},
           "withoutSession": {"errors": 0, "retries": 0}, "from": None, "to": None}
    if not isinstance(report, dict):
        return out
    seen = []
    for day, by_address in (day_index(report) or {}).items():
        if not _in_window(day, since, until):
            continue
        for address, bucket in by_address.items():
            if addresses is not None and address not in addresses:
                continue
            total = sum(bucket.values())
            out["errors"] += total
            for name, count in bucket.items():
                out["counts"][name] = out["counts"].get(name, 0) + count
            if address == WITHOUT_SESSION:
                out["withoutSession"]["errors"] += total
            else:
                slot = out["sessions"].setdefault(address, {})
                for name, count in bucket.items():
                    slot[name] = slot.get(name, 0) + count
            if day != UNDATED_DAY and total:
                seen.append(day)
    for day, by_address in (retry_index(report) or {}).items():
        if not _in_window(day, since, until):
            continue
        for address, count in by_address.items():
            if addresses is not None and address not in addresses:
                continue
            out["retries"] += count
            if address == WITHOUT_SESSION:
                out["withoutSession"]["retries"] += count
    if seen:
        out["from"], out["to"] = min(seen), max(seen)
    return out


def day_index(report):
    """`{day: {address: {class: n}}}` of a report, from whatever shape it has.

    `sources/logs.read_log` keeps the day map **and** the flat `counts`/`sessions`
    maps for the same lines, so reading both would count every error twice (tp-19
    round three: a bundle folding `counts` into a day-scoped report printed two
    where the panel printed one). The day map is the one shape the scoped and the
    unscoped read share, so when the report has one it is the source of truth; a
    report without one (hand-written) is re-shaped from its flat maps into a
    single `DATED_DAY` bucket, which is the whole log and every window.
    """
    days = report.get("days")
    if isinstance(days, dict):
        return days
    counts = report.get("counts") or {}
    sessions = report.get("sessions") or {}
    if not isinstance(counts, dict) or not isinstance(sessions, dict):
        return {}
    addresses = sum(int(n or 0) for n in counts.values() if not isinstance(n, bool))
    carried = sum(int(n or 0) for bucket in sessions.values()
                  if isinstance(bucket, dict) for n in bucket.values()
                  if not isinstance(n, bool))
    # The address map wins when it says at least what the totals do: the totals
    # of a report that never kept an address are the lines nobody claims.
    flat, rest = (dict(sessions), {}) if sessions and carried >= addresses \
        else ({}, dict(counts))
    rest = {name: int(n or 0) for name, n in rest.items() if n}
    without = int(report.get("without_session") or 0)
    bucket = {address: {str(name): int(n or 0) for name, n in values.items() if n}
              for address, values in flat.items() if isinstance(values, dict)}
    if rest or without:
        bucket[WITHOUT_SESSION] = dict(bucket.get(WITHOUT_SESSION) or {})
        for name, n in rest.items():
            bucket[WITHOUT_SESSION][name] = bucket[WITHOUT_SESSION].get(name, 0) + n
        if without and not rest:
            bucket[WITHOUT_SESSION][ERROR_CLASS_UNKNOWN] = \
                bucket[WITHOUT_SESSION].get(ERROR_CLASS_UNKNOWN, 0) + without
    return {DATED_DAY: bucket} if bucket else {}


def retry_index(report):
    """`{day: {address: n}}` of the retries, from the day map or the flat count."""
    days = report.get("retry_days")
    if isinstance(days, dict):
        return days
    retries = report.get("retries")
    if isinstance(retries, dict):
        return {DATED_DAY: {str(address): int(n or 0) for address, n in retries.items() if n}} \
            if retries else {}
    flat = {DATED_DAY: {WITHOUT_SESSION: int(retries)}} if retries else {}
    extra = int(report.get("retries_without_session") or 0)
    if extra and not flat:
        flat = {DATED_DAY: {}}
    if extra:
        row = flat[DATED_DAY]
        row[WITHOUT_SESSION] = row.get(WITHOUT_SESSION, 0) + extra
    return flat


__all__ = ["DATED_DAY", "WITHOUT_SESSION", "addresses_of", "day_index", "days_of",
           "native_id", "retry_index", "scope", "session_index"]
