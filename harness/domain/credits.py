"""Credits: what a Kiro credit is worth on a day, and what the estimate covers.

`.opencode/specs/backend-structure/design.md`: `domain/credits.py` - "credit
valuation is pure arithmetic". Credits are not rubles; they become rubles only
through the owner's price file, and only with the `estimate` label.

W1 moves `build_valuation` from `_legacy/serve_core.py` verbatim together with
every helper it reads: the rate selection (`rate_selection`, `rate_ref`,
`rate_of`, `rate_at`, `rub_from_usd`), the two readers of a row's day
(`pricing_day`, `row_credit_day`), the per-row estimates (`row_estimates`) and
the subscription spread (`subscriptions_for_day`). `domain.money` imports the
same rate selection, so the tooltip and the spend block cannot pick two
different periods - they are one function here.

`_validate_pricing` and `load_pricing` stay in the carrier: they read a file,
and `domain` has no I/O. The helpers left behind in the carrier
(`credit_rows`, `credit_split`, `project_credit_index`, `credit_repo_index`)
read the same rate functions through the carrier's copy of the import.

W5a added `attach_credit_estimates`: the join of `build_valuation`'s
`rowEstimates` onto the ledger rows by `key`. It is the reader of the
valuation this module produces, and it reads no file either.
"""
import calendar
import datetime as dt
import re

from harness.util.numbers import as_num, round2, round4
from harness.util.timeutil import parse_ts


def pricing_day(value):
    """`YYYY-MM-DD` from the price file, or None. Days are dates, never instants."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        return None
    return text


def rate_selection(pricing, day):
    """(tier, fx_entry) chosen for a UTC day, or (None, None) before the first period.

    The credit rate and the FX rate are chosen independently: each takes the last
    entry whose `validFrom` is not after the day. A row between two FX dates but
    inside one tier period therefore keeps the tier of the older period while
    taking the newer rate - which is what `rateRef` spells out.

    The two source entries are returned, not just their product: the tooltip has
    to show the rate in USD per credit and the FX rate with their dates, and it
    must show the very entries the rubles were computed from.
    """
    if not pricing or not day:
        return None, None
    tiers = [tier for tier in pricing.get("tiers") or () if tier["validFrom"] <= day]
    fx = [entry for entry in pricing.get("fx") or () if entry["validFrom"] <= day]
    if not tiers or not fx:
        return None, None
    tier_day = max(tier["validFrom"] for tier in tiers)
    # Packages sharing a date cost the same by rule; the reference names the
    # smallest id, so the label never depends on the order of the file.
    tier = min((item for item in tiers if item["validFrom"] == tier_day),
               key=lambda item: item["id"])
    return tier, max(fx, key=lambda item: item["validFrom"])


def rate_ref(tier, fx_entry):
    """The label of one (tier, fx) pair: `tier:<id>@<validFrom>/fx@<validFrom>`."""
    return "tier:%s@%s/fx@%s" % (tier["id"], tier["validFrom"], fx_entry["validFrom"])


def rate_of(tier, fx_entry):
    """RUB per credit: the one formula the estimate and the tooltip both use."""
    return tier["usdPerCredit"] * fx_entry["rubPerUsd"]


def rate_at(pricing, day):
    """(rubPerCredit, rateRef) for a UTC day, or (None, None) before the first period."""
    tier, fx_entry = rate_selection(pricing, day)
    if tier is None:
        return None, None
    return rate_of(tier, fx_entry), rate_ref(tier, fx_entry)


def rub_per_usd(pricing, day):
    """The dated FX rate and its `validFrom`, from `rate_selection` - one rate, one place."""
    _tier, fx_entry = rate_selection(pricing, day)
    if fx_entry is None:
        return None, None
    return fx_entry["rubPerUsd"], fx_entry["validFrom"]


def rub_from_usd(amount, day, pricing):
    """Rubles for a USD amount on a day, or None when no rate covers that day."""
    if amount is None or not day:
        return None
    rate, _ref = rub_per_usd(pricing, day)
    return None if rate is None else amount * rate


def subscriptions_for_day(day, pricing):
    """`[{id, usd, rub}]` for the subscriptions active on a day.

    A monthly price is spread over the calendar days of its month, so a 30-day
    month charges `usd * fx / 30` and the whole month adds back `usd * fx`.
    """
    active = (pricing or {}).get("subscriptions") or []
    if not active or not day:
        return []
    moment = dt.date.fromisoformat(day)
    days_in_month = calendar.monthrange(moment.year, moment.month)[1]
    out = []
    for entry in active:
        if entry["validFrom"] > day:
            continue
        if entry.get("activeUntil") and day >= entry["activeUntil"]:
            continue
        rub = rub_from_usd(entry["usd"], day, pricing)
        if rub is None:
            continue
        out.append({"id": entry["id"], "usd": entry["usd"],
                    "rub": rub / days_in_month})
    return out


def row_credit_day(row):
    """The UTC day of a credit line, whichever shape it arrives in.

    `credit_rows` has already turned the ledger `createdAt` into `date`; the raw
    ledger rows that `build_specs` groups keep only the stamp, so both are read
    here, and an overhead row falls back to its own `at`. No date, no estimate.
    """
    day = row.get("date")
    if day:
        return day
    stamp = parse_ts(row.get("createdAt"))
    return stamp.date().isoformat() if stamp else pricing_day(row.get("at"))


def row_estimates(rows, pricing):
    """One estimate per ledger row, joined onto `/api/state` rows by `key`.

    It reads the very same `rate_at` and the same UTC day as the aggregate, so
    the per-row figure cannot pick a different period than `estimatedRub`. A row
    without credits, without a period, or without a date carries `rub = null`
    and the reason instead of a made-up zero. A duplicate `key` keeps the last
    row, as every other source does.
    """
    out = {}
    for row in rows:
        if row.get("ledger") is False:
            continue
        key = str(row.get("key") or row.get("source") or "")
        credits = row.get("credits") or 0.0
        day = row.get("date")
        entry = {"key": key, "date": day, "credits": round4(credits),
                 "rub": None, "rateRef": None,
                 "estimateConfidence": "estimate", "reason": None}
        if not credits:
            entry["reason"] = "no-credits"
        elif not day:
            entry["reason"] = "no-date"
        else:
            rate, ref = rate_at(pricing, day)
            if rate is None:
                entry["reason"] = "no-pricing-period"
            else:
                entry["rub"] = round2(credits * rate)
                entry["rateRef"] = ref
        # Re-insert so the winner of a duplicate key is also in its row's place.
        out.pop(key, None)
        out[key] = entry
    return list(out.values())


def build_valuation(rows, pricing):
    """`summary.credits.valuation`: a dated estimate that never claims to be a bill.

    Rubles accumulate unrounded and are rounded once on the way out, so a rate
    change cannot move an unrelated row by a rounding step. Each rate group also
    carries the tier price and the FX rate it was priced with, unrounded and with
    their own dates, so the tooltip can show the numbers instead of guessing them
    from `rateRef`.

    Known defect, kept on purpose by W1: **`rows` must already be one row per
    estimate.** `total` is a plain sum over `rows`, so handing it the cumulative
    `usage_summary` events of one Kiro session counts the running total of every
    event instead of the final value - measured as 6.4x the true credits
    (`docs/money-rules.md` M13, `docs/telemetry-plane.md` row 8). W1 moves the
    body unchanged because pinning behaviour is the whole point of the wave;
    `money-truth` owns the fix, and `tests/test_domain_credits.py` pins today's
    sum on a fixture so the fix has to change that test on purpose.
    """
    if not pricing:
        return None
    total = estimated = rub = 0.0
    estimated_rows = 0
    credited_rows = 0
    refs, unpriced, days = {}, [], []
    for row in rows:
        credits = row.get("credits") or 0.0
        if not credits:
            continue
        credited_rows += 1
        total += credits
        day = row.get("date")
        if not day:
            unpriced.append({"date": None, "source": row["source"], "credits": credits,
                             "unpricedReason": "no-date"})
            continue
        days.append(day)
        tier, fx_entry = rate_selection(pricing, day)
        if tier is None:
            unpriced.append({"date": day, "source": row["source"], "credits": credits,
                             "unpricedReason": "no-pricing-period"})
            continue
        rate = rate_of(tier, fx_entry)
        ref = rate_ref(tier, fx_entry)
        estimated += credits
        estimated_rows += 1
        rub += credits * rate
        bucket = refs.setdefault(ref, {"rateRef": ref, "credits": 0.0, "rub": 0.0,
                                       "estimateConfidence": "estimate",
                                       "usdPerCredit": tier["usdPerCredit"],
                                       "rubPerUsd": fx_entry["rubPerUsd"],
                                       "tierValidFrom": tier["validFrom"],
                                       "fxValidFrom": fx_entry["validFrom"]})
        bucket["credits"] += credits
        bucket["rub"] += credits * rate

    warnings = []
    if not credited_rows:
        warnings.append("no-credit-rows")
    elif total and not estimated:
        # A price file that starts after the first credits prices nothing; the
        # UI shows two numbers, so zero coverage has to be said out loud.
        warnings.append("credits-pricing-zero-coverage")

    rate_refs = sorted(refs.values(), key=lambda item: item["rateRef"])
    for entry in rate_refs:
        entry["credits"] = round4(entry["credits"])
        entry["rub"] = round2(entry["rub"])
    return {
        "estimatedRub": round2(rub) if estimated else None,
        "credits": round4(total),
        "estimatedCredits": round4(estimated),
        "estimatedRows": estimated_rows,
        "rows": credited_rows,
        "coveragePct": round2(100.0 * estimated / total) if total else None,
        "rateRefs": rate_refs,
        # The same estimate cut into ledger rows, joined by `key` onto
        # `/api/state`; the aggregate above is still summed from its own
        # unrounded products.
        "rowEstimates": row_estimates(rows, pricing),
        "unpricedCredits": round4(sum(item["credits"] for item in unpriced)),
        "unpriced": unpriced,
        "estimateConfidence": "estimate",
        # The period of every accounted row, priced or not: a bound that only
        # covered priced rows would shrink when a price file is late.
        "periodStart": min(days) if days else None,
        "periodEnd": max(days) if days else None,
        "warnings": warnings,
    }


def attach_credit_estimates(ledger, valuation):
    """Join `valuation.rowEstimates` onto the raw ledger rows by `key`.

    The estimate never becomes part of `costRub`: the row keeps its measured
    rubles and gains a labelled block beside them. Without a valuation (missing
    or invalid price file) a row still says why it has no ruble figure, so the
    field is never absent on a row that carries credits.
    """
    estimates = {}
    for entry in (valuation or {}).get("rowEstimates") or ():
        estimates[entry["key"]] = {"rub": entry["rub"], "rateRef": entry["rateRef"],
                                   "estimateConfidence": entry["estimateConfidence"],
                                   "reason": entry["reason"]}
    for row in ledger:
        estimate = estimates.get(str(row.get("key") or ""))
        if estimate is None:
            estimate = {"rub": None, "rateRef": None, "estimateConfidence": "estimate",
                        "reason": "no-credits" if not (as_num(row.get("credits")) or 0)
                        else "no-pricing-period"}
        row["creditsEstimate"] = dict(estimate)
    return ledger
