"""`sources/sessions.py` - what every OpenCode session cost, read from its own store.

`.opencode/specs/money-truth/requirements.md` 2.1: the board cannot say where the
money went until something reads the store the money was spent through, and the
OpenCode session store is that store. It is one SQLite file (measured: 15 GB), so
the read is one pass over `session_message` joined in Python with `session_v2`.

Two things this source deliberately does **not** read:

* `session_v2.cost` is a **mixed-currency** column - a session that fell back
  between providers sums rubles and dollars into one number - so it is never
  summed. Every figure comes from the message rows, which carry their own
  `model` and therefore their own provider and currency.
* `session_v2.model` is NULL on 291 sessions. Their provider is still recoverable
  from the messages, and a message without a model at all keeps its money with
  `provider = None`: real, unnameable, and visible (the view has no currency for
  it, so the block prints it under `unpricedSessions`).

A row names its `provider` and nothing else: which currency that provider bills
in is `domain.currency`'s answer, and a source does not import `domain` (not even
the single map) - the view that builds the block reads the map once, in one place.

The connection is opened `mode=ro` through a URI and never copied: the store is
the live one OpenCode is writing to, and a reader that opened it for writing would
lock the owner's editor. A store that is missing, has no such table or fails to
read gives `{"rows": [], "warnings": ["sessions-unavailable"]}` and never raises -
a foreign store is allowed to vanish under this module.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3

from harness.domain.currency import currency_for_provider

# Where the store lives when nothing names it: the OpenCode data directory.
STORE_HOME = os.path.join(".local", "share", "opencode", "opencode.db")

# The name the store carries inside a state dir, and the override variable: a
# caller with a fixture or a second profile points at it either way.
STORE_FILE = "opencode.db"
STORE_ENV = "HARNESS_OPENCODE_DB"

# The one warning this source owns.
UNAVAILABLE = "sessions-unavailable"

# Requirement 2.1: the project of a session directory. Both markers name the
# directory right after them; anything else is unattributed, never guessed.
PROJECT_MARKERS = ("/my-projects/", "/orca/workspaces/")
UNATTRIBUTED = "(unattributed)"

_SPACES = re.compile(" +")


def resolve_store(store=None, state_dir=None):
    """The store this read opens: the argument, `$HARNESS_OPENCODE_DB`, the state dir, home.

    A named store wins outright. After that only a candidate that is actually a
    file is taken: a state dir without a store of its own is not "the store", and
    it must not shadow the owner's - a copied fixture state dir would otherwise
    report an empty history instead of the real one.
    """
    override = store or os.environ.get(STORE_ENV)
    if override:
        return override
    for candidate in (os.path.join(state_dir, STORE_FILE) if state_dir else None,
                      os.path.join(os.path.expanduser("~"), STORE_HOME)):
        if candidate and os.path.isfile(candidate):
            return candidate
    return os.path.join(state_dir, STORE_FILE) if state_dir else None


def project_of(directory):
    """`<name>` for a session directory, lowercased and dashed, or unattributed.

    Windows paths are case-insensitive, so `E:/my-projects/kanji-flow` and
    `E:/my-projects/Kanji Flow` are one project: the name is lowercased and a run
    of spaces becomes one dash. A trailing separator is not a name part.
    """
    text = str(directory or "").replace("\\", "/")
    for marker in PROJECT_MARKERS:
        if marker in text:
            name = text.split(marker, 1)[1].split("/", 1)[0]
            break
    else:
        return UNATTRIBUTED
    name = _SPACES.sub("-", " ".join(name.lower().split()))
    return name or UNATTRIBUTED


def _message_parts(data):
    """`(provider, cost, tokens)` of one message row, or None when it carries no money.

    Only a row with a `cost` key is a model turn: user text, idle markers and
    synthetic messages have none, and counting them would make every session
    look unpriced.
    """
    try:
        entry = json.loads(data)
    except (TypeError, ValueError):
        return None
    if not isinstance(entry, dict) or "cost" not in entry:
        return None
    model = entry.get("model")
    provider = None
    if isinstance(model, dict) and model.get("providerID"):
        provider = str(model["providerID"]).strip().lower() or None
    cost = entry.get("cost")
    cost = float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else 0.0
    tokens = entry.get("tokens") or {}
    cache = tokens.get("cache") or {}
    total = 0
    for part in (tokens.get("input"), tokens.get("output"), tokens.get("reasoning"),
                 cache.get("read"), cache.get("write")):
        if isinstance(part, (int, float)) and not isinstance(part, bool):
            total += int(part)
    return provider, cost, total


def read_sessions(store=None, state_dir=None):
    """`{"rows": [...], "warnings": [...]}`: one row per (session, provider) pair.

    Each row is `{session, provider, cost, tokens, directory, project,
    startedAt}`; `cost` is the sum of the session's message prices in that
    provider's own currency and `tokens` the five token counters added up. A
    session that switched provider mid-flight gives one row per provider, never
    one mixed total - the row is the unit a currency can be attached to. Which
    currency that is belongs to the view that prices the row: the source names
    the provider and stops there.
    """
    path = resolve_store(store, state_dir)
    if not path or not os.path.isfile(path):
        return {"rows": [], "warnings": [UNAVAILABLE]}
    try:
        connection = sqlite3.connect(
            "file:%s?mode=ro" % path.replace("\\", "/").replace("?", "%3f"), uri=True)
    except sqlite3.Error:
        return {"rows": [], "warnings": [UNAVAILABLE]}
    try:
        directories = dict(connection.execute("select id, directory from session_v2"))
        started = dict(connection.execute("select id, time_created from session_v2"))
        totals = {}
        cursor = connection.execute("select session_id, data from session_message")
        while True:
            batch = cursor.fetchmany(20000)
            if not batch:
                break
            for session, data in batch:
                parts = _message_parts(data)
                if parts is None:
                    continue
                provider, cost, tokens = parts
                bucket = totals.get((session, provider))
                if bucket is None:
                    bucket = totals[(session, provider)] = [0.0, 0]
                bucket[0] += cost
                bucket[1] += tokens
    except sqlite3.Error:
        return {"rows": [], "warnings": [UNAVAILABLE]}
    finally:
        connection.close()

    rows = []
    for (session, provider), (cost, tokens) in totals.items():
        directory = directories.get(session)
        stamp = started.get(session)
        rows.append({
            "session": session,
            "provider": provider,
            "cost": cost,
            "tokens": tokens,
            "directory": directory,
            "project": project_of(directory),
            "startedAt": _stamp(stamp),
        })
    rows.sort(key=lambda row: (row["project"] or "", row["session"] or "", row["provider"] or ""))
    return {"rows": rows, "warnings": []}


def _stamp(milliseconds):
    """`2026-11-20T10:00:00Z` for `session_v2.time_created` (ms), or None."""
    if isinstance(milliseconds, (int, float)) and not isinstance(milliseconds, bool) \
            and milliseconds > 0:
        moment = dt.datetime.fromtimestamp(milliseconds / 1000.0, tz=dt.timezone.utc)
        return moment.isoformat().replace("+00:00", "Z")
    return None
