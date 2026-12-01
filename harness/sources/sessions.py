"""`sources/sessions.py` - what every OpenCode session cost, read from its own store.

`.opencode/specs/money-truth/requirements.md` 2.1: the board cannot say where the
money went until something reads the store the money was spent through, and the
OpenCode session store is that store. It is one SQLite file (measured: 15 GB) of
`session_message` rows joined in Python with `session_v2`, and fifteen gigabytes
is why the fact read is cut to the block's thirty-day window (`WINDOW_DAYS`).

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

# Where the store lives when nothing names it: the OpenCode data directory.
STORE_HOME = os.path.join(".local", "share", "opencode", "opencode.db")

# The name the store carries inside a state dir, and the override variable: a
# caller with a fixture or a second profile points at it either way.
STORE_FILE = "opencode.db"
STORE_ENV = "HARNESS_OPENCODE_DB"

# The one warning this source owns.
UNAVAILABLE = "sessions-unavailable"

# The block window (metrics-sections 1.7): every block reports thirty days back
# from its own clock, so a session outside it is one no block would print.
WINDOW_DAYS = 30
# `--selftest` (selftest/sessions.py): this many message rows make a planned scan
# a real cost instead of a fixture's handful.
SCAN_ROWS = 20000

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
def repo_of(directory):
    """Requirement 1.3: the project name from a directory, or None (never invented).

    The rule is money-truth 2.1's, reused by name: `<name>` from `/my-projects/`
    or `/orca/workspaces/`, and an unknown directory gives `None` - not the
    unattributed label the money block prints. A fact may say "no repo";
    inventing one is what the requirement forbids.
    """
    name = project_of(directory)
    return None if name == UNATTRIBUTED else name


# The session-fact helpers live beside this module to keep it inside the
# module budget; the reader below is what `views/state.py` calls, and the rule
# functions it composes keep their names (`liveness_of`, `origin_of`, ...).
from harness.sources.session_facts import (  # noqa: E402  (the fact helpers)
    _columns, _dedupe, _fold_message, _json, _model_name, _now_utc, _selected_sql,
    _text, cost_kind_of, dispatch_of, liveness_of, origin_of, priced_only, purpose_of)
from harness.sources.session_rows import (  # noqa: E402  (the materialised facts)
    money_totals, read_served)


def _cost_of(money, currency_of=None):
    """`(cost_rub, cost_kind)` of a fact's money rows, or `(None, None)`.

    `currency_of` is the one provider -> currency map, handed in by the caller
    that may import `domain` (`sources` may reach `domain.models` only): without
    it the sum is real and its sort is `unknown`.
    """
    if not money:
        return None, None
    return round(sum(cost for _provider, cost in money), 6), cost_kind_of(
        [provider for provider, _cost in money], currency_of=currency_of)


def _window(columns, now=None, window_days=WINDOW_DAYS):
    """`(sql, params)` placing a `session_v2` row in `window_days` back from `now`.

    A session is placed by its start (`time_created`, the fact's `started_at`),
    and one without a start by `time_updated` - the rule the block applies to a
    fact (`views/agents_window.row_stamp`). A session with neither stamp is
    unknown, not old, and stays; a store without `time_created` is read whole.
    `window_days=None` means all time: no clause, no bound - the historical read
    every non-block caller expects.
    """
    if window_days is None:
        return "", ()
    since = int((_now_utc(now) - dt.timedelta(days=window_days)).timestamp() * 1000)
    if "time_created" not in columns:
        return "", ()
    if "time_updated" not in columns:
        return " where time_created >= ?", (since,)
    return (" where time_created >= ? or (coalesce(time_created, 0) <= 0"
            " and (coalesce(time_updated, 0) <= 0 or time_updated >= ?))",
            (since, since))


def read_session_facts(store=None, state_dir=None, now=None, costs=None,
                       currency_of=None, window_days=None, materialised=False):
    """`{"sessions": [...], "warnings": [...]}`: one row per session (1.1-1.6).

    Each row is `{id, runtime, session_id, origin, repo, purpose, agent,
    dispatch_id, task_key, join_kind, join_confidence, model, models,
    started_at, ended_at, last_event_at, turn_count, tool_calls, tool_errors,
    cost_rub, cost_kind, parent_session_id, liveness, liveness_age_minutes,
    capability}`. `runtime` is `opencode` for every fact this reader produces
    and `capability` is `"envelope"` - real spans arrive with the adapters.

    The join and aggregation fields are mapped here rather than left to the
    caller (tp-10a): `agent`, `dispatch_id`, `task_key`, `origin` and `join_kind`
    come from the session's own `.harness/dispatch.json` when it has one
    (`session_facts.dispatch_of`), `tool_calls`/`tool_errors` from its message
    rows, and `cost_rub` from the same rows the money reader prices. `costs` is
    the money reader's own rows for the same store, when a caller already read
    them: only a priced fact is summed over them (`money-rules`), and a fact
    whose session is not in them keeps `cost_rub = None` - a session priced by no
    row of the money read is unpriced, never zero.

    A store that is missing, lacks the tables or fails to read gives
    `{"sessions": [], "warnings": ["sessions-unavailable"]}` and never raises,
    exactly like the money reader.

    The read is cut to `window_days` back from `now` only when the caller asks
    for it, and no caller but the block does: `window_days=None` (the default)
    reads the store's whole history, so the ingest and the telemetry check never
    lose a session the block would not print. The block passes `window_days=WINDOW_DAYS`
    because `summary.sessions` counts the window, not the store's history; a
    session outside it has no row here at all - a stated absence, not a drop.

    `materialised=True` serves the facts the ingest already wrote into
    `harness.db` (`session_rows.read_served`) instead of re-deriving them from
    the store: 0.030-0.056 s for the whole history against 4-5 s for the
    thirty-day store pass. The store is still read for its `session_v2` header
    (`time_updated`, `time_archived`, `idle_outcome`, a few thousand rows), so
    `liveness` is the derivation's own verdict. It is opt-in, never the default,
    because the ingest calls this reader with `window_days=None` to *discover*
    sessions - a reader answered from its own table could never learn about a new
    one. The derivation below stays the fallback whenever the journal is absent,
    has no `sessions` table or holds no row of this runtime (an empty table is
    "I cannot answer", never an empty page).

    The materialised read carries the warning the store path never needs:
    `journal-stale: <n> min` when the table's newest write (`updated_at`) is
    older than `session_rows.STALE_MINUTES` - a stopped ingest must not render
    the same empty page as an honestly empty window, on a block that prints money.
    """
    if materialised:
        served = read_served(state_dir, now=now, window_days=window_days, costs=costs,
                             store=resolve_store(store, state_dir))
        if served is not None:
            return {"sessions": served.facts, "warnings": served.warnings}
    path = resolve_store(store, state_dir)
    if not path or not os.path.isfile(path):
        return {"sessions": [], "warnings": [UNAVAILABLE]}
    try:
        connection = sqlite3.connect(
            "file:%s?mode=ro" % path.replace("\\", "/").replace("?", "%3f"), uri=True)
    except sqlite3.Error:
        return {"sessions": [], "warnings": [UNAVAILABLE]}
    try:
        columns = _columns(connection, "session_v2")
        if not columns:
            return {"sessions": [], "warnings": [UNAVAILABLE]}
        wanted = ("id", "directory", "parent_id", "title", "model", "agent",
                  "time_created", "time_updated", "time_archived", "idle_outcome")
        window, params = _window(columns, now, window_days)
        rows = {row[0]: dict(zip(wanted, row)) for row in
                connection.execute("select %s from session_v2%s"
                                   % (_selected_sql(wanted, columns), window), params)}
        facts = {sid: {"parent": row["parent_id"], "directory": row["directory"],
                       "title": row["title"], "agent": _text(row["agent"]),
                       "created": row["time_created"],
                       "updated": row["time_updated"], "archived": row["time_archived"],
                       "idle_outcome": row["idle_outcome"], "turns": 0, "tools": 0,
                       "tool_errors": 0, "money": [],
                       "first_user": None, "first_user_at": None,
                       "last_event": row["time_updated"]}
                 for sid, row in rows.items()}
        # `(time_ms, model)` sightings: the session's own column seeds it at
        # `time_created`, and a message that names a model appends its own time,
        # so `model` is the last one seen and `models[]` is every model, in order.
        sightings = {sid: [] for sid in rows}
        for sid, row in rows.items():
            seed = _model_name(_json(row["model"]))
            if seed:
                sightings[sid].append((row["time_created"] or 0, seed))
        cursor = connection.execute(
            "select session_id, type, time_created, data from session_message"
            " where session_id in (select id from session_v2%s)" % window, params)
        while True:
            batch = cursor.fetchmany(20000)
            if not batch:
                break
            for session, kind, created, data in batch:
                fact = facts.get(session)
                if fact is not None:
                    # Decoded once here; `_fold_message` never decodes again, so
                    # a payload one decode leaves as a string counts for nothing.
                    _fold_message(fact, sightings[session], kind, created, _json(data))
    except sqlite3.Error:
        return {"sessions": [], "warnings": [UNAVAILABLE]}
    finally:
        connection.close()

    out = []
    for sid, fact in facts.items():
        live, age = liveness_of(fact["updated"], fact["archived"],
                                fact["idle_outcome"], now=now)
        ordered = [name for _, name in sorted(sightings[sid], key=lambda pair: pair[0])]
        model_list = _dedupe(ordered)
        repo = repo_of(fact["directory"])
        dispatch = dispatch_of(fact["directory"], repo, fact["parent"])
        cost_rub, cost_kind = _cost_of(fact["money"], currency_of)
        out.append({
            "id": "opencode:%s" % sid,
            "runtime": "opencode",
            "session_id": sid,
            "origin": dispatch["origin"],
            "repo": repo,
            "purpose": purpose_of(fact["title"], fact["first_user"]),
            "agent": dispatch["agent"] or fact["agent"],
            "dispatch_id": dispatch["dispatch_id"],
            "task_key": dispatch["task_key"],
            "join_kind": dispatch["join_kind"],
            "join_confidence": dispatch["join_confidence"],
            "model": model_list[-1] if model_list else None,
            "models": model_list,
            "started_at": _stamp(fact["created"]),
            "ended_at": _stamp(fact["archived"]),
            "last_event_at": _stamp(fact["last_event"]),
            "turn_count": fact["turns"],
            "tool_calls": fact["tools"],
            "tool_errors": fact["tool_errors"] if fact["turns"] else None,
            "cost_rub": cost_rub,
            "cost_kind": cost_kind,
            "parent_session_id": fact["parent"],
            "liveness": live,
            "liveness_age_minutes": age,
            "capability": "envelope",
        })
    if costs is not None:
        out = priced_only(out, money_totals(costs))
    out.sort(key=lambda row: (row["repo"] or "", row["session_id"] or ""))
    return {"sessions": out, "warnings": []}
