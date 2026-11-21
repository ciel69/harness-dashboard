"""`views/spend.py` - the credit and cost blocks, and the money they share.

Two blocks of the payload and the helpers both of them price with:

* `credits` - Kiro credits and what they would cost, always a labelled estimate;
* `cost` - the measured bill of the tasks, in rubles, split work / gate.

The daily ruble row that used to live here (`spend`) moved to `views/activity.py`
with its estimate: `spend.days` and `activity.days` are one window and one list
of dates, and the two readers of that list belong in one module.

Every body below is the carrier's, moved verbatim by W3b1: the only change is
the plumbing. `build_credits_block(snapshot)` and `build_cost_block(snapshot,
overhead)` take the `Snapshot` plus the `overhead` block they re-price, and each
returns its slice of the summary dict with the keys in the order `/api/state`
has always printed them. The money helpers (`credit_rows`, `credit_split`,
`project_credit_index`, ...) came with the bodies that use them, unchanged.

Nothing here reads a source or opens a file: a `Snapshot` is the whole input,
and `views/state.py` is the only module of `views/` allowed to read one
(`test_layering`, requirement 2.7).
"""
from __future__ import annotations

from harness.domain.credits import build_valuation, pricing_day, rate_at, row_credit_day
from harness.domain.money import row_is_priced
from harness.views.state import PRICING_INVALID
from harness.util.numbers import as_num, round2, round4
from harness.util.timeutil import parse_ts


def _sum_known(values):
    """Sum of the measured values, None when nothing was measured. A missing
    number is never coerced to zero: zero is a measurement of its own."""
    known = [value for value in values if value is not None]
    return sum(known) if known else None


def _total_rub(*parts):
    """Requirement 9.4: the total is the sum of the parts that are known.

    An unknown part is left out rather than counted as zero - that is exactly
    what keeps `totalRub` equal to the measured number when no credits exist.
    Rounded once, on the way out, so three round4 parts cannot drift apart.
    """
    total = _sum_known(parts)
    return round4(total) if total is not None else None


def credit_rows(ledger, overhead_rows, repo_of=None):
    """The rows the estimate covers: ledger `credits` and overhead `kind=kiro`.

    Only the `credits` field is read, never `creditsWork + creditsGate` (its
    parts). A creditless ledger row stays in the list so `rowEstimates` can say
    `no-credits` for it; the aggregate skips it exactly as before.

    `repo_of` is the repository lookup (`credit_repo_index`) that lets every row
    carry a `repo`, so the same list can be cut per project and per spec. It is
    handed in because the ledger rows here may be the raw rows or copies of
    them; neither keeps a lookup table of its own.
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


def credit_repo_index(ledger):
    """`key -> repo` for the credit rows, last row winning as everywhere else.

    A ledger row can arrive with `repo` cleared (the summary copies rows), so the
    credits are joined to their repository by `key` instead of reading the field.
    """
    index = {}
    for row in ledger:
        index[str(row.get("key") or "")] = row.get("repo") or ""
    return index


def credit_split(rows, pricing):
    """(creditRub, ledgerRub, overheadRub) priced with `rate_at` on each row's date.

    This is the cut behind Requirement 9 and the one place that decides what a
    project's, a spec's and the account's credit part are worth:

    * `creditRub` - the project's tasks **plus** its overhead `kind=kiro` rows;
    * `ledgerRub` - its tasks only, which is what `summary.specs[]` carries;
    * `overheadRub` - its overhead rows only.

    A line of the split is `None` when the pricing has no period covering it, so
    the returned triple is `(None, None, None)` when nothing could be priced.
    Crediting a row is decided by `build_valuation` with the same `rate_at`: a row
    with no date, no credits or no period contributes nothing here either.
    """
    ledger_rub = overhead_rub = 0.0
    priced_ledger = priced_overhead = False
    for row in rows:
        credits = row.get("credits") or 0.0
        day = row_credit_day(row)
        if not credits or not day:
            continue
        rate, _ = rate_at(pricing, day)
        if rate is None:
            continue
        # `credit_rows` marks its overview rows `ledger: False`, and an overhead
        # row is recognisable by its `kind` as well: `build_specs` hands raw
        # ledger rows here, which carry `task`/`spec` or a bare `createdAt`.
        if row.get("ledger") is False or row.get("kind") == "kiro":
            priced_overhead = True
            overhead_rub += credits * rate
        else:
            priced_ledger = True
            ledger_rub += credits * rate
    total = (ledger_rub + overhead_rub) if (priced_ledger or priced_overhead) else None
    return (total, ledger_rub if priced_ledger else None,
            overhead_rub if priced_overhead else None)


def project_credit_index(rows, pricing):
    """`repo -> {creditsRub, creditsRubTasks, creditsRubOverhead}` for every repo.

    Requirement 9.1: a project's `creditsRub` is its tasks plus its overhead
    credits; 9.2 gives a spec only the task half, so both halves are returned.
    A repo missing from the index has no credit line at all, which is not zero.
    """
    grouped = {}
    for row in rows:
        grouped.setdefault(row.get("repo") or "", []).append(row)
    index = {}
    for repo, chunk in grouped.items():
        total, ledger_part, overhead_part = credit_split(chunk, pricing)
        index[repo] = {"creditsRub": total, "creditsRubTasks": ledger_part,
                       "creditsRubOverhead": overhead_part}
    return index


def priced_kiro_repo_credits(overhead, pricing):
    """`overhead["perRepo"]` with `creditsRub` (Requirement 9.6), or without it.

    Kept out of `build_overhead` on purpose: a price file that fails validation
    must null every credit part (Requirement 9.7), and only `build_summary` knows
    the `valuationStatus`. A repo whose Kiro rows cannot be priced gets `null`,
    never a zero. The rest of the overhead block is passed through untouched.
    """
    block = overhead if isinstance(overhead, dict) else {}
    per_repo = block.get("perRepo") or []
    if not per_repo:
        return block
    entries = []
    for item in per_repo:
        entry = dict(item) if isinstance(item, dict) else {}
        # Each repo carries its own `kind=kiro` rows privately; they never reach
        # the payload, only the estimate they produce does.
        entry["creditsRub"] = round4(credit_split(entry.pop("_kiro", None) or [], pricing)[2]) \
            if pricing else None
        entries.append(entry)
    return dict(block, perRepo=entries)


def valuation_status(snapshot):
    """`ok | missing | invalid` for the snapshot's price file.

    The carrier's three-way status, decided from the snapshot alone: no price
    file is `invalid` when the file was there but broke (`credits-pricing-invalid`
    in its problems), `missing` when it was absent; anything else is `ok`.
    """
    if snapshot.pricing is not None:
        return "ok"
    return "invalid" if any(
        str(text).startswith(PRICING_INVALID)
        for text in pricing_problems(snapshot)) \
        else "missing"


def pricing_problems(snapshot):
    """The price file's own problem strings, whichever list carries them.

    `Snapshot.pricing_problems` is the `pricing` read's own list, so a file
    that failed validation is still `invalid` here even though the flattened
    `problems` dropped its code; a bare snapshot built by a test that never
    read a price file falls back to the flattened list.
    """
    own = list(getattr(snapshot, "pricing_problems", None) or ())
    return own or list(snapshot.problems or ())


def build_credits_block(snapshot, rows=None):
    """`summary.credits`: Kiro credits and what they would cost as an estimate.

    The valuation is a separate block on purpose: it never reaches into `cost`,
    and a missing or invalid price file leaves measured money untouched. A file
    that is absent is `missing`, one that was there and broke is `invalid`, and
    both leave every credit number `null` while the failure code travels in the
    top-level `warnings` (Requirement 9.7).
    """
    rows = snapshot.ledger if rows is None else rows
    pricing = snapshot.pricing
    status = valuation_status(snapshot)
    valuation = None
    if pricing is not None:
        valuation = build_valuation(credit_rows(rows, snapshot.overhead),
                                    pricing)
    credits_work = [row.get("creditsWork") for row in rows
                    if row.get("creditsWork") is not None]
    credits_gate = [row.get("creditsGate") for row in rows
                    if row.get("creditsGate") is not None]
    credits_all = [row.get("credits") for row in rows
                   if row.get("credits") is not None]
    return {
        "work": round2(sum(credits_work)),
        "gate": round2(sum(credits_gate)),
        "total": round2(sum(credits_all)),
        "tasksWithCredits": len(credits_all),
        "tasksWithWork": len(credits_work),
        "tasksWithGate": len(credits_gate),
        # What those credits would cost, dated and marked as an estimate.
        # `ok | missing | invalid`; the failure code travels in the top-level
        # warnings, so the two can never disagree.
        "valuationStatus": status,
        "valuation": valuation,
    }


def cost_sum(rows, field):
    """Sum of one money field over the priced rows, `None` when nothing is priced."""
    values = [row.get(field) for row in rows
              if row_is_priced(row) and row.get(field) is not None]
    return sum(values) if values else None


