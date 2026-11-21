"""Properties 11-18 of `summary.activity`: the activity year.

The rows sit inside and on both edges of the year, plus one older than `from` and
one newer than `to`; the window is the same four fixed days the day properties
use, so the year and the 14-day window are built around one reference day.
"""
import datetime as dt

from harness.selftest.support import build_overhead, build_summary
from harness.views.activity import build_activity_year


def check_year(data, report, close):
    """Properties 11-18: the year's 371 days and its agreement with the window."""
    pricing = data["pricing"]
    today = data["today"]
    task = data["task"]
    session = data["session"]

    rows18 = [task("p11/in", "2026-11-18", 1.0, model="plusvibe/x", outcome="merged"),
              task("p11/old", "2025-01-05", 1.0, model="plusvibe/x", outcome="merged"),
              task("p11/new", "2027-01-05", 1.0, model="plusvibe/x", outcome="merged")]
    overhead18 = [session("p11/s1", "2026-11-18", 4.0, "routerai", "RUB", requests=7),
                  session("p11/s2", "2026-11-16", 2.0, "routerai", "RUB", requests=3)]
    year18 = build_activity_year(rows18, overhead18, pricing, True, today)
    year_dates = [item["date"] for item in year18["days"]]
    by_date = {item["date"]: item for item in year18["days"]}

    # Property 11: every date is exactly one day after the previous one.
    continuous = all(dt.date.fromisoformat(year_dates[index])
                     - dt.date.fromisoformat(year_dates[index - 1]) == dt.timedelta(days=1)
                     for index in range(1, len(year_dates)))
    report(continuous, "property-11",
           "%d dates, each exactly one day after the previous one" % len(year_dates))

    # Property 12: 371 cells and the first date is a Monday.
    monday = dt.date.fromisoformat(year_dates[0]).weekday() == 0
    report(len(year_dates) == 371 and monday, "property-12",
           "days.length %d == 371, first date %s is a Monday: %s" % (
               len(year_dates), year_dates[0], monday))

    # Property 13: activeDays counts days with actions, totalActions sums them.
    expect_active = sum(1 for item in year18["days"] if item["actions"] > 0)
    expect_total = sum(item["actions"] for item in year18["days"])
    report(year18["activeDays"] == expect_active
           and year18["totalActions"] == expect_total and expect_active > 0,
           "property-13",
           "activeDays %d == %d days with actions; totalActions %d == sum %d" % (
               year18["activeDays"], expect_active, year18["totalActions"], expect_total))

    # Property 14: the two maxima are the maxima of their fields.
    expect_max_actions = max(item["actions"] for item in year18["days"])
    measured_spend = [item["spendRub"] for item in year18["days"]
                      if item.get("measured") and item["spendRub"] is not None]
    expect_max_spend = max(measured_spend) if measured_spend else None
    report(year18["maxActions"] == expect_max_actions
           and close(year18["maxSpendRub"], expect_max_spend), "property-14",
           "maxActions %d == max %d; maxSpendRub %s == max measured day %s" % (
               year18["maxActions"], expect_max_actions, year18["maxSpendRub"],
               expect_max_spend))

    # Property 15: a day with no rows is present, with zero actions and no money.
    empty18 = by_date.get("2026-06-01") or {}
    report(bool(empty18) and empty18.get("actions") == 0 and empty18.get("spendRub") is None
           and empty18.get("measured") is False and empty18.get("topRepos") == [],
           "property-15",
           "2026-06-01 present: actions %s, spendRub %s, measured %s" % (
               empty18.get("actions"), empty18.get("spendRub"), empty18.get("measured")))

    # Property 16: a row older than `from` and one newer than `to` are excluded.
    inside = (year18["from"] <= "2026-11-18" <= year18["to"])
    report(inside and "2025-01-05" not in by_date and "2027-01-05" not in by_date
           and "2026-11-18" in by_date, "property-16",
           "year %s..%s keeps 2026-11-18, drops 2025-01-05 and 2027-01-05" % (
               year18["from"], year18["to"]))

    # Property 17: the year prices a day exactly as the 14-day window does. Both
    # are built around the same reference day, so every window day is in the year.
    summary17 = build_summary(rows18, [], [], [], build_overhead(overhead18, rows18, []),
                              [], pricing=pricing, overhead_rows=overhead18)
    window_spend = {item["date"]: item for item in summary17["spend"]["days"]}
    reference17 = summary17["days"][-1]["start"] if summary17["days"] else today
    year17 = build_activity_year(rows18, overhead18, pricing, True, reference17)
    year_by_date = {item["date"]: item for item in year17["days"]}
    shared, mismatched17 = 0, []
    for day, window_entry in window_spend.items():
        year_entry = year_by_date.get(day)
        if year_entry is None:
            continue
        shared += 1
        expect_rub = window_entry["totalRub"] if window_entry["measured"] else None
        if not (close(year_entry["spendRub"], expect_rub)
                and year_entry["measured"] == bool(window_entry["measured"])):
            mismatched17.append(day)
    report(shared == len(window_spend) and not mismatched17, "property-17",
           "%d/%d shared day(s): year spendRub/measured equal the 14-day totalRub within "
           "0.01%s" % (shared, len(window_spend),
                       "" if not mismatched17 else "; differs: " + ", ".join(mismatched17)))

    # Property 18: the window lists stay 14 long after the year is built.
    report(len(summary17["spend"]["days"]) == 14
           and len(summary17["activity"]["days"]) == 14
           and len(summary17["activity"]["year"]["days"]) == 371, "property-18",
           "spend.days %d, activity.days %d, activity.year.days %d" % (
               len(summary17["spend"]["days"]), len(summary17["activity"]["days"]),
               len(summary17["activity"]["year"]["days"])))
