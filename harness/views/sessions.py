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

# The liveness vocabulary the brief fixed for this task (requirement 1.6).
LIVENESS = ("live", "stale", "unknown")

# The one row the catalog sessions get, so they are a line of their own and not
# a gap in the repository list: a session outside every project directory has a
# `repo` of `None` (1.3), and the view names that row rather than dropping it.
CATALOG_LABEL = "(catalog)"


def build_sessions_block(session_facts):
    """The `summary.sessions` block: counts by origin, the live/stale split, the catalog.

    `session_facts` is `{"sessions": [...], "warnings": [...]}` from the source.
    A missing or empty read is an honest empty block (`count: 0`), never an
    error: a store that vanished is a state the source already names in
    `warnings`, and this block is what the page draws either way.
    """
    rows = (session_facts or {}).get("sessions") or []
    by_origin = {origin: 0 for origin in ORIGINS}
    liveness = {state: 0 for state in LIVENESS}
    capability = {}
    repos = {}
    catalog = None
    for row in rows:
        origin = row.get("origin")
        by_origin[origin] = by_origin.get(origin, 0) + 1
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
        "liveness": liveness,
        "capability": capability,
        "byRepo": by_repo,
        "catalog": catalog,
        "warnings": list((session_facts or {}).get("warnings") or []),
    }


def _count_row(bucket, row):
    """One more session in `bucket`, with its liveness if the bucket tracks it."""
    bucket["sessions"] += 1
    state = row.get("liveness")
    if state in ("live", "stale") and state in bucket:
        bucket[state] += 1
