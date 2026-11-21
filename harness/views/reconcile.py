"""`views/reconcile.py` - the reconciliation codes of `summary.warnings`.

`.opencode/specs/money-truth/design.md`, the "Sverki" table and task 5: the four
codes that compare two readings of the same money, added to the one list the
three existing codes live in (`currency-unknown:<p>`, `fx-missing:<day>` and
`no-counter:<p>` are produced by `domain/currency.py` and `views/money.py` and
are never repeated here). Every input is already in the payload: a pure
function over `summary` blocks, so nothing below reads a source.

    counter-gap:<provider>:<pct>  `money.rows[]` whose `gapPct` leaves 0 by
                                  more than 2 %; the percentage, 2 decimals,
                                  sign kept
    bill-mismatch:<provider>      `spendByProject.allocation.billRub` against
                                  its `allocatedRub`, by more than 1 %
    book-over-bill:<day>:<book>/<provider>
                                  `days[].cost` of a day above the provider's
                                  own `overhead.perDay[].providerTotalRub`,
                                  both figures at 2 decimals
    store-divergence:<ledger>/<journal>
                                  `cost.totalRub` (the ledger's priced tasks)
                                  against `sum(days[].cost)` - the same rows,
                                  bucketed by day, both at 4 decimals

Two codes cannot fire, and they are named here rather than dressed up as
signals:

`bill-mismatch` is a guard, not a signal. `domain.money.allocate_bill` builds
the shares so that they sum to the bill on the kopeck and the largest share
absorbs the remainder, so `allocatedRub == billRub` on every payload this repo
can produce: the code exists to catch a slice that would break that invariant,
not to report one. It is reported as never firing - a decorative code would be
the worse answer, and this docstring is the documentation the brief asks for in
place of a fake signal.

`store-divergence` compares `cost.totalRub` with `sum(days[].cost)`, two sums of
the same priced rows, so it is a guard as well - it fires only on a broken sum.
`spend.totalRub` is NOT the other side: it counts the estimate and the credits
over its own 14-day window (12 634,05 against the ledger's 1 355,06 on the live
payload of 22.11.2026), so a code over that pair would fire every day - the
false alarm the brief forbids. The journal's independent total is not the other
side either: on the db path a journal row borrows its cost from the ledger row
of the same key, so the two would be the same number read twice.

`credit-accumulation` is deliberately not implemented. The design lists it, but
task 1 of this spec - the Kiro producer summing events instead of reading the
final accumulated value - was cancelled by the owner's ruling: Kiro credits
stay a sum, so a warning about the mechanism would alarm on a behaviour the
owner has accepted as correct.

A day is compared only when both sides are known: a day with no provider figure
is not a day the provider billed, and a `null` is never a zero. The day's book
cost is the level that moves most (a task's cost, the residual of a session),
so `book-over-bill` names the day rather than a percentage.
"""
from __future__ import annotations

from harness.util.numbers import as_num

# The two bands, in per cent (design.md: "> 2 %", "> 1 %").
COUNTER_GAP_PCT = 2.0
BILL_MISMATCH_PCT = 1.0

# The provider the allocation spreads (`views/project_spend.py`: `bill_rub_of`
# reads PlusVibe's month-to-date figure and no other provider's).
BILLED_PROVIDER = "plusvibe"

# The rounding the two totals are compared at: every sum in the payload is
# `round4`, so a difference under half of the last place is the same number.
SAME_TO_RUB = 0.005

# The codes this module owns, each a prefix of the string it emits.
COUNTER_GAP = "counter-gap"
BILL_MISMATCH = "bill-mismatch"
BOOK_OVER_BILL = "book-over-bill"
STORE_DIVERGENCE = "store-divergence"


def counter_gaps(money):
    """`["counter-gap:<p>:<pct>"]` for every row past the band, 2 decimals.

    `rows[]` already carries `gapPct` per provider (`views/money.py`): the
    session sum of the counter's own month against the counter, so the band is
    read straight off the row and never recomputed from two windows that might
    differ. A row with no counter has no `gapPct` and no code - that is
    `no-counter:<p>`, which the money block already emits.
    """
    out = []
    for row in (money or {}).get("rows") or ():
        gap = as_num(row.get("gapPct"))
        provider = row.get("provider")
        if gap is None or not provider or abs(gap) <= COUNTER_GAP_PCT:
            continue
        out.append("%s:%s:%.2f" % (COUNTER_GAP, provider, gap))
    return out


def bill_mismatches(allocation):
    """`["bill-mismatch:<p>"]` when the allocation leaves the bill by over 1 %.

    A guard: `allocate_bill` makes `allocatedRub` sum to `billRub`, so this
    fires only on a broken slice or a rounding above the band. A payload with
    no allocation (no readable bill or no month) has nothing to compare.
    """
    if not isinstance(allocation, dict):
        return []
    bill = as_num(allocation.get("billRub"))
    allocated = as_num(allocation.get("allocatedRub"))
    if bill is None or allocated is None or bill == 0:
        return []
    # Nothing to spread over is not a mismatched spread: with no session the
    # bill is the residual the store cannot see, which `spendByProject.residual`
    # already names, not a slice that lost money.
    if not allocation.get("sessions"):
        return []
    if abs(100.0 * (bill - allocated) / bill) <= BILL_MISMATCH_PCT:
        return []
    # The allocation is one bill (PlusVibe's) spread over its sessions, so the
    # provider named is the one whose month-to-date figure it is.
    return ["%s:%s" % (BILL_MISMATCH, BILLED_PROVIDER)]


def book_over_bills(days, overhead):
    """`["book-over-bill:<day>"]` for a day the board booked above the bill.

    `days[].cost` is what the board priced that day; `providerTotalRub` is the
    provider's own figure for the same day (`views/overhead.py`). Only a day
    with both known is compared, and only the direction that is a
    contradiction is named: booking **less** than the provider billed is the
    ordinary gap (a task's cost lands later), booking more is a book that
    cannot be paid for. The code carries both figures - the day is the key, so
    it comes first, and the reader gets the contradiction without a lookup.
    """
    provider_by_day = {entry.get("at"): as_num(entry.get("providerTotalRub"))
                       for entry in (overhead or {}).get("perDay") or ()}
    out = []
    for day in days or ():
        booked = as_num(day.get("cost"))
        billed = provider_by_day.get(day.get("start"))
        if booked is None or billed is None or booked <= billed:
            continue
        out.append("%s:%s:%.2f/%.2f" % (BOOK_OVER_BILL, day.get("start"), booked, billed))
    return out


def store_divergences(cost, days):
    """`["store-divergence:<ledger>/<journal>"]` when the two totals disagree.

    `cost.totalRub` is the ledger's priced tasks and `sum(days[].cost)` the
    same rows bucketed by day, so the two are two sums of one set: any
    difference is a broken sum, not a second window. `spend.totalRub` is
    deliberately not the other side - it counts the estimate and the credits
    over its own 14-day window (12 632,12 against the ledger's 1 353,13 on the
    live payload), so a code over that pair would fire every day. A side that
    is `null` (nothing priced) proves nothing and fires nothing - an unknown is
    not a disagreement. Both figures are printed at the sums' own precision.
    """
    ledger = as_num((cost or {}).get("totalRub"))
    bucketed = [as_num(day.get("cost")) for day in days or ()]
    bucketed = [value for value in bucketed if value is not None]
    if ledger is None or not bucketed:
        return []
    journal = sum(bucketed)
    if abs(ledger - journal) <= SAME_TO_RUB:
        return []
    return ["%s:%.4f/%.4f" % (STORE_DIVERGENCE, ledger, journal)]


def warnings(summary):
    """Every reconciliation code for one `summary` dict, in one list.

    The block is `summary` itself, so the function neither reads a source nor
    builds a second payload: each code reads the block that owns its two
    numbers (`money`, `spendByProject`, `overhead`, `days`, `cost`, `spend`).
    """
    summary = summary or {}
    return (counter_gaps(summary.get("money"))
            + bill_mismatches((summary.get("spendByProject") or {}).get("allocation"))
            + book_over_bills(summary.get("days"), summary.get("overhead"))
            + store_divergences(summary.get("cost"), summary.get("days")))
