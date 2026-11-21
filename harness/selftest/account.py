"""The provider block of `summary.spend`, one line per situation (group:

    py -3 serve.py --selftest-account

No live file: each case is a tiny state dir with one account line, so the date
rule is proven against a fixed clock instead of whatever the day is. The board's
own number comes from the same `build_spend` the window uses. The `providers`
list is proven here too: one entry per provider with data, two sums, and a gap
only where the provider publishes a figure.
"""
import datetime as dt
import json
import os
import sys
import tempfile

from harness.config import ACCOUNT_FILE
from harness.selftest.support import SourceCache, load_account
from harness.util.numbers import round4
from harness.views.spend_days import build_spend


def account():
    """The provider block of `summary.spend`, one line per situation."""
    failures = 0
    holders = []

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-16s %-22s %s" % ("[ok]  " if ok else "[fail]", "account", name, text))

    def close(a, b, tolerance=0.01):
        return (a is None and b is None) or (
            a is not None and b is not None and abs(a - b) <= tolerance)

    today = dt.date(2026, 11, 20)
    dates = ["2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]
    rows = [{"key": "a1/today", "repo": "synthetic", "task": "a1/today", "outcome": "merged",
             "costReported": 1, "costRub": 40.0, "costWorkRub": 40.0,
             "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0, "credits": None,
             "model": "plusvibe/x",
             "createdAt": "2026-11-20T10:00:00Z",
             "createdAtParsed": "2026-11-20T10:00:00+00:00"}]
    # A dollar row of the conductor's own (deepseek) on the same day: it is the
    # measured part of the DeepSeek entry, converted at the day's date.
    usd_rows = [{"key": "a1/usd", "repo": "synthetic", "task": "a1/usd", "outcome": "merged",
                 "costReported": 1, "costRub": 2.0, "costWorkRub": 2.0,
                 "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0, "credits": None,
                 "currency": "USD", "currencyEvidence": "row",
                 "model": "deepseek/deepseek-flash",
                 "createdAt": "2026-11-20T11:00:00Z",
                 "createdAtParsed": "2026-11-20T11:00:00+00:00"}]
    fx = 82.2281
    # The live price file declares exactly this subscription (the Codex CLI at
    # 20 USD a month), so the fixture must too: a day that carries background
    # spend is the only way `totalMeasuredTodayRub` can prove it excludes it.
    pricing = {"tiers": [{"id": "t1", "validFrom": "2026-01-01", "usdPerCredit": 0.004}],
               "fx": [{"rubPerUsd": fx, "validFrom": "2026-01-01"}],
               "subscriptions": [{"id": "codex", "name": "Codex CLI", "usd": 20,
                                  "period": "month", "validFrom": "2026-01-01",
                                  "activeUntil": None}]}
    # 2026-11-20 is one day of a 30-day month: 20 USD * fx / 30, rounded to four
    # places exactly as `subscriptions_for_day` and `spend_components` do.
    subs_day = round(20 * fx / 30, 4)

    def spend_for(account_rows=None, text=None):
        """A throwaway state dir; the account file is absent until a case writes it."""
        holder = tempfile.TemporaryDirectory(prefix="account-")
        holders.append(holder)
        path = os.path.join(holder.name, ACCOUNT_FILE)
        if account_rows is not None or text is not None:
            with open(path, "w", encoding="utf-8") as handle:
                if text is not None:
                    handle.write(text)
                for row in account_rows or ():
                    handle.write(json.dumps(row) + "\n")
        return path

    def block(path, ledger_rows=None):
        account_row, problems = load_account(SourceCache(), path, today=today)
        spend = build_spend(ledger_rows or rows, [], pricing, True, dates,
                            account=account_row, now=today)
        return spend, problems

    def entry(spend, ident):
        for item in spend.get("providers") or ():
            if item.get("id") == ident:
                return item
        return None

    live = {"at": "2026-11-20T07:57:27.1995639Z", "spendTodayRub": 508.90749,
            "spendMonthRub": 2150.30525436, "requestsToday": 2165,
            "balanceRub": 949.69, "currency": "RUB"}

    spend, problems = block(spend_for([live]))
    provider = spend["provider"] or {}
    # `measured` is copied from the day the window ends on, which is the one
    # `days[-1].totalRub` of the live board carries - that is what must agree.
    measured = spend["days"][-1]["totalRub"]
    report(not problems and provider.get("source") == "provider"
           and close(provider.get("spendTodayRub"), 508.90749)
           and provider.get("requestsToday") == 2165
           and close(spend["measuredTodayRub"], measured)
           and close(spend["unattributedTodayRub"], 508.90749 - measured)
           and spend["unattributedTodayRub"] > 0, "today",
           "today's row -> provider %.2f, measured %.4f == days[-1] %.4f, gap +%.4f" % (
               provider.get("spendTodayRub") or 0.0, spend["measuredTodayRub"] or 0.0,
               measured or 0.0, spend["unattributedTodayRub"] or 0.0))

    # Legacy flat line: the five fields at the top level, no `deepseek` block.
    flat = block(spend_for([dict(live)]))
    flat_spend = flat[0]
    legacy_entry = entry(flat_spend, "plusvibe")
    # This date declares no subscription, so the measured total is the day total.
    flat_day = flat_spend["days"][-1]
    flat_measured = flat_spend["totalMeasuredTodayRub"]
    report(not flat[1] and len(flat_spend["providers"]) == 1
           and legacy_entry is not None
           and entry(flat_spend, "deepseek") is None
           and close(legacy_entry["providerTodayRub"], 508.90749)
           and close(legacy_entry["balanceRub"], 949.69)
           and close(flat_spend["totalProviderTodayRub"], 508.90749)
           and close(flat_spend["totalGapRub"], 508.90749 - (flat_day.get("rub") or 0.0))
           and close(flat_measured, 40.0),
           "legacy-flat",
           "top-level spendTodayRub -> plusvibe %.2f, deepseek absent, no warning" % (
               (legacy_entry or {}).get("providerTodayRub") or 0.0))

    # Both providers, the current snapshot shape.
    nested = {"at": "2026-11-20T09:44:38Z", "currency": "RUB",
              "plusvibe": {"spendTodayRub": 594.533, "spendMonthRub": 2235.93,
                           "requestsToday": 2520, "balanceRub": 864.07,
                           "currency": "RUB"},
              "deepseek": {"balanceUsd": 0.70, "available": True, "currency": "USD"}}
    spend, problems = block(spend_for([nested]), ledger_rows=rows + usd_rows)
    pv = entry(spend, "plusvibe") or {}
    ds = entry(spend, "deepseek") or {}
    day = spend["days"][-1]
    expected_usd = round4((day.get("usdRub") or 0.0))
    # Three literal numbers, not the expression under test: 40.00 RUB of
    # PlusVibe work and 2.00 USD of DeepSeek work at fx 82.2281 -> 164.4562 RUB
    # are the measured day; this date declares no subscription, so the day total
    # is that measurement unchanged.
    day_work = 40.0 + round(2.0 * fx, 4)
    report(not problems and len(spend["providers"]) == 2
           and close(pv.get("providerTodayRub"), 594.533)
           and close(pv.get("measuredTodayRub"), day.get("rub"))
           and close(pv.get("gapRub"), 594.533 - (day.get("rub") or 0.0))
           and close(pv.get("balanceRub"), 864.07) and pv.get("balanceUsd") is None
           and pv.get("requestsToday") == 2520 and pv.get("currency") == "RUB"
           and ds.get("providerTodayRub") is None and ds.get("gapRub") is None
           and close(ds.get("measuredTodayRub"), expected_usd)
           and close(ds.get("balanceUsd"), 0.70) and ds.get("balanceRub") is None
           and ds.get("requestsToday") is None and ds.get("currency") == "USD"
           and close(spend["totalProviderTodayRub"], 594.533)
           # The day carries the subscription, so its total is work + subs.
           and close(day["totalRub"], day_work + subs_day)
           and close(spend["totalMeasuredTodayRub"], day_work)
           # Only PlusVibe publishes a figure, so the total gap is its own.
           and close(spend["totalGapRub"], pv.get("gapRub"))
           and close(spend["provider"]["gapRub"], pv.get("gapRub")),
           "both",
           "two entries: plusvibe gap %.4f, deepseek %.4f RUB measured, "
           "total provider %.3f / measured %.4f / gap %.4f" % (
               pv.get("gapRub") or 0.0, ds.get("measuredTodayRub") or 0.0,
               spend["totalProviderTodayRub"] or 0.0,
               spend["totalMeasuredTodayRub"] or 0.0, spend["totalGapRub"] or 0.0))

    # The subscription part is real background spend: it sits in the day total,
    # is excluded from the measured total, and from every provider's own
    # measured figure too. Each expected number is a literal expression, so
    # dropping the subtraction in `provider_totals` fails by exactly `subs_day`.
    subs_spend, _ = block(spend_for([nested]), ledger_rows=rows + usd_rows)
    subs_day = round(20 * fx / 30, 4)
    subs_day_total = subs_spend["days"][-1]
    subs_pv = entry(subs_spend, "plusvibe") or {}
    subs_ds = entry(subs_spend, "deepseek") or {}
    report(close(subs_day_total["subscriptionsRub"], subs_day)
           and close(subs_day_total["totalRub"], day_work + subs_day)
           and close(subs_spend["totalMeasuredTodayRub"], day_work)
           and close(subs_pv.get("measuredTodayRub"), 40.0)
           and close(subs_ds.get("measuredTodayRub"), round(2.0 * fx, 4))
           and close(subs_spend["unattributedTodayRub"], 594.533 - (day_work + subs_day))
           and close(subs_pv.get("gapRub"), 594.533 - 40.0)
           # The day's whole bill and the PlusVibe-only shortfall are different
           # questions once the day carries USD and a subscription: a future edit
           # must not quietly collapse them into one number.
           and not close(subs_spend["unattributedTodayRub"], subs_pv.get("gapRub")),
           "subscription-day",
           "day total %.4f = 40.0000 + %.4f + sub %.4f; measured %.4f excludes "
           "it; plusvibe %.2f / deepseek %.4f measured" % (
               subs_day_total["totalRub"] or 0.0, round(2.0 * fx, 4), subs_day,
               subs_spend["totalMeasuredTodayRub"] or 0.0,
               subs_pv.get("measuredTodayRub") or 0.0,
               subs_ds.get("measuredTodayRub") or 0.0))

    # DeepSeek known, but without `available` and without a balance: still an
    # entry, still measured, its balance null - the producer's silence is not 0.
    bare = {"at": "2026-11-20T09:44:38Z", "currency": "RUB",
            "plusvibe": nested["plusvibe"], "deepseek": {"currency": "USD"}}
    spend, problems = block(spend_for([bare]), ledger_rows=rows + usd_rows)
    ds = entry(spend, "deepseek") or {}
    report(not problems and len(spend["providers"]) == 2
           and ds.get("balanceUsd") is None and ds.get("available") is None
           and close(ds.get("measuredTodayRub"), expected_usd)
           and ds.get("gapRub") is None, "deepseek-bare",
           "no available/no balance -> balance null, entry listed, measured %.4f" % (
               ds.get("measuredTodayRub") or 0.0))

    # A day with no DeepSeek rows: measured 0.0 (the provider is there, nothing
    # was spent), and no gap, because a provider with no figure has no gap.
    spend, problems = block(spend_for([nested]), ledger_rows=rows)
    ds = entry(spend, "deepseek") or {}
    pv_without_usd = entry(spend, "plusvibe") or {}
    day_plain = spend["days"][-1]
    report(not problems and len(spend["providers"]) == 2
           and close(ds.get("measuredTodayRub"), 0.0) and ds.get("gapRub") is None
           # No dollar rows, so this day carries no charge to subtract: the
           # measured total is the day's own 40.00 RUB of work, unchanged.
           and close(spend["totalMeasuredTodayRub"], 40.0)
           and close(day_plain["totalRub"], 40.0 + subs_day)
           and close(pv_without_usd.get("gapRub"),
                     594.533 - (day_plain.get("rub") or 0.0)),
           "deepseek-empty-day",
           "no USD rows -> deepseek measured 0.0, gap null, total measured %.4f" % (
               spend["totalMeasuredTodayRub"] or 0.0))

    # The point of the whole block: the conductor's DeepSeek session is money
    # the PlusVibe figure can never include, so the day's measured total is
    # bigger than the PlusVibe gap suggests, and the scalar block keeps its
    # old meaning for compatibility.
    with_usd, _ = block(spend_for([nested]), ledger_rows=rows + usd_rows)
    with_usd_day = with_usd["days"][-1]
    report(close(with_usd["provider"]["gapRub"],
                 594.533 - (with_usd_day.get("rub") or 0.0))
           and close(with_usd["provider"]["spendTodayRub"], 594.533)
           # The scalar `measuredTodayRub` is the whole day minus the
           # subscription; the PlusVibe-only figure lives on the provider entry.
           and close(with_usd["measuredTodayRub"], day_work + subs_day)
           and close(entry(with_usd, "plusvibe")["measuredTodayRub"],
                     with_usd_day.get("rub") or 0.0)
           and (with_usd["totalMeasuredTodayRub"] or 0.0)
           > (with_usd["provider"]["measuredTodayRub"] or 0.0)
           and close(with_usd["totalMeasuredTodayRub"], day_work),
           "provider-scalar",
           "provider block unchanged: gap %.4f; totalMeasured %.4f includes "
           "deepseek %.4f" % (
               with_usd["provider"]["gapRub"] or 0.0,
               with_usd["totalMeasuredTodayRub"] or 0.0,
               entry(with_usd, "deepseek")["measuredTodayRub"] or 0.0))

    # The two orders this block used to read `currency` in - `row.currency or
    # nested` against `nested or row.currency` - must never disagree again: a
    # line whose two places contradict resolves through one function, and the
    # nested producer block wins in both the entry and the scalar block.
    split = dict(nested, currency="USD")
    spend, problems = block(spend_for([split]), ledger_rows=rows + usd_rows)
    split_pv = entry(spend, "plusvibe") or {}
    report(not problems and split_pv.get("currency") == "RUB"
           and (spend["provider"] or {}).get("currency") == "RUB", "currency-order",
           "row USD / plusvibe RUB -> entry %s == scalar %s" % (
               split_pv.get("currency"), (spend["provider"] or {}).get("currency")))

    yesterday = dict(live, at="2026-11-19T23:59:00Z")
    spend, problems = block(spend_for([yesterday]))
    report(spend["provider"] is None and spend["measuredTodayRub"] is None
           and spend["unattributedTodayRub"] is None and not problems
           and spend["providers"] == [], "yesterday",
           "row from 2026-11-19 -> provider null, measuredTodayRub null, "
           "unattributedTodayRub null (yesterday is not today)")

    spend, problems = block(spend_for())
    report(spend["provider"] is None and spend["measuredTodayRub"] is None
           and spend["unattributedTodayRub"] is None and problems == ["account-missing"]
           and spend["providers"] == [] and spend["totalProviderTodayRub"] is None,
           "missing",
           "no file -> all three null, providers [], one warning: %s" % (
               ", ".join(problems) if problems else "none"))

    over = dict(live, spendTodayRub=10.0)
    spend, problems = block(spend_for([over]))
    over_day = spend["days"][-1]["totalRub"]
    report(close(spend["unattributedTodayRub"], 10.0 - over_day)
           and spend["unattributedTodayRub"] < 0
           and close((entry(spend, "plusvibe") or {}).get("gapRub"),
                     10.0 - (spend["days"][-1].get("rub") or 0.0)),
           "over-estimated",
           "provider 10.00 below measured %.4f -> gap %.4f kept, not clamped" % (
               measured or 0.0, spend["unattributedTodayRub"] or 0.0))

    newest = dict(live, at="2026-11-20T09:00:00Z", spendTodayRub=123.0)
    spend, problems = block(spend_for([live, newest,
                                       dict(live, at="2026-11-20T01:00:00Z",
                                            spendTodayRub=999.0)]))
    report(not problems and close((spend["provider"] or {}).get("spendTodayRub"), 123.0)
           and close(spend["unattributedTodayRub"], 123.0 - measured), "newest",
           "three rows -> newest 09:00 wins: provider %.2f, gap %.4f" % (
               (spend["provider"] or {}).get("spendTodayRub") or 0.0,
               spend["unattributedTodayRub"] or 0.0))

    spend, problems = block(spend_for(text='{"at": "2026-11-20T0\n'))
    report(spend["provider"] is None and spend["unattributedTodayRub"] is None
           and len(problems) == 1
           and str(problems[0]).startswith("account-unreadable"), "unreadable",
           "unparsable line -> provider null, warning: %s" % (
               (problems[0] if problems else "none")[:48]))

    for holder in holders:
        holder.cleanup()
    if failures:
        print("SELFTEST-ACCOUNT failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures
