"""Money: what a row costs and what a day sums to, in the currency it is in.

`.opencode/specs/backend-structure/design.md`: `domain/money.py` - rubles and
dollars are never added to each other, an unknown price is `None` and never a
zero, and an estimate is labelled as one.

W1 moved the functions from the old `serve.py` verbatim, together with the
helpers they read. The helpers are here rather than left behind on purpose: a
moved function cannot be "bit-identical" while it resolves part of its own
arithmetic through an outside module, and W3's `views/*` must be able to call
`spend_components` without a layer edge the layering test forbids.

The evidence layer - implied price, the pair median, `price_flag` and
`derive_model_rates` - is one import away in `domain.rates`: a second reason for
a module to change, and this one stays inside the 400-line budget.

What is deliberately **not** here: `session_total_tokens`, `estimate_session_rub`
and `estimated_sessions`. They belong to the same block but W1 did not move
them, so `domain.rates` cannot call `session_total_tokens`; it inlines that very
expression, and says so at the call site. W5b put the three in
`harness/selftest/support.py`, where their last reader is.
"""
from harness.domain.credits import pricing_day, rate_at, row_credit_day, rub_from_usd, \
    subscriptions_for_day
from harness.domain.currency import PROVIDER_CURRENCY, currency_for_provider
from harness.domain.rates import median_price_index, price_flag
from harness.util.numbers import as_num, round4

# `row_credit_day` is the credits helper, so it lives in `domain.credits` and is
# imported above; this module re-exports the same object under the same name, so
# its own call sites read unchanged and there is never a second body to drift.
# `money -> credits` is an allowed edge; the reverse must not appear.
#
# `PROVIDER_CURRENCY` and `currency_for_provider` are the same deal one layer
# over: `domain.currency` is the one place the map lives (requirement 1.1), and
# this module re-exports both names so its own callers - `session_currency`,
# `currency_for_work` and the selftest fixture - read one map, never a copy.

# A PlusVibe session is the same bill as the provider invoice of its day.
RESIDUAL_PROVIDER = "plusvibe"

# The decimal place an allocation is written at: the kopeck is the ruble's
# hundredth, and 4 decimals is what the rest of the money blocks round to.
ALLOCATION_DECIMALS = 4


def allocate_bill(bill_rub, weights):
    """Shares of `bill_rub` proportional to `weights`, summing to it exactly.

    Rule M8 of `docs/money-rules.md`: a provider that publishes no per-request
    price is shared by weight, `bill * weight / sum(weight)`, and the shares are
    the bill **by construction** - a sum that misses the invoice by a kopeck is
    a defect of the allocation, not an acceptable rounding.

    Each share is rounded to `ALLOCATION_DECIMALS` and the residual - positive or
    negative - is added to the share of the largest weight. That keeps every
    other share at its exact rounded value and puts the whole error where it is
    least visible (the biggest number), so the sum is `bill_rub` to the kopeck.

    A `None` or negative bill, no weights, weights that sum to zero, or weights
    that are not a positive number share out `0.0` each and nothing is divided:
    no bill means no allocation, and the caller decides what that means. The
    return is a list of floats, one per weight, in the same order.
    """
    weights = list(weights or ())
    shares = [0.0] * len(weights)
    if not weights or not isinstance(bill_rub, (int, float)) \
            or isinstance(bill_rub, bool) or bill_rub <= 0:
        return shares
    known = []
    for index, weight in enumerate(weights):
        value = weight if isinstance(weight, (int, float)) and not isinstance(weight, bool) \
            else 0.0
        known.append(max(float(value), 0.0))
    total = sum(known)
    if not total:
        return shares
    largest = known.index(max(known))
    spent = 0.0
    for index, weight in enumerate(known):
        if index == largest:
            continue
        shares[index] = round(bill_rub * weight / total, ALLOCATION_DECIMALS)
        spent += shares[index]
    shares[largest] = round(bill_rub - spent, ALLOCATION_DECIMALS)
    return shares


def is_kiro_model(name):
    """A Kiro model name carries no `provider/` prefix: `claude-*`, `glm-*`, ..."""
    text = str(name or "").strip()
    return bool(text) and "/" not in text


def currency_for_work(model):
    """The currency of the work part of a row, read from its model, by role.

    A composed model (`claude-opus-5.5,deepseek/...`) is split on the comma and
    the first part with a provider prefix decides: the Kiro name in front of it
    belongs to the credit half, and the gates are rubles whatever the model was.
    """
    for part in str(model or "").split(","):
        text = part.strip()
        if not text or is_kiro_model(text):
            continue
        return currency_for_provider(text.split("/", 1)[0])
    return None


def session_currency(row):
    """A session row's currency: its own `currency`, else its provider, else None."""
    value = row.get("currency")
    if isinstance(value, str) and value.strip():
        return value.strip().upper()
    return currency_for_provider(row.get("provider"))


def row_is_priced(row):
    """costReported counts the dispatches the billing could price. Zero means
    unknown, and an unknown price is not zero rubles."""
    return (row.get("costReported") or 0) > 0


def work_breakdown(row):
    """`(rub, usd, credits, unpriced_rows)` for one ledger row, by role.

    The work part takes its currency from the model; the gates always went
    through PlusVibe, so they are rubles - the assumption is counted in
    `gate-currency-defaulted:<n>` and never made silently.
    """
    if not row_is_priced(row):
        return 0.0, 0.0, 0.0, 0
    rub = usd = 0.0
    work = row.get("costWorkRub")
    if work:
        currency = currency_for_work(row.get("model"))
        if currency == "RUB":
            rub += work
        elif currency == "USD":
            usd += work
        else:
            return rub, usd, row.get("credits") or 0.0, 1
    gates = (row.get("costGateRoutineRub") or 0.0) + (row.get("costGateDeepRub") or 0.0)
    rub += gates
    return rub, usd, row.get("credits") or 0.0, 0


def session_parts(row):
    """`(rub, usd, unreconciled)` of a session row split per message, or None.

    The producer writes `parts = {rub, usd}` and the remainder `unreconciled`
    when a session switched providers mid-flight; a row without a well-formed
    `parts` object has no split and returns None. `unreconciled` is a unit-less
    remainder, not money: it never enters either currency part.
    """
    parts = row.get("parts")
    if not isinstance(parts, dict):
        return None
    rub = as_num(parts.get("rub")) or 0.0
    usd = as_num(parts.get("usd")) or 0.0
    remainder = as_num(row.get("unreconciled")) or 0.0
    if remainder < 0:
        remainder = 0.0
    return rub, usd, remainder


def spend_components(rows, overhead, pricing, valuation_ok, dates=None):
    """The parts of every day of the window, unrounded, plus what could not be priced.

    `rows` are the ledger rows; `overhead` is the raw overhead file, which is
    where the residual invoice and the Kiro credit rows live. A day's rubles
    prefer the provider invoice over the PlusVibe rows of that day, and the
    invoice is never added on top of them; other ruble providers (RouterAI) are
    added either way. When the price file did not pass validation there is no
    rate and no tariff, so every estimated part is None and the day keeps only
    the rubles it measured.
    """
    provider_day = {}
    for row in overhead or ():
        if row.get("kind") == "residual" and row.get("providerTotalRub") is not None:
            provider_day[row["at"]] = row["providerTotalRub"]

    # Requirement 10.5: the median implied price is built once, before any row
    # is summed, from the rows that the paged split already reconciled.
    medians = median_price_index(overhead)
    thin_pairs = 0
    unverified_units = 0.0
    unverified_sessions = 0
    unverified_by_day = {}

    def blank():
        return {"rub": 0.0, "plusvibe": 0.0, "usd": 0.0, "rubRows": 0,
                "credits": 0.0, "kiro": 0.0, "unpricedRows": 0}

    def add_rub(bucket, amount):
        """A ruble part exists only when a row actually contributed one.

        `rub` is rounded and reported on the strength of this counter, not of
        the sum: no ruble row and ruble rows that happen to cancel out to zero
        are different answers, and only the first one is `null`.
        """
        bucket["rub"] += amount
        if amount:
            bucket["rubRows"] += 1

    def unverify(day, amount):
        """Count an amount the split could not attribute to a currency."""
        nonlocal unverified_units, unverified_sessions
        unverified_units += amount
        unverified_sessions += 1
        unverified_by_day[day] = unverified_by_day.get(day, 0.0) + amount

    parts, unpriced_rows, defaulted_gates = {}, 0, 0
    for row in rows:
        day = row_credit_day(row)
        if not day:
            continue
        rub, usd, credits, unpriced = work_breakdown(row)
        unpriced_rows += unpriced
        # Requirement 1.2: a priced row's gates are rubles, and a row that does
        # not say so is defaulted - which the warnings count.
        if row_is_priced(row) and (row.get("costGateRoutineRub") or row.get("costGateDeepRub")):
            evidence = row.get("currencyEvidence")
            if not evidence or evidence == "gate-default-rub":
                defaulted_gates += 1
        bucket = parts.setdefault(day, blank())
        add_rub(bucket, rub)
        bucket["usd"] += usd
        bucket["credits"] += credits
        bucket["unpricedRows"] += unpriced

    for row in overhead or ():
        kind = row.get("kind")
        day = pricing_day(row.get("at"))
        if not day:
            continue
        bucket = parts.setdefault(day, blank())
        if kind == "session":
            if not row.get("priced") or row.get("costRub") is None:
                if session_currency(row) is None:
                    bucket["unpricedRows"] += 1
                    unpriced_rows += 1
                continue
            # Requirement 10.4: the per-message split wins over `currency`. The
            # row's remainder is not money and is counted apart from both sums.
            split = session_parts(row)
            if split is not None:
                part_rub, part_usd, remainder = split
                add_rub(bucket, part_rub)
                provider = str(row.get("provider") or "").strip().lower()
                if provider in ("", RESIDUAL_PROVIDER):
                    bucket["plusvibe"] += part_rub
                bucket["usd"] += part_usd
                if remainder:
                    unverify(day, remainder)
                continue
            flag, verdict = price_flag(row, medians)
            if verdict == "thin":
                thin_pairs += 1
            if flag == "inconsistent":
                # Requirement 10.5: a row whose price is off its pair's median
                # is not folded into a currency - its whole cost is unverified.
                unverify(day, row["costRub"])
                continue
            currency = session_currency(row)
            if currency == "USD":
                bucket["usd"] += row["costRub"]
            elif currency == "RUB":
                # A PlusVibe session is the same bill as the account invoice. A
                # row that names no provider is the old producer and is the
                # PlusVibe shape too.
                provider = str(row.get("provider") or "").strip().lower()
                if provider in ("", RESIDUAL_PROVIDER):
                    bucket["plusvibe"] += row["costRub"]
                add_rub(bucket, row["costRub"])
            else:
                bucket["unpricedRows"] += 1
                unpriced_rows += 1
        elif kind == "kiro":
            bucket["kiro"] += row.get("credits") or 0.0

    # Requirement 4.2: the invoice replaces the PlusVibe rows of its own day -
    # it is never added to them, and every other ruble provider stays as is.
    for day, total in provider_day.items():
        bucket = parts.get(day)
        if bucket is None:
            continue
        bucket["rub"] = bucket["rub"] - bucket["plusvibe"] + total
        bucket["basis"] = "provider"

    # A subscription runs on days that carry no rows at all, so the days of the
    # window are made here, not by whatever the rows happened to touch.
    for day in dates or ():
        if day not in parts:
            parts[day] = blank()

    days = {}
    for day, bucket in parts.items():
        credits = max(bucket["kiro"], bucket["credits"])
        # Requirement 10.4: a ruble part exists only when a row contributed a
        # ruble amount. A day whose only money is unverified has `rub: null`,
        # never a rounded 0.0, and `unverified` never makes a day `measured`.
        known_rub = bucket["rubRows"] or bucket.get("basis") == "provider"
        rub = round4(bucket["rub"]) if known_rub else None
        unverified_day = round4(unverified_by_day.get(day, 0.0))
        usd_rub = rub_from_usd(bucket["usd"], day, pricing) if bucket["usd"] else None
        credits_rub = None
        if credits and valuation_ok:
            rate, _ref = rate_at(pricing, day)
            credits_rub = credits * rate if rate is not None else None
        subs = subscriptions_for_day(day, pricing) if valuation_ok else []
        subs_rub = round4(sum(item["rub"] for item in subs)) if subs else None
        days[day] = {
            "rub": rub,
            "usdRub": round4(usd_rub),
            "creditsRub": round4(credits_rub),
            "subscriptionsRub": subs_rub,
            "unverified": unverified_day or None,
            "basis": bucket.get("basis", "rows"),
            "unpricedRows": bucket["unpricedRows"],
            "parts": {"rub": rub, "usd": round4(usd_rub), "credits": round4(credits_rub),
                      "subscriptions": [{"id": item["id"], "usd": item["usd"],
                                         "rub": round4(item["rub"])} for item in subs]},
        }
    return days, {"rows": unpriced_rows, "gateDefaulted": defaulted_gates,
                  "unverified": {"units": round4(unverified_units),
                                 "sessions": unverified_sessions},
                  "thinPairs": thin_pairs}
