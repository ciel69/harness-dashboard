"""`sources/session_facts.py` - the helpers behind one session fact (telemetry-plane 1).

`read_session_facts` lives in `sources/sessions.py`, beside the money reader it
must not disturb; the pure functions it builds a fact from - the origin, repo,
purpose, liveness and message-folding rules - live here so `sessions.py` stays
inside the module budget (`test_module_budget.py`). Nothing here opens a store:
`liveness_of` reads the stamps it is given and takes `now` from the caller, and
the message helpers decode one row at a time, so every rule in requirement 1 is
testable without a database.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3

# --------------------------------------------------------------------------- #
# The session fact: one row per session (telemetry-plane 1.1-1.6)
#
# A session fact and a money row are different questions: the money row is one
# per (session, provider) pair and answers "where did the money go"; the fact is
# one per session and answers "what is this session". The two readers sit side by
# side in this module and share only the store resolution and `project_of`.
# --------------------------------------------------------------------------- #

# Requirement 1.1: the five origins. There is no sixth source of them.
ORIGINS = ("dispatch", "interactive", "automation", "subagent", "probe")

# Requirement 1.6: the brief redefines liveness for this task. The store's own
# idle signals decide it, never a question put to the OS: a source may not shell
# out, and it does not have to - `time_updated`, `time_archived` and
# `idle_outcome` say both halves ("is it working" and "did it stop").
LIVE_WINDOW_MINUTES = 5.0
LIVE = "live"
STALE = "stale"
UNKNOWN = "unknown"

# `idle_outcome` values in the live store that mean the session has stopped.
# `succeeded`/`failed`/`interrupted` are terminal; anything else (an unknown
# value, or a session that never idled) is not terminal.
TERMINAL_IDLE = frozenset({"succeeded", "failed", "interrupted"})

# Requirement 1.4: a title-less session falls back to its first user text, cut
# to this many characters.
PURPOSE_LIMIT = 120

_WS = re.compile(r"\s+")


def _now_utc(now=None):
    """`now` as an aware UTC datetime; the wall clock when it is None."""
    if now is None:
        return dt.datetime.now(dt.timezone.utc)
    if isinstance(now, str):
        text = now[:-1] + "+00:00" if now.endswith("Z") else now
        now = dt.datetime.fromisoformat(text)
    if isinstance(now, dt.datetime):
        return now.replace(tzinfo=dt.timezone.utc) if now.tzinfo is None \
            else now.astimezone(dt.timezone.utc)
    return dt.datetime(now.year, now.month, now.day, tzinfo=dt.timezone.utc)


def _ms(value):
    """A millisecond stamp as an aware UTC datetime, or None."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return dt.datetime.fromtimestamp(value / 1000.0, tz=dt.timezone.utc)
    return None


def _json(text):
    """A JSON column value decoded, or None when it is not JSON."""
    if isinstance(text, (dict, list)):
        return text
    if not isinstance(text, str):
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _columns(connection, table):
    """The column names `table` has; an empty set when it does not exist.

    A foreign or older store may carry a `session_v2` with fewer columns than the
    live one (the parity fixture has five), so a read that names `parent_id`
    blindly would fail on it. The reader asks the store what it has and treats a
    missing column as a missing value, never as a crash.
    """
    try:
        return {row[1] for row in connection.execute("pragma table_info(%s)" % table)}
    except sqlite3.Error:
        return set()


def _selected_sql(wanted, columns):
    """`a as a, NULL as b, ...` for the wanted columns a store actually has."""
    return ", ".join(name if name in columns else "NULL as %s" % name for name in wanted)


def _normalise(text):
    """Whitespace collapsed to one space, trimmed."""
    return _WS.sub(" ", text).strip() if isinstance(text, str) else ""


def purpose_of(title, first_user):
    """Requirement 1.4: the normalised title, else the first user text, cut to 120."""
    cleaned = _normalise(title)
    if cleaned:
        return cleaned
    fallback = _normalise(first_user)
    return fallback[:PURPOSE_LIMIT] if fallback else None


def origin_of(parent_id):
    """Requirement 1.2, the no-dispatch branch: parent -> subagent, else interactive.

    In this task a dispatch id is not observable: `session_v2` carries none and
    the launcher marker is a later task, so every fact takes the no-dispatch
    branch. A `parent_id` makes the session a `subagent`; otherwise it is
    `interactive` - the directory decides the repo, not the origin, once no
    dispatch owns the session. `automation` and `probe` are in the vocabulary for
    the adapters and the dispatch join, not guessed here.
    """
    return "subagent" if parent_id else "interactive"


def liveness_of(time_updated, time_archived, idle_outcome, now=None):
    """Requirement 1.6: `(liveness, age_minutes)` from the store's own idle signals.

    * `live` - `time_updated` within five minutes of `now`, not archived, and no
      terminal `idle_outcome`;
    * `stale` - anything else that still has a `time_updated`, carrying its age;
    * `unknown` - no `time_updated` at all.
    """
    moment = _ms(time_updated)
    if moment is None:
        return UNKNOWN, None
    age = (_now_utc(now) - moment).total_seconds() / 60.0
    stopped = (age > LIVE_WINDOW_MINUTES or bool(time_archived)
               or str(idle_outcome or "").strip().lower() in TERMINAL_IDLE)
    return (STALE, round(age, 2)) if stopped else (LIVE, round(age, 2))


def _model_name(model):
    """The model id of a `{id, providerID, variant}` block, or None."""
    if isinstance(model, dict):
        name = model.get("id")
        return str(name).strip() or None if name else None
    return None


def _first_user_text(data):
    """The first user message's `text`, or None."""
    entry = _json(data)
    text = entry.get("text") if isinstance(entry, dict) else None
    return text if isinstance(text, str) else None


def _tool_calls(entry):
    """How many `tool` parts one assistant message carries."""
    content = entry.get("content") if isinstance(entry, dict) else None
    if not isinstance(content, list):
        return 0
    return sum(1 for part in content if isinstance(part, dict) and part.get("type") == "tool")


def _fold_message(fact, sightings, kind, created, data):
    """Accumulate one `session_message` row into the fact and the model sightings."""
    stamp = created if isinstance(created, (int, float)) else 0
    if fact["last_event"] is None or stamp > fact["last_event"]:
        fact["last_event"] = stamp
    entry = _json(data)
    if kind == "assistant" and isinstance(entry, dict):
        fact["turns"] += 1
        fact["tools"] += _tool_calls(entry)
        name = _model_name(entry.get("model"))
        if name:
            sightings.append((stamp, name))
    elif kind == "model-switched" and isinstance(entry, dict):
        name = _model_name(entry.get("model"))
        if name:
            sightings.append((stamp, name))
    elif kind == "user":
        if fact["first_user_at"] is None or stamp < fact["first_user_at"]:
            text = _first_user_text(data)
            if text:
                fact["first_user"] = text
                fact["first_user_at"] = stamp


def _dedupe(names):
    """The names with duplicates dropped, first appearance kept."""
    out = []
    for name in names:
        if name and name not in out:
            out.append(name)
    return out


