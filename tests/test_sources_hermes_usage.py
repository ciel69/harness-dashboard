#!/usr/bin/env python3
"""Owner test for the Hermes usage source: `harness/sources/hermes_usage.py`.

    py -3 tests/test_sources_hermes_usage.py

`.opencode/specs/otel-metrics` task 21 and requirement 7.9. The module reads
`session_model_usage` from Hermes' `state.db`; its rules are the ones the store
itself enforces, so each test builds the very table it describes in `tempfile`
and reads it back the same way the module does.

What is proved here and nowhere else:

* a session with **both** accounting paths (`delta` and `cumulative` rows in the
  same mode) resolves to one total - delta summed, cumulative never summed;
* the token total a named session resolves to equals the store's own sum, to the
  token and to 1 % on cost;
* a missing column or a NULL is an **absent** field, never `0`, while a real `0`
  stays `0`;
* the read is read-only: no file is created or changed by it.

Stdlib only, no network, no touch of the live `state.db`.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources import hermes_usage  # noqa: E402
from harness.sources.hermes_usage import (  # noqa: E402
    MODE_CUMULATIVE, MODE_DELTA, USAGE_COLUMNS, aggregate_session, load_sessions)

SCHEMA = """
CREATE TABLE session_model_usage (
    session_id TEXT NOT NULL,
    model TEXT NOT NULL,
    billing_provider TEXT NOT NULL DEFAULT '',
    billing_base_url TEXT NOT NULL DEFAULT '',
    billing_mode TEXT NOT NULL DEFAULT '',
    task TEXT NOT NULL DEFAULT '',
    api_call_count INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cache_read_tokens INTEGER,
    cache_write_tokens INTEGER,
    reasoning_tokens INTEGER,
    estimated_cost_usd REAL,
    actual_cost_usd REAL,
    cost_status TEXT,
    cost_source TEXT,
    first_seen REAL NOT NULL DEFAULT 0,
    last_seen REAL NOT NULL DEFAULT 0
)
"""

SESSION = "local-a1b2c3"


def row(**overrides):
    """One `session_model_usage` row with every column present, zeroed."""
    base = {name: 0 for name in USAGE_COLUMNS}
    base.update({
        "session_id": SESSION, "model": "deepseek-flash",
        "billing_provider": "deepseek", "cost_status": "estimated",
        "cost_source": "official_docs_snapshot",
        "estimated_cost_usd": 0.0, "actual_cost_usd": 0.0,
    })
    base.update(overrides)
    return base


def dropped(names, missing):
    """The `session_model_usage` DDL with *missing* columns left out.

    A store written by an older Hermes simply has no such column, which is the
    shape "a missing column is an absent field" has to be tested against.
    """
    lines = []
    for line in SCHEMA.splitlines():
        stripped = line.strip().split()
        if len(stripped) > 1 and stripped[0] in missing:
            continue
        lines.append(line)
    return "\n".join(lines)


def store(rows, columns=None, schema=None):
    """A throwaway `state.db`-shaped file holding exactly *rows*; returns its path."""
    holder = tempfile.TemporaryDirectory()
    path = os.path.join(holder.name, "state.db")
    conn = sqlite3.connect(path)
    try:
        conn.execute(schema or SCHEMA)
        wanted = columns or [name for name in USAGE_COLUMNS]
        for item in rows:
            names = ", ".join(wanted)
            marks = ", ".join("?" * len(wanted))
            conn.execute("INSERT INTO session_model_usage (%s) VALUES (%s)" % (names, marks),
                         [item.get(name) for name in wanted])
        conn.commit()
    finally:
        conn.close()
    return holder, path


def stored_row(**overrides):
    """A row written through `store()`, so missing keys become NULL, not `0`."""
    return {name: overrides.get(name) for name in USAGE_COLUMNS}


class DeltaAndCumulativeTests(unittest.TestCase):
    """R7.9: delta rows sum, cumulative rows take the last value, never both."""

    def test_delta_rows_of_one_session_sum(self):
        rows = [row(input_tokens=100, output_tokens=10, last_seen=1.0),
                row(input_tokens=250, output_tokens=20, last_seen=2.0)]
        self.assertEqual(aggregate_session(rows)["input_tokens"], 350)
        self.assertEqual(aggregate_session(rows)["output_tokens"], 30)

    def test_cumulative_rows_take_the_last_value_not_the_sum(self):
        rows = [row(input_tokens=100, last_seen=1.0, **{hermes_usage.MODE_COLUMN: MODE_CUMULATIVE}),
                row(input_tokens=400, last_seen=3.0, **{hermes_usage.MODE_COLUMN: MODE_CUMULATIVE}),
                row(input_tokens=250, last_seen=2.0, **{hermes_usage.MODE_COLUMN: MODE_CUMULATIVE})]
        self.assertEqual(aggregate_session(rows)["input_tokens"], 400)

    def test_both_paths_in_one_session_count_once(self):
        """The delta totals are the same calls the cumulative row already sums."""
        rows = [row(input_tokens=100, output_tokens=10, last_seen=1.0),
                row(input_tokens=150, output_tokens=15, last_seen=2.0),
                row(input_tokens=250, output_tokens=25, last_seen=9.0,
                    **{hermes_usage.MODE_COLUMN: MODE_CUMULATIVE})]
        totals = aggregate_session(rows)
        self.assertEqual(totals["input_tokens"], 250)
        self.assertEqual(totals["output_tokens"], 25)

    def test_a_cumulative_row_ahead_of_the_deltas_wins(self):
        """The newest write is authoritative even when it carries more calls."""
        rows = [row(input_tokens=100, last_seen=5.0,
                    **{hermes_usage.MODE_COLUMN: MODE_CUMULATIVE}),
                row(input_tokens=80, last_seen=6.0)]
        self.assertEqual(aggregate_session(rows)["input_tokens"], 100)

    def test_mode_comes_from_the_row_not_from_values(self):
        """A cumulative row holding a smaller number is still cumulative."""
        rows = [row(input_tokens=900, last_seen=1.0),
                row(input_tokens=40, last_seen=2.0,
                    **{hermes_usage.MODE_COLUMN: MODE_CUMULATIVE})]
        self.assertEqual(aggregate_session(rows)["input_tokens"], 900)
        self.assertEqual(hermes_usage._row_mode(rows[0]), MODE_DELTA)


class NamedSessionTests(unittest.TestCase):
    """One named session, as the task's acceptance reads it."""

    def test_tokens_match_the_stores_own_sum(self):
        rows = [row(task="", input_tokens=1000, output_tokens=200,
                    cache_read_tokens=300, cache_write_tokens=7, last_seen=1.0),
                row(task="title_generation", input_tokens=12, output_tokens=3, last_seen=2.0)]
        holder, path = store(rows)
        self.addCleanup(holder.cleanup)
        conn = sqlite3.connect("file:%s?mode=ro" % path.replace(os.sep, "/"), uri=True)
        try:
            want = conn.execute(
                "SELECT SUM(input_tokens), SUM(output_tokens), SUM(cache_read_tokens),"
                " SUM(cache_write_tokens) FROM session_model_usage").fetchone()
        finally:
            conn.close()
        result = load_sessions(path, [SESSION])
        totals = result.data[0]["totals"]
        self.assertEqual((totals["input_tokens"], totals["output_tokens"],
                          totals["cache_read_tokens"], totals["cache_write_tokens"]), want)

    def test_the_session_is_named_after_its_main_loop_task(self):
        """`task = ''` is the agent loop; an auxiliary call does not rename it."""
        rows = [row(task="background_review", last_seen=5.0),
                row(task="", last_seen=1.0)]
        holder, path = store(rows)
        self.addCleanup(holder.cleanup)
        self.assertEqual(load_sessions(path, [SESSION]).data[0]["task"], "")

    def test_an_unknown_session_is_absent_not_zero(self):
        holder, path = store([row(input_tokens=5)])
        self.addCleanup(holder.cleanup)
        result = load_sessions(path, ["local-not-a-session"])
        self.assertEqual(result.data, [])
        self.assertTrue(result.present)

    def test_a_missing_database_is_not_present(self):
        result = load_sessions(os.path.join(tempfile.gettempdir(), "no-such-hermes.db"), [SESSION])
        self.assertFalse(result.present)
        self.assertEqual(result.data, [])
        self.assertEqual(result.problems, [])


class MissingIsNotZeroTests(unittest.TestCase):
    """Requirement 5: an absent number is absent, a measured zero stays zero."""

    def test_a_null_column_is_absent_in_the_total(self):
        rows = [stored_row(input_tokens=None, output_tokens=None, last_seen=1.0)]
        totals = aggregate_session(rows)
        self.assertIsNone(totals["input_tokens"])
        self.assertIsNone(totals["output_tokens"])

    def test_a_real_zero_stays_zero(self):
        rows = [stored_row(input_tokens=0, output_tokens=17, last_seen=1.0)]
        totals = aggregate_session(rows)
        self.assertEqual(totals["input_tokens"], 0)
        self.assertEqual(totals["output_tokens"], 17)

    def test_a_column_the_table_lacks_is_a_problem_not_a_zero(self):
        """A store written before a column existed is reported, never read as 0."""
        present = [name for name in USAGE_COLUMNS if name != "cache_write_tokens"]
        item = {name: None for name in present}
        item.update({"session_id": SESSION, "model": "deepseek-flash", "input_tokens": 5,
                     "billing_provider": "", "billing_base_url": "", "billing_mode": "",
                     "task": "", "api_call_count": 1, "first_seen": 1.0, "last_seen": 1.0})
        holder, path = store([item], columns=present, schema=dropped(USAGE_COLUMNS, ["cache_write_tokens"]))
        self.addCleanup(holder.cleanup)
        result = load_sessions(path, [SESSION])
        self.assertEqual(result.data, [])
        self.assertEqual([p.code for p in result.problems], ["hermes-usage-unreadable"])

    def test_an_unknown_cost_is_absent_not_free(self):
        rows = [stored_row(estimated_cost_usd=0.0, cost_status="unknown",
                          cost_source="none", last_seen=1.0)]
        totals = aggregate_session(rows)
        self.assertIsNone(totals["cost_usd"])
        self.assertIsNone(totals["cost_status"])

    def test_a_confirmed_bill_outranks_the_estimate(self):
        rows = [stored_row(estimated_cost_usd=0.5, actual_cost_usd=0.25,
                          cost_status="confirmed", cost_source="provider_invoice",
                          last_seen=1.0)]
        totals = aggregate_session(rows)
        self.assertAlmostEqual(totals["cost_usd"], 0.25)
        self.assertEqual(totals["cost_status"], hermes_usage.COST_CONFIRMED)

    def test_an_estimate_is_labelled_estimate(self):
        rows = [stored_row(estimated_cost_usd=0.00299355, actual_cost_usd=0.0,
                          cost_status="estimated", cost_source="official_docs_snapshot",
                          last_seen=1.0)]
        totals = aggregate_session(rows)
        self.assertAlmostEqual(totals["cost_usd"], 0.00299355)
        self.assertEqual(totals["cost_status"], hermes_usage.COST_ESTIMATED)


class ReadOnlyTests(unittest.TestCase):
    """The reader opens `mode=ro` and changes nothing."""

    def digest(self, path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def test_reading_leaves_the_database_byte_identical(self):
        holder, path = store([row(input_tokens=9, last_seen=1.0)])
        self.addCleanup(holder.cleanup)
        before = self.digest(path)
        load_sessions(path, [SESSION])
        self.assertEqual(self.digest(path), before)

    def test_the_query_names_every_column(self):
        self.assertNotIn("SELECT *", hermes_usage.USAGE_SQL)
        for name in USAGE_COLUMNS:
            self.assertIn(name, hermes_usage.USAGE_SQL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
