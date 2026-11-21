"""`views/money.py` - `summary.money`: the four sorts of number, per provider.

`.opencode/specs/money-truth/requirements.md` 1.1-1.4 and 3.1-3.3. The block is
additive: it is built beside `summary.cost` and `summary.spend` and reads
neither of them, so their keys, values and nesting stay exactly as they were.

One row per provider, and the four sorts kept apart:

    measured   a provider bill, or a session price the producer recorded
    estimate   tokens times a rate - the sessions a bill covers only in bulk
    weight     the dimensionless allocation weight (task 4; never money here)
    unknown    a `null` with the word for it, never `0 RUB`

The provider's currency comes from the one map in `domain.currency`, the rate
from `domain.credits.rub_from_usd` on the row's own day, and a missing rate or
an unknown provider is named in `warnings` instead of being guessed.

It is a module of its own for the 400-line budget of `views/spend.py`
(requirement 5.1 of `backend-structure`): the credit block and the money block
share one subject but not one reason to change.
"""
from __future__ import annotations

from harness.domain.currency import ESTIMATE, MEASURED, UNKNOWN, \
    currency_for_provider, currency_warnings, rub_from_usd_or_none
from harness.domain.credits import pricing_day
from harness.domain.money import session_currency
from harness.util.numbers import as_num, round4

# -- summary.money: the four sorts of number, one row per provider ---------- #

# What M11 counts as a measured bill: the provider that publishes a monthly bill
# of its own (`spendMonthRub`). RouterAI's counter is the sum of its own row
# prices, so adding it would count the same money twice - task 5 compares the two
# instead of summing them.
BILLED_PROVIDER = "plusvibe"


def _money_day(row):
    """The UTC day of a session row: its `at`, else the day of its `startedAt`."""
    return pricing_day(row.get("at")) or pricing_day(str(row.get("startedAt") or "")[:10])


def _merge(first, second):
    """`first + second` with each string kept once and the order preserved."""
    out = list(first)
    for text in second:
        if text not in out:
            out.append(text)
    return out


def _provider_counter(account, provider):
    """The counter a provider publishes for itself, or None when it has none.

    PlusVibe is the only provider the account line carries a bill for
    (`spendMonthRub`); a new provider adds its own branch here together with its
    currency (M6). DeepSeek publishes a balance and no monthly counter, so it
    answers None and is named `no-counter` (requirement 5.3).
    """
    if not isinstance(account, dict) or provider != BILLED_PROVIDER:
        return None, None
    part = account.get(provider) if isinstance(account.get(provider), dict) else account
    value = as_num(part.get("spendMonthRub"))
    return (value, "spendMonthRub") if value is not None else (None, None)


def _money_row(bucket):
    """One `rows[]` entry: its currency, its sort, its amount in that currency.

    `kind` is decided by what measured it, never by what was converted: a
    DeepSeek row is `measured` dollars (the producer priced each session) and
    `amountRub` carries what those dollars became at the day's rate. A row with
    no currency at all has no amount either - its money is unknown, and the
    estimate beside it stays in `estimateRub` rather than pretending to be the
    row's own figure.
    """
    currency = bucket["currency"]
    measured, estimate = bucket["measured"], bucket["estimateRub"]
    amount = measured if measured is not None else (
        estimate if currency is not None else None)
    row = {"provider": bucket["provider"], "currency": currency,
           "kind": MEASURED if measured is not None else (
               ESTIMATE if estimate is not None else UNKNOWN),
           "amount": round4(amount),
           "amountRub": round4(bucket["measuredRub"] if measured is not None
                               else estimate),
           "counter": bucket.get("counter"), "gapPct": None,
           "source": "bill" if bucket.get("counter") is not None else "sessions"}
    if measured is not None and estimate is not None:
        row["estimateRub"] = round4(estimate)
    return row


def money_rows(overhead, pricing, account=None, estimate_rub=None):
    """`(rows, warnings)` - one row per provider, the four sorts kept apart.

    A measured row is a session the producer priced: rubles stay rubles, dollars
    are converted at the rate of that row's own day, and both sides are kept -
    the amount in the provider's currency and the rubles it is worth. A dollar
    row whose day has no `fx[]` period contributes no rubles and names the day
    (`fx-missing:<day>`) - never a neighbouring day's rate (requirement 1.4,
    M12). A provider the map does not know contributes nothing and is named
    (`currency-unknown:<p>`), never a defaulted ruble (requirement 1.2).

    A row with no provider at all is **not** a provider: it is the old
    producer's shape, whose money is already inside the PlusVibe bill, so it
    gives no row of its own - one invented `""` provider would print an empty
    name on the page and count the same money twice.

    `estimate_rub` is `{provider: rub}` - the block's estimates, attributed to
    the provider each of them belongs to. An estimate is not measured money: it
    never enters `measured`, and its provider's row is `estimate` unless the same
    provider also measured something of its own.
    """
    buckets = {}

    def bucket_of(provider):
        return buckets.setdefault(provider, {
            "provider": provider, "currency": currency_for_provider(provider),
            "measured": None, "measuredRub": None, "estimateRub": None,
            "warnings": []})

    for row in overhead or ():
        if row.get("kind") != "session":
            continue
        provider = str(row.get("provider") or "").strip().lower()
        amount = as_num(row.get("costRub"))
        if not row.get("priced") or amount is None or not provider:
            continue
        bucket = bucket_of(provider)
        currency = session_currency(row)
        bucket["warnings"] = _merge(bucket["warnings"], currency_warnings(provider))
        if currency == "USD":
            rub, missing = rub_from_usd_or_none(amount, _money_day(row), pricing)
            if rub is None:
                # No rate for that day: the amount is still measured, its rubles
                # are not - the day is named and the row keeps `amountRub: null`.
                bucket["warnings"] = _merge(bucket["warnings"], missing)
                rubric = None
            else:
                rubric = rub
        elif currency == "RUB":
            rubric = amount
        else:
            continue
        bucket["measured"] = (bucket["measured"] or 0.0) + amount
        if rubric is not None:
            bucket["measuredRub"] = (bucket["measuredRub"] or 0.0) + rubric

    for provider, rub in sorted((estimate_rub or {}).items()):
        if rub is None:
            continue
        bucket = bucket_of(provider)
        bucket["estimateRub"] = rub
        bucket["warnings"] = _merge(bucket["warnings"], currency_warnings(provider))

    warnings = []
    for provider in sorted(buckets):
        bucket = buckets[provider]
        counter, _source = _provider_counter(account, provider)
        bucket["counter"] = counter
        # The bill measures the provider's own money in rubles; the rubles of
        # the session prices of the same period are its other reader, never an
        # addition - one bill, not two.
        if counter is not None:
            bucket["measuredRub"] = counter
        if counter is None and provider != "opencode" \
                and (bucket["measured"] is not None or bucket["estimateRub"] is not None):
            # A provider we have money for, with no counter of its own: named,
            # not silenced (requirement 5.3).
            bucket["warnings"] = _merge(bucket["warnings"], ["no-counter:%s" % provider])
        warnings = _merge(warnings, bucket["warnings"])
    return [_money_row(buckets[provider]) for provider in sorted(buckets)], warnings


def build_money_block(snapshot, overhead, dates=None, estimator=None, rates=None,
                      account=None):
    """`summary.money`: confirmed, estimated, their bound, and one row each.

    Additive by construction: nothing below reads `summary.cost` or
    `summary.spend`, and neither is rebuilt - the block is added beside them and
    their keys and nesting stay exactly as they were.

        confirmedRub  the provider bill, plus the measured session prices
        estimatedRub  the estimates, in rubles, never inside `confirmedRub`
        upperBoundRub confirmedRub + estimatedRub
        rows[]        one per provider, each carrying its `kind`
        warnings[]    `currency-unknown:<p>`, `fx-missing:<day>`, `no-counter:<p>`

    `confirmedRub` is null - not zero - when nothing was measured, and
    `upperBoundRub` is null with it: a bound over an unknown is still unknown,
    while a measured bill with an empty estimate side is a bound of its own
    (requirement 6.2/6.3 read these two; the hero row itself is task 6).

    The reconciliation codes of task 5 (`counter-gap`, `bill-mismatch`,
    `book-over-bill`, `store-divergence`) are deliberately absent: this task
    emits only the three codes it owns.
    """
    pricing = getattr(snapshot, "pricing", None)
    rows = getattr(snapshot, "overhead", None) or overhead or ()
    estimate_rub, fx_warnings = {}, {}
    if estimator is not None:
        block, _by_day, unpriced_usd = estimator(rows, rates or {}, dates)
        if block.get("rub") is not None:
            estimate_rub[BILLED_PROVIDER] = block["rub"]
        # The unpriced dollar sessions, converted day by day: the rate is the
        # one of the day the money was spent, never a neighbouring day's.
        for provider, per_day in sorted((unpriced_usd or {}).items()):
            for day in sorted(per_day):
                rub, missing = rub_from_usd_or_none(per_day[day], day, pricing)
                if rub is None:
                    fx_warnings = _merge(fx_warnings, missing)
                    continue
                estimate_rub[provider] = (estimate_rub.get(provider) or 0.0) + rub
    provider_rows, warnings = money_rows(
        rows, pricing, account=account,
        estimate_rub={provider: round4(rub) for provider, rub in estimate_rub.items()})
    confirmed_parts = [row["amountRub"] for row in provider_rows
                       if row["kind"] == MEASURED and row.get("amountRub") is not None]
    confirmed = sum(confirmed_parts) if confirmed_parts else None
    estimated_parts = []
    for row in provider_rows:
        amount = row.get("amountRub") if row["kind"] == ESTIMATE else row.get("estimateRub")
        if amount is not None:
            estimated_parts.append(amount)
    estimated = sum(estimated_parts) if estimated_parts else None
    upper = round4(confirmed + (estimated or 0.0)) if confirmed is not None else None
    warnings = _merge(warnings, fx_warnings)
    return {"confirmedRub": round4(confirmed), "estimatedRub": round4(estimated),
            "upperBoundRub": upper, "rows": provider_rows, "warnings": warnings}

