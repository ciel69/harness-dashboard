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

# The note a row carries when its provider publishes no counter of its own
# (requirement 5.3, design.md's API example).
NO_COUNTER = "no-counter"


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
    """`(counter, source)` a provider publishes for itself, or `(None, None)`.

    PlusVibe is the only provider the account line carries a bill for
    (`spendMonthRub` in every row of `harness-account.jsonl`), so the bill is its
    counter and its `gapPct` is the difference between the bill and the sum of
    its session prices. DeepSeek publishes a balance and no monthly counter, and
    RouterAI has no counter source at all in `harness-account.jsonl`, so both
    answer `(None, None)` and are named `no-counter` (requirement 5.3, 5.1 -
    collecting `/api/v1/key.usage` is not wired yet, see `docs/money-rules.md`
    section 2: the counter exists at the provider, we simply do not read it).
    """
    if not isinstance(account, dict) or provider != BILLED_PROVIDER:
        return None, None
    part = account.get(provider) if isinstance(account.get(provider), dict) else account
    value = as_num(part.get("spendMonthRub"))
    return (value, "spendMonthRub") if value is not None else (None, None)


def _money_row(bucket):
    """One `rows[]` entry: its currency, its sort, its amount in that currency.

    The sort is what the number is, not what priced it:

    * `measured` for a provider whose figure is a bill or a provider-reported
      per-request price **and a counter that can confirm it** - PlusVibe's bill
      and RouterAI's own session prices (requirement 5.1 keeps its numbers even
      though its counter is not collected yet);
    * `estimate` for a provider with no counter at all - DeepSeek reports a
      balance and nothing else, so its dollars are an estimate with the note
      `no-counter` (design.md's API example, requirement 5.3).

    `amount` is the figure in the row's own currency and `amountRub` what that
    same figure is worth in rubles, so the ratio between them is the fx of the
    row's day (design.md's example: `amount 324.41`, `currency "USD"`,
    `amountRub 26675.52`). A reader comparing providers by `amount` compares
    dollars to dollars and rubles to rubles, never one to the other. A provider
    whose currency is unknown has neither. An estimate that could not be
    converted - no `fx[]` period for its day - keeps `amount` and
    `amountRub: null`, never a zero, and never enters `estimatedRub`.
    """
    currency = bucket["currency"]
    measured, estimate = bucket["measured"], bucket["estimateRub"]
    kind = bucket["kind"]
    if kind == UNKNOWN and estimate is not None:
        kind = ESTIMATE
    if kind == ESTIMATE:
        native = bucket["estimateNative"] if bucket["estimateNative"] is not None \
            else (estimate if currency == "RUB" else None)
        amount_rub = estimate
    elif currency is not None:
        native = bucket["native"]
        amount_rub = bucket["nativeRub"] if bucket["nativeRub"] is not None \
            else (native if currency == "RUB" else None)
    else:
        native = amount_rub = None
    row = {"provider": bucket["provider"], "currency": currency, "kind": kind,
           "amount": round4(native), "amountRub": round4(amount_rub),
           "counter": bucket.get("counter"), "gapPct": bucket.get("gapPct"),
           "source": "bill" if bucket.get("counter") is not None else "sessions"}
    if kind == MEASURED and bucket.get("residualRub") is not None:
        # Informational only: the part of the bill its sessions do not itemise.
        # It is inside `amountRub` already and is in no total.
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
            # The provider's own figure and the rubles it is worth. They are two
            # numbers on purpose: `amount` is in the row's currency, `amountRub`
            # is that amount at the rate of the day, and the ratio between them
            # is the fx a reader can check.
            "native": None, "nativeRub": None, "nativePriced": False,
            "estimateNative": None,
            "measured": None, "measuredRub": None, "estimateRub": None,
            "counter": None, "gapPct": None, "note": None, "kind": UNKNOWN,
            "priced": False, "warnings": []})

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
        bucket["native"] = (bucket["native"] or 0.0) + amount
        bucket["nativePriced"] = True
        bucket["priced"] = True
        if rubric is not None:
            bucket["measuredRub"] = (bucket["measuredRub"] or 0.0) + rubric
            bucket["nativeRub"] = (bucket["nativeRub"] or 0.0) + rubric

    # The estimate side of the same period (a provider's residual sessions, or a
    # counter-less dollar provider's own figures). It is added to `estimateRub`,
    # never to `measured`.
    for provider, rub in sorted((estimate_rub or {}).items()):
        if rub is None:
            continue
        bucket = bucket_of(provider)
        bucket["estimateRub"] = rub
        if (estimate_usd or {}).get(provider) is not None:
            bucket["estimateNative"] = estimate_usd[provider]
        bucket["warnings"] = _merge(bucket["warnings"], currency_warnings(provider))

    # A provider that publishes a bill but no session rows still has money:
    # its bill is a row of its own, not a gap in the list.
    if isinstance(account, dict) and isinstance(account.get(BILLED_PROVIDER), dict):
        if as_num(account[BILLED_PROVIDER].get("spendMonthRub")) is not None:
            bucket_of(BILLED_PROVIDER)

    warnings = []
    extra_rows = []
    for provider in sorted(buckets):
        bucket = buckets[provider]
        counter, _source = _provider_counter(account, provider)
        bucket["counter"] = counter
        # The bill is the provider's own measurement in rubles; the rubles of
        # the session prices of the same period are its other reader, never an
        # addition - one bill, not two. `gapPct` is how far the two differ.
        if counter is not None:
            sessions = bucket["measuredRub"]
            if sessions is not None:
                bucket["gapPct"] = round4(100.0 * (sessions - counter) / counter) \
                    if counter else None
            bucket["measuredRub"] = counter
            bucket["measured"] = counter
            # The bill is the provider's own number: `amount` and `amountRub`
            # are one figure in rubles, so both are the bill and their ratio
            # is 1 - never a null where the provider did report a figure.
            bucket["native"] = counter
            bucket["nativeRub"] = counter
            bucket["nativePriced"] = True
            bucket["kind"] = MEASURED
            # The bill already holds every ruble the sessions account for, so the
            # uncovered residual is inside it: shown on the row for information
            # (`residualRub`), never added to a total a second time.
            bucket["residualRub"] = bucket["estimateRub"]
            bucket["estimateRub"] = None
        elif bucket["priced"] and bucket["currency"] == "RUB":
            # Provider-reported per-request prices in rubles with no counter to
            # confirm them: measured, and named `no-counter` (RouterAI today -
            # its `/api/v1/key.usage` is not collected yet, so 5.1 cannot run).
            # An estimate of the same provider is other money: its own row.
            bucket["kind"] = MEASURED
            if bucket["estimateRub"] is not None:
                extra_rows.append(_residual_row(bucket))
                bucket["estimateRub"] = None
        elif bucket["priced"] or bucket["estimateRub"] is not None:
            # No counter, so nothing here is confirmed: the priced sessions and
            # the unpriced dollars are both estimates and are ONE row. Every
            # ruble lands in `estimateRub` exactly once, and `amount` carries the
            # same two parts in the row's own currency.
            parts = [v for v in (bucket["measuredRub"], bucket["estimateRub"]) if v is not None]
            natives = [v for v in (bucket["native"], bucket["estimateNative"]) if v is not None]
            bucket["estimateRub"] = sum(parts) if parts else None
            bucket["estimateNative"] = sum(natives) if natives else None
            bucket["measured"] = None
            bucket["measuredRub"] = None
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
    `summary.spend`, and neither is rebuilt - the block is added beside them and
    their keys and nesting stay exactly as they were.

        confirmedRub  the rows a counter confirms: a provider bill, or its own
                      session prices while its counter is not collected yet
        estimatedRub  every `estimate` row, in rubles, never inside `confirmedRub`
        upperBoundRub confirmedRub + estimatedRub
        rows[]        one per provider, each carrying its `kind` and its `note`
        warnings[]    `currency-unknown:<p>`, `fx-missing:<day>`, `no-counter:<p>`

    A provider with no counter cannot confirm anything, so its dollars are an
    estimate and stay out of `confirmedRub` (requirement 5.3) - the confirmed
    total is the money a counter or a provider's own price actually reports.

    `confirmedRub` is null - not zero - when nothing was confirmed, and
    `upperBoundRub` is the sum of the two sides: null only when both are null
    (requirement 6.2/6.3 read these two; the hero row itself is task 6).

    The reconciliation codes of task 5 (`counter-gap`, `bill-mismatch`,
    `book-over-bill`, `store-divergence`) are deliberately absent: this task
    emits only the three codes it owns. `gapPct` per row is the counter gap as a
    number, which is the input those codes will read.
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

