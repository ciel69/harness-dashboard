#!/usr/bin/env python3
"""Owner test for the store read and the per-project block (money-truth 2.1-2.3).

    py -3 tests/test_spend_project.py

Two modules, one subject: `harness/sources/sessions.py` reads the OpenCode
session store into one row per (session, provider), and
`harness/views/project_spend.py` turns those rows into `summary.spendByProject`.

Every case here is hermetic: the source is handed a tiny store this file builds
in a temporary directory, so the owner's real 15 GB store is never opened.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources.sessions import project_of, read_sessions, resolve_store  # noqa: E402
from harness.views.project_spend import build_block  # noqa: E402

# A price file with one fx period: the rate every conversion below uses. The
# `fx[]` choice is shared with the tier choice (`domain.credits.rate_selection`
# asks for both), so a period that prices nothing on its own carries one tier.
PRICING = {"fx": [{"validFrom": "2026-11-01", "rubPerUsd": 90.0}],
           "tiers": [{"id": "plus", "validFrom": "2026-11-01", "usdPerCredit": 0.04}]}

# Two periods, so a row of each day converts at its own day's rate.
PRICING_TWO_DAYS = {
    "fx": [{"validFrom": "2026-05-01", "rubPerUsd": 80.0},
           {"validFrom": "2026-11-01", "rubPerUsd": 90.0}],
    "tiers": [{"id": "plus", "validFrom": "2026-05-01", "usdPerCredit": 0.04}],
}

SCHEMA = (
    "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, model TEXT,"
    " cost REAL, time_created INTEGER)",
    "CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, type TEXT,"
    " seq INTEGER, time_created INTEGER, data TEXT)",
)


def message(cost, provider=None, tokens=(0, 0, 0, 0, 0)):
    """One `session_message.data`: a cost, a token block, and a model or none."""
    entry = {"cost": cost, "tokens": {"input": tokens[0], "output": tokens[1],
                                      "reasoning": tokens[2],
                                      "cache": {"read": tokens[3], "write": tokens[4]}}}
    if provider:
        entry["model"] = {"providerID": provider, "id": "%s-model" % provider}
    return json.dumps(entry)


def make_store(root, sessions, messages):
    """Write a store with `session_v2` and `session_message` into `root`."""
    path = Path(root) / "opencode.db"
    connection = sqlite3.connect(str(path))
    try:
        for statement in SCHEMA:
            connection.execute(statement)
        connection.executemany(
            "insert into session_v2 (id, directory, model, cost, time_created)"
            " values (?, ?, NULL, 0.0, ?)", sessions)
        connection.executemany(
            "insert into session_message (id, session_id, type, seq, time_created, data)"
            " values (?, ?, 'assistant', 0, 0, ?)",
            [("msg_%d" % index, session, data)
             for index, (session, data) in enumerate(messages)])
        connection.commit()
    finally:
        connection.close()
    return str(path)


# Two sessions of one project spelled two ways, one of each other marker, one
# unpriced session and one message with no model at all.
SESSIONS = [
    ("ses_a", "E:/my-projects/kanji-flow/src", 1794000000000),
    ("ses_b", "E:/my-projects/Kanji Flow/worktree", 1794010000000),
    ("ses_c", "C:\\fx\\orca\\workspaces\\harness-dashboard\\mt-sessions", 1794020000000),
    ("ses_d", "C:/Users/fx/AppData/Local/Temp/scratch", 1794030000000),
    ("ses_e", "E:/my-projects/wave-test", 1794040000000),
    ("ses_f", None, 1794050000000),
]
MESSAGES = [
    ("ses_a", message(10.0, "plusvibe", (1, 2, 3, 4, 5))),
    ("ses_a", message(2.0, "deepseek", (10, 0, 0, 0, 0))),
    ("ses_b", message(5.0, "deepseek", (0, 1, 0, 0, 0))),
    ("ses_c", message(1.0, "deepseek", (1, 1, 0, 1, 1))),
    ("ses_d", message(3.0, "deepseek", (1, 0, 0, 0, 0))),
    ("ses_e", message(0.0, "lmstudio", (9, 0, 0, 0, 0))),
    ("ses_f", message(4.0, None, (1, 0, 0, 0, 0))),
    # Not a model turn: no `cost` at all, so it counts for nothing.
    ("ses_a", json.dumps({"text": "hello"})),
]


def rows_of(store):
    return read_sessions(store=store)["rows"]


def by_project(block):
    return {row["project"]: row for row in block["rows"]}


class ProjectRuleTests(unittest.TestCase):
    """Requirement 2.1: one name per project, whatever the path spelling is."""

    def test_my_projects_marker_names_the_directory(self):
        self.assertEqual(project_of("E:/my-projects/cinderhold/wt/dd-2-1"), "cinderhold")

    def test_orca_workspace_marker_names_the_repository(self):
        self.assertEqual(
            project_of("C:\\Users\\alex4\\orca\\workspaces\\harness-dashboard\\mt-sessions"),
            "harness-dashboard")

    def test_anything_else_is_unattributed(self):
        self.assertEqual(project_of("C:/Users/alex4/AppData/Local/Temp/x"), "(unattributed)")
        self.assertEqual(project_of(None), "(unattributed)")

    def test_case_and_spaces_merge_two_spellings(self):
        """`kanji-flow` and `Kanji Flow` are one Windows directory, so one project."""
        self.assertEqual(project_of("E:/my-projects/Kanji Flow/src"),
                         project_of("E:/my-projects/kanji-flow/src"))
        self.assertEqual(project_of("E:/my-projects/Kanji   Flow/"), "kanji-flow")


class ReadSessionsTests(unittest.TestCase):
    """The read: one row per (session, provider), never per message."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = make_store(self.tmp.name, SESSIONS, MESSAGES)
        self.rows = rows_of(self.store)

    def test_one_row_per_session_and_provider(self):
        """A session that named two providers gives two rows, not one mixed total."""
        pairs = {(row["session"], row["provider"]) for row in self.rows}
        self.assertIn(("ses_a", "plusvibe"), pairs)
        self.assertIn(("ses_a", "deepseek"), pairs)
        self.assertEqual(len(pairs), len(self.rows))

    def test_cost_and_tokens_are_summed_per_row(self):
        row = next(row for row in self.rows
                   if row["session"] == "ses_a" and row["provider"] == "plusvibe")
        self.assertEqual(row["cost"], 10.0)
        self.assertEqual(row["tokens"], 1 + 2 + 3 + 4 + 5)

    def test_a_row_names_its_provider_and_no_currency(self):
        """The map belongs to the view: the source hands over the provider only."""
        row = next(row for row in self.rows if row["session"] == "ses_e")
        self.assertEqual(row["provider"], "lmstudio")
        self.assertNotIn("currency", row)

    def test_a_message_without_a_model_keeps_its_money_unpriced(self):
        row = next(row for row in self.rows if row["session"] == "ses_f")
        self.assertIsNone(row["provider"])
        self.assertEqual(row["cost"], 4.0)
        self.assertEqual(row["project"], "(unattributed)")

    def test_a_message_that_is_not_a_model_turn_is_skipped(self):
        """The `hello` row carries no cost; a counted one would double `ses_a`."""
        self.assertEqual(len(self.rows), 7)

    def test_rows_carry_a_readable_stamp(self):
        row = next(row for row in self.rows if row["session"] == "ses_a")
        self.assertEqual(row["startedAt"], "2026-11-06T21:20:00Z")


class StoreResolutionTests(unittest.TestCase):
    """Requirement: the store is resolved, and a foreign one may vanish."""

    def test_missing_store_is_one_warning_and_no_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = read_sessions(store=str(Path(tmp) / "absent.db"))
        self.assertEqual(result, {"rows": [], "warnings": ["sessions-unavailable"]})

    def test_a_store_without_the_tables_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "opencode.db"
            connection = sqlite3.connect(str(path))
            connection.execute("create table other (id integer)")
            connection.commit()
            connection.close()
            result = read_sessions(store=str(path))
        self.assertEqual(result, {"rows": [], "warnings": ["sessions-unavailable"]})

    def test_explicit_store_wins_over_the_state_dir(self):
        os.environ["HARNESS_OPENCODE_DB"] = "env-store.db"
        self.addCleanup(os.environ.pop, "HARNESS_OPENCODE_DB", None)
        self.assertEqual(resolve_store("explicit.db", "state"), "explicit.db")

    def test_the_environment_names_the_store_without_an_argument(self):
        os.environ["HARNESS_OPENCODE_DB"] = "env-store.db"
        self.addCleanup(os.environ.pop, "HARNESS_OPENCODE_DB", None)
        self.assertEqual(resolve_store(None, "state"), "env-store.db")

    def test_the_state_dir_store_wins_when_it_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_store(tmp, [], [])
            self.assertEqual(resolve_store(None, tmp), os.path.join(tmp, "opencode.db"))

    def test_a_state_dir_without_a_store_does_not_hide_the_owners(self):
        """A copied fixture state dir is not "the store"; the owner's real one is."""
        with tempfile.TemporaryDirectory() as tmp:
            resolved = resolve_store(None, tmp).replace("\\", "/")
        self.assertIn(".local/share/opencode/opencode.db", resolved)
        self.assertNotIn(tmp.replace("\\", "/"), resolved)


class ProjectSpendBlockTests(unittest.TestCase):
    """The block: parts per currency, rubles, the residual and the warnings."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        store = make_store(self.tmp.name, SESSIONS, MESSAGES)
        self.rows = rows_of(store)

    def test_one_row_per_project_with_its_currency_split(self):
        block = build_block(self.rows, 900.0, fx_rate=90.0)
        projects = by_project(block)
        self.assertEqual(projects["kanji-flow"]["parts"], {"RUB": 10.0, "USD": 7.0})
        self.assertEqual(projects["kanji-flow"]["sessions"], 2)
        self.assertEqual(projects["harness-dashboard"]["parts"], {"USD": 1.0})

    def test_a_usd_part_is_converted_at_its_own_days_rate(self):
        """`fx_rate` is the fallback; a row with a `startedAt` uses its own day."""
        block = build_block(self.rows, 900.0, pricing=PRICING)
        row = by_project(block)["kanji-flow"]
        self.assertEqual(row["rub"], 630.0 + 10.0)

    def test_a_session_with_a_zero_cost_is_unpriced_not_dropped(self):
        row = by_project(build_block(self.rows, 900.0, pricing=PRICING))["wave-test"]
        self.assertEqual(row["sessions"], 1)
        self.assertEqual(row["unpricedSessions"], 1)
        self.assertEqual(row["parts"], {})

    def test_a_nameless_provider_makes_its_row_unknown(self):
        block = build_block(self.rows, 900.0, pricing=PRICING)
        self.assertEqual(by_project(block)["(unattributed)"]["kind"], "unknown")
        self.assertEqual(by_project(block)["kanji-flow"]["kind"], "measured")

    def test_money_with_no_provider_is_named_not_dropped(self):
        """A nameless `cost != 0` row is priced-but-unnamed, never invisible."""
        rows = [
            {"session": "ses_1", "provider": None, "cost": 4.0, "project": "a"},
            {"session": "ses_2", "provider": "deepseek", "cost": 2.0,
             "project": "a", "startedAt": "2026-05-15T10:00:00Z"},
        ]
        block = build_block(rows, 900.0, pricing=PRICING_TWO_DAYS)
        self.assertEqual(block["currencyUnknown"], {"sessions": 1, "amount": 4.0})
        self.assertEqual(by_project(block)["a"]["rub"], 160.0,
                         "the nameless 4.0 must not reach rub either")
        self.assertEqual(by_project(block)["a"]["parts"], {"USD": 2.0},
                         "the nameless 4.0 must not become a currency part")
        self.assertEqual(by_project(block)["a"]["unpricedSessions"], 0,
                         "a session that spent money is priced, just unnamed")
        self.assertEqual(block["rub"], 160.0)

    def test_money_with_no_provider_keeps_its_figure_across_every_row(self):
        """`currencyUnknown` is one block, the same object whatever the project."""
        rows = [
            {"session": "ses_1", "provider": None, "cost": 2.5, "project": "a"},
            {"session": "ses_2", "provider": None, "cost": 1.5, "project": "b"},
            {"session": "ses_3", "provider": "plusvibe", "cost": 10.0, "project": "a"},
        ]
        block = build_block(rows, 100.0, fx_rate=90.0)
        self.assertEqual(block["currencyUnknown"], {"sessions": 2, "amount": 4.0})
        self.assertEqual(by_project(block)["a"]["unpricedSessions"], 0)
        self.assertEqual(by_project(block)["b"]["sessions"], 1)
        self.assertEqual(block["rub"], 10.0, "unnamed money was priced in rub")

    def test_each_usd_row_converts_at_its_own_day(self):
        """Requirement 1.4: the rate is the row's own day's, never the clock's."""
        rows = [
            {"session": "ses_old", "provider": "deepseek", "cost": 10.0,
             "project": "p", "startedAt": "2026-05-15T10:00:00Z"},
            {"session": "ses_new", "provider": "deepseek", "cost": 10.0,
             "project": "p", "startedAt": "2026-11-15T10:00:00Z"},
        ]
        block = build_block(rows, 1000.0, pricing=PRICING_TWO_DAYS,
                            day="2026-11-20")
        self.assertEqual(block["rows"][0]["rub"], 1700.0,
                         "the May row was priced at the November rate")
        self.assertEqual(block["rub"], 1700.0, "the block total is the rows' sum")
        self.assertEqual(block["rows"][0]["parts"], {"USD": 20.0})

    def test_a_second_project_on_another_day_adds_its_own_rubles(self):
        """Two days, two rates, two projects: the total is the sum of both."""
        rows = [
            {"session": "ses_old", "provider": "deepseek", "cost": 1.0,
             "project": "a", "startedAt": "2026-05-15T10:00:00Z"},
            {"session": "ses_new", "provider": "deepseek", "cost": 2.0,
             "project": "b", "startedAt": "2026-11-15T10:00:00Z"},
        ]
        block = build_block(rows, 1000.0, pricing=PRICING_TWO_DAYS, day="2026-11-20")
        self.assertEqual(by_project(block)["a"]["rub"], 80.0)
        self.assertEqual(by_project(block)["b"]["rub"], 180.0)
        self.assertEqual(block["rub"], 260.0)

    def test_a_nameless_row_carrying_no_money_does_not_make_a_project_unknown(self):
        """A named priced row beside an unnamed zero-cost one is still `measured`."""
        rows = [
            {"session": "ses_1", "provider": "plusvibe", "cost": 12.0,
             "project": "cinderhold"},
            {"session": "ses_2", "provider": None, "cost": 0.0,
             "project": "cinderhold"},
        ]
        row = by_project(build_block(rows, 100.0))["cinderhold"]
        self.assertEqual(row["kind"], "measured")
        self.assertEqual(row["parts"], {"RUB": 12.0})

    def test_no_rate_leaves_the_usd_row_unpriced_and_names_it(self):
        """No `fx[]` period covers the rows' days: null rub, `fx-missing`, never zero."""
        block = build_block(self.rows, 900.0, pricing={"fx": [], "tiers": [
            {"id": "plus", "validFrom": "2026-11-01", "usdPerCredit": 0.04}]})
        row = by_project(block)["kanji-flow"]
        self.assertIsNone(row["rub"])
        self.assertEqual(row["parts"]["USD"], 7.0)
        self.assertIn("fx-missing:kanji-flow", block["warnings"])

    def test_a_row_with_no_stamp_falls_back_to_the_reference_day(self):
        """A store that never recorded `startedAt` prices at the caller's day."""
        rows = [{"session": "ses_x", "provider": "deepseek", "cost": 2.0,
                 "project": "p", "startedAt": None}]
        block = build_block(rows, 100.0, day="2026-11-20", pricing=PRICING)
        self.assertEqual(block["rub"], 180.0)

    def test_the_block_rub_is_the_sum_of_its_rows_and_nothing_else(self):
        block = build_block(self.rows, 900.0, fx_rate=90.0)
        total = sum(row["rub"] for row in block["rows"] if row["rub"] is not None)
        self.assertEqual(block["rub"], round(total, 2))

    def test_block_parts_are_the_raw_currency_totals(self):
        """2 + 5 + 1 + 3 USD named by a provider, and the nameless 4 has no part."""
        block = build_block(self.rows, 900.0, fx_rate=90.0)
        self.assertEqual(block["parts"], {"RUB": 10.0, "USD": 11.0})

    def test_unattributed_sorts_last(self):
        block = build_block(self.rows, 900.0, fx_rate=90.0)
        self.assertEqual(block["rows"][-1]["project"], "(unattributed)")

    def test_the_residual_is_the_confirmed_minus_the_store(self):
        block = build_block(self.rows, 2000.0, fx_rate=90.0)
        residual = block["residual"]
        self.assertEqual(residual["confirmedRub"], 2000.0)
        self.assertEqual(residual["storeRub"], block["rub"])
        self.assertEqual(residual["unexplainedRub"], round(2000.0 - block["rub"], 2))
        self.assertEqual(residual["note"], "kiro-credits-and-bills")

    def test_no_confirmed_figure_gives_no_residual_number(self):
        residual = build_block([], None)["residual"]
        self.assertIsNone(residual["confirmedRub"])
        self.assertIsNone(residual["unexplainedRub"])

    def test_the_caller_warnings_are_kept_first(self):
        block = build_block([], 10.0, warnings=["sessions-unavailable"])
        self.assertEqual(block["warnings"], ["sessions-unavailable"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
