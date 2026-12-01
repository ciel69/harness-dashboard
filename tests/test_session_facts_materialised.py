#!/usr/bin/env python3
"""Owner test for the materialised session-fact read (the Agents tab's cost).

    py -3 tests/test_session_facts_materialised.py

`sources/session_rows.read_served` serves the facts the ingest already wrote into
`harness.db.sessions` instead of re-deriving them from 785.8 MB of message
payloads (measured 2026-12-01: 5.458 s for the thirty-day store pass against
0.030-0.056 s for the table read). This file owns five things that read may not
get wrong:

1. **the contract** - the materialised fact carries every key of the store
   derivation, each from the column the contract names, and nothing else;
2. **liveness** - recomputed from `last_event_at` at the caller's `now`, never
   the stored verdict, which is stale by definition;
3. **the window** - `window_days=None` is all history, a window cuts on the
   start and places a start-less session by its last event;
4. **the fallback** - no journal, a journal without the `sessions` table and a
   table holding no row of this runtime all answer today's store derivation,
   unchanged, so the page never goes blank;
5. **the staleness** - a table whose newest event stopped moving answers
   `journal-stale: <n> min` in `warnings` (an empty window over a stopped
   ingest must not look like an honestly empty one), while rows outside the
   window over a live producer stay silent, and an empty table is a fallback
   rather than an answer (4).

The bound is the owner's: the read must stay under 1.5 s at thirty days. On the
measured machine it is 0.05 s, so the fixture below (3 000 rows) is a smoke
check of the shape of the cost, not a benchmark - the live bound is the
`sessionFacts` arm of `py -3 serve.py --selftest`.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources.session_rows import FACT_COLUMNS, read_facts  # noqa: E402
from harness.sources.sessions import read_session_facts  # noqa: E402

# The reference clock every liveness and window case is measured against.
NOW = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.timezone.utc)
MINUTE = 60
HOUR = 60 * MINUTE

# The fact contract (`sources/sessions.read_session_facts`'s docstring): both
# paths must answer exactly these keys, so a column added to one and not the
# other is a red test rather than a fact the page renders as missing.
FACT_KEYS = {
    "id", "runtime", "session_id", "origin", "repo", "purpose", "agent",
    "dispatch_id", "task_key", "join_kind", "join_confidence", "model", "models",
    "started_at", "ended_at", "last_event_at", "turn_count", "tool_calls",
    "tool_errors", "cost_rub", "cost_kind", "parent_session_id", "liveness",
    "liveness_age_minutes", "capability",
}

# The writer's `sessions` table, cut to the columns this read names (the token
# columns are the ledger's business). The affinities are the live ones: a TEXT
# column would turn `turns = 3` into the string `"3"` and the fact would carry
# a count the page cannot add up.
JOURNAL_SCHEMA = (
    "CREATE TABLE sessions (id TEXT PRIMARY KEY, runtime TEXT NOT NULL,"
    " session_id TEXT NOT NULL, origin TEXT NOT NULL, dispatch_id TEXT,"
    " task_key TEXT, repo TEXT, spec TEXT, agent TEXT, role TEXT,"
    " models_json TEXT, provider TEXT, purpose TEXT, attribution_json TEXT,"
    " started_at TEXT, ended_at TEXT, last_event_at TEXT,"
    " turns INTEGER, tool_calls INTEGER, tool_errors INTEGER,"
    " cost_rub REAL, cost_kind TEXT, parent_session_id TEXT, join_kind TEXT,"
    " join_confidence REAL, liveness TEXT, capability TEXT NOT NULL,"
    " attrs_json TEXT, updated_at TEXT NOT NULL)"
)

# The OpenCode store the fallback derives from, cut to what one session needs.
STORE_SCHEMA = (
    "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, parent_id TEXT,"
    " title TEXT, model TEXT, time_created INTEGER, time_updated INTEGER,"
    " time_archived INTEGER, idle_outcome TEXT)",
    "CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, type TEXT,"
    " seq INTEGER, time_created INTEGER, data TEXT)",
)


def iso(moment):
    """An aware datetime as the journal's stamp shape, or None."""
    return None if moment is None else moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def ms(moment):
    """An aware datetime as the store's millisecond stamp."""
    return int(moment.timestamp() * 1000)


def fact_row(**overrides):
    """One `sessions` row as the ingest writes it, with every column filled."""
    row = {
        "id": "opencode:ses_a", "runtime": "opencode", "session_id": "ses_a",
        "origin": "dispatch", "dispatch_id": "d-1", "task_key": "task-1",
        "repo": "harness-dashboard", "purpose": "fix the agents tab",
        "agent": "backend", "join_kind": "session-id", "join_confidence": 1.0,
        "started_at": iso(NOW - dt.timedelta(hours=2)), "ended_at": None,
        "last_event_at": iso(NOW - dt.timedelta(minutes=1)),
        "turns": 3, "tool_calls": 7, "tool_errors": 1, "cost_rub": 1.25,
        "cost_kind": "measured", "parent_session_id": None,
        "capability": "transcript",
        # A stored verdict that is *wrong* on purpose: the read must recompute
        # it (`last_event_at` is one minute before `NOW`, so it is `live`).
        "liveness": "stale",
    }
    row.update(overrides)
    return row


def make_journal(root, rows=()):
    """A `harness.db` carrying the writer's `sessions` table and `rows`."""
    path = os.path.join(root, "harness.db")
    names = FACT_COLUMNS + ("updated_at",)
    connection = sqlite3.connect(path)
    try:
        connection.execute(JOURNAL_SCHEMA)
        for row in rows:
            values = {name: row.get(name) for name in names}
            values["updated_at"] = values["updated_at"] or iso(NOW)
            connection.execute(
                "insert into sessions (%s) values (%s)"
                % (", ".join(names), ", ".join("?" for _ in names)),
                tuple(values[name] for name in names))
        connection.commit()
    finally:
        connection.close()
    return path


def make_store(root, session="ses_a", title="fix the agents tab"):
    """The OpenCode store the fallback path derives a fact from."""
    path = os.path.join(root, "opencode.db")
    connection = sqlite3.connect(path)
    try:
        for statement in STORE_SCHEMA:
            connection.execute(statement)
        connection.execute(
            "insert into session_v2 (id, directory, title, time_created,"
            " time_updated) values (?, ?, ?, ?, ?)",
            (session, "E:/my-projects/harness-dashboard", title, ms(NOW - dt.timedelta(hours=1)),
             ms(NOW - dt.timedelta(minutes=1))))
        connection.execute(
            "insert into session_message (id, session_id, type, seq, time_created,"
            " data) values (?, ?, ?, ?, ?, ?)",
            ("msg_1", session, "assistant", 1, ms(NOW - dt.timedelta(minutes=1)),
             json.dumps({"model": {"id": "deepseek-flash"}, "cost": 0.5,
                         "content": [{"type": "tool", "state": {"status": "error"}}]})))
        connection.commit()
    finally:
        connection.close()
    return path


class ContractTests(unittest.TestCase):
    """1. Every key, from the column the contract names."""

    def one(self, **overrides):
        with tempfile.TemporaryDirectory() as tmp:
            make_journal(tmp, [fact_row(**overrides)])
            return read_facts(tmp, now=NOW, window_days=None)[0]

    def test_the_fact_carries_exactly_the_contract_keys(self):
        self.assertEqual(set(self.one()), FACT_KEYS)

    def test_every_column_lands_on_its_key(self):
        fact = self.one()
        self.assertEqual(fact["id"], "opencode:ses_a")
        self.assertEqual(fact["runtime"], "opencode")
        self.assertEqual(fact["session_id"], "ses_a")
        self.assertEqual(fact["origin"], "dispatch")
        self.assertEqual(fact["dispatch_id"], "d-1")
        self.assertEqual(fact["task_key"], "task-1")
        self.assertEqual(fact["repo"], "harness-dashboard")
        self.assertEqual(fact["purpose"], "fix the agents tab")
        self.assertEqual(fact["agent"], "backend")
        self.assertEqual(fact["join_kind"], "session-id")
        self.assertEqual(fact["join_confidence"], 1.0)
        self.assertEqual(fact["started_at"], iso(NOW - dt.timedelta(hours=2)))
        self.assertIsNone(fact["ended_at"])
        self.assertEqual(fact["last_event_at"], iso(NOW - dt.timedelta(minutes=1)))
        self.assertEqual(fact["turn_count"], 3)
        self.assertEqual(fact["tool_calls"], 7)
        self.assertEqual(fact["tool_errors"], 1)
        self.assertEqual(fact["cost_rub"], 1.25)
        self.assertEqual(fact["cost_kind"], "measured")
        self.assertIsNone(fact["parent_session_id"])
        self.assertEqual(fact["capability"], "transcript")

    def test_models_is_the_decoded_list_and_model_is_its_last_name(self):
        fact = self.one(models_json=json.dumps(["deepseek-flash", "sonnet-4.5"]))
        self.assertEqual(fact["models"], ["deepseek-flash", "sonnet-4.5"])
        self.assertEqual(fact["model"], "sonnet-4.5")

    def test_no_model_is_no_model_not_an_empty_name(self):
        fact = self.one(models_json=None)
        self.assertEqual(fact["models"], [])
        self.assertIsNone(fact["model"])

    def test_a_broken_models_column_is_no_model(self):
        fact = self.one(models_json="{not json")
        self.assertEqual(fact["models"], [])
        self.assertIsNone(fact["model"])

    def test_the_entry_point_answers_from_the_table(self):
        """The reader's `materialised=True` is served by the journal, not the store.

        The store passed to it cannot hold a store: facts coming back at all
        prove the materialised branch produced them.
        """
        with tempfile.TemporaryDirectory() as tmp:
            make_journal(tmp, [fact_row()])
            result = read_session_facts(
                store=os.path.join(tmp, "no-store.db"), state_dir=tmp, now=NOW,
                window_days=30, materialised=True)
        self.assertEqual(result["warnings"], [])
        self.assertEqual([row["session_id"] for row in result["sessions"]], ["ses_a"])

    def test_only_the_store_runtime_is_served(self):
        """The page's population is the OpenCode store's; Kiro is another read.

        The journal's only row is Kiro's, so the read serves the store's session
        instead - the Kiro row never reaches the block as a fact.
        """
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            make_journal(tmp, [fact_row(id="kiro:k-1", runtime="kiro", session_id="k-1")])
            result = read_session_facts(store=store, state_dir=tmp, now=NOW,
                                        window_days=None, materialised=True)
        self.assertEqual([row["session_id"] for row in result["sessions"]], ["ses_a"])

    def test_a_dispatch_fact_is_priced_only_from_the_money_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_journal(tmp, [fact_row()])
            priced = read_facts(tmp, now=NOW, window_days=None,
                                costs={"ses_a": 2.5})[0]
            unpriced = read_facts(tmp, now=NOW, window_days=None, costs={})[0]
        self.assertEqual(priced["cost_rub"], 2.5)
        self.assertEqual(priced["cost_kind"], "measured")
        self.assertIsNone(unpriced["cost_rub"])
        self.assertIsNone(unpriced["cost_kind"])


class LivenessTests(unittest.TestCase):
    """2. `liveness` is "now minus the last event", never the stored verdict."""

    def read(self, now):
        with tempfile.TemporaryDirectory() as tmp:
            make_journal(tmp, [fact_row(liveness="stale")])
            return read_facts(tmp, now=now, window_days=None)[0]

    def test_the_age_moves_with_now_rather_than_the_stored_value(self):
        early = self.read(NOW)
        later = self.read(NOW + dt.timedelta(minutes=10))
        self.assertEqual(early["liveness_age_minutes"], 1.0)
        self.assertEqual(later["liveness_age_minutes"], 11.0)
        self.assertNotEqual(early["liveness"], later["liveness"])

    def test_the_stored_verdict_is_not_copied(self):
        """The row says `stale`; the event is a minute old, so the answer is `live`."""
        self.assertEqual(self.read(NOW)["liveness"], "live")
        self.assertEqual(self.read(NOW + dt.timedelta(minutes=6))["liveness"], "stale")

    def test_a_row_without_an_event_has_no_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_journal(tmp, [fact_row(last_event_at=None, started_at=None)])
            fact = read_facts(tmp, now=NOW, window_days=None)[0]
        self.assertEqual(fact["liveness"], "unknown")
        self.assertIsNone(fact["liveness_age_minutes"])


class WindowTests(unittest.TestCase):
    """3. The window: all history, or the start placed thirty days back."""

    def rows(self):
        return [
            fact_row(id="opencode:recent", session_id="recent",
                     started_at=iso(NOW - dt.timedelta(days=2))),
            fact_row(id="opencode:old", session_id="old",
                     started_at=iso(NOW - dt.timedelta(days=40))),
            fact_row(id="opencode:startless", session_id="startless", started_at=None,
                     last_event_at=iso(NOW - dt.timedelta(days=1))),
            fact_row(id="opencode:startless-old", session_id="startless-old",
                     started_at=None,
                     last_event_at=iso(NOW - dt.timedelta(days=60))),
            fact_row(id="opencode:undated", session_id="undated", started_at=None,
                     last_event_at=None),
        ]

    def ids(self, window_days):
        with tempfile.TemporaryDirectory() as tmp:
            make_journal(tmp, self.rows())
            return sorted(row["session_id"]
                          for row in read_facts(tmp, now=NOW, window_days=window_days))

    def test_no_window_is_all_history(self):
        self.assertEqual(self.ids(None),
                         ["old", "recent", "startless", "startless-old", "undated"])

    def test_a_window_cuts_on_the_start_and_keeps_the_undated(self):
        self.assertEqual(self.ids(30), ["recent", "startless", "undated"])


class FallbackTests(unittest.TestCase):
    """4. No journal, no table and no row of this runtime answer the store.

    An empty table is one of them: it cannot be told apart from an ingest that
    has not written yet, and the store may still hold the sessions.
    """

    def facts(self, tmp, store):
        return read_session_facts(store=store, state_dir=tmp, now=NOW,
                                  window_days=None, materialised=True)

    def test_no_journal_answers_the_store_derivation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            result = self.facts(tmp, store)
        self.assertEqual(result["warnings"], [])
        self.assertEqual([row["session_id"] for row in result["sessions"]], ["ses_a"])
        self.assertEqual(result["sessions"][0]["id"], "opencode:ses_a")

    def test_a_journal_without_the_sessions_table_answers_the_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            connection = sqlite3.connect(os.path.join(tmp, "harness.db"))
            connection.execute("CREATE TABLE tasks (id TEXT)")
            connection.commit()
            connection.close()
            result = self.facts(tmp, store)
        self.assertEqual([row["session_id"] for row in result["sessions"]], ["ses_a"])

    def test_the_fallback_carries_the_contract_keys(self):
        """The one shape both paths answer: a key missing from either is a defect."""
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            derived = self.facts(tmp, store)["sessions"][0]
            make_journal(tmp, [fact_row()])
            served = read_session_facts(store=store, state_dir=tmp, now=NOW,
                                        window_days=None, materialised=True)
        self.assertEqual(set(derived), FACT_KEYS)
        self.assertEqual(set(served["sessions"][0]), FACT_KEYS)

    def test_no_store_and_no_journal_is_the_unavailable_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.facts(tmp, os.path.join(tmp, "absent.db"))
        self.assertEqual(result["sessions"], [])
        self.assertIn("sessions-unavailable", result["warnings"])


class StalenessTests(unittest.TestCase):
    """5. A stopped ingest is stated; a live producer's window stays silent.

    The page prints money: an empty window over a table nobody writes any more
    must not render exactly like an honestly empty window.
    """

    def facts(self, tmp, rows):
        make_journal(tmp, rows)
        return read_session_facts(store=os.path.join(tmp, "absent.db"), state_dir=tmp,
                                  now=NOW, window_days=30, materialised=True)

    def test_a_stopped_ingest_is_named_with_its_lag(self):
        """Three hours without a write: the rows still come, with their lag."""
        with tempfile.TemporaryDirectory() as tmp:
            result = self.facts(tmp, [fact_row(
                started_at=iso(NOW - dt.timedelta(hours=4)),
                last_event_at=iso(NOW - dt.timedelta(hours=3)))])
        self.assertEqual([row["session_id"] for row in result["sessions"]], ["ses_a"])
        self.assertEqual(result["warnings"], ["journal-stale: 180 min"])

    def test_a_fresh_table_carries_no_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.facts(tmp, [fact_row(
                started_at=iso(NOW - dt.timedelta(hours=2)),
                last_event_at=iso(NOW - dt.timedelta(minutes=1)))])
        self.assertEqual(result["warnings"], [])

    def test_an_empty_window_over_a_stopped_table_is_named_not_silent(self):
        """The gate's case: nothing in thirty days while the table stopped.

        `{"sessions": [], "warnings": []}` here is the silent empty «Агенты» the
        store path never printed (it answered `sessions-unavailable`); the lag is
        what makes the absence readable.
        """
        with tempfile.TemporaryDirectory() as tmp:
            result = self.facts(tmp, [fact_row(
                started_at=iso(NOW - dt.timedelta(days=40)),
                last_event_at=iso(NOW - dt.timedelta(days=45)))])
        self.assertEqual(result["sessions"], [])
        self.assertEqual(result["warnings"], ["journal-stale: 64800 min"])

    def test_an_empty_table_answers_the_stores_rows(self):
        """A fresh, cleared or first-pass journal is "I cannot answer", not a page.

        The store below holds a session: an empty table must fall back to the
        derivation rather than print the ingest's empty answer, so a journal that
        has not been written yet never turns the Agents tab blank while the store
        holds the sessions it prints.
        """
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            make_journal(tmp, [])
            result = read_session_facts(store=store, state_dir=tmp, now=NOW,
                                        window_days=30, materialised=True)
        self.assertEqual([row["session_id"] for row in result["sessions"]], ["ses_a"])
        self.assertEqual(result["warnings"], [])


class CostTests(unittest.TestCase):
    """6. The bound: thirty days of a real-shaped table stays well under 1.5 s."""

    def test_three_thousand_rows_are_read_well_under_the_bound(self):
        rows = [fact_row(id="opencode:ses_%d" % index, session_id="ses_%d" % index,
                         started_at=iso(NOW - dt.timedelta(hours=index % 700)))
                for index in range(3000)]
        with tempfile.TemporaryDirectory() as tmp:
            make_journal(tmp, rows)
            started = time.perf_counter()
            facts = read_facts(tmp, now=NOW, window_days=30)
            spent = time.perf_counter() - started
        self.assertEqual(len(facts), 3000)
        self.assertLess(spent, 1.5, "%.3f s for 3 000 rows at 30 days" % spent)




class BoundaryWindowTests(unittest.TestCase):
    """The window cuts on the integer-millisecond boundary, the store's rule.

    Two rows are placed exactly at the thirty-day cut: one two seconds inside it
    and one two seconds outside it. Both answers must match the store arm's own
    millisecond rule, not a rounding of it.
    """

    def ids(self):
        rows = [
            fact_row(id='opencode:inside', session_id='inside',
                     started_at=iso(NOW - dt.timedelta(days=30) + dt.timedelta(seconds=2))),
            fact_row(id='opencode:outside', session_id='outside',
                     started_at=iso(NOW - dt.timedelta(days=30) - dt.timedelta(seconds=2))),
            fact_row(id='opencode:exactly', session_id='exactly',
                     started_at=iso(NOW - dt.timedelta(days=30))),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            make_journal(tmp, rows)
            return sorted(row['session_id'] for row in read_facts(tmp, now=NOW, window_days=30))

    def test_the_inside_row_survives_and_the_outside_row_does_not(self):
        self.assertEqual(self.ids(), ['exactly', 'inside'])


if __name__ == "__main__":
    unittest.main(verbosity=2)
