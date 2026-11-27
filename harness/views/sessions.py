"""`views/sessions.py` - the `summary.sessions` block (telemetry-plane 1).

The session fact is one row per session (`sources/sessions.read_session_facts`);
this module renders it into the small block the board reads now. The screen is
task 10's work, so nothing here is a table: the block answers three questions a
reader has today - how many sessions there are and of what origin, whether they
are `live` or `stale`, and how many sit in the catalog (outside any project)
rather than in a named repository.

Requirement 2.7 of `backend-structure` keeps `harness.sources` out of every
module of `views/` but `views/state.py`, so this renderer takes the facts as a
plain dict off the `Snapshot` and imports nothing from the sources layer. The
origin vocabulary is re-stated here because it is the shape the block prints,
and the block must print all five keys even when a run happens to produce none
of one - a missing origin key reads as "not asked" instead of "zero".
"""
from __future__ import annotations

# Requirement 1.1: the five origins, in the order the block lists them. The
# source owns the set a fact may carry; the block owns the order it prints, so
# a new origin shows up here too, and a run that produces none of one still
# prints its zero instead of dropping the key.
ORIGINS = ("dispatch", "interactive", "automation", "subagent", "probe")

# metrics-caller 2.1: the callers every run prints, even at zero (design, "Форма" -
# "Нулевые `automation`/`probe`/`unknown` остаются в блоке всегда"). These three are
# origins that are their own caller (or the resolver's fallback), so a run with none
# of one still answers `0` rather than leaving a consumer to guess the key. `owner`
# is not here: it is printed when it is a caller of the run, never invented.
ALWAYS_CALLERS = ("automation", "probe", "unknown")

# The rank a caller's key takes in `byCaller`, so the block prints its callers in
# the `ORIGINS` order (design, "Форма") and not in the order the rows happened to
# arrive: an owner first, the `owner (via ...)` subagent rows next, then dispatch
# and its `(role call)`s, then the two that are their own caller, then `unknown`
# last. A caller the table does not name sorts after every named one,
# alphabetically, so two runs with the same rows print byte-identical keys.
CALLER_ORDER = ("owner", "owner (via ", "conductor (", "conductor", "automation",
                "probe", "unknown")

# The liveness vocabulary the brief fixed for this task (requirement 1.6).
LIVENESS = ("live", "stale", "unknown")

# The one row the catalog sessions get, so they are a line of their own and not
# a gap in the repository list: a session outside every project directory has a
# `repo` of `None` (1.3), and the view names that row rather than dropping it.
CATALOG_LABEL = "(catalog)"


def build_sessions_block(session_facts, journal_rows=None):
    """The `summary.sessions` block: counts by origin, the live/stale split, the catalog.

    `session_facts` is `{"sessions": [...], "warnings": [...]}` from the source;
    `journal_rows` is the journal's own `sessions` table read (`journalSessions`
    label) - it is what lets a runtime outside the store (Kiro) resolve as a
    parent, and it never adds a row of its own to `count`, which is the store's
    session total. Both default to the empty read, so a caller passing only the
    facts renders exactly as before plus the two additive keys.
    """
    rows = (session_facts or {}).get("sessions") or []
    by_origin = {origin: 0 for origin in ORIGINS}
    liveness = {state: 0 for state in LIVENESS}
    capability = {}
    repos = {}
    catalog = None
    by_full, short = _index(rows, (journal_rows or {}).get("sessions") or [])
    stats = {"missing": 0, "ambiguous": 0}
    callers = {}
    for row in rows:
        origin = row.get("origin")
        by_origin[origin] = by_origin.get(origin, 0) + 1
        caller = caller_of(row, by_full, short, stats)
        callers[caller] = callers.get(caller, 0) + 1
        state = row.get("liveness")
        liveness[state] = liveness.get(state, 0) + 1
        cap = row.get("capability")
        capability[cap] = capability.get(cap, 0) + 1
        repo = row.get("repo")
        if repo is None:
            catalog = catalog or {"repo": None, "label": CATALOG_LABEL,
                                  "sessions": 0, "live": 0, "stale": 0}
            _count_row(catalog, row)
            continue
        bucket = repos.get(repo)
        if bucket is None:
            bucket = repos[repo] = {"repo": repo, "sessions": 0, "live": 0, "stale": 0}
        _count_row(bucket, row)
    catalog = catalog or {"repo": None, "label": CATALOG_LABEL,
                          "sessions": 0, "live": 0, "stale": 0}
    by_repo = [repos[name] for name in sorted(repos)]
    by_repo.append(catalog)
    return {
        "count": len(rows),
        "byOrigin": by_origin,
        # metrics-caller 2.1/2.2: additive beside `byOrigin`, whose value is not
        # recomputed. Every `ORIGINS` caller is present (the two that are their
        # own caller and `unknown` even at zero), and the sum of `byCaller` is
        # `count` - each row names exactly one caller, so no row can be double
        # counted and none can be dropped.
        "byCaller": _caller_block(callers),
        "callerStats": stats,
        "liveness": liveness,
        "capability": capability,
        "byRepo": by_repo,
        "catalog": catalog,
        "warnings": list((session_facts or {}).get("warnings") or []),
    }


def _short_of(session_id):
    """`opencode:ses_x` -> `ses_x`; an id with no runtime prefix is itself."""
    if not isinstance(session_id, str):
        return session_id
    return session_id.split(":", 1)[1] if ":" in session_id else session_id


def _index(facts, journal_rows):
    """`(by_full, short)` from the design: `"<runtime>:<id>" | "<id>" -> (agent, origin)`.

    The facts of this read are indexed first and a journal row only fills a
    key the facts do not already own (`setdefault`): the store is the richer
    read, and the journal is there for the runtime it cannot see (Kiro), whose
    row is the only place its agent and origin live. `short` maps an id with
    its runtime prefix stripped to the set of full ids it stands for, so a
    parent given in short form still resolves while a collision stays visible.
    """
    by_full, short = {}, {}
    for fact in facts:
        key = fact.get("id")
        if not key:
            continue
        by_full[key] = (fact.get("agent"), fact.get("origin"))
        short.setdefault(_short_of(key), set()).add(key)
    for row in journal_rows:
        key = row.get("id")
        if not key:
            continue
        by_full.setdefault(key, (row.get("agent"), row.get("origin")))
    return by_full, short


def resolve_parent(raw, by_full, short, stats):
    """The parent `(agent, origin)` of a raw id, or `None`; counts into `stats`.

    A full id always wins; a short id resolves only when exactly one full id
    stands behind it (more is `ambiguous`, "take the first" is never allowed);
    no candidate at all is `missing`. A `None`/empty raw is a session with no
    parent and counts as `missing`, exactly as the design writes `if not raw`.
    """
    if not raw:
        stats["missing"] += 1
        return None
    if raw in by_full:
        return by_full[raw]
    candidates = short.get(raw) or set()
    if len(candidates) > 1:
        stats["ambiguous"] += 1
        return None
    if not candidates:
        stats["missing"] += 1
        return None
    return by_full[next(iter(candidates))]


def caller_of(fact, by_full, short, stats):
    """The caller a session's fact names (design, "Резолв").

    `interactive` is the owner, `dispatch` the conductor, `automation`/`probe`
    are themselves; a `subagent` names the agent that spawned it - `owner (via
    <agent>)` when the parent was interactive, else `<agent> (role call)`. A
    parent that does not resolve, or one whose `agent` is `None`, is `unknown`
    and never `None (role call)`.
    """
    origin = fact.get("origin")
    if origin == "interactive":
        return "owner"
    if origin == "dispatch":
        return "conductor"
    if origin == "subagent":
        parent = resolve_parent(fact.get("parent_session_id"), by_full, short, stats)
        if not parent or not parent[0]:
            return "unknown"
        template = "owner (via %s)" if parent[1] == "interactive" else "%s (role call)"
        return template % parent[0]
    if origin in ("automation", "probe"):
        return origin
    return "unknown"


def _caller_block(callers):
    """`byCaller` in the `ORIGINS` order, every always-printed caller present.

    A caller name is a string, not a row, so the order cannot come from
    `ORIGINS` directly; `CALLER_ORDER` ranks the names the resolver prints -
    owner, the `owner (via ...)` rows, dispatch and its role calls, the two that
    are their own caller, then `unknown` last - so two runs with the same
    sessions print the same key order.
    """
    out = dict(callers)
    for name in ALWAYS_CALLERS:
        out.setdefault(name, 0)
    return {name: out[name] for name in _ordered(out)}


def _ordered(callers):
    """The `byCaller` keys in the block's order: `CALLER_ORDER`, then alphabetical."""
    def rank(name):
        for position, prefix in enumerate(CALLER_ORDER):
            if name == prefix or (prefix.endswith(" ") and name.startswith(prefix)):
                return (position, name)
        return (len(CALLER_ORDER), name)
    return sorted(callers, key=rank)


def _count_row(bucket, row):
    """One more session in `bucket`, with its liveness if the bucket tracks it."""
    bucket["sessions"] += 1
    state = row.get("liveness")
    if state in ("live", "stale") and state in bucket:
        bucket[state] += 1
