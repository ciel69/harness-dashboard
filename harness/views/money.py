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
from harness.util.timeutil import parse_ts

# -- summary.money: the four sorts of number, one row per provider ---------- #

# The counter each provider publishes in its own block of `harness-account.jsonl`
# (M3: every provider counts for itself). PlusVibe's bill is the month's spend,
# RouterAI's `/api/v1/key` counter is `usageMonthly` (month to date); DeepSeek
# publishes a balance and no monthly counter, so its row stays `no-counter`.
COUNTER_FIELDS = {"plusvibe": "spendMonthRub", "routerai": "usageMonthly"}

# The provider M11 treats as a bill: its counter is a whole month's spend, and the
# legacy flat account line carries its fields at the top level.
BILLED_PROVIDER = "plusvibe"

# The note a row carries when its provider publishes no counter of its own.
NO_COUNTER = "no-counter"


def _money_day(row):
    """The UTC day of a session row: its `at`, else the day of its `startedAt`."""
    return pricing_day(row.get("at")) or pricing_day(str(row.get("startedAt") or "")[:10])


def _counter_period(account):
    """The month a provider's counter covers (`YYYY-MM`), or None.

    `usage_monthly` is the key's **current** month, so the counter's own period
    is the month the account line was written in: comparing it with a whole
    history would report the difference between two windows, not two readings.
    A line without a readable `at` has no period, and the whole measured sum is
    compared instead - the old behaviour, never a guessed month.
    """
    stamp = parse_ts(account.get("at")) if isinstance(account, dict) else None
    return stamp.strftime("%Y-%m") if stamp is not None else None


def _merge(first, second):
    """`first + second` with each string kept once and the order preserved."""
    out = list(first)
    for text in second:
        if text not in out:
            out.append(text)
    return out


def _provider_counter(account, provider):
    """`(counter, source)` a provider publishes for itself, or `(None, None)`.

    A counter is the provider's own accounting for the month to date and lives in
    that provider's own block of the account line (`COUNTER_FIELDS`). DeepSeek
    publishes a balance and no monthly counter: `(None, None)`, named
    `no-counter`. The counter is compared with the same month's session prices,
    never summed with them - another reader of the same money, not more money.
    """
    if not isinstance(account, dict):
        return None, None
    field = COUNTER_FIELDS.get(provider)
    if field is None:
        return None, None
    part = account.get(provider) if isinstance(account.get(provider), dict) else None
    if part is None and provider == BILLED_PROVIDER:
        # The legacy flat line kept PlusVibe's figures at the top level.
        part = account
    value = as_num(part.get(field)) if isinstance(part, dict) else None
    return (value, field) if value is not None else (None, None)


def _merge_halves(bucket):
    """Fold a provider's estimate into its measured half, as ONE measured row.

    A provider that priced some sessions and left others to a rate-driven
    estimate has two halves of one figure, and neither may print as a second row
    with the same name. The estimate side receives the whole figure - rubles in
    `estimateRub`, amount in `estimateNative` - and the sort is the stronger half.
    """
    parts = [v for v in (bucket["measuredRub"], bucket["estimateRub"])
             if v is not None]
    natives = [v for v in (bucket["native"], bucket["estimateNative"])
               if v is not None]
    bucket["estimateRub"] = sum(parts) if parts else None
    bucket["estimateNative"] = sum(natives) if natives else None
    bucket["merged"] = True
    bucket["kind"] = MEASURED


def _money_row(bucket):
    """One `rows[]` entry: its currency, its sort, its amount in that currency.

    The sort is where a number comes from (the owner's ruling, 21.11.2026):
    `measured` is the provider's own accounting - a bill, its per-request price,
    or a counter it published; `estimate` is a token-times-rate figure nothing
    measured. A counter adds nothing: it replaces the session sum as the reader
    of the same money (`gapPct`), and a provider without one is still `measured`
    when its own prices came from the provider, only named `no-counter`.

    `amount` is the figure in the row's own currency and `amountRub` what that
    same figure is worth in rubles, so the ratio between them is the fx of the
    row's day (design.md: `amount 324.41`, `currency "USD"`, `amountRub
    26675.52`). For a ruble provider the two are therefore the same number, a
    counter included: the row is the money the provider charged, and a session
    sum it is compared with (`gapPct`, `periodRub`) is never the amount. A
    provider whose currency is unknown has neither; an estimate with no `fx[]`
    period for its day keeps its amount, nulls its rubles, and never enters
    `estimatedRub`.
    """
    currency = bucket["currency"]
    estimate = bucket["estimateRub"]
    kind = bucket["kind"] if bucket["kind"] != UNKNOWN or estimate is None \
        else ESTIMATE
    if kind == MEASURED:
        # `counterRub` is the row's ruble figure (a counter, or the measured half)
        # and `native` the same money in the row's currency - one number for a
        # ruble provider. The half-measured provider holds the whole figure on
        # the estimate side, both halves in both currencies.
        native, amount_rub = bucket["native"], bucket["counterRub"]
        if bucket["merged"]:
            native, amount_rub = bucket["estimateNative"], estimate
        if amount_rub is not None and native is None and currency == "RUB":
            native = amount_rub
    elif kind == ESTIMATE:
        native = bucket["estimateNative"] if bucket["estimateNative"] is not None \
            else (estimate if currency == "RUB" else None)
        amount_rub = estimate
    else:
        native = amount_rub = None
    row = {"provider": bucket["provider"], "currency": currency, "kind": kind,
           "amount": round4(native), "amountRub": round4(amount_rub),
           "counter": bucket.get("counter"), "gapPct": bucket.get("gapPct"),
           "source": "bill" if bucket.get("counter") is not None else "sessions"}
    if bucket.get("periodRub") is not None:
        # The session sum the counter is compared with (the month to date), never
        # the amount.
        row["periodRub"] = round4(bucket["periodRub"])
    if kind == MEASURED and bucket.get("residualRub") is not None:
        # Informational: the part of the bill its sessions do not itemise. It is
        # inside `amountRub` already and is in no total.
        row["residualRub"] = round4(bucket["residualRub"])
    if bucket.get("note"):
        row["note"] = bucket["note"]
    return row


def _residual_row(bucket):
    """A second row for a provider whose measured rows have no counter but whose
    estimate is other money: the estimate is its own `estimate` row."""
    rub = bucket["estimateRub"]
    return {"provider": bucket["provider"], "currency": bucket["currency"],
            "kind": ESTIMATE,
            "amount": round4(rub if bucket["currency"] == "RUB" else None),
            "amountRub": round4(rub), "counter": None, "gapPct": None,
            "source": "sessions", "note": NO_COUNTER}


def money_rows(overhead, pricing, account=None, estimate_rub=None, estimate_usd=None):
    """`(rows, warnings)` - one row per provider, the four sorts kept apart.

    A measured row is a session the producer priced: rubles stay rubles, dollars
    are converted at the rate of that row's own day, and both sides are kept -
    the amount in the provider's currency and the rubles it is worth. A dollar
    row whose day has no `fx[]` period contributes no rubles and names the day
    (`fx-missing:<day>`) - never a neighbouring day's rate (requirement 1.4,
    M12). A provider the map does not know contributes nothing and is named
    (`currency-unknown:<p>`), never a defaulted ruble (requirement 1.2).

    A row with no provider at all is **not** a provider: it is the old
    producer's shape, whose money is already inside the PlusVibe bill.

    `estimate_rub` is `{provider: rub}` - the block's estimates, attributed to
    the provider each of them belongs to. A provider that measured nothing is
    `estimate`; one that priced part of its sessions and left the rest to a
    rate-driven estimate is ONE measured row (`_merge_halves`).
    """
    buckets = {}
    period = _counter_period(account)

    def bucket_of(provider):
        return buckets.setdefault(provider, {
            # `native` is the row's figure in its own currency and `nativeRub`
            # what it is worth in rubles.
            "provider": provider, "currency": currency_for_provider(provider),
            "native": None, "nativeRub": None, "nativePriced": False,
            "estimateNative": None, "unpricedRows": 0, "merged": False,
            "measured": None, "measuredRub": None, "estimateRub": None,
            "monthRub": None, "pricedTotal": None, "counterRub": None,
            "counter": None, "gapPct": None, "note": None, "kind": UNKNOWN,
            "warnings": []})

    for row in overhead or ():
        if row.get("kind") != "session":
            continue
        provider = str(row.get("provider") or "").strip().lower()
        amount = as_num(row.get("costRub"))
        if not provider:
            continue
        bucket = bucket_of(provider)
        if not row.get("priced"):
            # An unpriced session still knows its provider. It is not "no
            # session": it is how we know the provider did not price this one,
            # which is what tells a half-measured provider from a fully one.
            bucket["unpricedRows"] = (bucket["unpricedRows"] or 0) + 1
            continue
        if amount is None:
            continue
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
        bucket["native"] = (bucket["native"] or 0.0) + amount
        bucket["nativePriced"] = True
        bucket["pricedTotal"] = (bucket["pricedTotal"] or 0.0) + amount
        if rubric is not None:
            bucket["measuredRub"] = (bucket["measuredRub"] or 0.0) + rubric
            bucket["nativeRub"] = (bucket["nativeRub"] or 0.0) + rubric
            bucket["counterRub"] = (bucket["counterRub"] or 0.0) + rubric
            day = _money_day(row)
            if period is not None and day and day.startswith(period):
                bucket["monthRub"] = (bucket["monthRub"] or 0.0) + rubric

    # The estimate side of the same period (a counter-less dollar provider's own
    # figures or its residual sessions): `estimateRub`, never `measured`.
    for provider, rub in sorted((estimate_rub or {}).items()):
        if rub is not None:
            bucket = bucket_of(provider)
            bucket["estimateRub"] = rub
            if (estimate_usd or {}).get(provider) is not None:
                bucket["estimateNative"] = estimate_usd[provider]
            bucket["warnings"] = _merge(bucket["warnings"],
                                        currency_warnings(provider))
    # A provider that publishes a counter but no session rows is still a row:
    # its counter is the money, not a gap in the list.
    if isinstance(account, dict):
        for provider in COUNTER_FIELDS:
            if _provider_counter(account, provider)[0] is not None:
                bucket_of(provider)

    # A provider that priced part of its sessions and left the rest unpriced is
    # known only now: ONE row, as strong as its measured half (`_merge_halves`).
    # A counter settles it already - its whole figure is the money charged, and
    # the sessions it cannot itemise are the residual, never a second half.
    for provider, bucket in buckets.items():
        if bucket["pricedTotal"] is not None and bucket["unpricedRows"] \
                and _provider_counter(account, provider)[0] is None:
            _merge_halves(bucket)

    warnings = []
    extra_rows = []
    for provider in sorted(buckets):
        bucket = buckets[provider]
        counter, _source = _provider_counter(account, provider)
        bucket["counter"] = counter
        # The counter is the provider's own accounting in rubles and the row's
        # figure; the session prices of its own month are what `gapPct` compares
        # against, kept in `measuredRub` and published as `periodRub`.
        if counter is not None:
            sessions = bucket["monthRub"] if period is not None else bucket["measuredRub"]
            if sessions is not None and counter:
                bucket["gapPct"] = round4(100.0 * (sessions - counter) / counter)
            bucket["periodRub"] = sessions
            bucket["measured"] = bucket["counterRub"] = counter
            # `amount` is the same money in the row's currency: the counter for a
            # ruble provider, and no native figure for a dollar one rather than
            # borrowing rubles. `nativePriced` records that the figure is the
            # provider's own, not a session sum.
            bucket["native"] = counter if bucket["currency"] == "RUB" else None
            bucket["nativeRub"] = counter
            bucket["nativePriced"] = True
            bucket["kind"] = MEASURED
            # The counter already holds every ruble the sessions account for, so
            # the uncovered residual is inside it: shown on the row for
            # information (`residualRub`), never added to a total a second time.
            bucket["residualRub"] = bucket["estimateRub"]
            bucket["estimateRub"] = None
        elif bucket["merged"]:
            bucket["kind"] = MEASURED
        elif bucket["pricedTotal"] is not None:
            # Priced sessions of the provider's own, with no counter to compare
            # against: measured, named `no-counter` (5.3 wants the warning, never
            # the money out of `measured`). A rate-driven estimate is other money:
            # its own row.
            bucket["kind"] = MEASURED
            if bucket["estimateRub"] is not None:
                extra_rows.append(_residual_row(bucket))
                bucket["estimateRub"] = None
        elif bucket["estimateRub"] is not None:
            # Nothing was priced: the row is the estimate, and says what is
            # missing instead of carrying a half-known money in `confirmedRub`.
            bucket["kind"] = ESTIMATE
            bucket["note"] = NO_COUNTER
        if counter is None and provider != "opencode" and bucket["kind"] != UNKNOWN:
            bucket["warnings"] = _merge(bucket["warnings"], ["no-counter:%s" % provider])
        warnings = _merge(warnings, bucket["warnings"])
    rows = [_money_row(buckets[provider]) for provider in sorted(buckets)]
    rows += extra_rows
    return rows, buckets, warnings


def build_money_block(snapshot, overhead, dates=None, estimator=None, rates=None,
                      account=None):
    """`summary.money`: confirmed, estimated, their bound, and one row each.

    Additive by construction: nothing below reads `summary.cost` or
    `summary.spend`, and neither is rebuilt.

        confirmedRub  every `measured` row: a bill, a counter the provider
                      published, or the provider's own per-request prices
        estimatedRub  every `estimate` row, in rubles, never inside `confirmedRub`
        upperBoundRub confirmedRub + estimatedRub
        rows[]        one per provider, each carrying its `kind` and its `note`
        warnings[]    `currency-unknown:<p>`, `fx-missing:<day>`, `no-counter:<p>`

    A provider that named its own number is `measured` whether or not a counter
    corroborates it (the owner's ruling, 21.11.2026), so `estimatedRub` holds
    only what nothing measured - today the Kiro credit estimate - and
    `no-counter` names a gap to close, never money moved out of `confirmedRub`
    (requirement 5.3). `confirmedRub` is null - not zero - when nothing was
    confirmed, and `upperBoundRub` is the sum of the two sides (6.2/6.3).

    This block emits the three codes it owns. The reconciliation codes of task 5
    (`counter-gap`, `bill-mismatch`, `book-over-bill`, `store-divergence`) are
    appended to the same list by `views/reconcile.py`, which reads this block's
    `rows[]` and `gapPct` - the number it compares against is the input those
    codes consume.
    """
    pricing = getattr(snapshot, "pricing", None)
    rows = getattr(snapshot, "overhead", None) or overhead or ()
    estimate_rub, fx_warnings = {}, []
    estimate_usd = {}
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
                estimate_usd[provider] = (estimate_usd.get(provider) or 0.0) + per_day[day]
    provider_rows, buckets, warnings = money_rows(
        rows, pricing, account=account,
        estimate_rub={provider: round4(rub) for provider, rub in estimate_rub.items()},
        estimate_usd=estimate_usd)
    # Every total is a sum of `rows[].amountRub`, so each ruble is in exactly one
    # row and one total: upperBoundRub == sum(rows[].amountRub) by construction.
    confirmed_parts = [row["amountRub"] for row in provider_rows
                       if row["kind"] == MEASURED and row.get("amountRub") is not None]
    confirmed = sum(confirmed_parts) if confirmed_parts else None
    estimated_parts = [row["amountRub"] for row in provider_rows
                       if row["kind"] == ESTIMATE and row.get("amountRub") is not None]
    estimated = sum(estimated_parts) if estimated_parts else None
    upper = round4((confirmed or 0.0) + (estimated or 0.0)) \
        if (confirmed is not None or estimated is not None) else None
    warnings = _merge(warnings, fx_warnings)
    return {"confirmedRub": round4(confirmed), "estimatedRub": round4(estimated),
            "upperBoundRub": upper, "rows": provider_rows, "warnings": warnings}

