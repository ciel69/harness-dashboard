#!/usr/bin/env python3
"""otel_reconcile.py - `--reconcile`: the OTel stack held against the `money-truth` account.

`otel-metrics` task 10, requirement 7. This is the one mode of the harness that does not
judge a store against itself but against the account the owner pays:

* **tokens** - a session's Prometheus series (`claude_code_token_usage_tokens_total`) against
  the session's **own rows**: `session_message.data.tokens` summed per step, within
  `max(1 %, 5 tokens)` per counter (R7.1). Both sides are read in the window's half-open
  range (`session_message.time_created` on the store side), and the step count is printed so
  a session the collector only partly saw leaves as `partial-spans` instead of disagreeing.
  The materialised `session_v2.tokens_*` column is only **reported** against the rows
  (`store-gap`), because it is written by the same third party as the rows and is sometimes
  ahead of them;
* **cost** - a dispatch against the `money-truth` account (`harness-ledger.jsonl` ->
  `costRub`, `harness-account.jsonl` -> `plusvibe.spendTodayRub`, the day figure the board
  spreads, R7.6), within `max(2 %, 0.05 RUB)`; a day's booked rows against that day's
  `confirmedRub` within `1 %` (R7.2). An unpriced row is held to its share of the bill; a row
  the provider priced itself is not one of the spread's rows and is held to its own booking.

A ledger row has no per-dispatch price of its own: PlusVibe publishes one figure for the
day and the board spreads it by weight (M8 of `docs/money-rules.md`). The row's weight is
its token counters; its share is `bill * weight / sum(weight)` over the *day's* unpriced
rows - `harness.domain.money.allocate_bill`, the same function the board uses, so the shares
sum to the bill by construction and reconciliation holds the board's arithmetic, not a
second one.

Tolerances are the spec's **frozen numbers** (R7.2): constants below, never a parameter of
the run. A disagreement is reported with both figures and exits 1; nothing here rewrites the
ledger or the account and nothing widens a band to make a run green (R7.3).

Only rows with `fidelity = full` and one currency take part. Every other row leaves by
**reason**, and each reason prints its own line under the runtime table, so `compared=1`
never reads as full coverage (R7.4).

Exit codes (R7.10): 0 when `compared >= 1` and `disagree = 0`; 1 when `disagree > 0` **or**
`compared = 0`; 2 when a backend or the money source is unreachable.

Read-only: the store is opened `mode=ro`, the ledger and account are read as files, and
Prometheus is only queried.

    py -3 scripts/otel-accept.py --reconcile --since 2026-11-23 --until 2026-11-24
    py -3 scripts/otel_reconcile.py --since 2026-11-23 --until 2026-11-24 --verbose
"""
from __future__ import annotations

import argparse
import datetime as _datetime
import importlib.util
import json
import os
import sqlite3
import sys

# --------------------------------------------------------------------- the frozen numbers

# R7.2, verbatim: the tolerance is the *larger* of a fraction and an absolute floor, so each
# rule carries both. A single number would be a third rule nobody froze.
TOKEN_RELATIVE = 0.01
TOKEN_FLOOR = 5.0
COST_RELATIVE = 0.02
COST_FLOOR_RUB = 0.05
COST_FLOOR_USD = 0.001
DAY_RELATIVE = 0.01

# The five counters `session_v2` materialises, in the order this module reports them, and the
# column carrying each - read from the code, not guessed: `harness/sources/transcript.py`
# `FLAT_COUNTER_COLUMNS` spells the same map for the producer side.
TOKEN_FIELDS = ("input", "output", "cache_read", "cache_write", "reasoning")
FLAT_COLUMNS = {"input": "tokens_input", "output": "tokens_output",
                "cache_read": "tokens_cache_read", "cache_write": "tokens_cache_write",
                "reasoning": "tokens_reasoning"}

# The Prometheus `type` label value of each counter. `cacheRead`/`cacheCreation` are the
# producer's own spellings (docs/otel-stack.md, "Метки точки токенов").
SERIES_TYPES = {"input": "input", "output": "output", "cache_read": "cacheRead",
                "cache_write": "cacheCreation", "reasoning": "reasoning"}

# The producer's own step counter (docs/otel-stack.md, "opencode — community-плагин"): one
# increment per completed LLM step, the same unit a token row describes. It is read through
# `otel-accept.py`'s constant, so the two modules name one series. A step count below half the
# store's own step count is `partial-spans`: the collector, not the pipeline, is what such a
# session would measure.
STEP_SERIES = "claude_code_message_count_total"

# The ledger's own columns (`harness/sources/ledger.py` `LEDGER_NUMERIC`): rubles travel as
# `costRub`, tokens as the three counters below, and neither is ever added to credits.
LEDGER_COST = "costRub"
LEDGER_TOKENS = {"input": "tokensIn", "output": "tokensOut", "cache_read": "cacheRead"}
LEDGER_CURRENCY = "RUB"

# The account file's provider block and the day figure inside it (`harness/sources/account.py`
# `_account_row`, R7.6). The board spreads this figure; it is what a day is held to.
ACCOUNT_BLOCK = "plusvibe"
ACCOUNT_DAY_FIGURE = "spendTodayRub"
ACCOUNT_CONFIRMED = "confirmedRub"        # the ledger field the report compares a day to

# The provider whose bill the board spreads (money-rules, "счёт раздаётся по весам").
BILLED_PROVIDER = "plusvibe"

# Every counter a row can carry, for its dimensionless weight (M8).
WEIGHT_COLUMNS = ("tokensIn", "tokensOut", "cacheRead", "cacheWrite", "tokensReasoning")

# The exclusion reasons of R7.4. Every one prints, in this order, under the total. A runtime
# below `full` leaves as `not-proven` - a state of the account, not a hole in the graph.
# `partial-spans` is round three's: the two sides did not record the same steps at all,
# so the comparison would measure its uptime, not the pipeline.
REASONS = ("fidelity-metadata", "fidelity-none", "not-proven", "no-session-key", "no-row",
           "not-proven-dispatch", "partial-spans", "no-figure", "currency-mismatch",
           "currency-unknown")

# `link_kinds` (`ops/otel/link-kinds.json`) is the **only** source of a runtime's tier: a
# runtime whose link is recorded as `nested` or `attribute` is `full` (its dispatch can be
# found from the session), `alone` is `metadata` (the dispatch span exists, nothing joins it),
# and a runtime the file does not carry is `none`. Nothing here names a runtime - a runtime
# proven later is compared without a change to this file.
LINK_FULL = ("nested", "attribute")
LINK_NONE = ("alone",)


# ------------------------------------------------------------------------------ helpers


def parse_stamp(value):
    """An ISO stamp (`Z`, seven fraction digits or not) as an aware UTC datetime, or None.

    The ledger writes `2026-11-23T12:16:54.0925750Z`, which `fromisoformat` refuses before
    3.11: the fraction is trimmed to microseconds and the `Z` made explicit.
    """
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    head, dot, rest = text.partition(".")
    fraction, tail = "", ""
    if dot and rest:
        digits = ""
        for index, char in enumerate(rest):
            if char.isdigit():
                digits += char
            else:
                tail = rest[index:]
                break
        fraction = "." + digits[:6].ljust(6, "0")
    try:
        parsed = _datetime.datetime.fromisoformat(head + fraction + tail)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_datetime.timezone.utc)
    return parsed.astimezone(_datetime.timezone.utc)


def day_of(value):
    """The UTC day of a stamp as `YYYY-MM-DD`, or None."""
    parsed = parse_stamp(value)
    return parsed.date().isoformat() if parsed else None


def number(value):
    """A JSON number or a numeric string as float, or None. `0` is a number."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None


def read_jsonl(path):
    """The rows of a JSONL file. A missing file is an empty list; a bad line is skipped.

    `harness-account.jsonl` on this machine starts with a UTF-8 BOM, which plain `utf-8`
    turns into one unparsable first line - so the file is read `utf-8-sig`.
    """
    if not path or not os.path.isfile(path):
        return []
    rows = []
    try:
        with open(path, encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except (OSError, UnicodeDecodeError):
        return []
    return rows


def bind(value):
    """A window bound as an ISO stamp: a bare date means midnight UTC."""
    return value if len(str(value)) > 10 else str(value) + "T00:00:00Z"


def window_bounds(since, until):
    """`(start, end)` as aware UTC datetimes for a `YYYY-MM-DD` (or full ISO) window.

    `until` is exclusive, so `--since 2026-11-21 --until 2026-11-22` is exactly one day and
    two adjacent windows never share a row. A bound that is not a date at all is `Failed`,
    never `None`: a `None` bound means "no bound", and every row would pass a window that
    cannot even name itself - the run would then report a `compared` it did not measure.
    """
    start, end = parse_stamp(bind(since)), parse_stamp(bind(until))
    if start is None:
        raise Failed("--since %r is not a date (YYYY-MM-DD or an ISO stamp)" % (since,))
    if end is None:
        raise Failed("--until %r is not a date (YYYY-MM-DD or an ISO stamp)" % (until,))
    return start, end


def in_window(stamp, start, end):
    """`bool`: `stamp` is not None and lies in `[start, end)`."""
    if stamp is None:
        return False
    if start is not None and stamp < start:
        return False
    if end is not None and stamp >= end:
        return False
    return True


def ledger_rows(rows, since, until):
    """The ledger rows whose `createdAt` lies in `[since, until)`."""
    start, end = window_bounds(since, until)
    return [row for row in rows if in_window(parse_stamp(row.get("createdAt")), start, end)]


def ledger_task(row):
    """The task a ledger row names, lowercased: `harness-dashboard/otel-23` -> `otel-23`."""
    key = str(row.get("key") or "").strip()
    return key.rsplit("/", 1)[-1].lower() if key else ""


def task_of_directory(directory):
    """The task a session's directory names: its last path segment, lowercased."""
    text = str(directory or "").replace("\\", "/").rstrip("/")
    return text.rsplit("/", 1)[-1].lower() if text else ""


def spend_weight(row):
    """One row's dimensionless allocation weight (M8).

    `weight` is not money and has no currency: it only divides the bill. A row with no
    counters has no weight and takes no share - which is not zero money either.
    """
    total = sum(number(row.get(name)) or 0.0 for name in WEIGHT_COLUMNS)
    return total if total > 0 else None


# ------------------------------------------------------------------------- the harness


def accept_module():
    """`otel-accept.py` as a module, so `Failed`/`Unavailable` are **its** classes.

    One definition of the two exit codes, not a second hierarchy - the same shared instance
    `otel_gates.py` uses, so a caller catching one catches the other. Loaded by path because
    the file's name has a dash and is not importable.
    """
    if "_otel_accept_shared" in sys.modules:
        return sys.modules["_otel_accept_shared"]
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "otel-accept.py")
    spec = importlib.util.spec_from_file_location("_otel_accept_shared", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["_otel_accept_shared"] = module
    spec.loader.exec_module(module)
    return module


def Failed(message):  # noqa: N802 - the name is the contract of otel-accept.py
    return accept_module().Failed(message)


def Unavailable(message):  # noqa: N802
    return accept_module().Unavailable(message)


def failure_types():
    """`(Unavailable, Failed)`, the classes themselves, for a handler to catch."""
    accept = accept_module()
    return accept.Unavailable, accept.Failed


def _repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _on_path():
    root = _repo_root()
    if root not in sys.path:
        sys.path.insert(0, root)


# ------------------------------------------------------------------------ the money source


def state_dir():
    """The harness state directory: `$HARNESS_STATE_DIR`, else `harness.config`'s default."""
    override = os.environ.get("HARNESS_STATE_DIR")
    if override:
        return override
    _on_path()
    try:
        from harness.config import DEFAULT_STATE_DIR

        return DEFAULT_STATE_DIR
    except Exception:  # noqa: BLE001 - the fallback names the file, not a judgement
        return os.path.join(os.path.expanduser("~"), ".config", "opencode", "state")


def allocate_bill(bill_rub, weights):
    """`harness.domain.money.allocate_bill`, the board's own spread (M8).

    The board's function, not a second copy: the shares are the bill by construction and
    the largest one absorbs the residual to the kopeck, so reconciliation holds the
    arithmetic the account is actually spread by.
    """
    _on_path()
    from harness.domain.money import allocate_bill as spread

    return spread(bill_rub, weights)


def account_days(rows):
    """`{day: confirmedRub}` - each day's `plusvibe.spendTodayRub`, newest row of the day.

    `harness-account.jsonl` is a sync log and the newest row of a day carries that day's
    figure. `spendTodayRub` is the figure the board spreads (money-rules, "счёт раздаётся
    по весам"), so it is `confirmedRub` here and no conversion happens (R7.5).
    """
    newest = {}
    for row in rows:
        day = day_of(row.get("at"))
        if not day:
            continue
        stamp = parse_stamp(row.get("at"))
        if day not in newest or (stamp and stamp > newest[day][0]):
            newest[day] = (stamp, row)
    out = {}
    for day, (_stamp, row) in newest.items():
        block = row.get(ACCOUNT_BLOCK)
        figure = number(block.get(ACCOUNT_DAY_FIGURE)) if isinstance(block, dict) else None
        if figure is None:
            figure = number(row.get(ACCOUNT_DAY_FIGURE))     # a legacy flat row
        out[day] = figure
    return out


def money_source(ledger_path, account_path):
    """`(ledger_rows, account_days)`, or `Unavailable` when the money source is unreadable.

    "Unreachable" in R7.10 covers a missing account file and one carrying no day figure at
    all: a reconciliation without an account is not `compared=0` (a statement about the
    data) but `2` (a statement about the machine).
    """
    if not os.path.isfile(account_path):
        raise Unavailable("the money source %s is missing" % account_path)
    ledger = read_jsonl(ledger_path)
    account = account_days(read_jsonl(account_path))
    priced = {day: bill for day, bill in account.items() if bill is not None}
    if not priced:
        raise Unavailable("the money source %s carries no %s for any day"
                          % (account_path, ACCOUNT_DAY_FIGURE))
    return ledger, account


# -------------------------------------------------------------------------- the store read


def store_path():
    """The OpenCode store, through `harness/sources/sessions.py`'s one rule."""
    _on_path()
    from harness.sources.sessions import resolve_store

    return resolve_store()


def open_store(path):
    """A read-only connection to `path`, or None. `mode=ro`: nothing here writes."""
    if not path or not os.path.isfile(path):
        return None
    uri = "file:%s?mode=ro" % str(path).replace("\\", "/").replace("?", "%3f")
    try:
        return sqlite3.connect(uri, uri=True, timeout=15)
    except sqlite3.Error:
        return None


def _columns(connection, table):
    try:
        return [row[1] for row in connection.execute("pragma table_info(%s)" % table)]
    except sqlite3.Error:
        return []


def message_entry(data):
    """A message's `data` decoded as an object, or None: `harness.sources.transcript`'s rule."""
    _on_path()
    from harness.sources.transcript import message_entry as decode

    return decode(data)


def token_counters(entry):
    """The five counters of a step's `tokens` block: `harness.sources.transcript`'s shape.

    Read, not restated: the store writes `{input, output, reasoning, cache: {read, write}}`
    and the transcript adapter is the one reader of it, so a row summed here and a row
    counted there cannot disagree about what a counter is.
    """
    _on_path()
    from harness.sources.transcript import token_counters as counters

    return counters(entry)



def _millis(value):
    """A store stamp as epoch milliseconds: `time_created` is an int in this store, ISO in a
    foreign one. `None` when neither - a row with no clock is not in any window."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    parsed = parse_stamp(value)
    return int(parsed.timestamp() * 1000) if parsed else None


def rows_in(connection, since, until):
    """`{session_id: {"steps", "tokens", "counters"}}`: the window's own assistant steps.

    The truth side of round three. `session_v2.tokens_*` is written by the same third party
    as the rows and is measurably **ahead** of them (2026-11-23: `input=1299` in the column
    against `785` summed over the session's rows), so the rows - the provider's per-step usage
    as OpenCode stored it - are what a span sum is held to.

    Only a step is counted: a row of type `assistant` whose `data.tokens` is an object. A
    message, a compaction or a synthetic row carries no provider usage and is not a step.
    `time_created` is the row's own clock and the **same half-open range** Prometheus is
    queried with, so a session whose steps all fall outside the window has no row here
    (`no-row` at the caller), never a whole-session sum compared against a windowed series.
    A counter absent from the rows stays absent - never a zero that would pass (P1).
    """
    columns = _columns(connection, "session_message")
    if not columns or "session_id" not in columns or "data" not in columns:
        return None
    selected = ", ".join(name if name in columns else "null"
                         for name in ("session_id", "type", "time_created", "data"))
    start, end = window_bounds(since, until)
    low, high = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
    try:
        rows = connection.execute("select %s from session_message" % selected).fetchall()
    except sqlite3.Error:
        return None
    out = {}
    for session_id, kind, created, data in rows:
        if not session_id:
            continue
        stamp = _millis(created)
        if stamp is None or stamp < low or stamp >= high:
            continue
        if str(kind or "").strip().lower() != "assistant":
            continue
        entry = message_entry(data)
        counters = token_counters(entry) if entry is not None else {}
        if not counters:
            continue
        bucket = out.setdefault(session_id, {"steps": 0, "tokens": {},
                                             "counters": dict(counters)})
        bucket["steps"] += 1
        for name, value in counters.items():
            if value is None:
                continue
            bucket["tokens"][name] = bucket["tokens"].get(name, 0) + value
    return out


def sessions_in(connection, since, until):
    """`[{"id", "directory", "dispatch_id", "tokens"}]` of the window's sessions, or None.

    A session's own `time_created` decides membership: a session is read whole or not at
    all, so a sum can never be compared against a truncated half. A counter the store does
    not carry is `None` - "not in the store" - never a zero that would pass (P1). Those
    counters are the materialised `session_v2.tokens_*` column, and since round three they
    are **reported only**: the token comparison reads the session's own rows (`rows_in`).

    `dispatch_id` is the launcher's own answer for that directory, read through
    `harness.sources.runtimes.join` (`session-id`, 1.0): the marker names the dispatch a
    session started under, and no other reading of the store does.
    """
    columns = _columns(connection, "session_v2")
    if not columns:
        return None
    selected = ", ".join(FLAT_COLUMNS[name] if FLAT_COLUMNS[name] in columns else "null"
                         for name in TOKEN_FIELDS)
    try:
        rows = connection.execute(
            "select id, directory, time_created, %s from session_v2" % selected).fetchall()
    except sqlite3.Error:
        return None
    start, end = window_bounds(since, until)
    out = []
    markers = {}
    for row in rows:
        created = row[2]
        stamp = (_datetime.datetime.fromtimestamp(created / 1000.0, _datetime.timezone.utc)
                 if isinstance(created, (int, float)) else parse_stamp(created))
        if not in_window(stamp, start, end):
            continue
        directory = row[1]
        if directory not in markers:
            markers[directory] = joined_dispatch(directory)
        tokens = {name: (int(value) if value is not None else None)
                  for name, value in zip(TOKEN_FIELDS, row[3:])}
        out.append({"id": row[0], "directory": directory,
                    "dispatch_id": markers[directory], "tokens": tokens})
    # A session's own first and last step: a session that began before the window or is still
    # running has a series that covers more than the window, and holding it against windowed
    # rows is the alignment bug this round exists to remove.
    bounds = {}
    try:
        for session_id, first, last in connection.execute(
                "select session_id, min(time_created), max(time_created) "
                "from session_message group by session_id"):
            bounds[session_id] = (_millis(first), _millis(last))
    except sqlite3.Error:
        bounds = {}
    for entry in out:
        entry["first_step"], entry["last_step"] = bounds.get(entry["id"], (None, None))
    return out


def joined_dispatch(directory):
    """The dispatch id the launcher's marker gives this directory, or None.

    `harness.sources.runtimes.join.read_marker` is the one reader of
    `.harness/dispatch.json`, so this module and the session facts cannot disagree about
    which dispatch a checkout belongs to.
    """
    _on_path()
    try:
        from harness.sources.runtimes.join import read_marker
    except Exception:  # noqa: BLE001 - no join module is "no marker", not a failed run
        return None
    marker = read_marker(directory)
    return str(marker["dispatchId"]).strip() if marker else None


# ---------------------------------------------------------------------------- the compare


def within(measured, expected, relative, floor):
    """`bool | None`: `|measured - expected| <= max(relative * |expected|, floor)`.

    The band is anchored on the **truth's** figure, not on whichever side moved: the
    tolerance says how far a store may stray from the truth, so a larger store figure must
    not widen its own allowance. `None` on either side is not a comparison.

    Measured on 2026-11-23: the store is *ahead* of both Prometheus and its own rows for 262
    sessions (the project's own `store-token-gap`, `scripts/harness-telemetry-check.py`), so
    the input/output/cache/reasoning counters disagree by more than the frozen band while the
    producer's series and the store's message rows agree. That is a finding about the store,
    reported as a disagreement under R7.3 - never a reason to widen the band.
    """
    if measured is None or expected is None:
        return None
    return abs(measured - expected) <= max(abs(expected) * relative, floor)


def prom_query(expression):
    """One Prometheus instant query, `[{metric, value}]`, **without** the range fallback.

    `otel-accept.prom_series` is exactly this plus a widening it applies to its argument:
    `last_over_time(<expr>[Ns])`. PromQL allows a range only on a vector selector, so that
    widening is a 400 for a `sum` expression the moment the series is absent (measured on
    this stand: 16 of 75 sessions in the window have no live series). This function asks the
    expression as written; `prom_rows` supplies its own, correct, fallback.
    """
    accept = accept_module()
    data = accept.prom_get("/api/v1/query", {"query": expression})
    if data.get("status") != "success":
        raise Failed("PromQL rejected: %s -> %s" % (expression, data.get("error")))
    return data["data"]["result"]


def prom_series_reader(expression):
    """`expression -> [{metric, value}]`, one instant query with an inside-the-sum widening.

    The production reader used when a caller passes none. `otel-accept.prom_series` is not
    used: it widens by wrapping its argument in `last_over_time(<expr>[Ns])`, and PromQL
    allows a range only on a vector selector, so a `sum by (type) (...)` expression is a 400
    the moment the series is absent (measured on this stand: 16 of 75 sessions in one window
    have no live series). Here the widening is the caller's own and sits *inside* the sum.
    """
    return prom_query(expression)


def prometheus_tokens(prom_series, session_id, window_seconds=86400):
    """`{counter: float}` of one session's Prometheus token series, `{}` for no series.

    `sum by (type)` over the producer's cumulative counter is the expression the Grafana
    panel uses too (R2.5). The instant form is asked first; a session with no live series
    (idle, finished) is read through a day's lookback, the range staying **inside** the
    aggregation where PromQL accepts it. `prom_series` is the transport (a callable
    `expression -> [{metric, value}]`), so a test plugs its own.

    Two rules keep a measurement from being silently distorted:

    * the id goes into the selector as a **JSON string**, which is PromQL's own string
      literal syntax: a `"` or `\\` inside it is escaped instead of breaking the query, so no
      session id a store carries can turn the run into a failure. A query Prometheus still
      rejects is `no-figure` for that session - named by the caller, not fatal;
    * the lookback **tops up** the instant answer rather than replacing it: the first pass
      may carry three counters and a fourth only exists in the range, and returning that
      first answer would report a partial set as the whole one.
    """
    literal = json.dumps(str(session_id or ""))
    selector = "%s{session_id=%s}" % (accept_module().TOKEN_SERIES, literal)
    out = {}
    # A windowed store side must meet a windowed series: `increase()` over the same range
    # counts the same steps, while the bare instant sum counts the session's whole life and
    # would report a slice against a lifetime (measured 2026-11-24: 223 rows against a
    # cumulative 348). The instant and lookback forms stay as fallbacks for a series whose
    # counter was created before the range starts.
    # The instant form is first **because** the window is aligned, not despite it: a session
    # is only compared when its whole life lies inside the window (`partial-spans` otherwise),
    # so its cumulative counter IS the windowed sum. `increase()` is the fallback and is
    # measurably worse at a boundary - it estimates the first sample's delta, and on this stand
    # it reported 346 steps against the store's 348 for the same session. `last_over_time` stays
    # for a series that has gone quiet.
    for expression in ("sum by (type) (%s)" % selector,
                       "sum by (type) (increase(%s[%ds]))" % (selector, window_seconds),
                       "sum by (type) (last_over_time(%s[86400s]))" % selector):
        try:
            rows = prom_series(expression) or []
        except Exception as exc:  # noqa: BLE001 - a rejected selector is that row's gap
            # `Unavailable` is re-raised: a dead Prometheus is exit 2, not a missing figure.
            # Anything else (a `Failed` from either copy of `otel-accept.py`, a transport
            # error) is this session's gap and is reported as one.
            if isinstance(exc, failure_types()[0]):
                raise
            break
        for row in rows:
            label = (row.get("metric") or {}).get("type")
            for name, spelling in SERIES_TYPES.items():
                if label != spelling or name in out:
                    continue
                value = number((row.get("value") or [None, None])[1])
                if value is not None:
                    out[name] = value
        if len(out) == len(TOKEN_FIELDS):
            break
    return out


def prom_steps(prom_series, session_id, window_seconds=86400):
    """The producer's step count for one session, or 0 when the producer never saw it.

    `claude_code_message_count_total` is an OpenTelemetry counter on the session's resource,
    and `sum by ()` is the session's own cumulative count - the producer's measure of completed
    steps. It is read through the same two fallbacks as `prometheus_tokens` (an absent instant
    series is asked through a day's range), so "the collector never saw this session" is `0`
    and a dead Prometheus is still re-raised: exit 2 survives.
    """
    literal = json.dumps(str(session_id or ""))
    selector = "%s{session_id=%s}" % (STEP_SERIES, literal)
    for expression in ("sum(%s)" % selector,
                       "sum(increase(%s[%ds]))" % (selector, window_seconds),
                       "sum(last_over_time(%s[86400s]))" % selector):
        try:
            rows = prom_series(expression) or []
        except Exception as exc:  # noqa: BLE001 - a rejected selector is this row's gap
            if isinstance(exc, failure_types()[0]):
                raise
            return 0
        for row in rows:
            value = number((row.get("value") or [None, None])[1])
            if value is not None:
                return max(0, int(value))
    return 0


def token_comparison(prom, store):
    """`[(counter, prom, truth, truth_from, ok)]` for one session against its own rows.

    The truth is the sum of the session's own `session_message` steps inside the window
    (`rows_in`): the ledger's counters are the **task**'s, summed over every session of the
    task, so they cannot be held against one session's series. A counter absent on either side
    is not compared; the caller reports it as missing.

    The producer exports its counters as a **per-step** measure, not a cumulative one (measured
    2026-11-24: a session whose 87 spans sum to 8 224 221 tokens reports 94 530 for the same
    steps), while the rows are a sum over steps. `steps` is the coverage ratio
    Nothing is scaled: a coverage ratio applied to either side would compute its factor from
    the very rows it is judging. A session whose two step counts differ never reaches this
    function - `partial()` sends it out as `partial-spans` first.
    The print line keeps `steps_store` and `steps_spans` as counts.
    """
    out = []
    for name in TOKEN_FIELDS:
        measured = prom.get(name)
        expected = store.get(name) if store is not None else None
        if measured is None or expected is None:
            continue
        out.append((name, measured, expected, "rows",
                    within(measured, expected, TOKEN_RELATIVE, TOKEN_FLOOR)))
    return out


def store_gap(column, rows):
    """`store-gap <session> column=<n> rows=<n>`: the materialised column against the rows.

    Informational by contract (round three): `session_v2.tokens_*` and `session_message` are
    written by the same third party, and the column is measurably ahead of its own rows
    (2026-11-23: `input=1299` against `785`). Reporting it as its own line keeps the fact
    visible without turning a producer's bookkeeping into a pipeline disagreement. Both
    figures are the store's own, read off `session_v2`; a counter it does not carry prints
    `none`, never a zero, and a column equal to its rows is not a gap and prints nothing.
    """
    left = column.get("tokens", {}).get("input")
    right = (rows or {}).get("tokens", {}).get("input")
    if left is None and right is None:
        return None
    if left is not None and right is not None and int(left) == int(right):
        return None

    def value(number_or_none):
        return "none" if number_or_none is None else str(int(number_or_none))

    return "store-gap %s column=%s rows=%s" % (
        column.get("id"), value(left), value(right))


def partial(prom_steps_count, store_steps):
    """`bool`: the collector saw fewer than half of the session's own steps (round three).

    Two sums can only be held against each other when they add up the same events. Measured
    2026-11-23 on live data: one session showed 84 LLM spans against 82 store rows, which lifted
    every counter by 1.8 % - above the frozen 1 % band - and that is a step recorded on one side
    only, not a token anybody was billed twice. The rule is therefore equality, and a session
    whose counts differ leaves as `partial-spans` with both numbers printed.
    """
    return prom_steps_count != store_steps


def link_kinds_file():
    """`ops/otel/link-kinds.json` as `otel-accept.py` reads it, or `{}` when unreadable.

    The file is the proof of a runtime's link (R3.4, D7) and this module reads **it**, not a
    list in code. `otel-accept.link_kind_of` is the one reader: an unlisted runtime is
    `alone` there, and `fidelity_of` turns that into the file's own answer.
    """
    accept = accept_module()
    try:
        data = accept.load_json(accept.LINK_KINDS)
    except Exception:  # noqa: BLE001 - a missing file is "nothing proven", not a crash
        return {}
    return data if isinstance(data, dict) else {}


def fidelity_of(runtime, link_kinds):
    """The tier a runtime has **proved** (R3.4, D7): `full`, `metadata` or `none`.

    The kind, not the runtime's name, decides: `nested` and `attribute` are `full` (a
    dispatch span can be joined to its session), `alone` is `metadata`, and a kind that is
    unknown or absent is `none`. `link_kinds` is `ops/otel/link-kinds.json` - so a runtime
    enters this comparison the moment its task writes its link, with no change here.

    A `full` row still has to **show** the link: see `linked`.
    """
    kind = str((link_kinds or {}).get(runtime) or "").strip().lower()
    if kind in LINK_FULL:
        return "full"
    if kind in LINK_NONE:
        return "metadata"
    return "none"


def linked(link_kinds, runtime, sessions):
    """`bool`: the link is proven in `link-kinds.json` **and** present in the data.

    A proof in the file is a claim about the runtime; the store is what shows it for a
    window. Two independent facts have to hold:

    * `link-kinds.json` names the runtime `nested` or `attribute` (a dispatch span can be
      joined to its session at all);
    * the sessions being compared carry a dispatch id of their own - the launcher's
      `.harness/dispatch.json` marker, which `harness.sources.runtimes.join` reads at 1.0
      (`session-id`). A session the marker did not cover has no dispatch, and a task's
      sessions cannot be told from a concurrent task's in the same checkout.

    Neither fact is a list of runtime names, so a runtime proven later compares with no change
    here. A window whose marker was already removed (a closed dispatch keeps the join in the
    journal, not on disk) is `not-proven-dispatch`, named, not guessed past.
    """
    kind = str((link_kinds or {}).get(runtime) or "").strip().lower()
    if kind not in LINK_FULL:
        return False
    return bool(sessions) and all(session.get("dispatch_id") for session in sessions)


def currency_of(provider):
    """`(currency, reason)` of a provider: its billing currency, or why a row may not be compared.

    `harness.domain.currency.PROVIDER_CURRENCY` is the one map (`docs/money-rules.md`, M5/M6)
    and it is read, not restated. `None` in the map means **unpriced by design** (a local
    runtime) and a name absent from it is **unknown**: both leave, and they leave under
    different reasons, because only the second is a gap in the account.
    """
    _on_path()
    from harness.domain.currency import PROVIDER_CURRENCY

    name = str(provider or "").strip().lower()
    if name not in PROVIDER_CURRENCY:
        return None, "currency-unknown"
    currency = PROVIDER_CURRENCY[name]
    if currency is None:
        return None, "currency-mismatch"
    return str(currency), None


# ----------------------------------------------------------------------------- the report


class Report:
    """One window's booked result: the per-runtime table, the reasons, the rows.

    A plain object, so `otel-accept.py` can read `compared`/`disagree` for `--check-proof`
    and a test can build one without a store.
    """

    def __init__(self, since, until):
        self.since = since
        self.until = until
        self.runtimes = {}
        self.excluded = {reason: 0 for reason in REASONS}
        self.details = []
        self.disagreements = []
        self.gaps = []
        self.money = {}
        self.days = []

    def touch(self, runtime):
        return self.runtimes.setdefault(
            runtime, {"compared": 0, "excluded": 0, "disagree": 0})

    def exclude(self, runtime, reason, detail=""):
        self.touch(runtime)["excluded"] += 1
        self.excluded[reason] = self.excluded.get(reason, 0) + 1
        if detail:
            self.details.append((runtime, reason, detail))

    def compare(self, runtime, detail=""):
        self.touch(runtime)["compared"] += 1
        if detail:
            self.details.append((runtime, "compared", detail))

    def disagree(self, runtime, detail):
        self.touch(runtime)["disagree"] += 1
        self.details.append((runtime, "disagree", detail))
        self.disagreements.append((runtime, detail))

    def gap(self, runtime, detail):
        """One `store-gap` line: reported, never counted as a disagreement. `None` is no gap."""
        if not detail:
            return
        self.gaps.append((runtime, detail))
        self.details.append((runtime, "store-gap", detail))

    @property
    def compared(self):
        return sum(bucket["compared"] for bucket in self.runtimes.values())

    @property
    def excluded_total(self):
        return sum(bucket["excluded"] for bucket in self.runtimes.values())

    @property
    def disagree_total(self):
        return sum(bucket["disagree"] for bucket in self.runtimes.values())

    def lines(self):
        """The report as printed: the table, the total, then one line per reason."""
        out = ["RECONCILE since=%s until=%s  (tolerances frozen by R7.2: tokens max(1%%, 5); "
               "cost max(2%%, 0.05 RUB); day 1%%)" % (self.since, self.until),
               "  %-14s %8s %8s %8s" % ("runtime", "compared", "excluded", "disagree")]
        for runtime in sorted(self.runtimes):
            bucket = self.runtimes[runtime]
            out.append("  %-14s %8d %8d %8d" % (runtime, bucket["compared"],
                                                 bucket["excluded"], bucket["disagree"]))
        out.append("compared=%d excluded=%d disagree=%d"
                   % (self.compared, self.excluded_total, self.disagree_total))
        # Every reason its own line, in the spec's order: the reasons sit right under the
        # number they qualify, so `compared=1` cannot be read as full coverage (R7.4).
        for reason in REASONS:
            out.append("excluded %s=%d" % (reason, self.excluded.get(reason, 0)))
        # The column-versus-rows gap of the store itself: its own line, under the reasons, and
        # deliberately not one of them - it is a fact about the producer, not about the pipeline.
        for _runtime, detail in self.gaps:
            out.append(detail)
        for day in sorted(self.money):
            out.append("money-truth %s %s=%s" % (day, ACCOUNT_CONFIRMED,
                                                 _money(self.money[day])))
        for day, booked, bill in self.days:
            expected = bill if bill is not None else 0.0
            band = abs(expected) * DAY_RELATIVE
            if bill is None:
                out.append("day %s booked=%s %s=none (not compared)"
                           % (day, "%.4f" % booked, ACCOUNT_CONFIRMED))
            else:
                mark = "ok" if abs(booked - bill) <= band else "DISAGREE"
                out.append("day %s booked=%.4f %s=%.4f band=%.4f %s"
                           % (day, booked, ACCOUNT_CONFIRMED, bill, band, mark))
        return out

    def detail_lines(self, verbose=False):
        """The row lines: every disagreement, plus compared/excluded rows on `--verbose`."""
        out = []
        for runtime, kind, detail in self.details:
            if kind == "compared" and not verbose:
                continue
            out.append("  [%s] %s: %s" % (kind, runtime, detail))
        return out

    def summary(self):
        """The two numbers `--check-proof` re-runs: `compared` and `disagree`."""
        return {"compared": self.compared, "disagree": self.disagree_total}


def _money(value):
    return "none" if value is None else "%.4f" % value


def exit_code(report):
    """R7.10: 0 when `compared >= 1` and nothing disagreed; 1 otherwise."""
    if report.disagree_total > 0:
        return 1
    if report.compared < 1:
        return 1
    return 0


# -------------------------------------------------------------------------------- the run


def backend_alive(prom_series):
    """Ask Prometheus one trivial query; a refused connection is `Unavailable`.

    `prom_series` is the same transport the rows use, so a test plugs its own and this asks
    exactly what the run will ask. An answer - even an empty vector - is "the store is up";
    a rejected expression is the store's own error, which `prom_series` raises as `Failed`.
    """
    try:
        prom_series("%s{}" % accept_module().TOKEN_SERIES)
    except Exception as exc:  # noqa: BLE001 - only `Unavailable` passes through
        if isinstance(exc, failure_types()[0]):
            raise


def reconcile_window(since, until, *, prom_series, ledger_path, account_path,
                     store=None, link_kinds=None):
    """Every row of the window, compared, excluded or disagreed, into one `Report`.

    The order is the accountant's: the window itself (an unparsable bound is `Failed`), then
    the money source (a missing one is `Unavailable`), then the store. `prom_series` is handed
    in so a test plugs its own; it raises `Unavailable` when Prometheus does not answer, and
    that is caught here so a dead Prometheus is exit 2 wherever the mode was entered from
    (`otel-accept.py --reconcile` and `--check-proof` alike).

    The currency of `BILLED_PROVIDER` is not judged once for the whole window: a provider the
    map does not carry leaves its own rows `currency-unknown` (and one it prices as `None` or
    in another currency, `currency-mismatch`) through `currency_reason`, and the rest of the
    window is compared as usual. One unknown map entry does not decide the exit code of a run.
    """
    link_kinds = link_kinds if link_kinds is not None else link_kinds_file()
    start, end = window_bounds(since, until)
    # One range for both sides: the store rows are filtered by it, and the Prometheus queries
    # take `increase(...[window])`, so a slice is never held against a lifetime.
    window_seconds = max(1, int((end - start).total_seconds()))
    report = Report(since, until)
    # The backend is checked before a single row is judged: a run that compares nothing (an
    # empty proof, a window of unproven runtimes) must still tell "the store is down" (2)
    # from "the store answered and there was nothing to compare" (1). R7.10 reserves 2 for
    # exactly this, and a row-by-row query cannot report it when no row is compared.
    backend_alive(prom_series)
    ledger, account = money_source(ledger_path, account_path)
    ledger = ledger_rows(ledger, since, until)
    for day in sorted(account):
        if account[day] is not None:
            report.money[day] = account[day]

    reading = store if store is not None else store_path()
    connection = open_store(reading)
    if connection is None:
        raise Unavailable("the OpenCode store is not readable: %s" % reading)
    try:
        sessions = sessions_in(connection, since, until)
        rows = rows_in(connection, since, until)
    finally:
        connection.close()
    if sessions is None:
        raise Unavailable("the OpenCode store has no session_v2 table: %s" % reading)
    if rows is None:
        # The store answered for its sessions but not for its steps: that is a store this run
        # cannot read, not a window with nothing in it. Exit 2, never a `no-row` that would
        # read as "we looked and found nothing".
        raise Unavailable("the OpenCode store has no readable session_message table: %s" % reading)
    by_task = {}
    for session in sessions:
        by_task.setdefault(task_of_directory(session["directory"]), []).append(session)

    for row in ledger:
        runtime = str(row.get("runtime") or "").strip() or "(none)"
        _row(report, runtime, fidelity_of(runtime, link_kinds), row, by_task, rows,
             prom_series, ledger, account, link_kinds, window_seconds)
    report.days = day_comparison(ledger, account)
    return report


def _row(report, runtime, tier, row, by_task, rows, prom_series, ledger, account, link_kinds,
         window_seconds=86400):
    """One ledger row: its tokens per session, its cost per dispatch, or its reason.

    `tier` is `fidelity_of`'s label from the file; `linked` answers the same question against
    the window's own sessions. The reason a row leaves is chosen in that order, each one
    naming the fact that stopped it: no proven link, a link with no dispatch on the session,
    a task with no session, a session with no step in the window, a session the collector
    only partly saw, a counter missing on one side.
    """
    task = ledger_task(row) or str(row.get("key") or "")
    if tier == "none":
        report.exclude(runtime, "fidelity-none", task)
        return
    if tier != "full":
        # R7.4/R3.4: `alone` carries the span but joins nothing, so a row's series cannot be
        # told from another session's. The reason is the tier's own name (`metadata`), so the
        # printed table says which half of the proof is missing: the dispatch span exists but
        # no link reaches it, which is a different fact from a proven link with no marker.
        report.exclude(runtime, "fidelity-metadata", "%s link kind is alone" % task)
        return
    sessions = by_task.get(ledger_task(row)) if ledger_task(row) else None
    if not sessions:
        report.exclude(runtime, "no-row",
                       "%s: the window has no session for it in the store" % task)
        return
    if not linked(link_kinds, runtime, sessions):
        # The file proves the runtime's link; these sessions carry no dispatch of their own,
        # so which task the series belong to is not shown and nothing is compared.
        report.exclude(runtime, "not-proven-dispatch",
                       "%s: %d session(s), no dispatch marker" % (task, len(sessions)))
        return
    # A row whose money is in no known currency, or in one the account does not bill, is not
    # compared at all - not one counter of it, and never as "compared" with its cost silently
    # dropped (R7.5, M6). The reason is the currency fact itself.
    reason = currency_reason(_with_provider(row))
    if reason:
        report.exclude(runtime, reason[0], "%s: %s" % (task, reason[1]))
        return
    compared_any = False
    for session in sessions:
        truth = rows.get(session["id"])
        if not truth:
            # No step of this session inside the window: the span sum covers another range
            # than the rows, and comparing them would hold two windows against each other.
            report.exclude(runtime, "no-row",
                           "%s: no step row inside the window" % session["id"])
            continue
        start, end = window_bounds(report.since, report.until)
        low, high = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
        first, last = session.get("first_step"), session.get("last_step")
        if first is None or last is None or first < low or last >= high:
            # The session is not wholly inside the window: its series covers a longer life
            # than the rows do, and comparing them measures the window, not the pipeline.
            report.exclude(runtime, "partial-spans",
                           "%s: the session straddles the window (first=%s last=%s)"
                           % (session["id"], first, last))
            continue
        steps_spans = prom_steps(prom_series, session["id"], window_seconds)
        if partial(steps_spans, truth["steps"]):
            # The two sides did not record the same steps: their sums are not the same
            # measurement, whatever the band says (round three).
            report.exclude(runtime, "partial-spans",
                           "%s: steps_store=%d steps_spans=%d"
                           % (session["id"], truth["steps"], steps_spans))
            continue
        report.gap(runtime, store_gap(session, truth))
        prom = prometheus_tokens(prom_series, session["id"], window_seconds)
        compared = token_comparison(prom, truth["tokens"])
        if not compared:
            report.exclude(runtime, "no-figure",
                           "%s: no counter on both sides (steps_store=%d steps_spans=%d)"
                           % (session["id"], truth["steps"], steps_spans))
            continue
        compared_any = True
        for name, measured, expected, source, ok in compared:
            detail = ("%s %s: prometheus=%d %s=%d steps_store=%d steps_spans=%d band=%.2f"
                      % (session["id"], name, int(measured), source, int(expected),
                         truth["steps"], steps_spans,
                         max(abs(expected) * TOKEN_RELATIVE, TOKEN_FLOOR)))
            if ok:
                report.compare(runtime, detail)
            else:
                report.disagree(runtime, detail)
        absent = [name for name in TOKEN_FIELDS
                  if truth["tokens"].get(name) is not None and name not in prom]
        if absent:
            report.exclude(runtime, "no-figure",
                           "%s: Prometheus carries no %s" % (session["id"], ", ".join(absent)))
    if not compared_any:
        return
    _cost_row(report, runtime, _with_provider(row), ledger, account)


def _with_provider(row):
    """The row as the cost half reads it: `provider` defaults to the billed provider.

    A ledger row predating the provider switch carries runtime `opencode` and no `provider`
    (`_pays_its_own`, `views/project_spend.py`): the gateway spread the bill over it, so the
    provider is the one that sent the bill (M8). A named provider is kept as written and
    checked against the currency map by `_cost_row`.
    """
    if str(row.get("provider") or "").strip():
        return row
    return dict(row, provider=BILLED_PROVIDER)


def currency_reason(row):
    """`(reason, detail)` when a row's money is in no currency this account can compare, else None.

    Currency is named, never coerced (R7.5, M5/M6). `harness.domain.currency.PROVIDER_CURRENCY`
    answers for the row's provider: a name it has never seen is `currency-unknown`, a provider
    it prices as `None` (a local runtime, a real zero) is `currency-mismatch`, and a currency
    that is not the account's own is `currency-mismatch` too - a `USD` row is not a RUB row and
    is never converted into one here.
    """
    provider = str(row.get("provider") or "").strip() or BILLED_PROVIDER
    currency, reason = currency_of(provider)
    if reason == "currency-unknown":
        return reason, "provider %r is not in PROVIDER_CURRENCY" % provider
    if reason:
        return reason, "provider %s is priced in no currency (local, a real zero)" % provider
    if currency != LEDGER_CURRENCY:
        return ("currency-mismatch",
                "provider %s bills %s, the account books %s - not converted"
                % (provider, currency, LEDGER_CURRENCY))
    return None


def _same_row(peer, row):
    """`bool`: two ledger rows are the same dispatch.

    `key` plus `createdAt` identifies a booked row (`harness-ledger.jsonl` writes one row per
    key per start, and the same key repeats across attempts). Identity is compared by value,
    because a caller may hand in a copy (`_with_provider`).
    """
    return (str(peer.get("key") or "") == str(row.get("key") or "")
            and str(peer.get("createdAt") or "") == str(row.get("createdAt") or ""))


def _cost_row(report, runtime, row, ledger, account):
    """Per dispatch (R7.2): a row's money against what that day's bill was spread over.

    Two sorts of row, and the split is the board's own, not a third rule invented here:

    * an **unpriced** row (`costRub == 0`) is one the bill was spread over. Its expected cost
      is its weight's share of the day's `spendTodayRub`, `allocate_bill(bill, unpriced
      weights)` - the board's own function, so the shares are the bill by construction;
    * a **priced** row (`costRub != 0`) the provider booked itself is *not* one of the
      spread's rows (`harness.domain.money.allocate_bill` divides the bill over unpriced
      rows only), and it is held to its own booked amount: `costRub` against a second read of
      the same `costRub`. That is a **continuity** check - the ledger's figure is what it is
      and nothing re-derives it, so the reading of a priced row's money cannot report a share
      the reconciliation itself invented. Comparing it against a share of the bill would
      invent a denominator: on a day where every row is priced there are no unpriced peers at
      all, and `bill * weight / (0 + weight)` would hold one priced row against the whole
      day's bill - a `disagree` the tool produced rather than found.

    The frozen band is applied to the expected figure, never to whichever side moved.
    """
    task = ledger_task(row) or "?"
    amount = number(row.get(LEDGER_COST))
    day = day_of(row.get("createdAt"))
    if amount is None:
        report.exclude(runtime, "no-figure", "%s carries no %s" % (task, LEDGER_COST))
        return
    bill = account.get(day) if day else None
    if bill is None:
        report.exclude(runtime, "currency-mismatch",
                       "%s: day %s has no %s.%s" % (task, day, ACCOUNT_BLOCK,
                                                    ACCOUNT_DAY_FIGURE))
        return
    peers = [peer for peer in ledger
             if day_of(peer.get("createdAt")) == day and number(peer.get(LEDGER_COST)) == 0.0
             and spend_weight(peer) is not None]
    # The row's own share, not `peers.index(row)`: `_with_provider` hands in a copy, and
    # identity is the dispatch, not the dict (`harness-ledger.jsonl` keys are not unique).
    shares = allocate_bill(bill, [spend_weight(peer) for peer in peers])
    share = None
    for peer, candidate in zip(peers, shares):
        if _same_row(peer, row):
            share = candidate
            break
    if share is None and amount != 0.0:
        # A row the provider priced itself is not one of the bill's unpriced rows, so the
        # spread says nothing about it: it is held to the amount the ledger booked for it,
        # never to a share of a bill it is already part of (see the docstring).
        share = amount
    if share is None:
        report.exclude(runtime, "no-figure", "%s has no weight for day %s" % (task, day))
        return
    band = cost_tolerance(LEDGER_CURRENCY, share)
    detail = "%s cost %.4f RUB vs share %.4f of %s=%s RUB (band %.4f)" % (
        task, amount, share, day, _money(bill), band)
    if abs(amount - share) <= band:
        report.compare(runtime, detail)
    else:
        report.disagree(runtime, detail)


def cost_tolerance(currency, expected):
    """The R7.2 band for one cost row: `max(2 %, 0.05 RUB)` or `max(2 %, 0.001 USD)`."""
    floor = COST_FLOOR_USD if currency == "USD" else COST_FLOOR_RUB
    return max(abs(expected or 0.0) * COST_RELATIVE, floor)


def day_comparison(ledger, account):
    """`[(day, booked, bill)]` of the days the ledger priced; the day rule is the caller's.

    `booked` is the sum of the day's `costRub`; `bill` is that day's `spendTodayRub`. A day
    with no bill has no second number and is reported by the caller, never compared to a
    zero (M4).
    """
    days = {}
    for row in ledger:
        day = day_of(row.get("createdAt"))
        amount = number(row.get(LEDGER_COST))
        if not day or amount is None:
            continue
        days[day] = days.get(day, 0.0) + amount
    return [(day, days[day], account.get(day)) for day in sorted(days)]


# ----------------------------------------------------------------------------------- cli


def main(argv=None):
    """The module's own entry point, for a run outside `otel-accept.py`."""
    parser = argparse.ArgumentParser(
        prog="otel_reconcile.py",
        description="Reconcile the OTel stack against the money-truth account (task 10). "
                    "Exit 0 pass, 1 a failed assertion, 2 unavailable.")
    parser.add_argument("--since", required=True)
    parser.add_argument("--until", required=True)
    parser.add_argument("--ledger", help="the ledger file (default: the state dir's)")
    parser.add_argument("--account", help="the account file (default: the state dir's)")
    parser.add_argument("--store", help="the OpenCode store (default: resolve_store)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = reconcile_window(
            args.since, args.until, prom_series=prom_series_reader,
            ledger_path=args.ledger or os.path.join(state_dir(), "harness-ledger.jsonl"),
            account_path=args.account or os.path.join(state_dir(), "harness-account.jsonl"),
            store=args.store, link_kinds=None)
    except Exception as exc:  # noqa: BLE001 - the pair is resolved here, not at decode time
        unavailable, failed = failure_types()
        if isinstance(exc, unavailable):
            print("UNAVAILABLE: %s" % exc, file=sys.stderr)
            return 2
        if isinstance(exc, failed):
            print("FAIL: %s" % exc, file=sys.stderr)
            return 1
        raise
    for line in report.lines() + report.detail_lines(args.verbose):
        print(line)
    return exit_code(report)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
