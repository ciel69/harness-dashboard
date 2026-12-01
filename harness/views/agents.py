"""`views/agents.py` - `summary.agents`: one row per role, its profile and its use.

`.opencode/specs/metrics-sections/design.md` («`summary.agents`») is the
contract, and this module is the whole of it: every role the profiles name and
every role the journal's sessions name, each with its profile rows, the model it
runs as, the dispatches it took, the money and credits they cost, the gates that
judged it, and the flags a reader acts on.

A role is one name and four sources of facts about it:

* the **profiles** (`sources.profiles`, read once per build and carried on the
  snapshot): the config's `agents`/`agent` blocks, the `agents/*.md` files beside
  the config, and `~/.kiro/agents/*.json`. A profile row is `path`, `model`,
  `bytes`, `skills`, `description`; the block prints every one it finds;
* the **dispatches** (the `journal` read's `dispatches`): the journal's dispatch
  rows of the last thirty days, which answer `dispatches`, `failed`,
  `p50/p90Minutes`, `tasks` and `merged`. A row without a real finish (`status ==
  "unknown"`, closed by the reconcile with an estimated `finished_at`) counts as a
  dispatch and never in the percentiles;
* the **sessions** (`snapshot.session_facts`, resolved by `views.sessions.caller_of`
  and joined to a role by the agent that ran them): the tool errors per session
  and the last time the role was used; and the pair «model × caller» of
  `calls[]`, which is the role-call file's subject when that file exists;
* the **gates** (the `journal` read's `gates`): `approved`/`total` and the
  verdict tally, beside the role a gate of that kind was judged for. A `gates`
  row has no role column, so the role is read through the task the gate judged:
  `task_key` joins the dispatches, and `dispatches.agent` (the profile name) is
  the role - a `role == "work"` row outweighs a gate's own reviewer row. Gates
  are cut by the same window as the dispatches: a gate is evidence about work
  in that window.

Neither a file nor a table is opened here: requirement 2.7 keeps
`harness.sources` out of `views/`, so the profiles, the facts and the gates all
arrive on the `Snapshot` or in the block's own journal read, and this renderer
only counts what it is handed. The flags themselves - the thresholds and the
`sentence` each one prints - live in `views/agents_flags.py` (the 400-line
budget).

Deliberate deviation, reported to the coordinator: requirements 1.1 and 1.6 name
a `harness-role-calls.jsonl` read (label `roleCalls`). That reader does not exist
yet and the deferred spec `role-invocations` owns it, so `calls[]` - the pair «model
× caller», exactly as the design's example prints it - is grouped from the same
`session_facts` the section already holds, joined to a role by the agent that ran
the session. When the `roleCalls` read lands, `calls` switches to it.
"""
from __future__ import annotations

import datetime as dt

from harness.util.numbers import percentile, round2, round4
from harness.util.timeutil import parse_ts
from harness.views import agents_flags as flags_view
from harness.views import agents_window as window
from harness.views.agents_window import in_window, row_stamp
from harness.views.sessions import _index, caller_of

# Requirement 1.7: the window the section reports over, in days.
WINDOW_DAYS = 30

# The percentiles the design prints: the median and the ninety-first minute of a
# real dispatch. `round2` gives the one decimal of the contract ("10.4").
P50 = 0.5
P90 = 0.9

# The reconcile's estimate: a row it closed carries `finished_at` as a guess, so
# neither its finish nor its start is a measurement (requirement 1.4).
UNKNOWN_STATUS = "unknown"

# A dispatch's failed statuses, beside the exit code that is the primary signal.
# `timeout` is the watchdog's kill (requirement 6.4, `harness-watchdog.ps1`): the
# dispatch was stopped for crossing a threshold, so it never finished its work.
# Counting it as a success would hide a watchdog kill behind a green row and
# inflate the role's completion rate; the README carries the decision.
FAILED_STATUSES = frozenset({"failed", "crashed", "timeout"})


def build_block(snapshot, journal, now):
    """The `summary.agents` section: one row per role, thirty days, `now` as the end.

    `snapshot` is the build's read of the profiles and the session facts,
    `journal` the block's `journal` read (`{"dispatches", "tasks", "gates", ...}`,
    the same rows `load_db_state` answers) - the dispatches, which are the role's
    work, the tasks, whose `merged` status is the `merged` count, and the gates,
    which judged the work. `now` is the request clock the window
    counts back from; `calls[]`'s caller is resolved from the same facts the
    `summary.sessions` block resolved its own from, by the same resolver.
    """
    moment = _reference(now)
    since = moment - dt.timedelta(days=WINDOW_DAYS)
    profiles = _profiles_of(snapshot)
    facts = _facts_of(snapshot.session_facts)
    journal_rows = _journal_rows_of(snapshot)
    by_full, short = _index(facts, journal_rows)
    stats = {"missing": 0, "ambiguous": 0}

    state = journal or {}
    rows = state.get("dispatches") or []
    dispatches = window.dispatch_index(rows, since)
    merged_tasks = window.merged_tasks(state.get("tasks") or ())
    gates = window.gate_index(state, window.task_roles(rows), since)
    # `failed` in `calls[]` is the session's dispatch judged by 1.4's rule, so the
    # rows are indexed by id once (the dispatches are windowed; a session's
    # dispatch may sit outside it, which is why this index is over every row).
    by_id = {row.get("id"): row for row in rows if row.get("id")}
    roles = _role_names(profiles, facts, dispatches, since)
    return {"windowDays": WINDOW_DAYS,
            "roles": [_role(name, profiles.get(name, []), dispatches.get(name, []),
                            gates.get(name, []), facts, by_full, short, stats,
                            by_id, moment, merged_tasks, since)
                      for name in roles]}


def _reference(now):
    """`now` as an aware UTC datetime; the wall clock when it is `None`.

    An ISO string is read by `parse_ts` (a block may pass the dump's `--now` as
    text), a naive datetime is UTC, and a `date` is that day's midnight.
    """
    if now is None:
        return dt.datetime.now(dt.timezone.utc)
    if isinstance(now, str):
        parsed = parse_ts(now)
        return parsed if parsed is not None else dt.datetime.now(dt.timezone.utc)
    if isinstance(now, dt.datetime):
        return now.replace(tzinfo=dt.timezone.utc) if now.tzinfo is None \
            else now.astimezone(dt.timezone.utc)
    return dt.datetime(now.year, now.month, now.day, tzinfo=dt.timezone.utc)


def _profiles_of(snapshot):
    """`{role: [profile, ...]}` from the snapshot's `profiles` read."""
    out = {}
    for row in ((snapshot.profiles or {}).get("profiles") or ()):
        name = _role_of_profile(row)
        if name:
            out.setdefault(name, []).append(dict(row))
    return out


def _facts_of(read):
    """The fact rows of a `session_facts` read."""
    return list((read or {}).get("sessions") or ())


def _journal_rows_of(snapshot):
    """The journal's own `sessions` rows (the caller resolver's second half)."""
    return list((snapshot.journal_sessions or {}).get("sessions") or ())


def _role_of_profile(row):
    """The role name a `sources/profiles` row belongs to: the last dotted key part.

    The path is `"<file>:<key>"` (`agents.backend`, a markdown stem, a Kiro name).
    """
    path = row.get("path")
    if not isinstance(path, str) or ":" not in path:
        return None
    return path.rsplit(":", 1)[1].rsplit(".", 1)[-1].strip() or None


def _fact_role(fact):
    """The role a session fact ran as: its `agent`, and nothing guessed."""
    agent = fact.get("agent")
    return agent.strip() if isinstance(agent, str) and agent.strip() else None


def _role_names(profiles, facts, dispatches, since):
    """Every role of the window, in one stable alphabetical order.

    Requirement 1.1: a role named only by a profile is a role; a role named only
    by a dispatch or a session of the window is one too. A session or dispatch
    outside the window does not name a role. `dispatches` is the already windowed
    index (`_dispatch_index`), keyed by the role its rows worked as. Case-insensitive order with the name
    itself breaking a case tie: the live store carries both `Sisyphus-Junior` and a
    lower-case twin, and they must not swap places between two builds.
    """
    names = set(profiles) | set(dispatches)
    for fact in facts:
        role = _fact_role(fact)
        if role and in_window(row_stamp(fact), since):
            names.add(role)
    return sorted(names, key=lambda name: (name.lower(), name))


def _role(name, profiles, dispatches, gates, facts, by_full, short, stats, by_id,
          moment, merged_tasks, since):
    """One role's row: its profiles, models, dispatches, money, gates and flags."""
    # Version 2 journal rows stamp `started_at`; the store's facts move with
    # `last_event_at`, of which `row_stamp` prefers the start.
    mine = [fact for fact in facts
            if _fact_role(fact) == name and in_window(row_stamp(fact), since)]
    finished = [row for row in dispatches if _is_finished(row)]
    minutes = [value for value in (_minutes(row) for row in finished)
               if value is not None]
    failed = [row for row in dispatches if _failed(row)]
    # One merged task counts once however many dispatches worked it.
    merged = len({row.get("task_key") for row in dispatches
                  if row.get("task_key") in merged_tasks})
    approved = sum(1 for row in gates if _approved(row))
    verdicts = {}
    for row in gates:
        verdict = _text(row.get("verdict"))
        if verdict:
            verdicts[verdict] = verdicts.get(verdict, 0) + 1
    tool_errors = _tool_errors_per_session(mine)
    # Requirement 1.5, `U`: the session stamps *and* the dispatches' starts - a
    # role with a dispatch and no session row (Kiro, a launcher without a
    # transcript) was used, and must not read as unused.
    stamps = [_stamp(row_stamp(row)) for row in mine] \
        + [_stamp(row_stamp(row)) for row in dispatches]
    last_used = _iso(max((stamp for stamp in stamps if stamp is not None), default=None))
    calls = _calls(mine, by_full, short, stats, by_id)
    models = _models(profiles, dispatches, mine)
    rub, credits = _money(dispatches)
    section = {"name": name, "profiles": profiles,
               "models": {"profile": models["profile"], "used": models["used"],
                          "all": models["all"]},
               "dispatches": len(dispatches), "failed": len(failed),
               "p50Minutes": round2(percentile(minutes, P50)) if minutes else None,
               "p90Minutes": round2(percentile(minutes, P90)) if minutes else None,
               "rub": rub, "credits": credits,
               "tasks": len({row.get("task_key") for row in dispatches
                             if row.get("task_key")}),
               "merged": merged,
               "gates": {"approved": approved, "total": len(gates),
                         "verdicts": dict(sorted(verdicts.items()))},
               "toolErrorsPerSession": tool_errors, "lastUsed": last_used,
               "calls": calls}
    flags, reasons = _flags(section, profiles, moment)
    section["flags"] = flags
    section["reasons"] = reasons
    return section


def _flags(section, profiles, moment):
    """The flags of requirement 1.5 and their reasons (`views/agents_flags`)."""
    return flags_view.flags_of(section, profiles, moment, WINDOW_DAYS)


def _models(profiles, dispatches, facts):
    """`profile` (the first profile's model), `used` and `all`, the model list.

    `profile` is the model the role's own profile declares - the first one, in
    the read's order; `used` is the model the role's last session ran; `all` is
    every model either source names, in first-seen order, without duplicates.
    """
    declared = [model for model in (_text(row.get("model")) for row in profiles) if model]
    seen = list(declared)
    for name in (fact.get("models") or [fact.get("model")] for fact in facts):
        for model in name:
            if isinstance(model, str) and model and model not in seen:
                seen.append(model)
    for row in dispatches:
        model = _text(row.get("model"))
        if model and model not in seen:
            seen.append(model)
    used = None
    for fact in sorted(facts, key=lambda item: item.get("last_event_at") or "",
                       reverse=True):
        used = _text(fact.get("model"))
        if used:
            break
    if used is None:
        used = seen[0] if seen else None
    return {"profile": declared[0] if declared else None, "used": used, "all": seen}


def _calls(facts, by_full, short, stats, dispatches_by_id):
    """Requirement 1.6 / design: one row per `(model, caller)`, empty with no facts.

    `failed` is the session's own dispatch failing by requirement 1.4's rule - the
    fact's `dispatch_id` joined to the journal's dispatch row - so a call that
    crashed its task is visible under the pair that made it. A fact with no
    dispatch (an interactive session) never counts as a failed call.
    """
    grouped, order = {}, []
    for fact in facts:
        model = _text(fact.get("model"))
        caller = caller_of(fact, by_full, short, stats)
        key = (model, caller)
        if key not in grouped:
            grouped[key] = {"model": model, "caller": caller, "calls": 0, "failed": 0,
                            "rub": 0.0, "credits": None, "priced": False}
            order.append(key)
        entry = grouped[key]
        entry["calls"] += 1
        cost = _number(fact.get("cost_rub"))
        if cost is not None:
            entry["rub"] = round4(entry["rub"] + cost)
            entry["priced"] = True
        row = dispatches_by_id.get(fact.get("dispatch_id"))
        if row is not None and _failed(row):
            entry["failed"] += 1
    out = []
    for key in order:
        entry = grouped[key]
        entry["rub"] = entry["rub"] if entry["priced"] else None
        del entry["priced"]
        out.append(entry)
    return out


def _tool_errors_per_session(facts):
    """`T`'s measure: tool errors over the sessions that measured at least one turn."""
    measured = [fact for fact in facts if fact.get("tool_errors") is not None]
    if not measured:
        return None
    errors = sum(_number(fact.get("tool_errors")) or 0 for fact in measured)
    return round2(1.0 * errors / len(measured))


def _money(dispatches):
    """`(rub, credits)` over the dispatches, each `None` when nothing measured one.

    Two of the three journal columns are sparsely filled (the ingest prices a
    dispatch only when it ran on a paid provider and recorded credits only for
    Kiro), so each is summed over the rows that carry one and is `null` - not
    `0` - when no row does: a zero would claim a measurement the journal lacks.
    """
    return (_summed(dispatches, "cost_rub"), _summed(dispatches, "credits"))


def _summed(rows, field):
    """The sum of `field` over `rows`, rounded, or `None` when no row carried one."""
    values = [value for value in (_number(row.get(field)) for row in rows)
              if value is not None]
    return round4(sum(values)) if values else None


def _is_finished(row):
    """A dispatch with a real finish: not `unknown`, not still running, both stamps."""
    return str(row.get("status") or "").lower() not in (UNKNOWN_STATUS, "running") \
        and parse_ts(row.get("started_at")) is not None \
        and parse_ts(row.get("finished_at")) is not None


def _failed(row):
    """Requirement 1.4: an explicit failure - a non-zero exit, or a failed status.

    `None != 0` is true in Python, so the exit test names `None` explicitly: a
    reconciled row with an empty `exit_code` is not a failure.
    """
    exit_code = _number(row.get("exit_code"))
    if exit_code is not None and exit_code != 0:
        return True
    return str(row.get("status") or "").strip().lower() in FAILED_STATUSES


def _minutes(row):
    """The real minutes of a finished dispatch start -> finish, or `None`."""
    started, finished = parse_ts(row.get("started_at")), parse_ts(row.get("finished_at"))
    if started is None or finished is None:
        return None
    return (finished - started).total_seconds() / 60.0


def _approved(row):
    """A gate whose verdict approves the work."""
    return str(row.get("verdict") or "").strip().upper() in ("APPROVED", "OK")


def _stamp(value):
    """A stamp as an aware UTC datetime, or `None`."""
    return parse_ts(value)


def _iso(moment):
    """An aware UTC datetime as the document's `Z` stamp, or `None`."""
    return moment.isoformat().replace("+00:00", "Z") if moment is not None else None


def _text(value):
    """A stripped non-empty string, or `None`."""
    return value.strip() or None if isinstance(value, str) else None


def _number(value):
    """A finite number, or `None` (a bool is not a number here)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)
