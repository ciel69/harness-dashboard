#!/usr/bin/env python3
"""Owner test for `journal_writer/terminals.py` as a presence reader.

`.opencode/specs/harness-in-vm/tasks.md` task 10 (requirements 4.3, 6.4, 6.5):
the module stopped running `orca terminal list --json` and now reads the
`presence` snapshot the ingest writes. The cases here are the acceptance's own:

* a fresh snapshot -> the list of `title`s;
* a snapshot older than the TTL -> `None`, **not** `[]`;
* no snapshot at all -> `None` (and no journal at all -> `None`);
* a `dispatch_known: false` row is in `rows()` and does not disappear;
* `ageSeconds` grows with `now`;
* an explicit `db_path` decides which journal is read, so a caller that owns the
  store (the acceptance probes) never reads the container's mounted one;
* the negative: an empty `presence` table returns `None` and the reconcile still
  runs - the aged row stays `running` and is counted `unverifiable`.

The journal is built by the writer's own schema and filled through the ingest's
own `write_presence`, so the rows have the shape the handler writes rather than a
copy of it. `HARNESS_DB_STATE_DIR` points the reader at the temp directory, the
same override the other writer tests use; the owner's real journal is never read.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.journal_writer import ingest_target, ingest_rows, schema, terminals  # noqa: E402

# A fixed clock, well after the snapshot stamps, so "now" is never the wall clock.
NOW = dt.datetime(2026, 12, 2, 12, 0, 0, tzinfo=dt.timezone.utc)

# One minute old, and 901 s old: the second crosses the 900 s default TTL.
FRESH_AGE = 60
STALE_AGE = terminals.DEFAULT_TTL_SECONDS + 1

# The keys `rows()` gives the block: the table's columns plus the two computed.
ROW_KEYS = {
    "handle", "title", "status", "last_output_at", "dispatch_id", "received_at",
    "source", "dispatch_known", "confirmed", "ageSeconds",
}


def _stamp(age_seconds):
    """The journal's own stamp shape, `age_seconds` before `NOW`."""
    moment = NOW - dt.timedelta(seconds=age_seconds)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _terminal(handle, title, dispatch_known=False, dispatch_id=None,
              status="active"):
    """One terminal of a snapshot, in the shape the sender pushes."""
    return {"handle": handle, "title": title, "status": status,
            "last_output_at": None, "dispatch_id": dispatch_id,
            "dispatch_known": dispatch_known}


class PresenceCase(unittest.TestCase):
    """One temp directory per test; the journal is its only file."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="presence-")
        self.saved = os.environ.get("HARNESS_DB_STATE_DIR")
        os.environ["HARNESS_DB_STATE_DIR"] = self.tmp
        self.path = os.path.join(self.tmp, "harness.db")

    def tearDown(self):
        if self.saved is None:
            os.environ.pop("HARNESS_DB_STATE_DIR", None)
        else:
            os.environ["HARNESS_DB_STATE_DIR"] = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def connect(self):
        """A writable connection to this test's journal, schema ensured.

        Autocommit, like the ingest's own connection (`schema.connect_path`), so
        `write_presence`'s explicit `BEGIN` is not nested inside an implicit one.
        """
        conn = sqlite3.connect(self.path, isolation_level=None)
        conn.row_factory = sqlite3.Row
        schema.ensure_schema(conn)
        return conn

    def snapshot(self, age_seconds, rows):
        """Write one snapshot through the ingest's own writer, then close."""
        conn = self.connect()
        try:
            ingest_rows.write_presence(conn, "watchdog", _stamp(age_seconds),
                                       list(rows))
        finally:
            conn.close()

    def running_dispatch(self, dispatch_id, age_seconds):
        """One `running` dispatch row, old enough for the reconcile's age rule."""
        conn = self.connect()
        try:
            started = _stamp(age_seconds)
            conn.execute(
                "INSERT INTO dispatches (id, task_key, status, started_at, updated_at)"
                " VALUES (?,?,?,?,?)",
                (dispatch_id, "demo/t", "running", started, started))
            conn.commit()
        finally:
            conn.close()


class LiveTerminalTitlesTests(PresenceCase):
    """`live_terminal_titles`: titles for a fresh snapshot, `None` otherwise."""

    def test_a_fresh_snapshot_answers_its_titles(self):
        self.snapshot(FRESH_AGE, [
            _terminal("a-1", "mr-1 :: backend d-20261202090000000-abcdef"),
            _terminal("b-2", "Terminal 1"),
        ])

        self.assertEqual(terminals.live_terminal_titles(now=NOW),
                         ["mr-1 :: backend d-20261202090000000-abcdef", "Terminal 1"])

    def test_a_snapshot_past_the_ttl_is_none_not_an_empty_list(self):
        """`None` is "unreadable"; `[]` would be "no worker is alive" - forbidden."""
        self.snapshot(STALE_AGE, [_terminal("a-1", "Terminal 1")])

        found = terminals.live_terminal_titles(now=NOW)
        self.assertIsNone(found)
        self.assertNotEqual(found, [])

    def test_the_ttl_boundary_is_inclusive(self):
        """`ageSeconds <= TTL` is confirmed - the design's own comparison."""
        self.snapshot(terminals.DEFAULT_TTL_SECONDS, [_terminal("a-1", "Terminal 1")])
        self.assertEqual(terminals.live_terminal_titles(now=NOW), ["Terminal 1"])

        self.snapshot(terminals.DEFAULT_TTL_SECONDS + 1, [_terminal("a-1", "Terminal 1")])
        self.assertIsNone(terminals.live_terminal_titles(now=NOW))

    def test_only_the_rows_a_fresh_snapshot_still_names_are_answered(self):
        """A dropped handle keeps its older `received_at`, so it ages out of the answer."""
        self.snapshot(FRESH_AGE, [_terminal("a-1", "fresh"),
                                  _terminal("b-2", "also fresh")])
        # A handle that the snapshot no longer names keeps its own older stamp.
        conn = self.connect()
        try:
            conn.execute(
                "INSERT INTO presence (handle, title, received_at, source, dispatch_known)"
                " VALUES (?,?,?,?,?)",
                ("c-3", "gone", _stamp(STALE_AGE), "watchdog", 0))
            conn.commit()
        finally:
            conn.close()

        self.assertEqual(terminals.live_terminal_titles(now=NOW),
                         ["fresh", "also fresh"])

    def test_without_any_snapshot_the_answer_is_none(self):
        """No snapshot at all is `None`, and it is never read as "nobody alive"."""
        self.assertIsNone(terminals.live_terminal_titles(now=NOW))

        conn = self.connect()          # a journal with the table and no rows
        conn.close()
        self.assertIsNone(terminals.live_terminal_titles(now=NOW))


class RowsTests(PresenceCase):
    """`rows()`: the block's snapshot, stale rows included."""

    def test_a_row_whose_dispatch_is_unknown_is_present_and_not_hidden(self):
        self.snapshot(FRESH_AGE, [_terminal("a-1", "Terminal 1", dispatch_known=False)])

        found = terminals.rows(now=NOW)

        self.assertIsNotNone(found)
        self.assertEqual(len(found), 1, "a row with no dispatch still exists")
        row = found[0]
        self.assertEqual(set(row), ROW_KEYS)
        self.assertEqual(row["handle"], "a-1")
        self.assertEqual(row["title"], "Terminal 1")
        self.assertIs(row["dispatch_known"], False)
        self.assertIs(row["confirmed"], True)
        self.assertEqual(row["ageSeconds"], FRESH_AGE)

    def test_a_known_dispatch_is_reported_as_known(self):
        self.snapshot(FRESH_AGE, [_terminal(
            "a-1", "backend d-20261202090000000-abcdef",
            dispatch_known=True, dispatch_id="d-20261202090000000-abcdef")])

        row = terminals.rows(now=NOW)[0]

        self.assertIs(row["dispatch_known"], True)
        self.assertEqual(row["dispatch_id"], "d-20261202090000000-abcdef")

    def test_age_seconds_grows_with_now_and_confirmed_flips_past_the_ttl(self):
        self.snapshot(FRESH_AGE, [_terminal("a-1", "Terminal 1")])

        first = terminals.rows(now=NOW)[0]
        later = terminals.rows(now=NOW + dt.timedelta(seconds=600))[0]
        past = terminals.rows(now=NOW + dt.timedelta(seconds=1200))[0]

        self.assertEqual(first["ageSeconds"], FRESH_AGE)
        self.assertEqual(later["ageSeconds"], FRESH_AGE + 600)
        self.assertGreater(later["ageSeconds"], first["ageSeconds"])
        self.assertIs(later["confirmed"], True, "660 s is inside the 900 s TTL")
        self.assertIs(past["confirmed"], False, "1260 s is past the TTL")
        self.assertEqual(len(terminals.rows(now=NOW)), 1,
                         "a stale row is kept: its age is data")

    def test_no_journal_is_unreadable_and_an_empty_table_is_an_empty_list(self):
        """`None` means "cannot read"; `[]` means "read, no snapshot yet"."""
        self.assertIsNone(terminals.rows(now=NOW))

        conn = self.connect()
        conn.close()
        self.assertEqual(terminals.rows(now=NOW), [])

    def test_an_explicit_db_path_wins_over_the_state_directory(self):
        """A caller that owns the store names it, so a mounted volume never decides for it."""
        self.snapshot(FRESH_AGE, [_terminal("state-1", "from the state directory")])
        other = tempfile.mkdtemp(prefix="presence-other-")
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        path = os.path.join(other, "harness.db")
        conn = sqlite3.connect(path, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            schema.ensure_schema(conn)
            ingest_rows.write_presence(conn, "watchdog", _stamp(FRESH_AGE),
                                       [_terminal("store-2", "from the named store")])
        finally:
            conn.close()

        self.assertEqual([row["handle"] for row in terminals.rows(now=NOW)], ["state-1"])
        self.assertEqual([row["handle"] for row in terminals.rows(now=NOW, db_path=path)],
                         ["store-2"])


class EmptyPresenceReconcileTests(PresenceCase):
    """Negative: an empty `presence` table returns `None` and the reconcile runs."""

    def test_an_empty_presence_table_does_not_break_the_reconcile(self):
        self.running_dispatch("d-20261202090000000-abcdef", age_seconds=7200)

        self.assertIsNone(terminals.live_terminal_titles(now=NOW))

        conn = self.connect()
        problems = []
        try:
            counts = ingest_target.reconcile(conn, NOW, problems)
        finally:
            conn.close()

        self.assertEqual(problems, [], "an unreadable list is not a problem here")
        self.assertEqual(counts["settled"], 0, "nothing is settled on no answer")
        self.assertEqual(counts["unverifiable"], 1, "the aged row is named, not guessed")

        conn = sqlite3.connect(self.path)
        try:
            status, finished = conn.execute(
                "SELECT status, finished_at FROM dispatches WHERE id = ?",
                ("d-20261202090000000-abcdef",)).fetchone()
        finally:
            conn.close()
        self.assertEqual(status, "running")
        self.assertIsNone(finished)


if __name__ == "__main__":
    unittest.main(verbosity=2)
