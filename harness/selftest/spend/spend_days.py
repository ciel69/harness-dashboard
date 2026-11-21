"""Properties 1-10b of `summary.spend`: the day totals and the shared dates.

Each property is one line. The window is the fixture's four fixed days, so `now`
is the last of them and nothing here reads the real clock.
"""
import datetime as dt

from harness.domain.credits import rate_at
from harness.selftest.support import build_overhead, build_summary, _sum_known  # noqa: F401
from harness.views.spend_days import build_spend


def check_days(data, report, close):
    """Properties 1-10b: the account total, the invoice, the estimate and dates."""
    pricing = data["pricing"]
    fx = data["fx"]
    no_subs = data["no_subs"]
    today = data["today"]
    dates = data["dates"]
    task = data["task"]
    session = data["session"]

    # Property 1: the account total is the sum of the known day totals.
    rows = [task("p1/a", "2026-11-17", 10.0, 1.0, model="plusvibe/x"),
            task("p1/b", "2026-11-18", 0.0, 2.0, credits=5.0, model="claude-sonnet-4.5")]
    overhead = [session("p1/s", "2026-11-18", 3.0, "routerai", "RUB")]
    spend = build_spend(rows, overhead, pricing, True, dates)
    summed = sum(item["totalRub"] for item in spend["days"] if item["totalRub"] is not None)
    report(close(spend["totalRub"], summed) and spend["totalRub"] is not None, "property-01",
           "totalRub %.4f == sum(days[].totalRub) %.4f over %d day(s)" % (
               spend["totalRub"] or 0.0, summed, spend["range"]["measuredDays"]))

    # Property 2: a day with neither rows nor a subscription stays unknown.
    empty = [item for item in build_spend([], [], no_subs, True, dates)["days"]
             if item["date"] == "2026-11-16"][0]
    report(empty["totalRub"] is None and empty["measured"] is False
           and empty["rub"] is None and empty["estimated"] is False, "property-02",
           "no rows, no subscription -> totalRub null, measured false, rub null (never 0)")

    # Property 3: the invoice replaces the PlusVibe rows, RouterAI is added to it.
    rows3 = [task("p3/a", "2026-11-18", 0.0, 40.0, model="plusvibe/x")]
    overhead3 = [{"key": "p3/res", "kind": "residual", "at": "2026-11-18",
                  "providerTotalRub": 100.0},
                 session("p3/pv", "2026-11-18", 300.0, "plusvibe", "RUB"),
                 session("p3/ra", "2026-11-18", 50.0, "routerai", "RUB")]
    day3 = [item for item in build_spend(rows3, overhead3, no_subs, True, dates)["days"]
            if item["date"] == "2026-11-18"][0]
    report(close(day3["rub"], 190.0) and day3["basis"] == "provider", "property-03",
           "residual 100 over PlusVibe rows 300 + RouterAI 50 + task 40 -> rub %.2f, basis %s" % (
               day3["rub"] or 0.0, day3["basis"]))
    rows3b = [task("p3/b", "2026-11-18", 0.0, 40.0, model="plusvibe/x")]
    day3b = [item for item in build_spend(rows3b, overhead3[1:], no_subs, True, dates)["days"]
             if item["date"] == "2026-11-18"][0]
    report(close(day3b["rub"], 390.0) and day3b["basis"] == "rows", "property-03b",
           "no invoice -> rub %.2f = rows 300 + 50 + 40, basis %s" % (
               day3b["rub"] or 0.0, day3b["basis"]))

    # Property 4: a Kiro row's gates are rubles and its credits are counted once.
    rows4 = [task("p4/a", "2026-11-18", 0.0, 3.52, credits=7.258,
                  model="claude-sonnet-4.5")]
    day4 = [item for item in build_spend(rows4, [], no_subs, True, dates)["days"]
            if item["date"] == "2026-11-18"][0]
    rate4, _ref = rate_at(pricing, "2026-11-18")
    report(close(day4["rub"], 3.52) and close(day4["creditsRub"], 7.258 * rate4)
           and close(day4["totalRub"], 3.52 + 7.258 * rate4), "property-04",
           "rub %.2f (gates only), creditsRub %.4f over 7.258 credit(s), total %.4f" % (
               day4["rub"] or 0.0, day4["creditsRub"] or 0.0, day4["totalRub"] or 0.0))

    # Property 5: a dollar row is converted at the dated rate and marked an estimate.
    rows5 = [task("p5/a", "2026-11-18", 1.0, model="deepseek/flash")]
    day5 = [item for item in build_spend(rows5, [], no_subs, True, dates)["days"]
            if item["date"] == "2026-11-18"][0]
    report(close(day5["usdRub"], fx) and day5["estimated"] is True
           and day5["measured"] is True and day5["rub"] is None, "property-05",
           "USD 1.00 -> usdRub %.4f (fx %.4f), estimated true, measured true, rub null" % (
               day5["usdRub"] or 0.0, fx))

    # Property 6: a monthly subscription is spread over the days of its month.
    subs = build_spend([], [], pricing, True, dates)
    day6 = [item for item in subs["days"] if item["date"] == "2026-11-18"][0]
    october = ["2026-10-%02d" % day for day in range(1, 32)]
    whole_month = build_spend([], [], pricing, True, october)
    report(close(day6["subscriptionsRub"], 20 * fx / 30) and day6["measured"] is False
           and len(whole_month["days"]) == 31
           and close(sum(item["subscriptionsRub"] or 0.0 for item in whole_month["days"]),
                     20 * fx / 31 * 31), "property-06",
           "day %.4f = 20 * %.4f / 30; measured false; 31 days -> %.4f = 20 * fx" % (
               day6["subscriptionsRub"] or 0.0, fx,
               sum(item["subscriptionsRub"] or 0.0 for item in whole_month["days"])))

    # Property 7: a row with no provable currency is counted, never summed.
    rows7 = [task("p7/ok", "2026-11-18", 2.0, model="plusvibe/x"),
             task("p7/unknown", "2026-11-18", 7.0, model="")]
    overhead7 = [session("p7/s", "2026-11-18", 3.0, "opencode", None)]
    spend7 = build_spend(rows7, overhead7, no_subs, True, dates)
    day7 = [item for item in spend7["days"] if item["date"] == "2026-11-18"][0]
    report(spend7["unpricedCurrency"]["rows"] == 2
           and spend7["unpricedCurrency"]["rubIfKnown"] is None
           and close(day7["rub"], 2.0) and day7["unpricedRows"] == 2
           and "currency-unknown:2 rows" in spend7["warnings"], "property-07",
           "%d unpriced row(s), rubIfKnown %s, rub %.2f keeps only the priced row" % (
               spend7["unpricedCurrency"]["rows"],
               spend7["unpricedCurrency"]["rubIfKnown"], day7["rub"] or 0.0))

    # Property 8: without a valid price file there is no rate and no tariff.
    rows8 = [task("p8/a", "2026-11-18", 0.0, 3.52, credits=7.258, model="claude-sonnet-4.5"),
             task("p8/b", "2026-11-18", 0.0, 1.0, model="deepseek/flash")]
    broken = build_spend(rows8, [], pricing, False, dates)
    day8 = [item for item in broken["days"] if item["date"] == "2026-11-18"][0]
    report(day8["creditsRub"] is None and day8["usdRub"] is None
           and day8["subscriptionsRub"] is None and day8["estimated"] is False
           and close(day8["totalRub"], 4.52), "property-08",
           "valuation not ok -> credits/usd/subscriptions null, estimated false, "
           "totalRub %.2f = the measured ruble gates only" % (day8["totalRub"] or 0.0))

    # Property 9: the measured fields the rest of the dashboard reads do not move.
    ledger9 = [task("p9/a", "2026-11-18", 10.0, 2.5, credits=4.0,
                    model="plusvibe/x", outcome="merged"),
               task("p9/b", "2026-11-18", 0.0, 1.5, credits=2.0,
                    model="claude-sonnet-4.5", outcome="merged")]
    overhead9 = [session("p9/s", "2026-11-18", 6.0, "routerai", "RUB")]
    snapshot = [(row["key"], row["costRub"], row["costWorkRub"]) for row in ledger9]
    summary9 = build_summary(ledger9, [], [], [], build_overhead(overhead9, ledger9, []),
                             [], pricing=pricing, overhead_rows=overhead9)
    after = [(row["key"], row["costRub"], row["costWorkRub"]) for row in ledger9]
    report(snapshot == after
           and summary9["spend"]["days"]
           and sum(1 for item in summary9["spend"]["days"] if item["totalRub"]) > 0,
           "property-09",
           "cost.totalRub %.4f, overhead.sessionRub %.4f, %d project(s) unchanged after "
           "build_spend; %d row(s) untouched" % (
               summary9["cost"]["totalRub"] or 0.0, summary9["overhead"]["sessionRub"] or 0.0,
               len(summary9["projects"]), len(after)))

    # Property 10: spend, activity and summary carry one list of dates. The
    # window ends at the injected clock, never at the day the check is run, and
    # the same fixture under a far-away clock proves the check is date-free.
    frozen = dt.datetime(2026, 11, 19, 12, tzinfo=dt.timezone.utc)
    summary10 = build_summary(ledger9, [], [], [], build_overhead(overhead9, ledger9, []),
                              [], pricing=pricing, overhead_rows=overhead9, now=frozen)
    summary_dates = [item["start"] for item in summary10["days"]]
    first = summary_dates[0]
    aligned = (len(summary_dates) == 14 and summary_dates[-1] == today
               and [item["date"] for item in summary10["spend"]["days"]] == summary_dates
               and [item["date"] for item in summary10["activity"]["days"]] == summary_dates)
    report(aligned, "property-10",
           "summary.days = spend.days = activity.days: %s..%s, %d date(s)" % (
               first, summary_dates[-1] if summary_dates else "n/a", len(summary_dates)))

    # Property 10b: a clock far from the fixture's rows moves the labels, not the
    # alignment: still one identical list of 14 dates, now ending at that clock.
    far = dt.datetime(2027, 3, 5, 12, tzinfo=dt.timezone.utc)
    summary10b = build_summary(ledger9, [], [], [], build_overhead(overhead9, ledger9, []),
                               [], pricing=pricing, overhead_rows=overhead9, now=far)
    dates10b = [item["start"] for item in summary10b["days"]]
    aligned10b = (len(dates10b) == 14 and dates10b[-1] == "2027-03-05"
                  and [item["date"] for item in summary10b["spend"]["days"]] == dates10b
                  and [item["date"] for item in summary10b["activity"]["days"]] == dates10b)
    report(aligned10b, "property-10b",
           "same fixture at 2027-03-05: %s..%s, %d date(s), all three lists identical" % (
               dates10b[0] if dates10b else "n/a",
               dates10b[-1] if dates10b else "n/a", len(dates10b)))
