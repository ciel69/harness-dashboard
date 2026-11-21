"""`views/project_spend.py` - `summary.spendByProject`: the store's money, per project.

`.opencode/specs/money-truth/requirements.md` 2.1-2.3: `money` says what the owner
was billed and `spendByProject` says which project the store saw that money
through. The two are never the same number, and the block makes the difference a
named one instead of a silent gap:

    rows              one per project, in rubles, from the session rows
    parts             the raw currency totals of every row, unconverted
    currencyUnknown   money with no currency name, named instead of dropped
    residual          confirmedRub (the money block's own figure, passed in) minus storeRub

The residual is the honest half. A Kiro task has no OpenCode session at all, and
a provider bill (RouterAI's counter) has no session either, so the store always
sees less than the money block confirmed. That number is not an error to drive
to zero: `unexplainedRub` is what the store cannot see, and its `note` says why.

Rubles come from the one map in `domain.currency`, read here in one place: the
source names a row's provider and no currency, so `_currency_of` is what turns a
provider into the currency its row is priced in. A USD part is converted with
the dated `domain.credits.rub_per_usd` of its own session's day. A day with no
`fx[]` entry leaves the row's `rub` null and names `fx-missing:<project>` - the
USD amount stays in `parts`, never silently dropped and never priced at zero.

Money with no currency name at all (`provider is None` and `cost != 0`) is not
converted - no currency means no rate - and is not added to `rub`. It is counted
in `currencyUnknown` instead, so the reader sees it: money that vanishes is the
one thing this block exists to prevent.
"""
from __future__ import annotations

from harness.domain.credits import rub_per_usd
from harness.domain.currency import FX_MISSING, currency_for_provider
from harness.util.numbers import round2, round4

# The note a residual carries: the two halves of the store's blindness.
RESIDUAL_NOTE = "kiro-credits-and-bills"

# The row name for a session the project rule could not place; it sorts last.
UNATTRIBUTED = "(unattributed)"

# The currencies `parts` may name, in the order a reader expects them.
CURRENCIES = ("RUB", "USD")

# A UTC day of a row: the day its own `fx[]` rate is chosen by.
DAY_LEN = 10


def _currency_of(row):
    """The currency a row's money is in: the supplier of the number names it here.

    The source hands over a `provider` and no currency, so the one map in
    `domain.currency` answers for it - in this one place, before `parts` and
    `kind` are built. A provider the map cannot price gives `None`, which is
    every ruble and dollar of that row staying out of `parts`.
    """
    return currency_for_provider(row.get("provider"))


def _group(session_rows):
    """`{project: [row, ...]}` in first-seen order, keeping no session twice.

    A `(session, provider)` pair is one row of the store; a project is a set of
    sessions. A session that switched provider mid-flight arrives twice, and its
    two halves must not count as two sessions.
    """
    groups = {}
    for row in session_rows or ():
        project = row.get("project") or UNATTRIBUTED
        groups.setdefault(project, []).append(row)
    return groups


def _day_of(row):
    """`YYYY-MM-DD` of the row's own `startedAt`, or None when it carries none.

    A session is priced on the day it started: the `fx[]` entry is chosen by
    that day, not by the request's clock, so old money keeps the rate of the day
    it was spent. A row with no stamp has no day, and its USD therefore has no
    rate - the same answer as a day before the first `fx[]` period.
    """
    stamp = row.get("startedAt")
    if not isinstance(stamp, str) or len(stamp) < DAY_LEN:
        return None
    return stamp[:DAY_LEN]


def _rate_on(pricing, day):
    """The `rubPerUsd` of one day, or None when no `fx[]` entry covers it."""
    if pricing is None or day is None:
        return None
    rate, _ref = rub_per_usd(pricing, day)
    return rate


def _project_row(project, rows, pricing, fx_rate):
    """One `rows[]` entry: its parts, its rubles and its unnamed money.

    Returns `(entry, warnings, unnamed_sessions, unnamed_amount)`: the last two
    are real money no currency could name - the sessions that spent it and the
    sum - counted by the caller for the block's `currencyUnknown` and kept out
    of every part and out of `rub`.

    `fx_rate` is the caller's fallback for a row that carries no day of its own;
    the rows that do carry a `startedAt` convert at their own day's rate through
    the same `domain.credits.rub_per_usd` the money block prices with.
    """
    parts, warnings = {}, []
    sessions, unpriced, unnamed_sessions = set(), set(), set()
    unnamed = 0.0
    usd_total = 0.0
    rub_missing = False
    for row in rows:
        session = row.get("session")
        sessions.add(session)
        amount = row.get("cost") or 0.0
        if not amount:
            unpriced.add(session)
            continue
        currency = _currency_of(row)
        if currency is None:
            # Real money with no name: it stays out of every currency part and
            # out of `rub`, and is counted once under `currencyUnknown`.
            unnamed += amount
            unnamed_sessions.add(session)
            continue
        parts[currency] = parts.get(currency, 0.0) + amount
        if currency != "USD":
            continue
        # This row's own day, not the request's: old money keeps its rate.
        day = _day_of(row)
        rate = _rate_on(pricing, day) if day is not None else fx_rate
        if rate is None:
            warnings.append("%s:%s" % (FX_MISSING, project))
            rub_missing = True
        else:
            usd_total += amount * rate

    rub = None if rub_missing else (parts.get("RUB") or 0.0) + usd_total
    return {
        "project": project,
        "sessions": len(sessions),
        "unpricedSessions": len(unpriced),
        "parts": {currency: round4(parts[currency]) for currency in CURRENCIES
                  if parts.get(currency)},
        "rub": round2(rub) if rub is not None else None,
    }, warnings, unnamed_sessions, unnamed


def _kinds(session_rows):
    """`{project: "measured"|"unknown"}`: false when a named part was not priced.

    `measured` says the provider priced every session of the row, which is
    `cost > 0` on a row with a provider - a zero on `lmstudio` is a real zero,
    not an unpriced session. A row carrying no money at all (`cost == 0`) has
    not been measured, so it sorts beside the unknown ones, at the bottom.

    A nameless row only spoils the row it is in when it **carries money**: an
    unnamed `cost == 0` row is noise (a session that spent nothing), and letting
    it flip a project whose every ruble has a named provider would print a false
    `unknown` next to a measured figure.
    """
    kinds, priced = {}, {}
    for row in session_rows or ():
        project = row.get("project") or UNATTRIBUTED
        named = row.get("provider") is not None and _currency_of(row) is not None
        paid = (row.get("cost") or 0.0) != 0
        if paid or named:
            kinds[project] = kinds.get(project, True) and named
        else:
            kinds.setdefault(project, True)
        if (row.get("cost") or 0.0) > 0:
            priced[project] = True
        else:
            priced.setdefault(project, False)
    return {project: "measured" if kinds[project] and priced.get(project) else "unknown"
            for project in kinds}


def _sort_key(entry):
    """Rubles descending; an unplaceable project last, whatever its figure."""
    rub = entry["rub"] if entry["rub"] is not None else -1.0
    return (entry["project"] == UNATTRIBUTED, -rub, entry["project"])


def build_block(session_rows, confirmed_rub, fx_rate=None, pricing=None, day=None,
                warnings=None):
    """`summary.spendByProject`: the store's spend per project and what it cannot see.

    `confirmed_rub` is the caller's `money.confirmedRub`, never recomputed here -
    the money block owns that figure and this block only says how much of it the
    store accounts for. A USD row converts at the rate of **its own**
    `startedAt` day, read through `domain.credits.rub_per_usd` - the very
    function the money block prices with. `fx_rate` and `day` are the fallback
    for a row with no stamp of its own: the caller's reference day (or, given a
    price file, that day's rate). A day with no `fx[]` entry leaves that row's
    `rub` out with an `fx-missing:<project>` warning. `warnings` is the read's
    own list (`sessions-unavailable`, `sessions-not-read`), kept first.
    """
    if fx_rate is None and pricing is not None:
        fx_rate, _ref = rub_per_usd(pricing, day)
    warnings = list(warnings or [])
    kinds = _kinds(session_rows)
    rows = []
    block_parts = {}
    unnamed_total = 0.0
    unnamed_sessions = 0
    for project, group in _group(session_rows).items():
        entry, found, unnamed_rows, unnamed = _project_row(
            project, group, pricing, fx_rate)
        entry["kind"] = kinds.get(project, "unknown")
        warnings.extend(found)
        unnamed_total += unnamed
        unnamed_sessions += len(unnamed_rows)
        for currency, amount in entry["parts"].items():
            block_parts[currency] = block_parts.get(currency, 0.0) + amount
        rows.append(entry)
    rows.sort(key=_sort_key)

    rubs = [entry["rub"] for entry in rows if entry["rub"] is not None]
    store_rub = round2(sum(rubs)) if rubs else None
    residual = {
        "confirmedRub": round4(confirmed_rub) if confirmed_rub is not None else None,
        "storeRub": store_rub,
        "unexplainedRub": round2(confirmed_rub - (store_rub or 0.0))
        if confirmed_rub is not None else None,
        "note": RESIDUAL_NOTE,
    }
    return {
        "rows": rows,
        "parts": {currency: round4(block_parts[currency]) for currency in CURRENCIES
                  if block_parts.get(currency)},
        "rub": store_rub,
        "currencyUnknown": {"sessions": unnamed_sessions,
                            "amount": round4(unnamed_total)},
        "residual": residual,
        "warnings": warnings,
    }
