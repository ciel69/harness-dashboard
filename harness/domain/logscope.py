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
    """
    report = report or {}
    out = {"errors": 0, "retries": 0, "counts": {}, "sessions": {},
           "withoutSession": {"errors": 0, "retries": 0}, "from": None, "to": None}
    if "days" not in report:
        return out if (addresses is not None or since or until) else _totals(report, out)
    seen = []
    for day, by_address in (report.get("days") or {}).items():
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
            if day != UNDATED_DAY:
                seen.append(day)
    for day, by_address in (report.get("retry_days") or {}).items():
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


def _totals(report, out):
    """An unscoped read of a report that has no day map: its own totals, as counted."""
    out["errors"] = int(report.get("errors") or 0)
    retries = report.get("retries")
    out["retries"] = int(sum(retries.values()) if isinstance(retries, dict) else retries or 0)
    out["counts"] = {name: int(n) for name, n in (report.get("counts") or {}).items() if n}
    out["sessions"] = {address: dict(bucket) for address, bucket in
                       (report.get("sessions") or {}).items() if address != WITHOUT_SESSION}
    out["withoutSession"] = {"errors": int(report.get("without_session") or 0),
                             "retries": int(report.get("retries_without_session") or 0)}
    return out


__all__ = ["WITHOUT_SESSION", "addresses_of", "days_of", "native_id", "scope", "session_index"]
