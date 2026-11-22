"""`views/logs.py` - the `summary.logs` block: what went wrong in the runtime logs.

`.opencode/specs/telemetry-plane` task 19 and requirement 10.1: the screen
answers "which class dominates" and "where", from the report
`sources/logs.collect` already counted, **per agent and per window**. Four
decisions, each so a zero cannot be mistaken for a gap:

* **Every class is a row, zero included.** `classes` always lists the six
  classes and `unknown` in the table's own order, with `count: 0` where the log
  has none. `provider-5xx: 0` beside `mcp: 45062` is the point of the
  classification (45 062 MCP failures were correctly kept out of the provider
  count); a row that disappeared at zero would hide exactly that.
* **"Without a session" is a row of its own**, never spread over the sessions by
  guessing from the timestamp. It is left out of `sessions` and carried as
  `withoutSession`, so the two never add up twice; `unattributed` names the same
  bucket at the top level (tp-19 round four: a run the facts cannot be held to
  is not an agent's line, and the bundle carries the same count).
* **The block is served per scope, not filtered in the browser.** `scopes` holds
  one complete block for every agent and every window the selectors offer, and
  each is built by `domain/logscope.scope` over the report **after
  `logscope.translate`** - the same join and the same call the analyst bundle
  makes - so the panel and the bundle cannot disagree about one pair. The top
  level of the block is the unfiltered scope (every agent, the whole log).
* **A row opens the session it came from, or nothing.** An address that is the
  native id of a session whose drill-down the payload ships (`session_detail.shipped`,
  the newest 100) carries that fact's id as `sessionId`; a run, a directory, or a
  session older than the shipped ones has none and stays plain text - a link
  that lands on "not in the payload" would be a lie.

An absent log is `present: false` with every count zero: an empty state, not an
error. The block opens no file; the report arrives off the `Snapshot`.
"""
from __future__ import annotations

import datetime as dt

from harness.domain import logscope
from harness.util.numbers import round1
from harness.views import proposals as proposals_view, session_detail
from harness.views.state import ERROR_CLASSES, ERROR_CLASS_UNKNOWN

# The rows the screen shows: the table's order, then `unknown`.
CLASS_ORDER = tuple(ERROR_CLASSES) + (ERROR_CLASS_UNKNOWN,)
# The per-session list is a screen, not the log: the heaviest addresses only.
MAX_SESSIONS = 10
# The selector key of "every agent", and the windows the selector offers: the
# whole log, then the last N days counted back from the payload's own day.
ALL_AGENTS = "*"
WINDOWS = (("all", None), ("30d", 30), ("7d", 7), ("1d", 1))


def _count(value):
    """A counter as an int; a gap is zero here because the log was read and counted."""
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _classes(counts, errors):
    """One row per class, in table order, with its share of all errors."""
    names = list(CLASS_ORDER) + sorted(name for name in counts if name not in CLASS_ORDER)
    return [{"class": name, "count": _count(counts.get(name)),
             "share": round1(100.0 * _count(counts.get(name)) / errors) if errors else None}
            for name in names]


def _sessions(addresses, index):
    """The heaviest addresses, ties by name; `sessionId` only where a session owns one."""
    rows = [{"session": address, "sessionId": index.get(address),
             "total": sum(_count(n) for n in bucket.values()),
             "counts": {name: _count(n) for name, n in sorted(bucket.items())}}
            for address, bucket in (addresses or {}).items()]
    rows.sort(key=lambda row: (-row["total"], row["session"]))
    return rows[:MAX_SESSIONS], len(rows)


def scope_block(report, index, addresses=None, since=None, until=None):
    """One scope's block: the counts `logscope.scope` finds, laid out for the screen."""
    found = logscope.scope(report, addresses, since, until)
    errors = _count(found["errors"])
    classes = _classes(found["counts"], errors)
    top = max(classes, key=lambda row: row["count"]) if errors else None
    sessions, total = _sessions(found["sessions"], index)
    return {
        "errors": errors,
        "retries": _count(found["retries"]),
        "classes": classes,
        "dominant": top["class"] if top else None,
        "withoutSession": found["withoutSession"],
        "sessions": sessions,
        "sessionsTotal": total,
        "from": found["from"], "to": found["to"],
    }


def _windows(day):
    """`[{id, from, to}]`: the selector's windows, counted back from `day` (ISO) inclusive."""
    today = dt.date.fromisoformat(day) if day else None
    return [{"id": name, "from": (today - dt.timedelta(days=span - 1)).isoformat()
             if span and today else None, "to": day if span and today else None}
            for name, span in WINDOWS if span is None or today]


def _agent_names(session_facts, contract):
    """The agents the selector lists: those with a recorded session, and the declared ones."""
    names = {fact["agent"] for fact in session_facts or () if isinstance(fact, dict) and fact.get("agent")}
    names.update(row["agent"] for row in contract or () if isinstance(row, dict) and row.get("agent"))
    return sorted(names)


def _named_by(report, addresses):
    """True when the log has an error or a retry on one of `addresses`."""
    found = logscope.scope(report, addresses)
    return bool(found["errors"] or found["retries"])


def build_logs_block(report, session_facts=None, contract=None, day=None):
    """The `summary.logs` dict for one merged report (`None` is an absent log).

    `session_facts` are the snapshot's (they say which agent owns an address; only an agent
    the log names is offered),
    `contract` the declared agents and `day` the payload's own `YYYY-MM-DD`, the
    anchor the relative windows count back from.

    **One join, applied once (tp-19 round four).** The reader addresses a line
    by the id it carried - a `sessionID` when the runtime wrote one, and
    otherwise the process `run` (`96d2744a`) - and only the first kind names a
    session. `logscope.run_agent` answers which of those the session facts can
    be held to (the facts joined at `session-id`), and `logscope.translate`
    re-keys the report onto those sessions; this block and the analyst bundle
    (`bundle_logs`) both do exactly that before scoping, so they cannot print
    two figures for one (agent, window) pair. `unattributed` is the bucket no
    join claims - a run no session can be held to, or a line with no address -
    named once for the top level and carried by the bundle too.

    A scope that found no line of its agent in its window is reported **as its
    window**: `from`/`to` are the window's bounds, not `None`. A consumer reads
    those two fields as "the scope this figure is about" (the analyst bundle
    does), so leaving them empty made an empty day read as the whole log and
    printed the log's count beside the panel's zero (tp-19 round three).
    """
    report = report or {}
    index = logscope.session_index(session_detail.shipped(session_facts or []))
    runs = logscope.run_agent(session_facts, logscope.log_addresses(report))
    report = logscope.translate(report, runs)
    windows = _windows(day)
    # Only an agent the log names gets a scope: 70 declared agents with no log line
    # would be 70 identical zero blocks in a payload the page fetches every few seconds.
    agents = [name for name in _agent_names(session_facts, contract)
              if _named_by(report, logscope.addresses_of(session_facts, name))]
    scopes = {}
    for key in [ALL_AGENTS] + agents:
        owned = None if key == ALL_AGENTS else logscope.addresses_of(session_facts, key)
        scopes[key] = {win["id"]: _emptied(scope_block(report, index, owned, win["from"],
                                                       win["to"]), win)
                       for win in windows}
    block = scope_block(report, index)
    block.update({
        "present": bool(report.get("present")),
        "lines": _count(report.get("lines")),
        "malformed": _count(report.get("malformed")),
        "unattributed": dict(block["withoutSession"]),
        "filter": {"agents": agents, "windows": windows, "all": ALL_AGENTS},
        "scopes": scopes,
    })
    return block


def _emptied(scope, window):
    """A scope with no line says which window it is empty over, not `None`."""
    if scope["from"] or scope["to"] or not window.get("from"):
        return scope
    scope["from"], scope["to"] = window["from"], window["to"]
    return scope


def build_panels(snapshot, now):
    """The two blocks of the Agents screen's lower half, keyed as the summary wants them."""
    day = now.date().isoformat() if now is not None else None
    facts = (snapshot.session_facts or {}).get("sessions")
    return {"logs": build_logs_block(snapshot.logs, facts, snapshot.agents, day),
            "proposals": proposals_view.build_proposals_block(snapshot.proposals)}
