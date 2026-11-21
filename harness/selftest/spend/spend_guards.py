"""Properties 10.7-10.14 of `summary.spend`: the money the guard keeps honest.

A split session's parts win over its `currency`, an unverified remainder is
counted as neither, an outlier against its model's median leaves the day
unmeasured instead of pricing it, the estimate never enters a measured number,
and `range` carries the same integer under both names the UI reads.
"""
import json

from harness.domain.money import session_parts
from harness.domain.rates import derive_model_rates
from harness.selftest.support import estimated_sessions, estimate_session_rub
from harness.views.spend_days import build_spend


def check_guards(data, report, close):
    """Properties 10.7-10.14: split rows, the median guard and the estimate."""
    pricing = data["pricing"]
    fx = data["fx"]
    no_subs = data["no_subs"]
    dates = data["dates"]
    task = data["task"]
    session = data["session"]
    split_session = data["split_session"]

    # Property 10.7: a split row's parts win over `currency`, and the remainder
    # is counted in `unverified` instead of either currency.
    mixed_day = "2026-11-17"
    overhead11 = [
        split_session("p11/mixed", mixed_day, 168.4, "deepseek", "USD",
                      {"rub": 167.5, "usd": 0.9}),
        split_session("p11/gap", mixed_day, 168.13, "deepseek", "USD",
                      {"rub": 0.0, "usd": 0.0}, unreconciled=168.13),
    ]
    spend11 = build_spend([], overhead11, no_subs, True, dates)
    day11 = [item for item in spend11["days"] if item["date"] == mixed_day][0]
    report(close(day11["rub"], 167.5) and close(day11["usdRub"], 0.9 * fx)
           and close(spend11["unverified"]["units"], 168.13)
           and spend11["unverified"]["sessions"] == 1
           and "mixed-unreconciled:1" in spend11["warnings"], "property-10.7",
           "parts rub %.2f + usd %.4f -> rub %.2f, usdRub %.4f; unreconciled 168.13 -> "
           "unverified %.2f over %d session(s)" % (
               day11["rub"] or 0.0, day11["usdRub"] or 0.0, day11["rub"] or 0.0,
               day11["usdRub"] or 0.0, spend11["unverified"]["units"],
               spend11["unverified"]["sessions"]))

    # Property 10.9: nothing a session paid disappears between the parts.
    pre_fx = 0.0
    currency_rows = 0
    for row in overhead11:
        parts = session_parts(row)
        pre_fx += parts[0] + parts[1] + parts[2]
        currency_rows += 1
    conserved = (day11["rub"] or 0.0) + (day11["usdRub"] or 0.0) / fx \
        + spend11["unverified"]["units"]
    report(close(conserved, pre_fx) and currency_rows == len(overhead11), "property-10.9",
           "rub %.4f + usd %.4f + unverified %.4f = %.4f == rows' cost %.4f (%d row(s))" % (
               day11["rub"] or 0.0, (day11["usdRub"] or 0.0) / fx,
               spend11["unverified"]["units"], conserved, pre_fx, currency_rows))

    # Property 10.11: unverified money is not a ruble part. One old row priced
    # 50x off its model's median leaves the day with `rub: null` and unmeasured.
    guard_day = "2026-11-18"
    dates12 = dates + ["2026-11-20"]

    def old_split(key, day):
        """A row the paged split figured up cleanly: its `parts` only."""
        row = session(key, day, 0.5, "deepseek", "USD")
        row["model"] = "deepseek/v4"
        row["tokensIn"] = 1000000
        row["parts"] = {"rub": 0.0, "usd": 0.5}
        row["unreconciled"] = 0.0
        return row

    def old_plain(key, day, cost):
        """A row from before the split: priced by its currency, no `parts`."""
        row = session(key, day, cost, "deepseek", "USD")
        row["model"] = "deepseek/v4"
        row["tokensIn"] = 1000000
        return row

    baseline = [old_split("p11/median%d" % index, guard_day) for index in range(6)]
    outlier = old_plain("p11/outlier", guard_day, 25.0)
    # The day carries the six clean 0.50 USD rows and the 50x outlier: the guard
    # is what prices it, and `rub` must start at null the moment it fires.
    spend12 = build_spend([], baseline + [outlier], no_subs, True, dates12)
    day12 = [item for item in spend12["days"] if item["date"] == guard_day][0]
    # The same median, then the outlier alone on a day of its own, where nothing
    # else can price it: `unverified` is its only content and it stays unmeasured.
    only = build_spend([], [old_plain("p11/alone", "2026-11-16", 25.0)]
                       + [old_split("p11/b%d" % index, "2026-11-15")
                          for index in range(6)], no_subs, True, dates12)
    day_only = [item for item in only["days"] if item["date"] == "2026-11-16"][0]
    report(day12["rub"] is None and close(day12["usdRub"], 3.0 * fx)
           and day12["measured"] is True and close(day12["totalRub"], 3.0 * fx)
           and day_only["rub"] is None and day_only["measured"] is False
           and day_only["totalRub"] is None
           and close(spend12["unverified"]["units"], 25.0)
           and close(only["unverified"]["units"], 25.0), "property-10.11",
           "50x outlier 25.00 -> unverified %.2f, rub %s, measured %s, totalRub %.2f "
           "= its six clean rows; alone on its day: rub %s, measured %s, totalRub %s" % (
               spend12["unverified"]["units"], day12["rub"], day12["measured"],
               day12["totalRub"] or 0.0, day_only["rub"], day_only["measured"],
               day_only["totalRub"]))

    # Property 10.12: the estimated block. Two priced dispatches of one model
    # blend into one rate; a session of known tokens is priced by it, and a
    # model with no priced row or a session with no tokens stays null.
    def priced_dispatch(key, model, work, tokens_in, tokens_out, cache=0):
        row = task(key, "2026-11-16", work, model=model)
        row["tokensIn"] = tokens_in
        row["tokensOut"] = tokens_out
        row["cacheRead"] = cache
        return row

    def covered(key, day, model, tokens_in, tokens_out, cache=0, provider="plusvibe"):
        return {"key": key, "kind": "session", "at": day, "repo": "synthetic",
                "provider": provider, "currency": "RUB", "model": model,
                "priced": False, "costRub": None, "requests": 5,
                "tokensIn": tokens_in, "tokensOut": tokens_out, "cacheRead": cache,
                "unpricedReason": "covered-by-residual"}

    # 0.60 RUB over 2 x 100 000 tokens -> 3e-6 RUB/token exactly.
    rates14 = derive_model_rates([priced_dispatch("p10.12/a", "plusvibe/m", 0.40,
                                                  60000, 40000),
                                  priced_dispatch("p10.12/b", "plusvibe/m", 0.20,
                                                  100000, 0)])
    want_rate = 0.6 / 200000
    # (d) a dollar-priced row is not evidence: `deepseek/` is USD, and its cost
    # would be divided by tokens as if they were rubles, poisoning the blend.
    # (e) `MIN_RATE_TOKENS` is "one row of 100 000+ tokens", not a sum: two
    # 60 000-token rows of one model add up to 120 000 and still derive nothing.
    usd_dispatch = priced_dispatch("p10.12/usd", "deepseek/flash", 5.0, 300000, 0)
    thin_rows = [priced_dispatch("p10.12/t1", "plusvibe/thin", 0.30, 60000, 0),
                 priced_dispatch("p10.12/t2", "plusvibe/thin", 0.30, 60000, 0)]
    rates14c = derive_model_rates([priced_dispatch("p10.12/a", "plusvibe/m", 0.40,
                                                   60000, 40000),
                                   priced_dispatch("p10.12/b", "plusvibe/m", 0.20,
                                                   100000, 0),
                                   usd_dispatch] + thin_rows)
    # (a) a synthetic session of 150 000 tokens -> 0.45 RUB.
    syn = covered("p10.12/s", "2026-11-18", "plusvibe/m", 100000, 50000)
    # (b) a model with no priced row, (c) a session with zero tokens.
    unrated = covered("p10.12/unrated", "2026-11-18", "plusvibe/other", 100000, 50000)
    zero = covered("p10.12/zero", "2026-11-18", "plusvibe/m", 0, 0, 0)
    got_syn = estimate_session_rub(syn, rates14)
    report(close(rates14["plusvibe/m"]["rate"], want_rate, 1e-12)
           and got_syn == 0.45
           and estimate_session_rub(unrated, rates14) is None
           and estimate_session_rub(zero, rates14) is None
           and set(rates14c) == {"plusvibe/m"}
           and close(rates14c["plusvibe/m"]["rate"], want_rate, 1e-12),
           "property-10.12",
           "rate %.3e RUB/token from 2 priced row(s) -> 150 000 tokens = %s RUB; "
           "unrated model %s, zero tokens %s; dollar row and 2 x 60 000 tokens "
           "derive nothing: %s" % (
               rates14["plusvibe/m"]["rate"], got_syn,
               estimate_session_rub(unrated, rates14),
               estimate_session_rub(zero, rates14), sorted(rates14c)))

    # Property 10.13: the estimate never enters a measured number, and it covers
    # the window and nothing else. The same window with and without the covered
    # session keeps days[].totalRub, days[].measured and totalRub identical; the
    # block reports the estimate; two unpriced sessions of a priced model - one
    # inside the window, one a year before it - leave only the inside one; and
    # estimatedRub == sum(estimatedDays[].rub) == sum(estimatedByModel[].rub).
    base14_rows = [priced_dispatch("p10.13/a", "plusvibe/m", 0.40, 60000, 40000),
                   priced_dispatch("p10.13/b", "plusvibe/m", 0.20, 100000, 0)]
    base14_overhead = [session("p10.13/meas", "2026-11-18", 2.0, "routerai", "RUB")]
    without = build_spend(base14_rows, base14_overhead, no_subs, True, dates)
    with_text = build_spend(base14_rows, base14_overhead + [syn], no_subs, True, dates)
    unchanged = (without["totalRub"] == with_text["totalRub"]
                 and [(item["totalRub"], item["measured"]) for item in without["days"]]
                 == [(item["totalRub"], item["measured"]) for item in with_text["days"]]
                 and without["measuredTodayRub"] == with_text["measuredTodayRub"]
                 and without["totalMeasuredTodayRub"] == with_text["totalMeasuredTodayRub"]
                 and without["providers"] == with_text["providers"])
    report(unchanged and with_text["estimatedRub"] == 0.45
           and with_text["estimatedSessions"] == 1
           and without["estimatedRub"] is None
           and [item["date"] for item in with_text["estimatedDays"]] == ["2026-11-18"],
           "property-10.13",
           "totalRub %s unchanged by the estimate; estimatedRub %s over %d session(s), "
           "%d day(s)" % (
               with_text["totalRub"], with_text["estimatedRub"],
               with_text["estimatedSessions"], len(with_text["estimatedDays"])))

    # Property 10.13b: the estimate is limited to the window. `syn` (2026-11-18,
    # 150 000 tokens, 0.45 RUB) is inside `dates`; the same model a year before
    # it is outside. Only the inside one may be counted - Blocker 1's fixture.
    old_session = covered("p10.13/old", "2025-11-18", "plusvibe/m", 100000, 50000)
    # The block `build_spend` reports, computed here from the same fixture: the
    # support's estimate table is what the group measures, and the two must agree
    # row for row.
    session_rates14 = derive_model_rates(base14_rows)
    windowed_block, windowed_by_day = estimated_sessions(
        base14_overhead + [syn, old_session], session_rates14, dates)
    windowed = build_spend(base14_rows, base14_overhead + [syn, old_session],
                           no_subs, True, dates)
    windowed_models = [item["model"] for item in windowed["estimatedByModel"]]
    report(windowed["estimatedRub"] == 0.45
           and windowed["estimatedRub"] == windowed_block["rub"]
           and windowed["estimatedSessions"] == windowed_block["sessions"]
           and [{"date": "2026-11-18", "rub": 0.45, "sessions": 1}] == windowed_by_day
           and windowed["estimatedSessions"] == 1
           and [item["date"] for item in windowed["estimatedDays"]] == ["2026-11-18"]
           and sum(item["rub"] for item in windowed["estimatedDays"]) == 0.45
           and "p10.13/old" not in json.dumps(windowed["estimatedDays"])
           and windowed["estimatedDays"] == [{"date": "2026-11-18", "rub": 0.45,
                                              "sessions": 1}]
           and windowed_models == ["plusvibe/m"],
           "property-10.13b",
           "window 2026-11-16..19 + a session a year before: estimatedRub %s, "
           "%d session(s), %d day(s) %s, models %s" % (
               windowed["estimatedRub"], windowed["estimatedSessions"],
               len(windowed["estimatedDays"]),
               [item["date"] for item in windowed["estimatedDays"]], windowed_models))

    # Property 10.13c: estimatedRub == sum(estimatedDays[].rub) ==
    # sum(estimatedByModel[].rub) on a live-shaped fixture: several models over
    # several days of the window, one of them with no derivable rate.
    live_rows = [priced_dispatch("p10.13c/m1", "plusvibe/m", 0.40, 60000, 40000),
                 priced_dispatch("p10.13c/m2", "plusvibe/n", 0.90, 200000, 0)]
    live_overhead = [covered("p10.13c/a", "2026-11-16", "plusvibe/m", 100000, 50000),
                     covered("p10.13c/b", "2026-11-18", "plusvibe/m", 60000, 0),
                     covered("p10.13c/c", "2026-11-17", "plusvibe/n", 100000, 0),
                     covered("p10.13c/d", "2026-11-19", "plusvibe/z", 100000, 0)]
    live_shaped = build_spend(live_rows, live_overhead, no_subs, True, dates)
    sum_days = sum(item["rub"] for item in live_shaped["estimatedDays"])
    sum_models = sum(item["rub"] or 0.0 for item in live_shaped["estimatedByModel"])
    unrated_model = [item for item in live_shaped["estimatedByModel"]
                     if item["model"] == "plusvibe/z"]
    report(close(live_shaped["estimatedRub"], sum_days)
           and close(live_shaped["estimatedRub"], sum_models)
           and live_shaped["estimatedSessions"] == 3
           and len(live_shaped["estimatedDays"]) == 3
           and unrated_model == [{"model": "plusvibe/z", "rate": None, "rows": None,
                                  "tokens": None, "rub": None, "sessions": 1,
                                  "confidence": None}],
           "property-10.13c",
           "estimatedRub %.4f == sum(days) %.4f == sum(models) %.4f over %d "
           "session(s); unrated model kept as %s" % (
               live_shaped["estimatedRub"] or 0.0, sum_days, sum_models,
               live_shaped["estimatedSessions"],
               [(item["model"], item["rate"], item["rub"], item["sessions"])
                for item in live_shaped["estimatedByModel"]]))

    # Property 10.14: `spend.range` carries `estimatedDays` and
    # `estimatedDayCount`, the same integer under both names. The chart
    # caption reads `range.estimatedDays`; a rename that kept only the new
    # name left that read undefined and the caption silently printed 0. The
    # key set is asserted explicitly so a future rename fails here rather
    # than in the browser.
    range_keys = set(with_text["range"])
    range_est = with_text["range"].get("estimatedDays")
    range_count = with_text["range"].get("estimatedDayCount")
    report("estimatedDays" in range_keys
           and "estimatedDayCount" in range_keys
           and type(range_est) is int and type(range_count) is int
           and range_est == range_count,
           "property-10.14",
           "range keys %s; estimatedDays %r == estimatedDayCount %r (%s)" % (
               sorted(range_keys), range_est, range_count,
               type(range_est).__name__))
