"""The price source: `harness-credits-pricing.json`, authored by the owner.

Moved verbatim from `_legacy/serve_core.py` (W2) except for the return type
(`SourceResult`) and the problems (`Problem`).

`_validate_pricing` stays with the source that reads the file, as it always
was: one broken rule invalidates the whole file, because a wrong rate would
silently turn an estimate into a number that reads as measured. An absent file
is a state, not a problem - `pricing` is None, the summary says
`valuationStatus = "missing"`, and `warnings` stays untouched: a warning is for
a broken source, not an optional one.
"""
from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.cache import DataError
from harness.util.numbers import as_num

PRICING_FILE = "harness-credits-pricing.json"
# No `credits-pricing-missing` code: an absent file is an empty state, reported
# only through `summary.credits.valuationStatus`.
PRICING_INVALID = "credits-pricing-invalid:"
PRICING_REQUIRED = ("tiers", "fx")
# The code every field-level refusal carries: `credits-pricing-invalid` with
# the field the file broke in `detail`.
PRICING_CODE = "credits-pricing-invalid"


def pricing_problem(code):
    """One `credits-pricing-invalid` problem naming the field that broke."""
    return Problem(code=PRICING_CODE, source="", detail=PRICING_INVALID + code)


def fingerprint(path):
    """`(mtime_ns, size)` of the price file, or None when it is absent."""
    return file_fingerprint(path)


def _validate_pricing(raw, pricing_day=None):
    """(pricing, problems). One broken rule invalidates the whole file: a wrong
    rate would silently turn an estimate into a number that reads as measured.

    `pricing_day` is `harness.domain.credits.pricing_day` - every `validFrom` in the
    file is a date, and a source may not import `domain.credits` (requirement 2.1),
    so the day reader is handed in and the carrier passes the very one it had.
    """
    def bad(field):
        return None, [pricing_problem(field)]

    if not isinstance(raw, dict):
        return bad("root")
    for name in PRICING_REQUIRED:
        if name not in raw:
            return bad(name)
    if not isinstance(raw.get("tiers"), list):
        return bad("tiers")
    if not isinstance(raw.get("fx"), list):
        return bad("fx")

    tiers, rate_on_day = [], {}
    for entry in raw["tiers"]:
        if not isinstance(entry, dict):
            return bad("tiers")
        # Two sources of truth for the rate would let them disagree.
        if "usdPerCredit" in entry:
            return bad("tiers.usdPerCredit")
        tier_id = str(entry.get("id") or "").strip()
        if not tier_id:
            return bad("tiers.id")
        credits = as_num(entry.get("credits"))
        if credits is None or credits <= 0:
            return bad("tiers.credits")
        usd = as_num(entry.get("usd"))
        if usd is None or usd <= 0:
            return bad("tiers.usd")
        day = pricing_day(entry.get("validFrom"))
        if day is None:
            return bad("tiers.validFrom")
        rate = usd / credits
        # Several packages may start on one day only while they cost the same
        # (1000/$20, 2000/$40, 5000/$100 are all 0.02). Two different rates on
        # one day would make `rateRef` - and the estimate - a lie.
        known = rate_on_day.setdefault(day, rate)
        if abs(known - rate) > 1e-12:
            return bad("tiers.validFrom")
        tiers.append({"id": tier_id, "credits": credits, "usd": usd,
                      "validFrom": day, "usdPerCredit": rate})

    fx, fx_days = [], set()
    for entry in raw["fx"]:
        if not isinstance(entry, dict):
            return bad("fx")
        day = pricing_day(entry.get("validFrom"))
        if day is None:
            return bad("fx.validFrom")
        kind = as_num(entry.get("rubPerUsd"))
        if kind is None or kind <= 0:
            return bad("fx.rubPerUsd")
        if day in fx_days:
            return bad("fx.validFrom")
        fx_days.add(day)
        fx.append({"rubPerUsd": kind, "validFrom": day})

    subscriptions = []
    if "subscriptions" in raw:
        if not isinstance(raw["subscriptions"], list):
            return bad("subscriptions")
        seen = set()
        for entry in raw["subscriptions"]:
            if not isinstance(entry, dict):
                return bad("subscriptions")
            sub_id = str(entry.get("id") or "").strip()
            if not sub_id or sub_id in seen:
                return bad("subscriptions.id")
            seen.add(sub_id)
            usd = as_num(entry.get("usd"))
            if usd is None or usd <= 0:
                return bad("subscriptions.usd")
            if entry.get("period") != "month":
                return bad("subscriptions.period")
            start = pricing_day(entry.get("validFrom"))
            if start is None:
                return bad("subscriptions.validFrom")
            until = None
            if entry.get("activeUntil") not in (None, ""):
                until = pricing_day(entry.get("activeUntil"))
                if until is None:
                    return bad("subscriptions.activeUntil")
            name = entry.get("name")
            subscriptions.append({"id": sub_id,
                                  "name": str(name).strip() if name else sub_id,
                                  "usd": usd, "period": "month",
                                  "validFrom": start, "activeUntil": until})

    return {"tiers": tiers, "fx": fx,
            "overage": raw.get("overage"),
            "subscriptions": subscriptions,
            "currency": raw.get("currency")}, []


def load_pricing(cache, path, strict=False, pricing_day=None):
    """The owner-authored price file, read-only and cached by (mtime_ns, size).

    An absent file is a state, not a problem: `pricing` stays None, which the
    summary reports as `valuationStatus = "missing"`, and nothing is added to
    `warnings` - a warning is for a broken source, not an optional one. A file
    that is there but doubtful is `credits-pricing-invalid:<field>`.
    """
    pricing, problems = None, None
    present = False
    try:
        raw = cache.read_json(path)
    except DataError:
        present = True
        problems = [pricing_problem("json")]
    else:
        present = raw is not None
        if raw is None:
            problems = []
        else:
            pricing, problems = _validate_pricing(raw, pricing_day)
    if problems and strict:
        raise DataError("%s: %s" % (path, ", ".join(p.render() for p in problems)))
    return SourceResult(data=pricing, problems=list(problems or []), present=present)
