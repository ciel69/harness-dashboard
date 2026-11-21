"""Sources read files; the pure readers they need are handed to them.

`test_layering` requirement 2.1 lets `sources` reach `harness.util` and
`harness.domain.models` only - not `domain.violations`, not `domain.credits`.
The readers a source needs to normalise a row (`row_violations` for the ledger,
`pricing_day` for the price file, the `account` helpers for the account line)
are therefore parameters with the same default they always had: the carrier
calls each loader positionally exactly as before, and W3+ can pass the very
same function from `views`. No behaviour moves; only the import edge does, and
it moves out of the layer that is not allowed to hold it.

`_spec_item_key` and `spec_join_name` follow the same rule: they live with the
disk scan, which is a source, and the journal imports them from there.
"""
import datetime as dt
import os

from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.cache import DataError
from harness.util.numbers import as_num
from harness.util.timeutil import parse_ts

ACCOUNT_FILE = "harness-account.jsonl"
# The provider account line could not be read. The block it feeds goes null and
# the request still answers: the money it qualifies is already on the board.
ACCOUNT_UNREADABLE = "account-unreadable: "
# The blocks that are a provider's own figure, and therefore the ones a missing
# block may be carried for. A counter does not move without a bill, so the last
# snapshot that carried it is the last known truth, not a gap. The day figures
# stay today's: carrying yesterday's spend forward would be a different lie.
CARRYABLE_BLOCKS = ("plusvibe", "deepseek", "routerai")


def _routerai_row(row):
    """The RouterAI part of an account line, or None when the host did not collect it."""
    part = row.get("routerai")
    return part if isinstance(part, dict) else None


def account_problem(code, detail="", source=""):
    """One problem of the account source: a branch code, and the sentence it prints."""
    return Problem(code=code, source=source, detail=detail)


def fingerprint(path):
    """`(mtime_ns, size)` of the account file, or None when it is absent."""
    return file_fingerprint(path)


def _account_row_problem(row, plusvibe_of):
    """Why a line cannot be read, or None. A legacy line must still be whole."""
    plusvibe = plusvibe_of(row)
    if plusvibe is None:
        return "row %s has neither a plusvibe block nor the flat form" % row.get("at")
    for name in ("spendTodayRub", "spendMonthRub"):
        if name not in plusvibe:
            return "row %s is missing %s" % (row.get("at"), name)
    if as_num(plusvibe.get("spendTodayRub")) is None \
            or as_num(plusvibe.get("spendMonthRub")) is None:
        return "row %s has a non-numeric spend" % row.get("at")
    return None


def _account_row(row, plusvibe_of, deepseek_of, currency_of, routerai_of=None):
    """One normalized account line: every provider that carries data.

    `plusvibe` is always present (the line is rejected without it); `deepseek`
    is present only when the producer wrote a `deepseek` block, and a block
    without `available` or a balance is still an entry - its figures are just
    null, never invented. `routerai` is present only when the host snapshot
    collected `/api/v1/key`; its `usageMonthly` is the provider's own counter for
    the key's current month (M3), so absent is "no counter yet", never zero.
    """
    plusvibe = plusvibe_of(row) or {}
    deepseek = deepseek_of(row)
    currency = currency_of(row, plusvibe)
    entry = {
        "at": row.get("at"),
        "plusvibe": {
            "spendTodayRub": as_num(plusvibe.get("spendTodayRub")),
            "spendMonthRub": as_num(plusvibe.get("spendMonthRub")),
            "requestsToday": plusvibe.get("requestsToday"),
            "balanceRub": as_num(plusvibe.get("balanceRub")),
            "currency": currency,
        },
        "deepseek": None,
        "routerai": None,
        # The legacy flattening, kept because callers and the selftest pin the
        # old keys: `spendTodayRub` here is always the PlusVibe figure.
        "spendTodayRub": as_num(plusvibe.get("spendTodayRub")),
        "spendMonthRub": as_num(plusvibe.get("spendMonthRub")),
        "requestsToday": plusvibe.get("requestsToday"),
        "balanceRub": as_num(plusvibe.get("balanceRub")),
        "currency": currency,
        "source": "provider",
    }
    if deepseek is not None:
        entry["deepseek"] = {
            "balanceUsd": as_num(deepseek.get("balanceUsd")),
            "available": deepseek.get("available"),
            "currency": deepseek.get("currency") or "USD",
        }
    routerai = routerai_of(row) if routerai_of is not None else None
    if routerai is not None:
        entry["routerai"] = {
            "usage": as_num(routerai.get("usage")),
            "usageMonthly": as_num(routerai.get("usageMonthly")),
            "limitRemaining": as_num(routerai.get("limitRemaining")),
            "name": routerai.get("name"),
        }
    return entry


def _carry_blocks(row, older):
    """`row` with every provider block it lacks taken from the newest row carrying it.

    A sync that could not reach a provider writes a row without that provider's
    block, and reading that row alone moves a confirmed counter to the session
    prices: the total drops on one failed HTTP call. Absence of a snapshot is
    not evidence the figure changed, so the newest row's own blocks win and a
    missing one is filled from the most recent row that has it. A block no row
    ever carried stays absent - the `no-counter` warning covers that case as it
    always did. The row is returned as is when nothing is missing, so the common
    path allocates nothing.
    """
    missing = [name for name in CARRYABLE_BLOCKS if not isinstance(row.get(name), dict)]
    if not missing:
        return row
    filled = dict(row)
    for name in missing:
        for _stamp, older_row in older:
            block = older_row.get(name)
            if isinstance(block, dict):
                filled[name] = block
                break
    return filled


def load_account(cache, path, today=None, strict=False, plusvibe_of=None,
                 deepseek_of=None, currency_of=None, routerai_of=None):
    """The provider's newest account row, or (None, [warning]).

    The file is a JSONL of sync runs and the newest row wins - a row written
    yesterday is still the newest, and it is `build_spend` that refuses to call
    it today's spend. A provider block the newest row lacks is carried from the
    most recent row that has it (`_carry_blocks`), so a failed snapshot never
    moves a confirmed counter; the day figures stay the newest row's own. A
    malformed shape is reported and yields no row: this block qualifies the
    money, it never blocks the request.

    The three readers of one line (`_account_plusvibe`, `_account_deepseek`,
    `_account_currency`) are handed in, because they live in
    `harness.domain.account` and a source may not import that module
    (requirement 2.1). The carrier passes its own imported copies, so the line
    is normalized by exactly the functions it always was. `routerai_of` is this
    module's own reader and defaults to it: the `routerai` block is a plain
    pass-through, not a rule of `domain`.
    """
    today = today if isinstance(today, dt.date) else dt.datetime.now(dt.timezone.utc).date()
    routerai_of = routerai_of or _routerai_row
    try:
        rows = cache.read_jsonl(path)
    except (OSError, UnicodeDecodeError, DataError) as exc:
        message = ACCOUNT_UNREADABLE + "%s: %s" % (os.path.basename(path), exc)
        if strict:
            raise DataError(message) from exc
        return SourceResult(data=None, present=False,
                            problems=[account_problem("account-unreadable", message, path)])
    if rows is None:
        return SourceResult(data=None, present=False,
                            problems=[account_problem("account-missing", "", path)])
    if not rows:
        message = ACCOUNT_UNREADABLE + os.path.basename(path) + ": no rows"
        return SourceResult(data=None, present=True,
                            problems=[account_problem("account-unreadable", message, path)])

    stamps = [(parse_ts(row.get("at")), row) for row in rows]
    dated = [(stamp, row) for stamp, row in stamps if stamp is not None]
    if not dated:
        message = ACCOUNT_UNREADABLE + os.path.basename(path) + ": no row carries a readable at"
        if strict:
            raise DataError(message)
        return SourceResult(data=None, present=True,
                            problems=[account_problem("account-unreadable", message, path)])
    stamp, row = max(dated, key=lambda item: (item[0], str(item[1].get("at"))))
    row = _carry_blocks(row, sorted(dated, key=lambda item: (item[0], str(item[1].get("at"))),
                                    reverse=True))
    problem = _account_row_problem(row, plusvibe_of)
    if problem:
        message = ACCOUNT_UNREADABLE + problem
        if strict:
            raise DataError(message)
        return SourceResult(data=None, present=True,
                            problems=[account_problem("account-unreadable", message, path)])
    return SourceResult(data=_account_row(row, plusvibe_of, deepseek_of, currency_of,
                                          routerai_of),
                        present=True)
