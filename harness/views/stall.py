"""`views/stall.py` - `summary.stall`: how busy each repository was, and where it stood still.

`.opencode/specs/metrics-sections/design.md` («`summary.stall`») is the contract
and this module is the whole of it. Five rules, in the order the design writes
them:

1. **the interval** of a dispatch is `[started_at, finished_at]`. A row without
   `finished_at` - and a row `status='unknown'`, which the reconcile closed with
   an *estimated* `finished_at` - ends at its start plus fifteen minutes, and a
   row that already carries a finish earlier than that ends at min(finished_at,
   started + 15 min): the cap is an upper bound, never a stretch of a short
   interval, so an estimate is never counted as hours of work (requirement 2.5);
2. **cut and merge**: every interval is cut to the window (`now` minus
   `windowDays`) and overlaps are merged **per repository** - two dispatches of
   two repositories running at once are one repository busy, not two;
3. **a gap** is a stretch of at least half an hour with no merged interval
   standing. Gaps sort by duration, longest first, and a tie is broken by the
   start it opened at, earliest first (requirement 2.3);
4. **`openTasks`** of a gap: the tasks that existed before it began and had not
   finished when it began. A task's finish is a real stamp only (`closed_at` else
   `merged_at`); a row closed by its own status alone (`closed`/`merged`/`done`)
   with no stamp is **closed** - its status is what closed it - so it is never
   open in any gap. A task with no finish stamp at all is open from its creation
   onward. A key that shows no creation stamp and no close is the empty state,
   never a guess. The tasks counted are the ones of the repository the section
   row belongs to (a task that names no repository is counted in no row);
5. **`stuckRunning`**: a `running` dispatch older than six hours, and the age of
   the oldest one.

A repository is reported when its dispatches number three or more inside the
window (requirement 2.1). A dispatch row carries no repository of its own: its
`task_key` joins the journal's `tasks`, and the task's `repo` is the repository
the row belongs to. `spanHours` runs from the repository's own first merged
interval to its own last one inside the window, and is the whole window only for
a repository whose first interval opens at the window's start or whose last one
closes at the window's end; `busyHours` is the sum of the merged lengths,
`idleHours` the difference, and `busyPct` is busy over span.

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

# The finish a task closed by its status alone carries: it has no moment of its
# own, so it reads as finished before any window can open - the epoch is earlier
# than every gap the section can measure, which is exactly "closed, never open".
CLOSED_AT_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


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
    tasks = state.get("tasks") or ()
    stuck = _stuck(state.get("dispatches") or (), moment)
    windows = _repo_windows(state.get("dispatches") or (), tasks, since, moment)
    repos = []
    for name in sorted(windows, key=lambda value: (value.lower(), value)):
        rows, started = windows[name]
        if started < MIN_DISPATCHES:
            continue
        legs = _leg_index(_repo_tasks(tasks, name), moment)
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


def _repo_tasks(tasks, name):
    """The task rows whose `repo` is `name`: the population this row's gaps count.

    Rule 2 keeps repositories apart, so their task queues are apart too: a row
    of `cinderhold` never reports `harness-dashboard`'s open tasks. A task that
    names no repository (or a blank one) belongs to none of them and is counted
    in no row, rather than guessed into one.
    """
    return [row for row in tasks
            if _text(row.get("repo")) is not None
            and _text(row.get("repo")).lower() == name.lower()]


def _end_of(row, started):
    """The interval's end for one dispatch row (requirement 2.5's fifteen minutes).

    A row with no `finished_at`, and a row `status='unknown'` whose finish is the
    reconcile's estimate, is capped at fifteen minutes from its start. The cap is
    a bound, not a floor: an `unknown` row whose own estimate ends earlier than
    that (or a real finish that does) ends at `min(finished_at, started + 15 min)`,
    so a short row is never stretched to the cap.
    """
    status = str(row.get("status") or "").strip().lower()
    finished = parse_ts(row.get("finished_at"))
    cap = started + dt.timedelta(minutes=CAP_MINUTES)
    if finished is None or status == UNKNOWN_STATUS:
        return min(finished, cap) if finished is not None else cap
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
    # The span the section reports is the repository's own activity inside the
    # window: from its first merged interval to its last one. Only a repository
    # with no merged interval (its rows were all cut away) is the window itself.
    span_start = merged[0][0] if merged else since
    span_end = merged[-1][1] if merged else moment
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

    A task's creation is its `created_at`; its finish is a real stamp - `closed_at`
    when it carries one, else `merged_at`. A row closed by its own status alone
    (a `closed`/`merged`/`done` word with no stamp) has no moment of its own: the
    status is what closed it, so it is finished for every gap and counts as open
    in none (`finished` is `CLOSED_AT_EPOCH`, earlier than any gap can be). A row
    that is neither stamped nor closed is still open: `finished` is `None` - never
    a guessed stamp. Only tasks created before `moment` are kept: a task created
    after the window closes cannot be open during a gap inside it.
    """
    out = []
    for row in tasks:
        key = _text(row.get("key"))
        if not key:
            continue
        created = parse_ts(row.get("created_at"))
        finished = parse_ts(row.get("closed_at")) or parse_ts(row.get("merged_at"))
        if finished is None and str(row.get("status") or "").strip().lower() in CLOSED_WORDS:
            # A status-only close: the row is finished and is open in no gap. It
            # carries no real moment, so the epoch stands in and is never later
            # than a stamp would have been.
            finished = CLOSED_AT_EPOCH
        if created is not None and created > moment:
            continue
        out.append((key, created, finished))
    return out


def _open_tasks(legs, beginning):
    """Requirement 2.4: tasks that existed before `beginning` and were not finished.

    A task with no `created_at` at all predates the window by construction (the
    journal never learned when it started), so it counts as existing. A task with
    no finish stamp is still open; a status-only close already carries
    `CLOSED_AT_EPOCH` as its finish and so is closed in every gap. A task whose
    creation is not before the gap's start did not exist then, and one finished at
    or before the start was not open - a task that closes inside the gap was.
    """
    count = 0
    for _key, created, finished in legs:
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
