"""The provider's account line, and the two blocks that compare it with the board.

`.opencode/specs/backend-structure/design.md`: `domain/account.py` - "the
provider account is its own domain".

W1 moves `provider_entries` and `account_block` from `_legacy/serve_core.py`
verbatim together with the helpers they read: the three readers of one line
(`_account_plusvibe`, `_account_deepseek`, `_account_currency`), the day lookups
(`_today_day`, `_today_is_account_day`) and the sign-keeping subtraction
(`_gap`). `provider_totals`, `_account_row`, `_account_row_problem` and `load_account`
stay in the carrier: the first two are not in W1's table, and `load_account` reads
a file, which `domain` may not do.

Every figure here is read off the same day bucket the day series is built from,
so the account block can never disagree with it. A missing number stays `null`;
nothing is clamped and nothing is guessed.
"""
import datetime as dt

from harness.util.numbers import as_num, round4
from harness.util.timeutil import parse_ts


def _account_plusvibe(row):
    """The PlusVibe part of an account line, flat legacy form included.

    The current producer nests it under `plusvibe`; the flat form carried the
    same five fields at the top level and is still read, because an old file
    must never break the page. A row with neither shape has no PlusVibe entry.
    """
    nested = row.get("plusvibe")
    if isinstance(nested, dict):
        return nested
    if any(name in row for name in ("spendTodayRub", "spendMonthRub", "balanceRub")):
        return row
    return None


def _account_deepseek(row):
    """The DeepSeek part of an account line, or None when it is not there."""
    part = row.get("deepseek")
    return part if isinstance(part, dict) else None


def _account_currency(row, plusvibe):
    """The one order a line's ruble currency is resolved in, for every reader.

    The nested producer block is the authoritative part; the top-level
    `currency` is the legacy location of the same fact. Both `_account_row` and
    `account_block` resolve it through this function, so a row whose two places
    disagree cannot be read two different ways depending on the caller.
    """
    return (plusvibe or {}).get("currency") or row.get("currency")


def _today_day(days, now=None, stamp=None):
    """The spend day of *today*, or None when the window does not reach it.

    `now` is the clock: a datetime is read in UTC, a date is taken as is.
    `stamp` is kept only because callers pass it; the day is never read off it -
    it is looked up by `now` in the window and is null when absent, which covers
    both a window that ends yesterday and an account line from another day (the
    latter is `_today_is_account_day`'s verdict, not this function's).
    """
    if now is None:
        today = dt.datetime.now(dt.timezone.utc).date()
    elif isinstance(now, dt.datetime):
        today = now.astimezone(dt.timezone.utc).date()
    else:
        today = now
    for entry in days or ():
        if entry.get("date") == today.isoformat():
            return entry
    return None


def _today_is_account_day(account, now=None):
    """True when the account line was written today (UTC)."""
    stamp = parse_ts(account.get("at")) if isinstance(account, dict) else None
    if stamp is None:
        return False
    if now is None:
        today = dt.datetime.now(dt.timezone.utc).date()
    elif isinstance(now, dt.datetime):
        today = now.astimezone(dt.timezone.utc).date()
    else:
        today = now
    return stamp.date() == today


def _gap(provider_rub, measured_rub):
    """provider - measured, sign kept; null when either side is unknown."""
    if provider_rub is None or measured_rub is None:
        return None
    return round4(provider_rub - measured_rub)


def provider_entries(account, days, now=None):
    """One entry per provider that has data, for `summary.spend.providers`.

    Every measured figure is read off the same day bucket `days[-1].totalRub`
    comes from, so the list can never disagree with the day series: PlusVibe's
    share is the ruble part, DeepSeek's is the dollar part converted at the
    day's rate. A provider whose own API publishes no per-day figure
    (`deepseek`) carries `providerTodayRub: null` and therefore `gapRub: null`
    too - a missing figure never becomes a zero, and a zero gap would be a lie
    of its own. No provider figure below the measured one is clamped: an
    over-estimated day shows a negative gap, which is the honest answer.

    A day with no rows of a provider still lists it with `measuredTodayRub`
    `0.0`, because the absence of a row is a measurement of zero here - the
    provider is present in the account line. A day with no bucket at all (a
    window that does not reach today, or an account line from another day)
    leaves both sides null instead.
    """
    if not isinstance(account, dict) or account.get("source") != "provider":
        return []
    if not _today_is_account_day(account, now):
        return []
    day = _today_day(days, now)
    if day is None:
        return []
    has_rows = day.get("measured") is True or day.get("totalRub") is not None
    plusvibe = account.get("plusvibe") or {}
    entries = [{
        "id": "plusvibe",
        "currency": plusvibe.get("currency") or "RUB",
        "providerTodayRub": as_num(plusvibe.get("spendTodayRub")),
        "measuredTodayRub": (day.get("rub") or 0.0) if has_rows else None,
        "gapRub": _gap(as_num(plusvibe.get("spendTodayRub")),
                       (day.get("rub") or 0.0) if has_rows else None),
        "balanceRub": as_num(plusvibe.get("balanceRub")),
        "balanceUsd": None,
        "requestsToday": plusvibe.get("requestsToday"),
    }]
    deepseek = account.get("deepseek")
    if isinstance(deepseek, dict):
        measured_usd = (day.get("usdRub") or 0.0) if has_rows else None
        entries.append({
            "id": "deepseek",
            "currency": deepseek.get("currency") or "USD",
            # No per-day endpoint on the provider: null, never 0.
            "providerTodayRub": None,
            # Today every USD row in the ledger is the conductor's own DeepSeek
            # session, so the day's converted USD bucket stands in for this
            # vendor's figure. That is an assumption, not a measurement: a
            # second USD provider would be counted here as DeepSeek too.
            "measuredTodayRub": measured_usd,
            # A provider with no figure never produces a gap.
            "gapRub": None,
            "balanceRub": None,
            "balanceUsd": as_num(deepseek.get("balanceUsd")),
            "requestsToday": None,
        })
    return entries


def account_block(account, days, now=None):
    """(provider, measuredTodayRub, unattributedTodayRub) for `summary.spend`.

    The board can only see what it priced itself; the provider bills every
    request of the day, including a worker still running, a session that
    belongs to no task, and pricing it counts slightly differently. The gap is
    the honest answer and is handed over as a number, not hidden: when the
    provider reports less than the board an over-estimated day, the negative
    value is returned as is. A row from a day other than today is not today's
    spend, so all three keys go null instead of showing yesterday's total.

    `unattributedTodayRub` and `plusvibe.gapRub` are deliberately not the same
    number: this one compares the provider with the *whole* day (`totalRub`),
    the entry's gap compares it with that provider's own measured part
    (`day["rub"]`). The two part company as soon as the day carries dollars,
    credits or a subscription - money the PlusVibe bill cannot include - and
    collapsing them into one figure would hide exactly that difference.
    """
    if not isinstance(account, dict) or account.get("source") != "provider":
        return None, None, None
    stamp = parse_ts(account.get("at"))
    if stamp is None:
        return None, None, None
    if not _today_is_account_day(account, now):
        return None, None, None

    day = _today_day(days, now)
    measured = day.get("totalRub") if day else None
    plusvibe = account.get("plusvibe") or {}
    provider_rub = as_num(plusvibe.get("spendTodayRub"))
    unattributed = round4(provider_rub - measured) \
        if provider_rub is not None and measured is not None else None
    entries = provider_entries(account, days, now)
    plusvibe_entry = entries[0] if entries else None
    provider = {
        "at": account.get("at"),
        "spendTodayRub": provider_rub,
        "spendMonthRub": as_num(plusvibe.get("spendMonthRub")),
        "requestsToday": plusvibe.get("requestsToday"),
        "balanceRub": as_num(plusvibe.get("balanceRub")),
        "currency": _account_currency(account, plusvibe),
        "source": "provider",
        # The same entry the `providers` list carries, so the two can never
        # drift: the scalar block is the PlusVibe one, kept for compatibility.
        "providerTodayRub": plusvibe_entry["providerTodayRub"] if plusvibe_entry else None,
        "measuredTodayRub": plusvibe_entry["measuredTodayRub"] if plusvibe_entry else None,
        "gapRub": plusvibe_entry["gapRub"] if plusvibe_entry else None,
        "balanceUsd": None,
    }
    return provider, measured, unattributed
