"""`views/activity.py` - `summary.activity`, the 14-day window and the year.

The carrier kept two counters here, `build_activity` for the window and
`build_activity_year` for the calendar, each walking the same rows and the same
overhead sessions. W3b1 moves both verbatim and gives them one entry point,
`build_activity_block(snapshot, spend, dates, now)`, which returns the
`activity` slice of the summary: the window's days, its range, and `year` under
its own key, exactly as the carrier assembled it.

`spend` and `dates` stay explicit because the window is one definition shared
with `spend` and the 14 `summary.days` buckets - a second window here would be
the drift this module exists to prevent. Nothing here reads a source or a
file: `Snapshot` is the input, and only `views/state.py` may read one.
"""
from __future__ import annotations

import datetime as dt

from harness.domain.credits import pricing_day, row_credit_day
from harness.util.numbers import round4
# The year prices its own dates with the very same daily builder the window
# uses - one definition of a day's rubles, never a second one.
from harness.views.spend_days import build_spend


YEAR_CELLS = 371  # 53 weeks of 7 days: a year counted as whole calendar weeks


def build_activity(rows, overhead, spend, dates):
    """`summary.activity`: what happened on each day of the same window.

    Counters are read off the actual rows - no extrapolation - and a day
    without sessions reports `requests: null`, because the absence of a session
    is not a measurement of zero requests. `spendRub` is copied from the spend
    day and only when that day is `measured`.
    """
    spend_day = {entry["date"]: entry for entry in spend.get("days") or []}

    dispatches, sessions, credits = {}, {}, {}
    for row in rows:
        day = row_credit_day(row)
        if not day:
            continue
        bucket = dispatches.setdefault(day, {"dispatches": 0, "merged": 0, "gates": 0,
                                             "fixRounds": 0, "repos": {}})
        bucket["dispatches"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        bucket["gates"] += int(row.get("gateRounds") or 0) + int(row.get("deepGates") or 0)
        bucket["fixRounds"] += int(row.get("fixRounds") or 0)
        repo = row.get("repo")
        if repo:
            bucket["repos"][repo] = bucket["repos"].get(repo, 0) + 1
        if row.get("credits") is not None:
            credits[day] = credits.get(day, 0.0) + row["credits"]

    for row in overhead or ():
        day = pricing_day(row.get("at"))
        if not day:
            continue
        if row.get("kind") == "session":
            bucket = sessions.setdefault(day, {"sessions": 0, "requests": 0,
                                               "repos": {}})
            bucket["sessions"] += 1
            bucket["requests"] += int(row.get("requests") or 0)
            repo = row.get("repo")
            if repo:
                bucket["repos"][repo] = bucket["repos"].get(repo, 0) + 1
        elif row.get("kind") == "kiro" and row.get("credits"):
            credits[day] = credits.get(day, 0.0) + row["credits"]

    days, max_actions, max_spend = [], 0, None
    for day in dates:
        counts = dispatches.get(day) or {"dispatches": 0, "merged": 0, "gates": 0,
                                         "fixRounds": 0, "repos": {}}
        session = sessions.get(day)
        repos = dict(counts["repos"])
        if session:
            for repo, count in session["repos"].items():
                repos[repo] = repos.get(repo, 0) + count
        top = [repo for repo, _count in sorted(repos.items(), key=lambda item: (-item[1],
                                                                               item[0]))[:3]]
        spend_entry = spend_day.get(day) or {}
        spend_rub = spend_entry.get("totalRub") if spend_entry.get("measured") else None
        actions = counts["dispatches"] + (session["sessions"] if session else 0) + counts["merged"]
        max_actions = max(max_actions, actions)
        if spend_rub is not None:
            max_spend = spend_rub if max_spend is None else max(max_spend, spend_rub)
        days.append({
            "date": day,
            "dispatches": counts["dispatches"],
            "merged": counts["merged"],
            "sessions": session["sessions"] if session else 0,
            "requests": session["requests"] if session else None,
            "gates": counts["gates"],
            "fixRounds": counts["fixRounds"],
            "credits": round4(credits[day]) if day in credits else None,
            "spendRub": spend_rub,
            "topRepos": top,
        })

    return {"days": days,
            "range": {"from": days[0]["date"] if days else None,
                      "to": days[-1]["date"] if days else None,
                      "days": len(days), "maxActions": max_actions,
                      "maxSpendRub": round4(max_spend)}}


def year_window(today, last_row_day=None):
    """(from, to) of the activity year: whole weeks, ending no earlier than today.

    `to` is today (UTC) or the last row's day when that is newer, so a log the
    clock has run past is never cut short. `from` is the Monday of the week that
    contains `to - 364 days`; since 364 is a whole number of weeks, that Monday
    is also 364 days before the Sunday of `to`'s week, and the two ends always
    span exactly 53 weeks - asserted here instead of padding the tail.
    """
    end = today if isinstance(today, dt.date) else dt.date.fromisoformat(str(today))
    if last_row_day:
        row_day = (last_row_day if isinstance(last_row_day, dt.date)
                   else dt.date.fromisoformat(str(last_row_day)))
        end = max(end, row_day)
    start = end - dt.timedelta(days=364)
    start -= dt.timedelta(days=start.weekday())
    last = end + dt.timedelta(days=6 - end.weekday())
    span = last.toordinal() - start.toordinal() + 1
    assert span == YEAR_CELLS, "activity year must be %d days, got %d" % (YEAR_CELLS, span)
    return start.isoformat(), end.isoformat()


def build_activity_year(rows, overhead, pricing, valuation_ok, today, last_row_day=None):
    """`summary.activity.year`: every day of the year, not only the window's 14.

    Counters come from the same rows `build_activity` reads and money from the
    one `build_spend` call, run over the year's own date list. `build_spend` is a
    pure function of rows and date, so a day's rubles do not depend on the window
    it was computed in: the year and the fortnight agree to the kopeck on the days
    they share. A date with no rows is present with zero actions and no money.
    """
    start, end = year_window(today, last_row_day)
    first = dt.date.fromisoformat(start)
    # 364 is 52 whole weeks, so `from` is the Monday of `to`'s week minus 52 weeks
    # and the Sunday of `to`'s week is exactly `from + 370`: 371 dates, no padding.
    dates = [(first + dt.timedelta(days=offset)).isoformat() for offset in range(YEAR_CELLS)]
    assert len(dates) == YEAR_CELLS and dates[0] == start

    spend = build_spend(rows, overhead, pricing, valuation_ok, dates)
    money = {entry["date"]: entry for entry in spend["days"]}

    dispatches, sessions, credits = {}, {}, {}
    for row in rows or ():
        day = row_credit_day(row)
        if not day:
            continue
        bucket = dispatches.setdefault(day, {"dispatches": 0, "merged": 0, "gates": 0,
                                             "fixRounds": 0, "repos": {}})
        bucket["dispatches"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        bucket["gates"] += int(row.get("gateRounds") or 0) + int(row.get("deepGates") or 0)
        bucket["fixRounds"] += int(row.get("fixRounds") or 0)
        repo = row.get("repo")
        if repo:
            bucket["repos"][repo] = bucket["repos"].get(repo, 0) + 1
        if row.get("credits") is not None:
            credits[day] = credits.get(day, 0.0) + row["credits"]

    for row in overhead or ():
        day = pricing_day(row.get("at"))
        if not day:
            continue
        if row.get("kind") == "session":
            bucket = sessions.setdefault(day, {"sessions": 0, "requests": 0, "repos": {}})
            bucket["sessions"] += 1
            bucket["requests"] += int(row.get("requests") or 0)
            repo = row.get("repo")
            if repo:
                bucket["repos"][repo] = bucket["repos"].get(repo, 0) + 1
        elif row.get("kind") == "kiro" and row.get("credits"):
            credits[day] = credits.get(day, 0.0) + row["credits"]

    days, active_days, total_actions, max_actions, max_spend = [], 0, 0, 0, None
    for day in dates:
        counts = dispatches.get(day) or {"dispatches": 0, "merged": 0, "gates": 0,
                                         "fixRounds": 0, "repos": {}}
        session = sessions.get(day)
        repos = dict(counts["repos"])
        if session:
            for repo, count in session["repos"].items():
                repos[repo] = repos.get(repo, 0) + count
        top = [repo for repo, _count in sorted(repos.items(), key=lambda item: (-item[1],
                                                                               item[0]))[:3]]
        entry = money.get(day) or {}
        spend_rub = entry.get("totalRub") if entry.get("measured") else None
        actions = counts["dispatches"] + (session["sessions"] if session else 0) + counts["merged"]
        active_days += 1 if actions > 0 else 0
        total_actions += actions
        max_actions = max(max_actions, actions)
        if spend_rub is not None:
            max_spend = spend_rub if max_spend is None else max(max_spend, spend_rub)
        days.append({
            "date": day,
            "actions": actions,
            "dispatches": counts["dispatches"],
            "merged": counts["merged"],
            "sessions": session["sessions"] if session else 0,
            "requests": session["requests"] if session else None,
            "gates": counts["gates"],
            "fixRounds": counts["fixRounds"],
            "credits": round4(credits[day]) if day in credits else None,
            "spendRub": spend_rub,
            "measured": bool(entry.get("measured")),
            "topRepos": top,
        })

    return {"from": start, "to": end, "days": days,
            "activeDays": active_days, "totalActions": total_actions,
            "maxActions": max_actions, "maxSpendRub": round4(max_spend)}


# --------------------------------------------------------------------------- #
# summary
# --------------------------------------------------------------------------- #


def build_activity_block(snapshot, spend, dates, now, rows=None):
    """`summary.activity` for a `Snapshot`: the window, then `year` inside it.

    Both halves read the same rows and the same overhead sessions, so the two
    can never disagree about a day they share: `build_activity` counts the
    window's dates, `build_activity_year` counts the year's own and prices it
    with its own `build_spend` call. `rows` is what `build_state` assembled for
    the lifecycle (the journal's rows, carrying their claims) and defaults to the
    snapshot's ledger - the same list the payload's bucket series counts.
    """
    rows = snapshot.ledger if rows is None else rows
    overhead_rows = snapshot.overhead or ()
    activity = build_activity(rows, overhead_rows, spend, dates)
    # The calendar reads a year of the same rows while the chart keeps the
    # window; the year owns its own date list and its own `build_spend` call.
    activity["year"] = build_activity_year(
        rows, overhead_rows, snapshot.pricing, snapshot.pricing is not None,
        now.date(), last_row_day(rows))
    return activity


def last_row_day(rows):
    """The newest `createdAtParsed` day among the rows, or None.

    The carrier took it from the `days_seen` list it built in `build_summary`;
    it is the last day a row was created, so a log the clock has run past is
    never cut short by the year window.
    """
    stamps = [row.get("createdAtParsed") for row in rows
              if row.get("createdAtParsed")]
    days = sorted({stamp[:10] for stamp in stamps})
    return days[-1] if days else None
