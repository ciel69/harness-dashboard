"""`views/spend_days.py` - `summary.spend`: one window of days, in rubles.

The daily row of the payload: what the account paid each day of the window, the
sessions the invoice covers only in bulk, and the provider's own bill next to
the board's own. The carrier kept the three helpers and the builder that use
them together; W3b1 moves all four verbatim and puts `build_spend_block` on top
of them.

The module is separate from `views/activity.py` on purpose, and only for the
400-line budget: `spend.days` and `activity.days` are one window and one list of
dates, so the two readers of that list stay a pair and neither may invent a
second one. Nothing here reads a source or a file: `Snapshot` is the input.
"""
from __future__ import annotations

from harness.domain.account import account_block, provider_entries, _today_day
from harness.domain.credits import pricing_day
from harness.domain.currency import PROVIDER_CURRENCY
from harness.domain.money import session_currency, spend_components
from harness.domain.rates import BLENDED_CONFIDENCE, ESTIMATE_REASON, \
    derive_model_rates
from harness.util.numbers import as_num, round4
from harness.views.spend import _sum_known

# What a provider bills in. The map lives in `domain.currency` (requirement
# 1.1) and is imported here, never re-spelled: this module used to carry a
# fourth copy without `opencode`, so a row of the old producer was unpriced.
# Nothing else is assumed: a provider the map does not know is unpriced, never
# a ruble.
# The price file may record a monthly subscription the LLM bill never shows.
SUBSCRIPTIONS_NOT_DECLARED = "subscriptions-not-declared"



def session_total_tokens(row):
    """`tokensIn + tokensOut + cacheRead` of a row, or None when it carries none.

    None is the honest answer for a row without tokens: a session of zero
    tokens cannot be priced, and a zero would read as a priced nothing.
    """
    parts = [as_num(row.get(field)) for field in ("tokensIn", "tokensOut", "cacheRead")]
    if all(part is None for part in parts):
        return None
    return sum(part for part in parts if part)


def estimate_session_rub(row, rates):
    """The blended estimate for one overhead session row, or None.

    An estimate needs all of: `kind == "session"`, `priced == false` (a priced
    row already carries its measured cost), a provider in `PROVIDER_CURRENCY`,
    a model with a derived rate and a token count. Anything missing gives None,
    never 0: an unknown estimate and an estimate of nothing are different facts.
    The session's currency has to be the rate's currency too - a rate learned
    from ruble dispatches says nothing about a dollar session.
    """
    if not isinstance(row, dict):
        return None
    if row.get("kind") != "session" or row.get("priced"):
        return None
    if str(row.get("provider") or "").strip().lower() not in PROVIDER_CURRENCY:
        return None
    if session_currency(row) != "RUB":
        return None
    model = str(row.get("model") or "").strip()
    known = (rates or {}).get(model)
    if not known:
        return None
    tokens = session_total_tokens(row)
    if not tokens:
        return None
    return round4(known["rate"] * tokens)


def estimated_sessions(overhead, rates, dates=None):
    """(block, byDay) for the sessions the account invoice covers only in bulk.

    `block` is `summary.spend.estimated`: the sum of the known estimates only,
    cut per model. `byDay` maps a UTC day to `{rub, sessions}` for the days that
    carry at least one estimate.

    The estimate covers the window, and only the window: a session counts when
    its `pricing_day(row["at"])` is in `dates`, the same list `build_spend` builds
    `summary.days` from. A session from a day outside it is priced for no part of
    this block - otherwise the total would quietly grow with history while
    `byDay` kept listing the window's days, and the two would disagree by
    construction. A `dates` of None means no window was asked for and every
    session counts.

    `estimatedRub`, `estimatedSessions`, `estimatedByModel[].{rub,sessions,rows,
    tokens}` and `estimatedDays` are all computed over that exact set, so the
    invariant holds by construction:

        estimatedRub == sum(estimatedDays[].rub) == sum(estimatedByModel[].rub)

    A model with no derivable rate is still reported, with `rate: null,
    rub: null` and its session count, so a reader sees what could not be
    estimated instead of it silently vanishing. Money is rounded with `round4`,
    the same step the measured fields use.
    """
    block, by_day, _unpriced = estimate_window(overhead, rates, dates)
    return block, by_day


def estimate_window(overhead, rates, dates=None):
    """`(block, byDay, unpricedUSD)` - the estimate with its dollar side counted.

    `block` and `byDay` are exactly `estimated_sessions`' answers (that function
    is this one, minus its third element). `unpricedUSD` is
    `{provider: {day: usd}}` of the **dollar** sessions whose per-session price
    the producer did not record: their measured figure is missing, so what the
    `summary.money` block can offer is an estimate of the same money, labelled
    as one (requirement 3.2: an estimate never occupies a measured slot). The
    day is kept because the rate is the one of the day the session ran. A
    session that carries `costRub` is priced and is not counted here - it is
    already in the measured sums.
    """
    window = None if dates is None else set(dates)
    models, per_day, unpriced = {}, {}, {}
    total_rub, sessions = 0.0, 0
    for row in overhead or ():
        day = pricing_day(row.get("at"))
        if window is not None and day not in window:
            continue
        model = str(row.get("model") or "").strip()
        if not model:
            continue
        if row.get("kind") == "session" and not row.get("priced"):
            currency = session_currency(row)
            amount = as_num(row.get("costRub"))
            if currency == "USD" and amount is not None and day:
                provider = str(row.get("provider") or "").strip().lower()
                days = unpriced.setdefault(provider, {})
                days[day] = (days.get(day) or 0.0) + amount
        estimate = estimate_session_rub(row, rates)
        if estimate is None:
            # A model with no derivable rate is named, never dropped: it enters
            # `byModel` with `rate: null, rub: null` and its session count, so
            # the page can say what could not be estimated. Its money is outside
            # every sum - `null` rub is an unknown, not a zero.
            if row.get("kind") == "session" and not row.get("priced") \
                    and str(row.get("provider") or "").strip().lower() in PROVIDER_CURRENCY:
                models.setdefault(model, {"rub": None, "sessions": 0})
                models[model]["sessions"] += 1
            continue
        bucket = models.setdefault(model, {"rub": 0.0, "sessions": 0})
        bucket["rub"] = (bucket["rub"] or 0.0) + estimate
        bucket["sessions"] += 1
        total_rub += estimate
        sessions += 1
        if day:
            day_bucket = per_day.setdefault(day, {"rub": 0.0, "sessions": 0})
            day_bucket["rub"] += estimate
            day_bucket["sessions"] += 1

    by_model = []
    for model in sorted(models):
        known = rates.get(model) or {}
        entry = models[model]
        by_model.append({
            "model": model,
            "rate": known.get("rate"),
            "rows": known.get("rows"),
            "tokens": known.get("tokens"),
            "rub": round4(entry["rub"]) if entry["rub"] is not None else None,
            "sessions": entry["sessions"],
            "confidence": BLENDED_CONFIDENCE if known else None,
        })
    by_model.sort(key=lambda item: (-(item["rub"] or 0.0), item["model"]))
    by_day = []
    for day in sorted(per_day):
        bucket = per_day[day]
        by_day.append({"date": day, "rub": round4(bucket["rub"]),
                       "sessions": bucket["sessions"]})
    block = {
        "rub": round4(total_rub) if sessions else None,
        # A count of rows and a count of sessions happen to be the same thing
        # today: one estimate per overhead session row. Both are reported so a
        # consumer never has to guess which one it is reading.
        "sessions": sessions,
        "rows": sessions,
        "byModel": by_model,
        "reason": ESTIMATE_REASON,
        "estimateConfidence": BLENDED_CONFIDENCE,
    }
    return block, by_day, unpriced


def build_spend_block(snapshot, overhead, dates, account=None, now=None):
    """`summary.spend` for a `Snapshot`.

    The carrier's `build_spend(rows, overhead, pricing, valuation_ok, dates,
    account, now)` with four of its arguments taken off the `Snapshot` instead
    of from the caller: the rows are the snapshot's ledger, the overhead file
    rows are `snapshot.overhead`, and `valuation_ok` is "the snapshot's price
    file is present". `overhead`, `dates`, `account` and `now` stay explicit:
    the window and the already-priced overhead block describe the request.
    """
    return build_spend(snapshot.ledger, snapshot.overhead or (), snapshot.pricing,
                       snapshot.pricing is not None, dates, account=account, now=now)


def build_spend(rows, overhead, pricing, valuation_ok, dates, account=None, now=None):
    """`summary.spend`: the daily row and the account total, in rubles.

    `dates` is the window `summary.days` is built from - the same list, so the
    two day series cannot drift apart and a second window never appears.

    A day is `measured` when a ruble, dollar or credit part is known; a
    subscription alone is background spend, not a measurement of work. Anything
    whose currency could not be proven is kept out of the sums and counted in
    `unpricedCurrency` instead, with a warning that names it.

    `account` is the provider's newest account row (see `load_account`) and
    `now` the clock `today` is read from; together they add the three keys that
    say how much of the provider's own bill the board could not attribute. They
    never change `days[]`: the measured day totals stay exactly as they were.

    `estimatedRub`, `estimatedByModel` and `estimatedDays` are the one block that
    prices the PlusVibe sessions the invoice only covers in bulk. The rate is
    blended from the priced dispatches (`derive_model_rates`) and the estimate is
    built by `estimated_sessions`, which is limited to the same `dates` window as
    the day series - so `estimatedRub == sum(estimatedDays[].rub) ==
    sum(estimatedByModel[].rub)`. Neither reads nor writes a measured field.
    """
    by_day, meta = spend_components(rows, overhead, pricing, valuation_ok, dates)

    # The PlusVibe sessions the invoice covers only in bulk: the provider sells
    # them inside the residual and publishes no per-model price, so their rubles
    # are derived from the priced dispatches. This block is additive and never
    # reaches a measured field - `days[].totalRub`, `days[].measured`, `totalRub`
    # and every provider/gap figure below are computed from the measured parts
    # alone, exactly as they were before this block existed.
    rates = derive_model_rates(rows)
    estimate_block, estimated_by_day = estimated_sessions(overhead, rates, dates)

    days, warnings = [], []
    totals = {"measured": 0, "estimated": 0, "unpriced": 0}
    known_total = None
    for day in dates:
        entry = by_day.get(day) or {"rub": None, "usdRub": None, "creditsRub": None,
                                    "subscriptionsRub": None, "unverified": None,
                                    "basis": "rows",
                                    "unpricedRows": 0,
                                    "parts": {"rub": None, "usd": None, "credits": None,
                                              "subscriptions": []}}
        parts = [entry["rub"], entry["usdRub"], entry["creditsRub"],
                 entry["subscriptionsRub"]]
        total = _sum_known(parts)
        measured = any(entry[name] is not None
                       for name in ("rub", "usdRub", "creditsRub"))
        estimated = any(entry[name] is not None
                        for name in ("usdRub", "creditsRub", "subscriptionsRub"))
        day_entry = {"date": day, "rub": entry["rub"], "usdRub": entry["usdRub"],
                     "creditsRub": entry["creditsRub"],
                     "subscriptionsRub": entry["subscriptionsRub"],
                     "totalRub": round4(total), "measured": measured,
                     "estimated": estimated, "basis": entry["basis"],
                     "unverified": entry.get("unverified"),
                     "unpricedRows": entry["unpricedRows"], "parts": entry["parts"]}
        days.append(day_entry)
        if total is not None:
            known_total = (known_total or 0.0) + total
        totals["measured"] += 1 if measured else 0
        totals["estimated"] += 1 if estimated else 0
        totals["unpriced"] += 1 if entry["unpricedRows"] else 0

    if pricing is None or not pricing.get("subscriptions"):
        warnings.append(SUBSCRIPTIONS_NOT_DECLARED)
    if meta["gateDefaulted"]:
        warnings.append("gate-currency-defaulted:%d" % meta["gateDefaulted"])
    if meta["rows"]:
        warnings.append("currency-unknown:%d rows" % meta["rows"])
    # Requirement 10.4: what the split could not attribute is not money. It is
    # counted apart, with a warning that names how many sessions carry it.
    unverified = meta.get("unverified") or {"units": 0.0, "sessions": 0}
    if unverified["sessions"]:
        warnings.append("mixed-unreconciled:%d" % unverified["sessions"])
    if meta.get("thinPairs"):
        warnings.append("median-thin:%d" % meta["thinPairs"])

    # The provider's own bill next to the board's own: three keys, all null when
    # the account line is missing, unreadable or not from today. `measured` is
    # the rubric of the day that is *today*, never the last day of the window -
    # the two are the same only when the window ends today.
    provider, measured_today, unattributed = account_block(account, days, now)

    # The same numbers, one line per provider: the conductor's own DeepSeek
    # session is real money the PlusVibe bill can never include, so the board
    # has to say it apart from the provider that does publish a daily figure.
    providers = provider_entries(account, days, now)
    total_provider, total_measured, total_gap = provider_totals(providers, days, now)

    return {
        "days": days,
        # `estimatedDays` and `estimatedDayCount` are the same number, kept under
        # both names for compatibility: `src/charts/spend.js` reads
        # `range.estimatedDays` for the caption and the "estimate" mark, and
        # `estimatedDayCount` is the unambiguous name. They must stay equal -
        # property-10.14 asserts the key set so a rename cannot pass silently.
        # This is a count of days, not the top-level `estimatedDays` list, which
        # is a different object (one entry per estimated day) and keeps its name.
        "range": {"from": days[0]["date"] if days else None,
                  "to": days[-1]["date"] if days else None,
                  "days": len(days),
                  "measuredDays": totals["measured"],
                  "estimatedDays": totals["estimated"],
                  "estimatedDayCount": totals["estimated"],
                  "unpricedDays": totals["unpriced"]},
        "totalRub": round4(known_total),
        "estimated": bool(totals["estimated"]),
        # The estimated half of the PlusVibe bill, kept apart from every measured
        # number above: `rub` is a labelled approximation, and `estimatedDays`
        # gives the same figure per day so the page can print "approximately".
        "estimatedRub": estimate_block["rub"],
        "estimatedSessions": estimate_block["sessions"],
        "estimatedByModel": estimate_block["byModel"],
        "estimatedReason": estimate_block["reason"],
        "estimatedConfidence": estimate_block["estimateConfidence"],
        "estimatedDays": estimated_by_day,
        # Requirement 10.4: `units` is a unit-less remainder, not money, and it
        # is deliberately outside `totalRub`.
        "unverified": {"units": round4(unverified["units"]),
                       "sessions": unverified["sessions"]},
        # The field exists so the UI never tries to price it: a sum we could
        # know would already be in rubles.
        "unpricedCurrency": {"rows": meta["rows"], "rubIfKnown": None},
        "provider": provider,
        "measuredTodayRub": measured_today,
        "unattributedTodayRub": unattributed,
        "providers": providers,
        "totalProviderTodayRub": total_provider,
        "totalMeasuredTodayRub": total_measured,
        "totalGapRub": total_gap,
        "warnings": warnings,
    }


def provider_totals(entries, days, now=None):
    """(totalProviderTodayRub, totalMeasuredTodayRub, totalGapRub).

    `totalMeasuredTodayRub` is the day's `totalRub` minus its subscription
    part: money measured from work and providers, not the flat charge. A day
    without a subscription part is simply `totalRub` - only a present part is
    subtracted, and an absent one is no charge, not a zero to guess at. The gap
    total adds only the measured portions of providers that publish a figure,
    so it is `plusvibe.gapRub` while PlusVibe is the only one reporting - a
    null is left out of a sum, never treated as a number.
    """
    known = _sum_known([entry["providerTodayRub"] for entry in entries])
    total_provider = round4(known) if known is not None else None

    day = _today_day(days, now)
    total_measured = None
    if day is not None:
        total = day.get("totalRub")
        if total is not None:
            # `None` is "this day declares no subscription", not a missing
            # number: only a present part is subtracted.
            subs = day.get("subscriptionsRub")
            total_measured = round4(total - subs) if subs is not None else round4(total)

    gaps = _sum_known([entry["gapRub"] for entry in entries
                       if entry["providerTodayRub"] is not None])
    total_gap = round4(gaps) if gaps is not None else None
    return total_provider, total_measured, total_gap


# -- the three blocks ------------------------------------------------ #
