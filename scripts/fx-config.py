#!/usr/bin/env python3
"""fx-config.py - the daily RUB -> USD refresh of the proxy config.

The proxy bills in USD, the provider bills in roubles, and the owner's decisions are in
roubles: `pv-deep` 120 RUB/day, `pv-flash` 180 RUB/day, `bots` 20 RUB/day (requirements
3.1, 3.2). This script is the single conversion point between the two:

    py -3 scripts/fx-config.py
    py -3 scripts/fx-config.py --config <path> --state <path> [--db <journal>]
    py -3 scripts/fx-config.py --key-file <plusvibe.key>

What it does, in one run
------------------------
1. Reads the CBR rate, RUB per 1 USD, from `XML_daily.asp` (Valute/CharCode=USD).
2. Reads the provider's own usage feed, `GET /v1/usage?from=..&to=..&limit=1000` over the
   last 30 days (`detail_retention_days`), and derives a rouble price per 1M tokens per
   model: `priceRub / (promptTokens + completionTokens + cacheReadTokens) * 1e6`, taken
   as the **median** of the model's rows - the feed is history, not a price list, so the
   median is what keeps one anomalous row out of the price.
3. Writes both prices (`input_cost_per_token`, `output_cost_per_token`) and every lane's
   `max_budget` into the proxy config, atomically (temp file + `os.replace`).
4. Writes the rouble prices, `lastRunAt` and `lastErrorAt` into the state mark, so the
   next run can keep a price when the feed has no row for a model.
5. Appends one `fx-refresh` event to the harness journal.

The two conversions are deliberately not symmetric
-------------------------------------------------
    usd_per_token = rub_per_1m / rate / 1e6 * 1.03     # the +3 % slippage lives HERE
    usd_budget    = rub_per_day / rate                 # no slippage, no /1e6

The margin covers a rate move on the tokens a lane spends, and it can only over-state
the price, so the guard cuts earlier. In the budget it must be absent: a `*1.03` on both
sides cancels out, and the lane would then cut at exactly 120/180/20 RUB with no margin
at all (decision 2 of the spec, requirement 2.2). `tests/test_fx_config.py` pins both
directions.

The feed has one rate per row
-----------------------------
`priceRub` is one number for the request and does not separate prompt from completion
tokens, so `in` and `out` get the same rate; the out price is therefore over-stated,
which for a budget guard is the safe direction. That decision is written into the
event's `payload.warnings`, next to the models the feed had no row for (requirement 2.4).

A model with no rows in the window keeps the previous rouble price from the state mark and
is named in `payload.warnings`; a price of 0 is never written. With no previous price
either, the model's entry is left exactly as it is and only the warning is recorded.

Failure, and what is *not* touched
----------------------------------
When the CBR is unreachable the config is not opened for writing at all, `lastRunAt` does
not move (so the watchdog retries on its next tick), and one `fx-refresh` event with
`payload.error` is recorded - at most once an hour (`lastErrorAt`), so 144 failures a day
do not bury the successful refreshes (requirement 2.7).

`mtime` is a hint, not proof
----------------------------
The config is rewritten only when a number really changes: the rendered text is compared
with the file, and a difference that is pure formatting is discarded. The journal's
`fx-refresh` row is the evidence of a refresh.

What is written, and what is not
--------------------------------
Only the fields requirement 2.1/2.2 and task 3 name: `input_cost_per_token`,
`output_cost_per_token` and every lane's `max_budget`. `cache_read_input_token_cost` keeps
the value task 1 seeded, so after a large rate move it lags the input price; that is
recorded as a risk in the task report, because making it follow is a spec change, not an
implementation detail of this script.

Stdlib plus PyYAML for the config; no network beyond the two documented URLs.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import yaml

HOME = os.path.expanduser("~")
DEFAULT_CONFIG = os.path.join(HOME, ".config", "opencode", "scripts", "litellm.config.yaml")
DEFAULT_STATE = os.path.join(HOME, ".config", "opencode", "state", "fx-config.json")
DEFAULT_KEY_FILE = os.path.join(HOME, ".config", "opencode", "secrets", "plusvibe.key")
JOURNAL_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "harness-db.py"
)

CBR_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
USAGE_URL = "https://plusvibeapi.ru/v1/usage"
USAGE_LIMIT = 1000
WINDOW_DAYS = 30

# The slippage, and it belongs to the price only (requirement 2.1, decision 2).
SLIP = 1.03

# The lanes in roubles per day (requirements 3.1, 3.2; `bots` is the owner's "копеечный"):
# rub_per_day / rate, with neither the slippage nor the /1e6 of a per-token price.
LANE_RUB_PER_DAY = {"pv-deep": 120.0, "pv-flash": 180.0, "bots": 20.0}

TOKEN_FIELDS = ("promptTokens", "completionTokens", "cacheReadTokens")
PRICE_KEYS = ("input_cost_per_token", "output_cost_per_token")

TASK_KEY = "harness-dashboard/proxy-budgets"
EVENT_KIND = "fx-refresh"
# At most one error event an hour: without it 144 rows a day bury the real refresh.
ERROR_EVENT_INTERVAL = 3600

SHARED_RATE_WARNING = "in and out share one rate: the usage feed bills one priceRub per row"

_LINE = re.compile(
    r"^(?P<indent>\s*)(?P<dash>-\s+)?(?P<key>[A-Za-z_][\w]*):(?P<sep>\s+)(?P<value>\S+)(?P<rest>.*)$"
)


# ---------------------------------------------------------------- conversions


def convert_price(rub_per_1m, rate, slip=SLIP):
    """RUB per 1M tokens -> USD per token, with the +3 % slippage (only here)."""
    return float(rub_per_1m) / float(rate) / 1e6 * slip


def convert_budget(rub_per_day, rate):
    """RUB per day -> USD per day: no slippage and no /1e6 (requirement 2.2)."""
    return float(rub_per_day) / float(rate)


def parse_cbr_rate(xml_text):
    """The USD rate out of `XML_daily.asp`, RUB per 1 USD (value / nominal).

    The file is a list of `Valute` nodes with a comma decimal separator and a `Nominal`
    that is 1 for the dollar but not for every currency, so the rate is `Value / Nominal`.
    """
    root = ET.fromstring(xml_text)
    for node in root.iter("Valute"):
        if (node.findtext("CharCode") or "").strip().upper() != "USD":
            continue
        raw = (node.findtext("Value") or "").replace("\xa0", "").replace(" ", "").replace(",", ".")
        nominal = (node.findtext("Nominal") or "1").strip() or "1"
        value = float(raw)
        divisor = float(nominal)
        if value <= 0 or divisor <= 0:
            break
        return value / divisor
    raise ValueError("XML_daily.asp carries no USD rate")


# ---------------------------------------------------------------- the two sources


def http_get(url, headers=None, timeout=30):
    request = urllib.request.Request(url)
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def get_cbr_rate(get=http_get, url=CBR_URL):
    return parse_cbr_rate(get(url))


def read_key(path=DEFAULT_KEY_FILE):
    with open(path, "r", encoding="utf-8") as handle:
        key = handle.read().strip()
    if not key:
        raise ValueError("%s is empty" % path)
    return key


def usage_url(start, end, base=USAGE_URL, limit=USAGE_LIMIT):
    return "%s?from=%s&to=%s&limit=%d" % (
        base,
        urllib.parse.quote(start, safe=""),
        urllib.parse.quote(end, safe=""),
        limit,
    )


def fetch_usage(now=None, get=http_get, key=None, url=USAGE_URL, days=WINDOW_DAYS):
    """The feed's rows over the last `days`, the window the provider still details."""
    moment = now or datetime.now(timezone.utc)
    start = (moment - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = get(usage_url(start, end, url), {"Authorization": "Bearer " + (key or read_key())})
    payload = json.loads(raw)
    rows = payload.get("data") if isinstance(payload, dict) else payload
    return list(rows or [])


def median_rub_per_1m(rows, model_id):
    """The model's median rouble price per 1M tokens, or None when it has no usable row.

    A row counts when `model` or `requestedModel` names the model (with or without a
    vendor prefix) and carries a positive `priceRub` and at least one token; rows of zero
    tokens would divide by zero and rows of zero roubles are not a price.
    """
    wanted = {model_id, model_id.rsplit("/", 1)[-1]}
    rates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        names = set()
        for field in ("model", "requestedModel"):
            value = row.get(field)
            if isinstance(value, str) and value:
                names.add(value)
                names.add(value.rsplit("/", 1)[-1])
        if not (names & wanted):
            continue
        try:
            price = float(row.get("priceRub") or 0)
            tokens = sum(float(row.get(field) or 0) for field in TOKEN_FIELDS)
        except (TypeError, ValueError):
            continue
        if price <= 0 or tokens <= 0:
            continue
        rates.append(price / tokens * 1e6)
    if not rates:
        return None
    return statistics.median(rates)


# ---------------------------------------------------------------- files


def iso(moment):
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_iso(value):
    """An ISO stamp from the mark, or None when it is missing or unreadable."""
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def atomic_write(path, text):
    """temp file beside the target, then `os.replace`: no reader ever sees half a config."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=directory, prefix=".fx-config-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


def load_state(path):
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        state = json.load(handle)
    return state if isinstance(state, dict) else {}


def save_state(path, state):
    atomic_write(path, json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _number(value):
    """The shortest exact float literal that YAML still reads as a number.

    `repr` is the shortest text that round-trips to the same float, so the same value
    always renders to the same line. It is then forced to carry a decimal point: YAML 1.1
    (PyYAML, and therefore LiteLLM's config loader) resolves `3e-07` as a **string** and
    only `3.0e-07` as a float, and a cost that arrives as a string is a broken lane.
    """
    text = repr(float(value))
    if "e" in text or "E" in text:
        mantissa, _, exponent = text.replace("E", "e").partition("e")
        if "." not in mantissa:
            mantissa += ".0"
        return mantissa + "e" + exponent
    if "." not in text:
        text += ".0"
    return text


def render_config(text, prices, budgets):
    """Rewrite the price and budget scalars in place, keeping every comment and layout.

    `prices` is `{model_name: (input_usd, output_usd)}`, `budgets` is `{budget_id: usd}`.
    The file is the owner's documented review copy, so a round-trip through
    `yaml.safe_dump` (which drops all of it) is not an option: the scalars are replaced on
    the line that already carries them, and the key, indentation, dash and trailing
    comment stay byte-identical.
    """
    output = []
    model = None
    lane = None
    replaced = set()
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        match = _LINE.match(body)
        if match:
            indent = match.group("indent")
            key = match.group("key")
            if indent == "" and key not in ("model_list", "budget"):
                model = lane = None
            if key == "model_name":
                model = match.group("value").strip("'\"")
                lane = None
            elif key == "budget_id":
                lane = match.group("value").strip("'\"")
                model = None
            elif model in prices and key in PRICE_KEYS:
                new_value = _number(prices[model][0 if key == "input_cost_per_token" else 1])
                body = "%s%s%s:%s%s%s" % (
                    indent,
                    match.group("dash") or "",
                    key,
                    match.group("sep"),
                    new_value,
                    match.group("rest"),
                )
                replaced.add(("price", model, key))
            elif lane in budgets and key == "max_budget":
                body = "%s%s%s:%s%s%s" % (
                    indent,
                    match.group("dash") or "",
                    key,
                    match.group("sep"),
                    _number(budgets[lane]),
                    match.group("rest"),
                )
                replaced.add(("budget", lane, "max_budget"))
        output.append(body + ending)
    return "".join(output), replaced


# ---------------------------------------------------------------- journal


def journal_event(payload, db=None, script=JOURNAL_SCRIPT, python=None):
    """One `fx-refresh` row through the CLI, never a direct write to the journal."""
    argv = [
        python or sys.executable,
        script,
        "event",
        "--kind",
        EVENT_KIND,
        "--task",
        TASK_KEY,
        "--payload-json",
        json.dumps(payload, ensure_ascii=False),
    ]
    if db:
        argv[2:2] = ["--db", db]
    done = subprocess.run(argv, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(
            "journal write failed (exit %s): %s" % (done.returncode, (done.stderr or done.stdout).strip())
        )
    return done.stdout.strip()


# ---------------------------------------------------------------- the run


def _record_error(state_path, state, now, error, db_path, journal):
    """One CBR failure: an event at most once an hour, the config and `lastRunAt` untouched."""
    payload = {"date": now.strftime("%Y-%m-%d"), "error": str(error)}
    last = parse_iso(state.get("lastErrorAt"))
    event_written = False
    if last is None or (now - last).total_seconds() >= ERROR_EVENT_INTERVAL:
        try:
            (journal or (lambda body: journal_event(body, db=db_path)))(payload)
            event_written = True
            state["lastErrorAt"] = iso(now)
            save_state(state_path, state)
        except Exception as journal_error:  # a failed event retries on the next tick
            payload = dict(payload, journalError=str(journal_error))
    return {
        "ok": False,
        "changed": False,
        "error": str(error),
        "eventWritten": event_written,
        "payload": payload,
        "lastRunAt": state.get("lastRunAt"),
        "lastErrorAt": state.get("lastErrorAt"),
    }


def refresh(
    config_path,
    state_path,
    db_path=None,
    now=None,
    fetch_rate=None,
    fetch_feed=None,
    journal=None,
    key_file=DEFAULT_KEY_FILE,
):
    """One refresh; returns the run's facts as a dict. Never raises for a source failure."""
    now = now or datetime.now(timezone.utc)
    state = load_state(state_path)

    try:
        rate = (fetch_rate or get_cbr_rate)()
        if not isinstance(rate, (int, float)) or rate <= 0:
            raise ValueError("CBR rate %r is not a positive number" % (rate,))
        rate = float(rate)
    except Exception as error:
        return _record_error(state_path, state, now, error, db_path, journal)

    with open(config_path, "r", encoding="utf-8", newline="") as handle:
        text = handle.read()
    config = yaml.safe_load(text)
    if not isinstance(config, dict):
        raise SystemExit("%s: not a mapping" % config_path)
    models = [
        entry.get("model_name")
        for entry in config.get("model_list") or []
        if isinstance(entry, dict) and isinstance(entry.get("model_name"), str)
    ]

    try:
        rows = (fetch_feed or (lambda: fetch_usage(now, key=read_key(key_file))))()
        feed_error = None
    except Exception as error:  # a dead feed keeps every previous price; budgets still move
        rows = []
        feed_error = str(error)

    previous = state.get("rubPrice") if isinstance(state.get("rubPrice"), dict) else {}
    warnings = []
    if feed_error:
        warnings.append("usage feed unavailable (%s): every price kept from the mark" % feed_error)
    prices = {}
    rub_prices = {}
    feed_priced = False
    for model in models:
        rub = median_rub_per_1m(rows, model)
        if rub is not None:
            feed_priced = True
        if rub is None:
            prior = previous.get(model) or {}
            prior = prior.get("in") if isinstance(prior, dict) else None
            if isinstance(prior, (int, float)) and not isinstance(prior, bool) and prior > 0:
                rub = float(prior)
                warnings.append("%s: no rows in the usage feed, keeping the previous rub price" % model)
            else:
                warnings.append(
                    "%s: no rows in the usage feed and no previous price, left unchanged" % model
                )
                continue
        if rub <= 0:  # a price of 0 is forbidden (requirement 2.4)
            warnings.append("%s: the feed's price is 0, left unchanged" % model)
            continue
        usd = convert_price(rub, rate)
        prices[model] = (usd, usd)
        rub_prices[model] = {"in": rub, "out": rub}

    budgets = {}
    for entry in config.get("budget") or []:
        if not isinstance(entry, dict):
            continue
        lane = entry.get("budget_id")
        if lane in LANE_RUB_PER_DAY:
            budgets[lane] = convert_budget(LANE_RUB_PER_DAY[lane], rate)
        elif isinstance(lane, str):
            warnings.append("%s: no rouble budget is defined for this lane, left unchanged" % lane)

    # The feed prices a row, not an in/out pair: both columns take its one rate, and the
    # decision is recorded in the event so a reader of the price never has to guess.
    if feed_priced:
        warnings.insert(0, SHARED_RATE_WARNING)

    rendered, replaced = render_config(text, prices, budgets)
    expected = {("price", model, key) for model in prices for key in PRICE_KEYS}
    expected |= {("budget", lane, "max_budget") for lane in budgets}
    missing = sorted(expected - replaced)
    if missing:
        raise SystemExit("%s: could not rewrite %r" % (config_path, missing))

    # A rewrite that only moved formatting is not a change: the file stays byte-identical.
    changed = rendered != text
    if changed and yaml.safe_load(rendered) == config:
        changed = False
    if changed:
        atomic_write(config_path, rendered)

    payload = {"date": now.strftime("%Y-%m-%d"), "rate": rate, "effectiveRate": rate * SLIP}
    if warnings:
        payload["warnings"] = warnings
    journal_error = None
    try:
        (journal or (lambda body: journal_event(body, db=db_path)))(payload)
    except Exception as error:
        journal_error = str(error)

    # `lastRunAt` means "the refresh happened and left its row": when the journal write
    # fails the mark keeps the previous stamp, so the watchdog's next tick repeats the run
    # (idempotent - the numbers do not move) and the evidence still gets written.
    state["rubPrice"] = rub_prices
    if journal_error is None:
        state["lastRunAt"] = iso(now)
    save_state(state_path, state)

    return {
        "ok": journal_error is None,
        "changed": changed,
        "rate": rate,
        "effectiveRate": rate * SLIP,
        "warnings": warnings,
        "payload": payload,
        "journalError": journal_error,
        "lastRunAt": state.get("lastRunAt"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Convert the proxy config's rouble prices and lane budgets to USD at the CBR rate."
    )
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="proxy config to rewrite in place")
    parser.add_argument("--state", default=DEFAULT_STATE, help="state mark: lastRunAt, lastErrorAt, rubPrice")
    parser.add_argument(
        "--db", default=None, help="journal DB for the fx-refresh event (default: harness-db.py's own)"
    )
    parser.add_argument("--key-file", default=DEFAULT_KEY_FILE, help="file with the PlusVibe provider key")
    args = parser.parse_args(argv)

    result = refresh(args.config, args.state, db_path=args.db, key_file=args.key_file)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError) as error:
        print("FAIL %s" % error, file=sys.stderr)
        sys.exit(1)
