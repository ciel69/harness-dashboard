"""How strong the price evidence is: a session's implied price, and model rates.

`.opencode/specs/backend-structure/design.md`: `domain/money.py` carries the
money; this is the second reason a module changes - the evidence behind an
estimate. It holds what the carrier grouped under one "spend" banner:

* `implied_price` and `median_price_index` - what a session's own cost says it
  costs per million tokens, and the median of that per `(provider, model)`;
* `price_flag` - whether one session is off its pair's median by more than 5x;
* `derive_model_rates` - a blended ruble rate learned from the dispatches whose
  money is known, labelled `blended` because one priced request cannot separate
  input, output and cache tokens.

`domain.money` imports `median_price_index` and `price_flag` from here, so this
module may not import `domain.money` back. The two helpers `price_flag` and
`median_price_index` read - `session_parts` and `currency_for_work` - are
therefore defined here as well as in `domain.money`: one drop-in import cycle
either way, and the carrier itself carries both copies today. They are three
lines each; the tests pin the numbers both copies produce.
"""
import statistics

from harness.domain.currency import PROVIDER_CURRENCY
from harness.util.numbers import as_num

# A session row's implied price is checked against its `(provider, model)` pair.
MIN_CHECKED_SESSION_ROWS = 5
INCONSISTENT_HIGH = 5.0
INCONSISTENT_LOW = 0.2

# `PROVIDER_CURRENCY` comes from `domain.currency`, which is the one place the
# map lives (requirement 1.1). This module imports it and keeps no copy: the
# same object `domain.money` re-exports, so the two cannot drift.

# A model's rate is derived from a priced dispatch only once **at least one** of
# its rows carries this many tokens: a single 100 000+ token dispatch is real
# evidence, while a handful of short rows that merely add up to the same figure
# would let one rounding step set the price. Below it the rate is not guessed.
MIN_RATE_TOKENS = 100000
# The label every derived rate carries. A single priced row cannot separate the
# input, output and cache parts of the bill, so the rate is blended over all
# three - and says so instead of pretending to be three true prices.
BLENDED_CONFIDENCE = "blended"
ESTIMATE_REASON = "rate-from-priced-dispatches"


def session_parts(row):
    """`(rub, usd, unreconciled)` of a session row split per message, or None.

    The copy `price_flag` reads. `domain.money` defines the same body for its
    own `spend_components`; this module cannot import it without a cycle.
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


def is_kiro_model(name):
    """A Kiro model name carries no `provider/` prefix: `claude-*`, `glm-*`, ...

    The copy `currency_for_work` reads; see the module docstring.
    """
    text = str(name or "").strip()
    return bool(text) and "/" not in text


def currency_for_work(model):
    """The currency of the work part of a row, read from its model, by role.

    The copy `derive_model_rates` reads. `domain.money` defines the same body
    for `work_breakdown`; this module cannot import it without a cycle.
    """
    for part in str(model or "").split(","):
        text = part.strip()
        if not text or is_kiro_model(text):
            continue
        return PROVIDER_CURRENCY.get(text.split("/", 1)[0].strip().lower())
    return None


def implied_price(row):
    """`costRub / ((tokensIn + cacheRead) / 1e6)`, or None when it has no scale."""
    tokens = (as_num(row.get("tokensIn")) or 0.0) + (as_num(row.get("cacheRead")) or 0.0)
    cost = as_num(row.get("costRub"))
    if tokens <= 0 or not cost or cost <= 0:
        return None
    return cost / (tokens / 1e6)


def median_price_index(overhead):
    """The median implied price per `(provider, model)` over the window.

    Only rows that the split paged could be trusted go in: a row with `parts`
    and nothing left unreconciled. A historical row without `parts` cannot be
    used to judge its own kind, and an empty pair or a row with no price scale
    says nothing about the pair. The list stays a list, so `len` of it is the
    pair's sample count when a `(provider, model)` pair is checked.
    """
    samples = {}
    for row in overhead or ():
        if row.get("kind") != "session":
            continue
        parts = session_parts(row)
        if parts is None or parts[2]:
            continue
        provider = str(row.get("provider") or "").strip()
        model = str(row.get("model") or "").strip()
        if not provider or not model:
            continue
        price = implied_price(row)
        if price is None:
            continue
        samples.setdefault((provider, model), []).append(price)
    return samples


def price_flag(row, medians):
    """`(flag, verdict)` for one session row that has no `parts`.

    `flag` is `"inconsistent"` when the implied price is more than 5x off its
    pair's median or less than a fifth of it, else None. `verdict` explains a
    skip - "unpriced" for a row or pair that cannot be judged at all, "thin"
    for a pair below `MIN_CHECKED_SESSION_ROWS` - and is "clean" otherwise.
    """
    provider = str(row.get("provider") or "").strip()
    model = str(row.get("model") or "").strip()
    if not provider or not model:
        return None, "unpriced"
    samples = medians.get((provider, model))
    if not samples:
        return None, "unpriced"
    if len(samples) < MIN_CHECKED_SESSION_ROWS:
        return None, "thin"
    price = implied_price(row)
    if price is None:
        return None, "clean"
    ratio = price / statistics.median(samples)
    if ratio > INCONSISTENT_HIGH or ratio < INCONSISTENT_LOW:
        return "inconsistent", "clean"
    return None, "clean"


def derive_model_rates(rows):
    """A blended ruble rate per model, from the ledger rows that were priced.

    The evidence is the dispatches whose money is known: a row with
    `costWorkRub > 0`, a `model` and tokens. For each model the rate is the
    ratio of the totals, never the mean of per-row ratios:

        rate = SUM costWorkRub / SUM (tokensIn + tokensOut + cacheRead)

    The rate is **blended** across input, output and cache tokens because a
    single priced row cannot separate them: the provider publishes one figure
    for the whole request, so any three-way split would be invented. The rate
    is therefore labelled `confidence: "blended"` and the estimate built from
    it is an approximation, never a measurement.

    Only a row whose work part is rubles is evidence: a dollar-priced row is
    divided by the same token count and would poison the blended rate, so a row
    with `currency_for_work(row["model"]) != "RUB"` is skipped.

    A model is derived only when at least one of its priced rows carries
    `MIN_RATE_TOKENS` (100 000) tokens or more - the stricter reading, not a
    sum over all rows: a short row's rounding must never set the price. Below
    that its rate is not guessed and the model stays unestimated. Each model
    keeps its row count and token total so the caller can report how strong the
    evidence is. The result maps `model -> {rate, rows, tokens}`.

    The token count is inlined, not called: W1 left `session_total_tokens` in the
    carrier, so calling it here would be the `domain -> app` edge the layering
    test refuses. Keep the two in step until the wave that moves it replaces
    this block with the call.
    """
    sums = {}
    for row in rows or ():
        cost = as_num(row.get("costWorkRub"))
        if cost is None or cost <= 0:
            continue
        model = str(row.get("model") or "").strip()
        if not model:
            continue
        if currency_for_work(model) != "RUB":
            continue
        parts = [as_num(row.get(field)) for field in ("tokensIn", "tokensOut", "cacheRead")]
        tokens = None if all(part is None for part in parts) \
            else sum(part for part in parts if part)
        if not tokens:
            continue
        bucket = sums.setdefault(model, {"rub": 0.0, "tokens": 0.0, "rows": 0,
                                         "maxTokens": 0.0})
        bucket["rub"] += cost
        bucket["tokens"] += tokens
        bucket["rows"] += 1
        bucket["maxTokens"] = max(bucket["maxTokens"], tokens)
    rates = {}
    for model, bucket in sums.items():
        if bucket["maxTokens"] < MIN_RATE_TOKENS:
            continue
        rates[model] = {"rate": bucket["rub"] / bucket["tokens"],
                        "rows": bucket["rows"],
                        "tokens": int(bucket["tokens"]),
                        "confidence": BLENDED_CONFIDENCE}
    return rates
