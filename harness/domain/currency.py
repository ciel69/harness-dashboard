"""The one currency map, the four kinds of number, and the dated FX rate.

`.opencode/specs/money-truth/requirements.md` 1.1-1.4, 3.1-3.3. Before this
module the map existed four times (`domain/money.py`, `domain/rates.py`,
`views/spend_days.py`, `selftest/fixtures.py`) and the two copies disagreed with
the design: `opencode` was missing from two of them, so an old row with no
provider was silently unpriced. Criterion 1.1 says the map lives in **one**
place, so it lives here and every reader imports it.

What is here:

* `PROVIDER_CURRENCY` - provider -> its billing currency, or `None` when the
  provider is explicitly unpriced. A provider absent from the map is **not**
  given a default: it is unknown, and `currency_warnings` says so.
* `MoneyKind` - the four sorts a number can have. `measured` is the provider's
  own figure, `estimate` is tokens times a rate, `weight` is the dimensionless
  allocation weight, `unknown` is a `null`.
* `rub_from_usd`, `rate_at`, `pricing_day` - re-exported from `domain.credits`,
  where W1 put them. They already implement criterion 1.4 (the last `fx[]` entry
  with `validFrom <= day`, `None` before the first period), so this module does
  not carry a second body: `views/spend.py` and the money block read the very
  functions the tooltip reads.

`domain` may not import `os`, `json` or `sqlite3` (requirement 2.2): the map is
a literal and the helpers are arithmetic, so this module stays inside that.
"""
from harness.domain.credits import pricing_day, rate_at, rub_from_usd  # noqa: F401

# What each provider bills in. The single source of requirement 1.1 and M6:
# a new provider enters only with its currency, its counter and a test row.
PROVIDER_CURRENCY = {
    "plusvibe": "RUB",   # bill only; no per-request price
    "routerai": "RUB",   # /api/v1/key usage is the counter
    "deepseek": "USD",   # balance only; no monthly counter
    "lmstudio": "RUB",   # local; 0 is a real zero
    "opencode": None,    # old rows with no provider
}

# The four sorts of number (requirement 3.1). Not an `enum` on purpose: the
# payload carries these as plain strings, and a second spelling would be one
# more thing to keep in step.
MEASURED = "measured"
ESTIMATE = "estimate"
WEIGHT = "weight"
UNKNOWN = "unknown"
MONEY_KINDS = (MEASURED, ESTIMATE, WEIGHT, UNKNOWN)

# The word a reader prints where a number is unknown; `null` plus this word,
# never `0 RUB` (requirement 3.3, M4).
UNKNOWN_LABEL = "неизвестно"

# Warning codes this module owns. Task 5 adds the reconciliation codes
# (`counter-gap`, `bill-mismatch`, `book-over-bill`, `store-divergence`).
CURRENCY_UNKNOWN = "currency-unknown"
FX_MISSING = "fx-missing"


def provider_of(value):
    """The map key of a provider name: trimmed and lowercased, `""` when absent."""
    return str(value or "").strip().lower()


def currency_for_provider(provider):
    """`RUB`, `USD` or `None` for a provider name.

    An unknown provider and a provider that is explicitly unpriced both give
    `None`; they differ in the warning, which `currency_warnings` names.
    """
    return PROVIDER_CURRENCY.get(provider_of(provider))


def currency_warnings(provider):
    """`["currency-unknown:<provider>"]` for a name the map has never seen.

    A known name - including `opencode`, whose currency is `None` by design -
    carries no warning: its silence is the answer, not a gap (requirement 1.2).
    """
    name = provider_of(provider)
    if not name:
        return []
    if name in PROVIDER_CURRENCY:
        return []
    return ["%s:%s" % (CURRENCY_UNKNOWN, name)]


def fx_missing_warning(day):
    """The warning a day with no `fx[]` period carries."""
    return "%s:%s" % (FX_MISSING, day)


def kind_of(amount, kind):
    """`kind` kept only when there is a number; a missing number is `unknown`.

    The one place that decides what a `null` is called, so a row cannot claim
    to be `measured` while carrying nothing.
    """
    if amount is None:
        return UNKNOWN
    return kind if kind in MONEY_KINDS else UNKNOWN


def rub_from_usd_or_none(amount, day, pricing):
    """`(rub, warnings)` for a USD amount on a day.

    The rate is the last `fx[]` entry with `validFrom <= day`, read through
    `domain.credits.rub_from_usd`. No rate gives `(None, ["fx-missing:<day>"])`:
    never zero, never an assumed rate (requirement 1.4, M12). A day that is not
    a day at all is the same unknown, named by its own string.
    """
    if amount is None:
        return None, []
    rub = rub_from_usd(amount, day, pricing)
    if rub is None:
        return None, [fx_missing_warning(day)]
    return rub, []
