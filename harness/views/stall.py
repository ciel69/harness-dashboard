"""`views/stall.py` - `summary.stall`: how busy each repository was, and where it stood still.

`.opencode/specs/metrics-sections/design.md` («`summary.stall`») is the contract
and this module is the whole of it. Five rules, in the order the design writes
them:

1. **the interval** of a dispatch is `[started_at, finished_at]`. A row without
   `finished_at` - and a row `status='unknown'`, which the reconcile closed with
   an *estimated* `finished_at` - is capped at fifteen minutes from its start, so
   an estimate is never counted as hours of work (requirement 2.5);
2. **cut and merge**: every interval is cut to the window (`now` minus
   `windowDays`) and overlaps are merged **per repository** - two dispatches of
   two repositories running at once are one repository busy, not two;
3. **a gap** is a stretch of at least half an hour with no merged interval
   standing. Gaps sort by duration, longest first, and a tie is broken by the
   start it opened at, earliest first (requirement 2.3);
4. **`openTasks`** of a gap: the tasks that existed before it began and had not
   finished when it began - a key that shows no creation stamp and no close is
   the empty state, never a guess;
5. **`stuckRunning`**: a `running` dispatch older than six hours, and the age of
   the oldest one.

A repository is reported when its dispatches number three or more inside the
window (requirement 2.1). A dispatch row carries no repository of its own: its
`task_key` joins the journal's `tasks`, and the task's `repo` is the repository
the row belongs to. `spanHours` runs from the window's start to its end unless
the repository's own merged intervals push it further inside that window,
`busyHours` is the sum of the merged lengths, `idleHours` the difference, and
`busyPct` is busy over span.

No file and no table is opened here: requirement 2.7 keeps `harness.sources` out
of `views/`, so the `dispatches` the section is cut from and the `tasks` its gaps
are counted against (and its repositories read from) all arrive in the block's
own `journal` read, and this renderer only measures what it is handed.
"""
from __future__ import annotations

import datetime as dt

from harness.util.timeutil import parse_ts

# Requirement 2.1: the window the section reports over, in days.
WINDOW_DAYS = 7

# Requirement 2.1: a repository becomes a row of the section at this many
# dispatches in the window; fewer is a spot of work, not a slice of time.
MIN_DISPATCHES = 3

# Requirement 2.2: the shortest stretch with no work that is a gap at all.
GAP_MIN_HOURS = 0.5

# Requirement 2.2: the section publishes the five largest gaps of a repository.
TOP_GAPS = 5

# Requirement 2.5: how far a row with no real finish is counted as busy.
CAP_MINUTES = 15

# Requirement 2.4: a `running` row older than this is stuck.
STUCK_HOURS = 6

# The reconcile's estimate: a row it closed carries `finished_at` as a guess, so
# its length is capped exactly as a row with no finish at all (requirement 2.5).
UNKNOWN_STATUS = "unknown"

# The one status a dispatch still in flight carries.
RUNNING_STATUS = "running"

# The four endings a task can have, beside its close stamps.
CLOSED_WORDS = frozenset({"closed", "merged", "done"})


def build_block(snapshot, journal, now):
    """The `summary.stall` section: seven days ending at `now`, one row per repo.

    `journal` is the block's own `journal` read (`{"dispatches", "tasks", ...}`,
    the same rows `load_db_state` answers) - the dispatches are the busy time, the
    tasks are the population a gap is measured against and the table that names each
    dispatch's repository. `snapshot` is accepted for the signature the other two
    sections share (`agents.build_block`), and nothing on it is read: this section
    is the journal's own rows.
    """
    moment = _reference(now)
    since = moment - dt.timedelta(days=WINDOW_DAYS)
    state = journal or {}
    legs = _leg_index(state.get("tasks") or (), moment)
    stuck = _stuck(state.get("dispatches") or (), moment)
    windows = _repo_windows(state.get("dispatches") or (), state.get("tasks") or (),
                            since, moment)
    repos = []
    for name in sorted(windows, key=lambda value: (value.lower(), value)):
        rows, started = windows[name]
        if started < MIN_DISPATCHES:
            continue
        repos.append(_repo(name, rows, since, moment, legs))
    return {"windowDays": WINDOW_DAYS, "repos": repos, "stuckRunning": stuck}

def _reference(now):
    """`now` as an aware UTC datetime; the wall clock when it is `None`.

    The same reading `views/agents.py` gives its own clock: an ISO string is
    parsed as a stamp, a naive datetime is UTC, a `date` is its midnight.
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


def _repo_windows(dispatches, tasks, since, moment):
    """`{repo: (rows, started_inside)}`: the rows of the window, and how many began in it.

    A dispatch row carries no repository column: its `task_key` joins the
    journal's `tasks` table, and the task's `repo` is the repository it belonged
    to. A row whose task is unknown, or whose task names no repository, is not a
    repository row: the section is cut by repository, and a key-less row would
    have to be filed under one guessed for it.

    A row that starts inside the window is in; a row that started before it and
    is still running inside it is in too (its interval is cut to the window in
    `_merged`), so a long dispatch is not silently lost.

    The second half is requirement 2.1's sample, and it counts **only** the rows
    that started inside the window: a repository whose only rows in the list began
    before it has a window of the world but no dispatch *in* it, and is not the
    section's repository.
    """
    repos = {row.get("key"): _text(row.get("repo")) for row in tasks}
    out = {}
    for row in dispatches:
        started = parse_ts(row.get("started_at"))
        if started is None:
            continue
        repo = repos.get(row.get("task_key"))
        if not repo:
            continue
        ends = _end_of(row, started)
        if started > moment or ends <= since:
            continue
        rows, inside = out.setdefault(repo, ([], 0))
        rows.append(row)
        if started >= since:
            out[repo] = (rows, inside + 1)
    return out


def _end_of(row, started):
    """The interval's end for one dispatch row (requirement 2.5's fifteen minutes)."""
    status = str(row.get("status") or "").strip().lower()
    finished = parse_ts(row.get("finished_at"))
    if finished is None or status == UNKNOWN_STATUS:
        return started + dt.timedelta(minutes=CAP_MINUTES)
    return finished


def _intervals(row_list):
    """`[(start, end), ...]` for the dispatches, each already cut to the window.

    The cap is applied per row, before the window cut, so an estimate's thirty
    minutes are not stretched by the cut either.
    """
    out = []
    for row in row_list:
        started = parse_ts(row.get("started_at"))
        if started is None:
            continue
        end = _end_of(row, started)
        if end < started:
            end = started
        out.append((started, end))
    return out


def _merged(intervals, since, moment):
    """The intervals cut to `[since, moment]` and merged: no two overlap.

    A closed interval that starts exactly where another ends is one busy
    stretch: the boundary minute belongs to whichever writer arrived first and
    is never a gap of its own.
    """
    cut = []
    for started, finished in intervals:
        lo, hi = max(started, since), min(finished, moment)
        if hi > lo:
            cut.append((lo, hi))
    cut.sort()
    merged = []
    for lo, hi in cut:
        if merged and lo <= merged[-1][1]:
            if hi > merged[-1][1]:
                merged[-1] = (merged[-1][0], hi)
            continue
        merged.append((lo, hi))
    return merged


def _repo(name, rows, since, moment, legs):
    """One repository's row: its span, the busy part, the idle part and the gaps."""
    merged = _merged(_intervals(rows), since, moment)
    first = merged[0][0] if merged else since
    last = merged[-1][1] if merged else moment
    # The span the section reports runs over the repository's own activity inside
    # the window; a repository with no merged interval is the window itself.
    span_start, span_end = min(first, since), max(last, moment)
    span_hours = (span_end - span_start).total_seconds() / 3600.0
    busy_hours = sum((hi - lo).total_seconds() for lo, hi in merged) / 3600.0
    busy_hours = min(busy_hours, span_hours)
    idle_hours = max(span_hours - busy_hours, 0.0)
    return {
        "repo": name,
        "spanHours": _round2(span_hours),
        "busyHours": _round2(busy_hours),
        "idleHours": _round2(idle_hours),
        "busyPct": _round2(100.0 * busy_hours / span_hours) if span_hours else None,
        "gaps": _gaps(merged, span_start, span_end, legs),
    }


def _gaps(merged, span_start, span_end, legs):
    """The five largest gaps of a merged list, ties by start (requirements 2.2/2.3)."""
    holes = []
    cursor = span_start
    for lo, hi in merged:
        if lo > cursor:
            holes.append((cursor, lo))
        cursor = max(cursor, hi)
    if span_end > cursor:
        holes.append((cursor, span_end))
    measured = []
    for started, finished in holes:
        hours = (finished - started).total_seconds() / 3600.0
        if hours >= GAP_MIN_HOURS:
            measured.append((hours, started, finished))
    # Requirement 2.3: duration first, the start as the tie-break, both ascending.
    measured.sort(key=lambda item: (-item[0], item[1]))
    return [{"hours": _round2(hours), "from": _iso(started), "to": _iso(finished),
             "openTasks": _open_tasks(legs, started)}
            for hours, started, finished in measured[:TOP_GAPS]]


def _leg_index(tasks, moment):
    """`[(key, created, finished), ...]` for every task a gap may count.

    A task's creation is its `created_at`; its finish is `closed_at` when it
    carries one, else `merged_at`, else a closed word in its `status` (a closed
    row without a stamp finished by the status the journal wrote, and an active
    one is still open). `finished` is a datetime or `None` for a still-open task -
    never a guessed stamp. Only tasks created before `moment` are kept: a task
    created after the window closes cannot be open during a gap inside it.
    """
    out = []
    for row in tasks:
        key = _text(row.get("key"))
        if not key:
            continue
        created = parse_ts(row.get("created_at"))
        finished = parse_ts(row.get("closed_at")) or parse_ts(row.get("merged_at"))
        if finished is None and str(row.get("status") or "").strip().lower() in CLOSED_WORDS:
            # A status-only close has no stamp; the row is finished, so it is
            # never open. `moment` reads as "finished no later than now".
            finished = moment
        if created is not None and created > moment:
            continue
        out.append((key, created, finished))
    return out


def _open_tasks(legs, beginning):
    """Requirement 2.4: tasks that existed before `beginning` and were not finished.

    A task with no `created_at` at all predates the window by construction (the
    journal never learned when it started), so it counts as existing; a task with
    no finish is still open. A task whose creation is not before the gap's start
    did not exist then, and one finished at or before the start was not open.
    """
    count = 0
    for _key, created, finished in list(legs):
        if created is not None and created >= beginning:
            continue
        if finished is not None and finished <= beginning:
            continue
        count += 1
    return count


def _stuck(dispatches, moment):
    """Requirement 2.4: `{count, oldestHours}` for the running rows past six hours."""
    ages = []
    cutoff = dt.timedelta(hours=STUCK_HOURS)
    for row in dispatches:
        if str(row.get("status") or "").strip().lower() != RUNNING_STATUS:
            continue
        started = parse_ts(row.get("started_at"))
        if started is None:
            continue
        age = moment - started
        if age > cutoff:
            ages.append(age.total_seconds() / 3600.0)
    return {"count": len(ages),
            "oldestHours": _round2(max(ages)) if ages else 0.0}


def _round2(value):
    """A number to two decimals, `None` staying `None`."""
    return None if value is None else round(value, 2)


def _iso(moment):
    """An aware UTC datetime as the document's `Z` stamp."""
    return moment.isoformat().replace("+00:00", "Z") if moment is not None else None


def _text(value):
    """A stripped non-empty string, or `None`."""
    return value.strip() or None if isinstance(value, str) else None
