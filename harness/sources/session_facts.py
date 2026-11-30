"""`sources/session_facts.py` - the helpers behind one session fact (telemetry-plane 1).

`read_session_facts` lives in `sources/sessions.py`, beside the money reader it
must not disturb; the pure functions it builds a fact from - the origin, repo,
purpose, liveness and message-folding rules - live here so `sessions.py` stays
inside the module budget (`test_module_budget.py`). Nothing here opens a store:
`liveness_of` reads the stamps it is given and takes `now` from the caller, and
the message helpers decode one row at a time, so every rule in requirement 1 is
testable without a database.

The join and aggregation fields (tp-10a). A fact that only named a session would
leave the Agents screen nothing to aggregate on live data, so this module also
owns the three reads that turn a store row into a KPI input:

* `dispatch_of` reads the launcher's `.harness/dispatch.json` from the session's
  own directory (`runtimes/join.py` owns the file's shape) and lifts out the
  dispatch id, task key and agent. A directory without the marker is the owner
  working, so the join kind is the store's directory match (`dir`), never a
  guessed dispatch - the same ladder section 3.2 spells;
* `tool_failures` counts a message's `tool` parts whose `state.status` is
  `"error"`, so `tool_errors` is measured, not invented;
* `money_row` names the same `session_message` row the money reader prices
  (`_message_parts` in `sessions.py`), so the fact's `cost_rub` is one sum over
  the rows rather than a second price path.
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

    This is the answer when no launcher marker owns the session: `parent_id`
    makes it a `subagent`, otherwise it is `interactive`. The dispatch branch is
    `dispatch_of`'s - and since tp-10a round three the parent is read **before**
    the marker's directory: a subagent shares its parent's working directory, so
    inheriting the marker there would count work the agent delegated as work it
    did. A session with both a `parent_id` and a marker is therefore a
    `subagent`. `automation` and `probe` are in the vocabulary for the adapters
    and the dispatch join, not guessed here.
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


def _first_user_text(entry):
    """The first user message's `text` of one decoded payload, or None.

    `entry` is the row's `data` already decoded once by the reader
    (`_fold_message`): a payload that is not a mapping is a payload with no text.
    """
    text = entry.get("text") if isinstance(entry, dict) else None
    return text if isinstance(text, str) else None


def _tool_calls(entry):
    """How many `tool` parts one assistant message carries."""
    content = entry.get("content") if isinstance(entry, dict) else None
    if not isinstance(content, list):
        return 0
    return sum(1 for part in content if isinstance(part, dict) and part.get("type") == "tool")


# --------------------------------------------------------------------------- #
# The join and aggregation fields (tp-10a): dispatch marker, tool errors, money
# --------------------------------------------------------------------------- #

# The marker the launcher writes into a task worktree, relative to its root
# (`docs/telemetry-plane.md` 3.2). `runtimes/join.py` owns the file's shape and
# the ladder; this module only needs the values, so it reads the file itself
# (a marker per session directory, not a second join ladder).
MARKER = os.path.join(".harness", "dispatch.json")

# The ladder's names this module can answer alone (sections 3.2/3.3): the
# launcher's marker is a fact (`session-id`, 1.0); a directory in a repository
# without one is `dir` (0.5), and a directory outside every repository is `none`.
# A `subagent` joins nothing here even inside a marked worktree: its dispatch is
# its parent's, and that is not a fact this read holds.
JOIN_SESSION_ID = "session-id"
JOIN_DIR = "dir"
JOIN_NONE = "none"
JOIN_CONFIDENCE = {JOIN_SESSION_ID: 1.0, JOIN_DIR: 0.5, JOIN_NONE: 0.0}

# A tool part's `state.status` that means the call failed (section 3.1).
TOOL_ERROR_STATUS = "error"


def _text(value):
    """A stripped non-empty string, or None (never `""` for unknown)."""
    return value.strip() or None if isinstance(value, str) else None


def read_marker(directory):
    """`.harness/dispatch.json` under `directory` as a dict, or None.

    None is every "there is no marker here": a missing directory, a missing file,
    a file that is not a JSON object, and one without a `dispatchId`, which a
    join of 1.0 must never be built on. A file that exists but cannot be read is
    the same answer - a marker somebody else wrote must not fail the board.
    """
    if not directory:
        return None
    try:
        with open(os.path.join(str(directory), MARKER), "r", encoding="utf-8") as handle:
            marker = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(marker, dict) or not _text(marker.get("dispatchId")):
        return None
    return marker


def dispatch_of(directory, repo, parent_id):
    """`{origin, agent, dispatch_id, task_key, join_kind, join_confidence}`.

    The precedence (tp-10a round three): `parent_id` first, the marker second,
    the directory last.

    * a `parent_id` makes the session a `subagent`, whatever its directory says:
      a subagent runs in its parent's worktree, which carries the launcher's
      marker, and inheriting it would count delegated work as the agent's own.
      `dispatch_id` stays None and the join is `none` - the dispatch it belongs
      to is its parent's, and reaching through the parent is not this read;
    * without a parent, a marker in the session's own directory is a `dispatch`
      with the marker's id, task key and agent, joined at `session-id`/1.0;
    * otherwise `origin_of` answers (`interactive`), and the join is the store's
      own directory match - `dir` when the directory names a repo, `none` when
      it does not.
    """
    if parent_id:
        return {"origin": "subagent", "agent": None, "dispatch_id": None,
                "task_key": None, "join_kind": JOIN_NONE,
                "join_confidence": JOIN_CONFIDENCE[JOIN_NONE]}
    marker = read_marker(directory)
    if marker is not None:
        return {"origin": "dispatch", "agent": _text(marker.get("agent")),
                "dispatch_id": _text(marker.get("dispatchId")),
                "task_key": _text(marker.get("taskKey")),
                "join_kind": JOIN_SESSION_ID,
                "join_confidence": JOIN_CONFIDENCE[JOIN_SESSION_ID]}
    kind = JOIN_DIR if repo else JOIN_NONE
    return {"origin": origin_of(parent_id), "agent": None, "dispatch_id": None,
            "task_key": None, "join_kind": kind,
            "join_confidence": JOIN_CONFIDENCE[kind]}


def tool_failures(entry):
    """How many of one message's `tool` parts failed (`state.status == "error"`)."""
    content = entry.get("content") if isinstance(entry, dict) else None
    if not isinstance(content, list):
        return 0
    calls = 0
    for part in content:
        if not isinstance(part, dict) or part.get("type") != "tool":
            continue
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        if str(state.get("status") or "").strip().lower() == TOOL_ERROR_STATUS:
            calls += 1
    return calls


def money_row(entry):
    """`(provider, cost)` of a decoded message payload that carried money, or None.

    `entry` is the payload **already decoded once** by the reader (`_json(data)`),
    so this is the one place a row is priced: a payload with a `cost` key is a
    model turn - the same test `sessions._message_parts` applies - so the fact's
    money is the money reader's own rows, summed in place instead of a second
    price path. `provider` is the currency key: the view that prices the sum
    reads the one map, never this module. A payload that is not a mapping (a bare
    string, a list, a blob that is not JSON) carries no money.
    """
    if not isinstance(entry, dict) or "cost" not in entry:
        return None
    model = entry.get("model")
    provider = None
    if isinstance(model, dict):
        provider = _text(model.get("providerID"))
    cost = entry.get("cost")
    cost = float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else 0.0
    return (provider.lower() if provider else None), cost


def cost_kind_of(providers, currency_of=None):
    """The sort of a fact's `cost_rub`, from the currencies its money rows billed in.

    `measured` - every row billed in rubles, so the sum is the provider's own
    figure; `unknown` - no row, or a row in a currency the caller cannot turn
    into rubles (USD was not converted here: the FX day is the view's argument,
    not the reader's). `currency_of` is the one provider -> currency map
    (`domain.currency.currency_for_provider`), passed in because a reader in
    `sources/` may not import `domain`; without it nothing is `measured`.
    """
    if not providers or currency_of is None:
        return None if not providers else "unknown"
    if all(currency_of(provider) == "RUB" for provider in providers):
        return "measured"
    return "unknown"


def priced_only(rows, costs):
    """The facts priced by `costs` - the money reader's own rows for the store.

    A fact that counts for an agent (`origin == dispatch`) is priced only from
    the money read: `{session: cost}` is the sum of the same message rows, so
    one session cannot be priced twice or from a second formula. A dispatch fact
    the money read does not carry keeps `cost_rub = None` - unpriced, never a
    zero (`telemetry-plane` P1: a metric with no source is `null`, never `0`).
    The same holds for a row the money read carries at `0.0`: a rubric price of
    nothing is a missing price, not a free dispatch, and keeping it would drag
    `cost_per_merged` down to a number nobody paid.
    """
    out = []
    for row in rows:
        if row.get("origin") != "dispatch":
            out.append(row)
            continue
        cost = (costs or {}).get(row.get("session_id"))
        if not cost:
            out.append(dict(row, cost_rub=None, cost_kind=None))
            continue
        out.append(dict(row, cost_rub=cost, cost_kind="measured"))
    return out


def _fold_message(fact, sightings, kind, created, entry):
    """Accumulate one `session_message` row into the fact and the model sightings.

    `entry` is the row's `data` **decoded once by the caller** (`_json(data)`),
    and this function never decodes it a second time. That is the whole
    difference a decode can make: a payload that is not a JSON object - a bare
    string, a list, or a double-encoded object, which one decode leaves as the
    string `{"model": ...}` - is a payload this read cannot use, so it counts for
    no turn, no money and no first-user text, exactly as the single decode inside
    this function decided before the decode moved to the caller.
    """
    stamp = created if isinstance(created, (int, float)) else 0
    if fact["last_event"] is None or stamp > fact["last_event"]:
        fact["last_event"] = stamp
    money = money_row(entry)
    if money is not None:
        fact["money"].append((money[0], money[1]))
    if kind == "assistant" and isinstance(entry, dict):
        fact["turns"] += 1
        fact["tools"] += _tool_calls(entry)
        fact["tool_errors"] += tool_failures(entry)
        name = _model_name(entry.get("model"))
        if name:
            sightings.append((stamp, name))
    elif kind == "model-switched" and isinstance(entry, dict):
        name = _model_name(entry.get("model"))
        if name:
            sightings.append((stamp, name))
    elif kind == "user":
        if fact["first_user_at"] is None or stamp < fact["first_user_at"]:
            text = _first_user_text(entry)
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


