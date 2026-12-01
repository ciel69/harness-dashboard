#!/usr/bin/env python3
"""Owner test for the materialised session-fact read (the Agents tab's cost).

    py -3 tests/test_session_facts_materialised.py

`sources/session_rows.read_served` serves the facts the ingest already wrote into
`harness.db.sessions` instead of re-deriving them from 785.8 MB of message
payloads (5.458 s at thirty days against 0.056 s for the table, measured
2026-12-01). Five rules that read may not get wrong:

1. **the contract** - every key of the store derivation, from its own column only;
2. **liveness** - recomputed at the caller's `now` from the store's session header
   (`time_updated`, `time_archived`, `idle_outcome`), never the stored verdict;
3. **the window** - `None` is all history; a window cuts on the start's
   millisecond boundary and places a start-less session by its last event;
4. **the fallback** - no journal, no `sessions` table, an empty table and a table
   holding no row of this runtime answer the store derivation, unchanged;
5. **the staleness** - a stopped producer is named, a writing one is silent.

The fixture is the writer's own `SCHEMA_SQL_V2`, so a `FACT_COLUMNS` drift from
the real table is a red test and not a silent slide back to the 4-5 s store path.
The `-wal` stamp is `test_blocks_reads.py`'s case; the 1.5 s bound is measured
live by `py -3 serve.py --selftest`, and the 3 000-row case here is a shape check.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.journal_writer.schema import SCHEMA_SQL_V2  # noqa: E402
from harness.sources.session_rows import FACT_COLUMNS, read_facts  # noqa: E402
from harness.sources.sessions import read_session_facts  # noqa: E402

# The reference clock every liveness and window case is measured against.
NOW = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.timezone.utc)

# The fact contract: both paths must answer exactly these keys, so a column added
# to one and not the other is a red test, not a fact the page renders as missing.
FACT_KEYS = {
    "id", "runtime", "session_id", "origin", "repo", "purpose", "agent",
    "dispatch_id", "task_key", "join_kind", "join_confidence", "model", "models",
    "started_at", "ended_at", "last_event_at", "turn_count", "tool_calls",
    "tool_errors", "cost_rub", "cost_kind", "parent_session_id", "liveness",
    "liveness_age_minutes", "capability",
}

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
    """One `sessions` row as the ingest writes it; `updated_at` is its write stamp,
    and the stored `liveness` is wrong on purpose - the event is a minute old."""
    row = {
        "id": "opencode:ses_a", "runtime": "opencode", "session_id": "ses_a",
        "origin": "dispatch", "dispatch_id": "d-1", "task_key": "task-1",
        "repo": "harness-dashboard", "purpose": "fix the agents tab",
        "agent": "backend", "join_kind": "session-id", "join_confidence": 1.0,
        "started_at": iso(NOW - dt.timedelta(hours=2)), "ended_at": None,
        "last_event_at": iso(NOW - dt.timedelta(minutes=1)),
        "turns": 3, "tool_calls": 7, "tool_errors": 1, "cost_rub": 1.25,
        "cost_kind": "measured", "parent_session_id": None,
        "capability": "transcript", "updated_at": iso(NOW), "liveness": "stale",
    }
    row.update(overrides)
    return row


def make_journal(root, rows=()):
    """A `harness.db` carrying the writer's own `sessions` table and `rows`."""
    path = os.path.join(root, "harness.db")
    names = tuple(dict.fromkeys(FACT_COLUMNS + ("updated_at",)))
    connection = sqlite3.connect(path)
    try:
        connection.executescript(SCHEMA_SQL_V2)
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


def make_store(root, archived=None, idle=None):
    """The OpenCode store the fallback path derives a fact from."""
    path = os.path.join(root, "opencode.db")
    message = {"model": {"id": "deepseek-flash"}, "cost": 0.5,
               "content": [{"type": "tool", "state": {"status": "error"}}]}
    connection = sqlite3.connect(path)
    try:
        for statement in STORE_SCHEMA:
            connection.execute(statement)
        connection.execute(
            "insert into session_v2 (id, directory, title, time_created,"
            " time_updated, time_archived, idle_outcome) values (?, ?, ?, ?, ?, ?, ?)",
            ("ses_a", "E:/my-projects/harness-dashboard", "fix the agents tab",
             ms(NOW - dt.timedelta(hours=1)), ms(NOW - dt.timedelta(minutes=1)),
             None if archived is None else ms(archived), idle))
        connection.execute(
            "insert into session_message (id, session_id, type, seq, time_created,"
            " data) values (?, ?, ?, ?, ?, ?)",
            ("msg_1", "ses_a", "assistant", 1, ms(NOW - dt.timedelta(minutes=1)),
             json.dumps(message)))
        connection.commit()
    finally:
        connection.close()
    return path


class FactCase(unittest.TestCase):
    """One temp dir per call (removed after the test), and the shared reads."""

    def tmp(self):
        path = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, path, True)
        return path

    def served(self, rows, now=None, **kwargs):
        """`read_facts` over a journal holding `rows`, at `now` (default `NOW`)."""
        tmp = self.tmp()
        make_journal(tmp, rows)
        kwargs.setdefault("window_days", None)
        return read_facts(tmp, now=now or NOW, **kwargs)

    def entry(self, rows, store=None, window_days=None):
        """`read_session_facts(materialised=True)` over `rows` and one store."""
        tmp = self.tmp()
        make_journal(tmp, rows)
        return read_session_facts(
            store=store or os.path.join(tmp, "no-store.db"), state_dir=tmp,
            now=NOW, window_days=window_days, materialised=True)

    def arms(self, **store_args):
        """`(derived, served)` for the one session of one store and one journal."""
        tmp = self.tmp()
        store = make_store(tmp, **store_args)
        make_journal(tmp, [fact_row()])
        derived = read_session_facts(store=store, state_dir=tmp, now=NOW,
                                     window_days=None)["sessions"][0]
        served = read_session_facts(store=store, state_dir=tmp, now=NOW,
                                    window_days=None, materialised=True)["sessions"][0]
        return derived, served


class ContractTests(FactCase):
    """1. Every key, from the column the contract names."""

    # `fact_row`'s columns as the fact keys they must reach.
    EXPECTED = {
        "id": "opencode:ses_a", "runtime": "opencode", "session_id": "ses_a",
        "origin": "dispatch", "dispatch_id": "d-1", "task_key": "task-1",
        "repo": "harness-dashboard", "purpose": "fix the agents tab",
        "agent": "backend", "join_kind": "session-id", "join_confidence": 1.0,
        "started_at": iso(NOW - dt.timedelta(hours=2)), "ended_at": None,
        "last_event_at": iso(NOW - dt.timedelta(minutes=1)), "turn_count": 3,
        "tool_calls": 7, "tool_errors": 1, "cost_rub": 1.25,
        "cost_kind": "measured", "parent_session_id": None, "capability": "transcript",
    }

    def test_the_fact_carries_the_contract_keys_and_every_column_on_its_key(self):
        fact = self.served([fact_row()])[0]
        self.assertEqual(set(fact), FACT_KEYS)
        self.assertEqual({key: fact[key] for key in self.EXPECTED}, self.EXPECTED)

    def test_models_is_the_decoded_list_and_model_its_last_name_or_none(self):
        """Three shapes of `models_json`: a list, no value, and a broken one."""
        listed = self.served([fact_row(
            models_json=json.dumps(["deepseek-flash", "sonnet-4.5"]))])[0]
        self.assertEqual((listed["models"], listed["model"]),
                         (["deepseek-flash", "sonnet-4.5"], "sonnet-4.5"))
        for broken in (None, "{not json"):
            with self.subTest(models_json=broken):
                fact = self.served([fact_row(models_json=broken)])[0]
                self.assertEqual((fact["models"], fact["model"]), ([], None))

    def test_the_entry_point_serves_the_table_and_never_widens_it(self):
        """`materialised=True` answers from the journal, and only its runtime.

        The first store cannot hold a store, so facts coming back prove the
        materialised branch produced them; the second journal's only row is
        Kiro's, another read that would widen the block's counts.
        """
        served = self.entry([fact_row()], window_days=30)
        self.assertEqual(served["warnings"], [])
        self.assertEqual([row["session_id"] for row in served["sessions"]], ["ses_a"])
        kiro_only = self.entry([fact_row(id="kiro:k-1", runtime="kiro",
                                         session_id="k-1")],
                               store=make_store(self.tmp()))
        self.assertEqual([row["session_id"] for row in kiro_only["sessions"]],
                         ["ses_a"])

    def test_a_dispatch_fact_is_priced_only_from_the_money_read(self):
        priced = self.served([fact_row()], costs={"ses_a": 2.5})[0]
        unpriced = self.served([fact_row()], costs={})[0]
        self.assertEqual((priced["cost_rub"], priced["cost_kind"]), (2.5, "measured"))
        self.assertEqual((unpriced["cost_rub"], unpriced["cost_kind"]), (None, None))

    def test_the_fixture_is_the_writers_schema_and_holds_every_fact_column(self):
        """Built from `SCHEMA_SQL_V2`, so a column `FACT_COLUMNS` names must exist."""
        connection = sqlite3.connect(make_journal(self.tmp(), [fact_row()]))
        try:
            columns = {row[1] for row in
                       connection.execute("pragma table_info(sessions)")}
        finally:
            connection.close()
        self.assertEqual(sorted(set(FACT_COLUMNS) - columns), [])


class LivenessTests(FactCase):
    """2. `liveness` is "now minus the last event", never the stored verdict."""

    def test_the_age_is_recomputed_from_now_and_an_eventless_row_is_unknown(self):
        """The row says `stale`; the event is a minute old, so the answer is `live`."""
        early = self.served([fact_row()])[0]
        later = self.served([fact_row()], now=NOW + dt.timedelta(minutes=10))[0]
        self.assertEqual((early["liveness"], early["liveness_age_minutes"]),
                         ("live", 1.0))
        self.assertEqual((later["liveness"], later["liveness_age_minutes"]),
                         ("stale", 11.0))
        undated = self.served([fact_row(last_event_at=None, started_at=None)])[0]
        self.assertEqual((undated["liveness"], undated["liveness_age_minutes"]),
                         ("unknown", None))


class LivenessAgreementTests(FactCase):
    """2b. Both arms answer one verdict: the store's header, not just the message.

    A row carries neither `time_archived` nor `idle_outcome`, and its
    `last_event_at` is the newest message while the store ages a session by its own
    `time_updated`: on the row alone an archived session answered `live` here and
    `stale` from the store.
    """

    def test_both_arms_agree_on_a_live_an_archived_and_an_idle_session(self):
        """The gate's case is the archived one: last message a minute ago, archived four."""
        for expected, store_args in (("live", {}),
                                     ("stale", {"archived": NOW - dt.timedelta(minutes=4)}),
                                     ("stale", {"idle": "succeeded"})):
            with self.subTest(expected=expected, **store_args):
                derived, served = self.arms(**store_args)
                self.assertEqual((derived["liveness"], served["liveness"]),
                                 (expected, expected))
                self.assertEqual(served["liveness_age_minutes"],
                                 derived["liveness_age_minutes"])

    def test_without_a_store_the_row_ages_by_its_own_event(self):
        """No header to read: `last_event_at` is the only stamp there is."""
        fact = self.served([fact_row(
            last_event_at=iso(NOW - dt.timedelta(minutes=30)))])[0]
        self.assertEqual((fact["liveness"], fact["liveness_age_minutes"]),
                         ("stale", 30.0))


class WindowTests(FactCase):
    """3. The window: all history, the start's millisecond cut, the undated kept."""

    def ids(self, rows, window_days=30):
        return sorted(row["session_id"]
                      for row in self.served(rows, window_days=window_days))

    def test_no_window_is_all_history_and_a_window_keeps_the_undated(self):
        rows = [fact_row(id="opencode:" + name, session_id=name, started_at=started,
                         last_event_at=event)
                for name, started, event in (
                    ("recent", iso(NOW - dt.timedelta(days=2)), None),
                    ("old", iso(NOW - dt.timedelta(days=40)), None),
                    ("startless", None, iso(NOW - dt.timedelta(days=1))),
                    ("startless-old", None, iso(NOW - dt.timedelta(days=60))),
                    ("undated", None, None))]
        self.assertEqual(self.ids(rows, None),
                         ["old", "recent", "startless", "startless-old", "undated"])
        self.assertEqual(self.ids(rows), ["recent", "startless", "undated"])

    def test_the_cut_is_the_stores_millisecond_boundary(self):
        """Two seconds either side of the thirty-day cut, and the cut itself."""
        rows = [fact_row(id="opencode:" + name, session_id=name,
                         started_at=iso(NOW - dt.timedelta(days=30) + offset))
                for name, offset in (("inside", dt.timedelta(seconds=2)),
                                     ("outside", -dt.timedelta(seconds=2)),
                                     ("exactly", dt.timedelta()))]
        self.assertEqual(self.ids(rows), ["exactly", "inside"])


class FallbackTests(FactCase):
    """4. No journal, no table, an empty table and no row of this runtime.

    An empty table cannot be told apart from an ingest that has not written yet,
    and the store may still hold the sessions the page prints. A journal carrying
    only another runtime is
    `ContractTests.test_the_entry_point_serves_the_table_and_never_widens_it`.
    """

    def test_each_unanswerable_journal_answers_the_store_derivation(self):
        """A journal that cannot answer is "I cannot answer", never an empty page."""

        def no_table(tmp):
            connection = sqlite3.connect(os.path.join(tmp, "harness.db"))
            connection.execute("CREATE TABLE tasks (id TEXT)")
            connection.commit()
            connection.close()

        makers = (("no-journal", lambda tmp: None), ("no-table", no_table),
                  ("empty-table", lambda tmp: make_journal(tmp, [])))
        for name, make in makers:
            with self.subTest(name):
                tmp = self.tmp()
                make(tmp)
                result = read_session_facts(store=make_store(tmp), state_dir=tmp,
                                            now=NOW, window_days=None,
                                            materialised=True)
                self.assertEqual(result["warnings"], [])
                self.assertEqual([row["id"] for row in result["sessions"]],
                                 ["opencode:ses_a"])

    def test_the_fallback_carries_the_contract_keys(self):
        """The one shape both paths answer: a key missing from either is a defect."""
        store = make_store(self.tmp())
        derived = self.entry([], store=store)["sessions"][0]
        served = self.entry([fact_row()], store=store)["sessions"][0]
        self.assertEqual((set(derived), set(served)), (FACT_KEYS, FACT_KEYS))

    def test_no_store_and_no_journal_is_the_unavailable_read(self):
        tmp = self.tmp()
        result = read_session_facts(store=os.path.join(tmp, "absent.db"),
                                    state_dir=tmp, now=NOW, window_days=None,
                                    materialised=True)
        self.assertEqual(result["sessions"], [])
        self.assertIn("sessions-unavailable", result["warnings"])


class StalenessTests(FactCase):
    """5. The warning ages the producer's write stamp; a live one stays silent.

    The page prints money: aged by `last_event_at` a quiet night read
    `journal-stale: 180 min` on a healthy ingest, and an empty window over a stopped
    table rendered exactly like an honestly empty one.
    """

    def test_the_producer_stamp_decides_the_warning(self):
        stopped = self.entry([fact_row(
            started_at=iso(NOW - dt.timedelta(hours=4)),
            last_event_at=iso(NOW - dt.timedelta(hours=3)),
            updated_at=iso(NOW - dt.timedelta(hours=3)))], window_days=30)
        self.assertEqual([row["session_id"] for row in stopped["sessions"]], ["ses_a"])
        self.assertEqual(stopped["warnings"], ["journal-stale: 180 min"])
        empty = self.entry([fact_row(
            started_at=iso(NOW - dt.timedelta(days=40)),
            last_event_at=iso(NOW - dt.timedelta(days=45)),
            updated_at=iso(NOW - dt.timedelta(days=45)))], window_days=30)
        self.assertEqual((empty["sessions"], empty["warnings"]),
                         ([], ["journal-stale: 64800 min"]))
        for name, started, event, wrote in (
                ("quiet night, fresh write", dt.timedelta(hours=5),
                 dt.timedelta(hours=3), dt.timedelta(minutes=1)),
                ("fresh table", dt.timedelta(hours=2),
                 dt.timedelta(minutes=1), dt.timedelta())):
            with self.subTest(name):
                result = self.entry([fact_row(
                    started_at=iso(NOW - started), last_event_at=iso(NOW - event),
                    updated_at=iso(NOW - wrote))], window_days=30)
                self.assertEqual(result["warnings"], [])
                self.assertEqual([row["session_id"] for row in result["sessions"]],
                                 ["ses_a"])


class CostTests(FactCase):
    """6. The bound: thirty days of a real-shaped table stays well under 1.5 s."""

    def test_three_thousand_rows_are_read_well_under_the_bound(self):
        rows = [fact_row(id="opencode:s%d" % index, session_id="s%d" % index,
                         started_at=iso(NOW - dt.timedelta(hours=index % 700)))
                for index in range(3000)]
        started = time.perf_counter()
        facts = self.served(rows)
        spent = time.perf_counter() - started
        self.assertEqual(len(facts), 3000)
        self.assertLess(spent, 1.5, "%.3f s for 3 000 rows at 30 days" % spent)


if __name__ == "__main__":
    unittest.main(verbosity=2)
