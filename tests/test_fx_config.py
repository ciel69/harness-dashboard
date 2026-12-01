#!/usr/bin/env python3
"""Owner test for `scripts/fx-config.py`.

    py -3 -m pytest tests/test_fx_config.py -q

The script is the one place where a rouble becomes a dollar: the owner's numbers are in
roubles (120/180/20 RUB a day), the proxy bills in USD, and the CBR rate moves. The tests
drive the real script against the real review copy of the proxy config, with the two
external sources faked (no test opens cbr.ru, plusvibeapi.ru or the live config) and pin:

* the asymmetry the spec calls decision 2 - the +3 % slippage is in `convert_price` and
  absent from `convert_budget`, and the budget is not divided by 1e6, so the lane still
  cuts at 120/180/20 roubles instead of at `rub * 1.03 / 1e6`;
* a model with no rows in the usage feed keeps the previous rouble price from the mark and
  is named in `payload.warnings`, because a price of 0 would let the lane run free;
* the CBR failure path - the config is byte-identical, `lastRunAt` does not move, one
  `fx-refresh` row carries `payload.error`, and a second failure in the same hour adds no
  row (`lastErrorAt`), so 144 ticks a day do not bury the real refresh;
* `mtime` moves only when a number really changed: a second run at the same rate writes
  nothing;
* the CLI flags `--config`/`--state`/`--db` point every write at a temp path, and the
  event goes through the real `harness-db.py` CLI into a temp journal.

Stdlib plus PyYAML (the config parser the script already uses).
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "fx-config.py"
# The review copy of the live proxy config: the same bytes task 1 shipped, so the test
# rewrites the shape the proxy actually reads instead of an invented fixture.
TEMPLATE = ROOT / ".opencode" / "specs" / "proxy-budgets" / "litellm.config.yaml"

_spec = importlib.util.spec_from_file_location("fx_config", SCRIPT)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

RATE = 82.3692
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

CBR_XML = """<?xml version="1.0" encoding="windows-1251"?>
<ValCurs Date="01.12.2026" name="Foreign Currency Market">
  <Valute ID="R01239"><CharCode>EUR</CharCode><Nominal>1</Nominal><Value>90,1234</Value></Valute>
  <Valute ID="R01235"><CharCode>USD</CharCode><Nominal>1</Nominal><Value>82,3692</Value></Valute>
  <Valute ID="R01820"><CharCode>JPY</CharCode><Nominal>100</Nominal><Value>55,0000</Value></Valute>
</ValCurs>"""


def feed_row(model, price, prompt=1_000_000, completion=0, cache=0, requested=None):
    table = {
        "model": model,
        "priceRub": price,
        "promptTokens": prompt,
        "completionTokens": completion,
        "cacheReadTokens": cache,
    }
    if requested is not None:
        table["requestedModel"] = requested
    return table


# One row of a million prompt tokens each: `priceRub` is then the rouble price per 1M
# tokens directly, so the expected USD price is readable off the fixture.
FEED = [
    feed_row("claude-sonnet-5.5", 10.0),
    feed_row("claude-opus-5.5", 20.0),
    feed_row("deepseek-v4.1-flash-1017", 0.2),
]


class FxConfigTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fx-config-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.config = os.path.join(self.dir, "litellm.config.yaml")
        self.state = os.path.join(self.dir, "fx-config.json")
        self.db = os.path.join(self.dir, "harness.db")
        self.key = os.path.join(self.dir, "plusvibe.key")
        shutil.copyfile(TEMPLATE, self.config)
        Path(self.key).write_text("pv-test-key", encoding="utf-8")

    # -- helpers

    def run_refresh(self, feed=None, rate=None, now=NOW, journal=None):
        events = journal if journal is not None else []
        result = fx.refresh(
            self.config,
            self.state,
            db_path=self.db,
            now=now,
            fetch_rate=(lambda: RATE) if rate is None else rate,
            fetch_feed=(lambda: FEED) if feed is None else feed,
            journal=events.append,
            key_file=self.key,
        )
        return result, events

    def written_config(self):
        return yaml.safe_load(Path(self.config).read_text(encoding="utf-8"))

    def model_params(self):
        data = self.written_config()
        return {entry["model_name"]: entry["litellm_params"] for entry in data["model_list"]}

    def lane_budgets(self):
        return {entry["budget_id"]: entry["max_budget"] for entry in self.written_config()["budget"]}

    # -- the two conversions, in both directions (decision 2)

    def test_convert_price_carries_the_slippage(self):
        self.assertEqual(fx.convert_price.__defaults__, (1.03,))
        rub, rate = 14.5849, RATE
        self.assertAlmostEqual(fx.convert_price(rub, rate), rub / rate / 1e6 * 1.03, places=20)
        self.assertAlmostEqual(fx.convert_price(1.0, 1.0, slip=1.0) * 1e6, 1.0, places=12)
        self.assertAlmostEqual(fx.convert_price(1.0, 1.0) * 1e6, 1.03, places=12)

    def test_convert_budget_has_no_slippage_and_no_million(self):
        usd = fx.convert_budget(120, RATE)
        self.assertAlmostEqual(usd, 120 / RATE, places=12)
        # No 1.03 and no /1e6: converting back gives the roubles the owner set, exactly.
        self.assertAlmostEqual(usd * RATE, 120.0, places=9)
        self.assertGreater(usd, 1.0)

    # -- the sources

    def test_cbr_xml_picks_the_usd_rate_with_its_comma(self):
        self.assertAlmostEqual(fx.parse_cbr_rate(CBR_XML), 82.3692)
        with self.assertRaises(ValueError):
            fx.parse_cbr_rate("<ValCurs><Valute><CharCode>EUR</CharCode><Value>1,0</Value></Valute></ValCurs>")

    def test_feed_median_ignores_anomalies_and_matches_requested_model(self):
        rows = [
            feed_row("claude-sonnet-5.5", 10.0),
            feed_row("claude-sonnet-5.5", 100.0),
            feed_row("claude-sonnet-5.5", 12.0),
            feed_row("claude-sonnet-5.5", 0.0),
            feed_row("claude-sonnet-5.5", 5.0, prompt=0),
        ]
        self.assertEqual(fx.median_rub_per_1m(rows, "claude-sonnet-5.5"), 12.0)
        vendor = [feed_row("openai/claude-sonnet-5.5", 5.0, requested="claude-sonnet-5.5")]
        self.assertEqual(fx.median_rub_per_1m(vendor, "claude-sonnet-5.5"), 5.0)
        self.assertIsNone(fx.median_rub_per_1m([], "claude-sonnet-5.5"))

    def test_feed_request_carries_the_key_and_the_thirty_day_window(self):
        seen = {}

        def get(url, headers=None, timeout=None):
            seen["url"] = url
            seen["headers"] = headers
            return json.dumps({"data": [feed_row("deepseek-flash", 1.0)]})

        rows = fx.fetch_usage(NOW, get=get, key=fx.read_key(self.key))
        self.assertEqual(rows, [feed_row("deepseek-flash", 1.0)])
        self.assertEqual(seen["headers"]["Authorization"], "Bearer pv-test-key")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(seen["url"]).query)
        self.assertEqual(query["limit"], ["1000"])
        start = datetime.strptime(query["from"][0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        end = datetime.strptime(query["to"][0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.assertEqual(end, NOW)
        self.assertEqual((end - start).days, 30)

    # -- the successful run

    def test_success_writes_prices_budgets_state_and_the_event(self):
        result, events = self.run_refresh()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["changed"])

        params = self.model_params()
        for model, rub in (
            ("claude-sonnet-5.5", 10.0),
            ("claude-opus-5.5", 20.0),
            ("deepseek-v4.1-flash-1017", 0.2),
        ):
            expected = fx.convert_price(rub, RATE)
            self.assertAlmostEqual(params[model]["input_cost_per_token"], expected, places=18)
            self.assertAlmostEqual(params[model]["output_cost_per_token"], expected, places=18)

        budgets = self.lane_budgets()
        self.assertAlmostEqual(budgets["pv-deep"], 120 / RATE, places=12)
        self.assertAlmostEqual(budgets["pv-flash"], 180 / RATE, places=12)
        self.assertAlmostEqual(budgets["bots"], 20 / RATE, places=12)
        self.assertGreater(budgets["pv-deep"], 1.0)  # not divided by 1e6

        # deepseek-flash has no feed rows and no previous price: left as it is, warned.
        self.assertAlmostEqual(params["deepseek-flash"]["input_cost_per_token"], 3e-7, places=18)
        self.assertAlmostEqual(params["deepseek-flash"]["output_cost_per_token"], 1.2e-6, places=18)

        # The comments and the untouched keys survive the rewrite (line-preserving).
        text = Path(self.config).read_text(encoding="utf-8")
        self.assertIn("# The three lane budgets", text)
        self.assertEqual(self.written_config()["budget"][0]["budget_duration"], "1d")

        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertEqual(state["lastRunAt"], "2026-12-01T12:00:00.000000Z")
        self.assertAlmostEqual(state["rubPrice"]["claude-opus-5.5"]["in"], 20.0, places=9)
        self.assertAlmostEqual(state["rubPrice"]["claude-opus-5.5"]["out"], 20.0, places=9)

        self.assertEqual(len(events), 1)
        payload = events[0]
        self.assertEqual(payload["date"], "2026-12-01")
        self.assertAlmostEqual(payload["rate"], RATE)
        self.assertAlmostEqual(payload["effectiveRate"], RATE * 1.03)
        self.assertIn(fx.SHARED_RATE_WARNING, payload["warnings"])
        self.assertTrue(any("deepseek-flash" in warning for warning in payload["warnings"]))

    def test_mtime_moves_only_when_a_number_changes(self):
        old = 1_600_000_000
        os.utime(self.config, (old, old))
        self.run_refresh()
        first = os.stat(self.config).st_mtime
        self.assertGreater(first, old)
        before = Path(self.config).read_bytes()

        again, events = self.run_refresh(now=NOW + timedelta(hours=1))
        self.assertFalse(again["changed"])
        self.assertTrue(again["ok"])
        self.assertEqual(os.stat(self.config).st_mtime, first)
        self.assertEqual(Path(self.config).read_bytes(), before)
        self.assertEqual(len(events), 1)

    def test_a_model_without_rows_keeps_the_previous_price(self):
        Path(self.state).write_text(
            json.dumps({"lastRunAt": "2026-11-30T12:00:00.000000Z",
                        "rubPrice": {"claude-sonnet-5.5": {"in": 7.5, "out": 7.5}}}),
            encoding="utf-8",
        )
        feed = [feed_row("claude-opus-5.5", 20.0), feed_row("deepseek-v4.1-flash-1017", 0.2)]
        result, events = self.run_refresh(feed=lambda: feed)
        self.assertTrue(result["ok"], result)
        params = self.model_params()
        self.assertAlmostEqual(
            params["claude-sonnet-5.5"]["input_cost_per_token"], fx.convert_price(7.5, RATE), places=18
        )
        self.assertTrue(any("claude-sonnet-5.5: no rows" in warning for warning in events[0]["warnings"]))
        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertAlmostEqual(state["rubPrice"]["claude-sonnet-5.5"]["in"], 7.5, places=9)

    def test_a_failed_journal_write_keeps_last_run_back_for_the_next_tick(self):
        Path(self.state).write_text(json.dumps({"lastRunAt": "2026-11-30T12:00:00.000000Z"}),
                                    encoding="utf-8")

        def dead_journal(payload):
            raise RuntimeError("journal is down")

        result = fx.refresh(
            self.config, self.state, db_path=self.db, now=NOW,
            fetch_rate=lambda: RATE, fetch_feed=lambda: FEED, journal=dead_journal,
            key_file=self.key,
        )
        self.assertFalse(result["ok"])
        self.assertIn("journal is down", result["journalError"])
        # The config moved (the numbers are real) but the day is not marked as refreshed,
        # so the watchdog's next tick repeats the run and the evidence still lands.
        self.assertGreater(self.lane_budgets()["pv-deep"], 1.0)
        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertEqual(state["lastRunAt"], "2026-11-30T12:00:00.000000Z")
        self.assertAlmostEqual(state["rubPrice"]["claude-opus-5.5"]["in"], 20.0, places=9)

    # -- the CBR failure path
    def test_cbr_failure_leaves_the_config_and_last_run_alone(self):
        keep = {"lastRunAt": "2026-11-30T12:00:00.000000Z"}
        Path(self.state).write_text(json.dumps(keep), encoding="utf-8")
        before = Path(self.config).read_bytes()

        def dead():
            raise OSError("cbr.ru unreachable")

        events = []
        result, _ = self.run_refresh(rate=dead, journal=events)
        self.assertFalse(result["ok"])
        self.assertFalse(result["changed"])
        self.assertEqual(Path(self.config).read_bytes(), before)

        state = json.loads(Path(self.state).read_text(encoding="utf-8"))
        self.assertEqual(state["lastRunAt"], keep["lastRunAt"])
        self.assertTrue(state["lastErrorAt"].startswith("2026-12-01T12:00"))

        self.assertEqual(len(events), 1)
        self.assertIn("cbr.ru unreachable", events[0]["error"])
        self.assertNotIn("rate", events[0])
        self.assertNotIn("effectiveRate", events[0])

        within_the_hour, _ = self.run_refresh(rate=dead, now=NOW + timedelta(minutes=10), journal=events)
        self.assertFalse(within_the_hour["eventWritten"])
        self.assertEqual(len(events), 1)
        self.assertEqual(Path(self.config).read_bytes(), before)

        next_hour, _ = self.run_refresh(rate=dead, now=NOW + timedelta(minutes=61), journal=events)
        self.assertTrue(next_hour["eventWritten"])
        self.assertEqual(len(events), 2)

    # -- the CLI and the real journal

    def test_cli_flags_point_every_write_at_a_temp_path(self):
        with mock.patch.object(fx, "get_cbr_rate", lambda: RATE), mock.patch.object(
            fx, "fetch_usage", lambda *args, **kwargs: FEED
        ):
            code = fx.main(["--config", self.config, "--state", self.state, "--db", self.db,
                            "--key-file", self.key])
        self.assertEqual(code, 0)
        self.assertGreater(self.lane_budgets()["pv-deep"], 1.0)

        connection = sqlite3.connect(self.db)
        try:
            rows = connection.execute(
                "SELECT kind, task_key, payload FROM events WHERE kind = 'fx-refresh'"
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "fx-refresh")
        self.assertEqual(rows[0][1], "harness-dashboard/proxy-budgets")
        payload = json.loads(rows[0][2])
        self.assertAlmostEqual(payload["rate"], RATE)
        self.assertAlmostEqual(payload["effectiveRate"], RATE * 1.03)
        self.assertRegex(payload["date"], r"^\d{4}-\d{2}-\d{2}$")


if __name__ == "__main__":
    unittest.main()
