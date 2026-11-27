"""The adapters and tables the ten `--selftest` groups read.

Every check in this package is written against the same two shapes, and both are
older than the package: a source is read through an adapter that unpacks its
`SourceResult` into a `(data, [rendered problem])` tuple, and the summary is
assembled through one call shape whose arguments are the parsed sources rather
than a `Snapshot`. `golden/selftest.txt` pins the output of both byte for byte,
so the adapters move with their last reader instead of being rewritten.

The bodies are the carrier's, verbatim (W5a kept them for exactly this): W5b
moved them into `harness/selftest/support.py` and deleted the carrier.
"""
import datetime as dt

from harness.app.blocks.dump import dump_blocks
from harness.domain.account import _account_currency, _account_deepseek, _account_plusvibe
from harness.domain.credits import pricing_day, rate_at
from harness.domain.rates import BLENDED_CONFIDENCE, ESTIMATE_REASON
from harness.domain.money import session_currency
from harness.domain.violations import outcome_of, row_violations
from harness.sources import account as account_source, evals as evals_source, \
    journal as journal_source, ledger as ledger_source, overhead as overhead_source, \
    pricing as pricing_source, reviews as reviews_source, rules as rules_source, \
    specs_on_disk as specs_source
from harness.sources.cache import SourceCache
from harness.sources.external import ccusage as ccusage_source
from harness.util.numbers import as_num, round4
from harness.util.timeutil import parse_ts
from harness.views.overhead import build_overhead
from harness.views.state import Snapshot
from harness.views.summary import build_summary as _summarise

# `specs_on_disk.SPEC_DIRS` is what `scan_specs` defaults to; re-exported here so
# a group writes the default once.
SPEC_DIRS = specs_source.SPEC_DIRS


# --------------------------------------------------------------------------- #
# the summary adapter
# --------------------------------------------------------------------------- #
def build_summary(rows, rules, reviews, evals, overhead, warnings,
                  pricing=None, pricing_problems=None, overhead_rows=None,
                  spec_items=None, spec_problems=None, now=None, account=None):
    """The document's `summary`: a thin adapter onto `views/summary.py`.

    The assembling function takes a `Snapshot` and calls one builder per block.
    This function keeps the signature the checks were written against, builds the
    `Snapshot` those arguments describe and returns what the assembly produced.
    It computes nothing itself. `pricing` may arrive as a parsed price file or as
    a path, in which case it is read here through the same source the builder
    reads.
    """
    pricing_data = pricing
    if isinstance(pricing, str):
        pricing_data = load_pricing(SourceCache(), pricing)[0]
    snapshot = Snapshot(
        generated_at=now.isoformat().replace("+00:00", "Z")
        if isinstance(now, dt.datetime) else "",
        ledger=list(rows or []),
        rules=list(rules or []),
        reviews=list(reviews or []),
        evals=list(evals or []),
        overhead=list(overhead_rows or ()),
        dispatches=[],
        journal=None,
        pricing=pricing_data,
        account=account,
        spec_items=list(spec_items or []),
        problems=list(warnings or []),
        problem_lists=[],
        pricing_problems=list(pricing_problems or []),
        # The weight answer the CLI gives once, read here rather than in a view
        # (money-truth 2.3); absent on this machine, so it is the empty state.
        ccusage=ccusage_source.read(),
        # A check declares no agents: the block is the empty state task 10 defines.
        agents=[],
    )
    overhead_block = overhead if isinstance(overhead, dict) \
        else build_overhead([], [], [])
    return _summarise(snapshot, overhead_block, spec_items,
                      spec_problems=spec_problems, now=now, account=account,
                      rows=list(rows or []))


# --------------------------------------------------------------------------- #
# the credit and estimate tables
# --------------------------------------------------------------------------- #
def credit_rows(ledger, overhead_rows, repo_of=None):
    """The rows the estimate covers: ledger `credits` and overhead `kind=kiro`.

    Only the `credits` field is read, never `creditsWork + creditsGate` (its
    parts). A creditless ledger row stays in the list so `rowEstimates` can say
    `no-credits` for it; the aggregate skips it exactly as before.

    `repo_of` is the repository lookup that lets every row carry a `repo`, so the
    same list can be cut per project and per spec.
    """
    lookup = repo_of or {}
    rows = []
    for row in ledger:
        stamp = parse_ts(row.get("createdAt"))
        key = str(row.get("key") or "")
        rows.append({"source": key, "key": key, "ledger": True,
                     "repo": lookup.get(key, row.get("repo") or ""),
                     "credits": as_num(row.get("credits")) or 0.0,
                     "date": stamp.date().isoformat() if stamp else None})
    for row in overhead_rows or ():
        if row.get("kind") != "kiro":
            continue
        credits = as_num(row.get("credits"))
        if not credits:
            continue
        day = pricing_day(row.get("at"))
        key = str(row.get("key") or "")
        # Overhead rows are the aggregate's own set: they never appear in
        # `rowEstimates`, which exists to be joined onto ledger rows by `key`.
        rows.append({"source": key, "key": key, "ledger": False,
                     "repo": row.get("repo") or "",
                     "credits": credits, "date": day})
    return rows


def session_total_tokens(row):
    """`tokensIn + tokensOut + cacheRead` of a row, or None when it carries none.

    None is the honest answer for a row without tokens: a session of zero tokens
    cannot be priced, and a zero would read as a priced nothing.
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
    """
    from harness.selftest.fixtures import PROVIDER_CURRENCY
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
    carry at least one estimate. The estimate covers the window and only the
    window, so

        estimatedRub == sum(estimatedDays[].rub) == sum(estimatedByModel[].rub)

    holds by construction. A model with no derivable rate is still reported, with
    `rate: null, rub: null` and its session count.
    """
    from harness.selftest.fixtures import PROVIDER_CURRENCY
    window = None if dates is None else set(dates)
    models, per_day = {}, {}
    total_rub, sessions = 0.0, 0
    for row in overhead or ():
        day = pricing_day(row.get("at"))
        if window is not None and day not in window:
            continue
        model = str(row.get("model") or "").strip()
        if not model:
            continue
        estimate = estimate_session_rub(row, rates)
        if estimate is None:
            # A model with no derivable rate is named, never dropped: it enters
            # `byModel` with `rate: null, rub: null` and its session count, so
            # the page can say what could not be estimated.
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
    return block, by_day


def _sum_known(values):
    """Sum of the measured values, None when nothing was measured. A missing
    number is never coerced to zero: zero is a measurement of its own."""
    known = [value for value in values if value is not None]
    return sum(known) if known else None


# --------------------------------------------------------------------------- #
# the source adapters
# --------------------------------------------------------------------------- #
# The checks were written against the `(data, problems)` shape and their output
# is pinned by `golden/selftest.txt`, so the shape stays here: one `SourceResult`
# unpacked, every `Problem` rendered back to the exact sentence it always
# printed.
def load_ledger(cache, path, strict=False):
    """The ledger rows, or `([], [])` when the file is absent (adapter)."""
    result = ledger_source.load_ledger(cache, path, strict=strict,
                                       violations_of=row_violations)
    return result.data, [problem.render() for problem in result.problems]


def load_rules(cache, path, strict=False):
    """The rules, or `([], [])` when the file is absent (adapter)."""
    result = rules_source.load_rules(cache, path, strict=strict, outcome_of=outcome_of)
    return result.data, [problem.render() for problem in result.problems]


def load_reviews(cache, directory, strict=False):
    """The reviews of the directory, or `([], [])` when it is absent (adapter)."""
    result = reviews_source.load_reviews(cache, directory, strict=strict)
    return result.data, [problem.render() for problem in result.problems]


def load_evals(cache, path, strict=False):
    """The eval runs, or `([], [])` when the file is absent (adapter)."""
    result = evals_source.load_evals(cache, path, strict=strict)
    return result.data, [problem.render() for problem in result.problems]


def load_overhead(cache, path, strict=False):
    """The overhead rows, or `([], [])` when the file is absent (adapter)."""
    result = overhead_source.load_overhead(cache, path, strict=strict)
    return result.data, [problem.render() for problem in result.problems]


def _validate_pricing(raw):
    """(pricing, problems) for one parsed price file (adapter).

    One broken rule invalidates the whole file: a wrong rate would silently turn
    an estimate into a number that reads as measured.
    """
    pricing, problems = pricing_source._validate_pricing(raw, pricing_day)
    return pricing, [problem.render() for problem in problems]


def load_pricing(cache, path, strict=False):
    """The owner-authored price file (adapter).

    An absent file is a state, not a problem: `pricing` stays None and nothing is
    added to `warnings`. A file that is there but doubtful renders as
    `credits-pricing-invalid:<field>`.
    """
    result = pricing_source.load_pricing(cache, path, strict=strict,
                                         pricing_day=pricing_day)
    return result.data, [problem.render() for problem in result.problems]


def load_account(cache, path, today=None, strict=False):
    """The provider's newest account row, or (None, [warning]) (adapter)."""
    result = account_source.load_account(cache, path, today=today, strict=strict,
                                         plusvibe_of=_account_plusvibe,
                                         deepseek_of=_account_deepseek,
                                         currency_of=_account_currency)
    return result.data, [problem.render() for problem in result.problems]


def load_db_state(path, orca_keys=None, file_rows=None, now=None):
    """Everything the summary blocks need from the journal (adapter)."""
    result = journal_source.load_db_state(path, orca_keys, file_rows=file_rows,
                                         now=now, violations_of=row_violations)
    return result.data


def scan_specs(repos, spec_dirs=SPEC_DIRS, cache=None):
    """Every `<repo>/<spec dir>/*/tasks.md` as (items, warnings) (adapter)."""
    result = specs_source.scan_specs(repos, spec_dirs=spec_dirs, cache=cache)
    return result.data, [problem.render() for problem in result.problems]


# The blocks the `summary` line of `--selftest` reads: the counts, the two
# percentiles, the violation total and the credits. The four section blocks that
# came with `metrics-sections` are not among them - `summary.agents` alone builds
# the 81 roles and their profiles in 12 s and `summary.sessions` walks the store in
# 10 s, which is most of the design's 60 s budget for a line that never prints them.
SUMMARY_BLOCKS = ("meta.shell", "overview.kpi", "overview.violations",
                  "overview.money", "overview.trend", "overview.activity",
                  "overview.specs", "projects.list")


def _built_payload(paths, cache=None, now=None, blocks=SUMMARY_BLOCKS):
    """The block document for a check, built exactly as `--dump-state` builds it.

    Every named block is collected once and merged (`harness/app/blocks/dump.py`) -
    the very function the CLI dumps with - so a property is checked on the document
    a client is served rather than on a second copy of the assembly. `blocks`
    defaults to the seven the summary line reads; a check that needs a section hands
    its ids in. The dump is closed (`allowRun` false): a selftest is not a server.
    """
    return dump_blocks(dict(paths), now=now, blocks=blocks)


# `rate_at` is re-exported: the pricing and spend groups compute their expected
# numbers from it rather than pasting them, and so does the estimate above.
__all__ = [
    "SPEC_DIRS", "SourceCache", "build_overhead", "build_summary", "credit_rows",
    "estimate_session_rub", "estimated_sessions", "load_account", "load_db_state",
    "load_evals", "load_ledger", "load_overhead", "load_pricing", "load_reviews",
    "load_rules", "rate_at", "scan_specs", "session_total_tokens",
    "_built_payload", "_sum_known", "_validate_pricing",
]
