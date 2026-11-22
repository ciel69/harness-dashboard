#!/usr/bin/env python3
"""Owner test for one telemetry ingest pass and its cursor.

`.opencode/specs/telemetry-plane/tasks.md` task 5 (requirements 7.5, 7.6, 2.2):

    py -3 tests/test_ingest.py

Five properties, and each is a case the brief names:

* two passes over the same window leave the same row counts, and the second
  reports zero new sessions;
* a record that lands after the first pass is picked up by the second;
* a missing database -> a summary with a problem, no exception, and the pass
  creates no file;
* a missing store -> sessions zero, the problem named, no exception;
* the cursor advances to the newest record written, not to `now`, so a record
  older than the pass's clock is not skipped on the next run.

The pass is exercised over throwaway SQLite fixtures in a temp directory: a
minimal `session_v2` / `session_message` store, and a real `harness.db` built by
the writer's own `ingest_target`. Nothing here touches the owner's store or
journal, and no test writes outside its temp dir.

Stdlib only, no network.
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

from harness.journal_writer import ingest_target  # noqa: E402
from harness.sources import runtimes  # noqa: E402
from harness.sources import sessions as sessions_module  # noqa: E402
from harness.telemetry.ingest import CURSOR_KEY, ingest  # noqa: E402

# The three halves the layer table keeps off the ingest module: passed
# explicitly, exactly as the app-level entry point does it.
HALVES = {"journal": ingest_target, "reader": sessions_module,
          "registry": runtimes.REGISTRY}

# A fixed clock well after every fixture stamp, so "the cursor is not `now`" is a
# real distinction rather than a coincidence.
NOW = "2026-11-22T12:00:00Z"


def _ms(stamp):
    """An ISO stamp as epoch milliseconds (the store's own unit)."""
    return int(dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() * 1000)


def _make_store(directory, sessions=()):
    """A minimal `session_v2` + `session_message` store holding `sessions`.

    Each entry is `(session_id, started_iso, last_event_iso)`; a last event that
    differs from the start is stored as one `assistant` message, so the fact
    reader's `last_event` is the later of the two - the field the cursor tracks.
    """
    path = os.path.join(directory, "opencode.db")
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, parent_id TEXT,"
        " title TEXT, model TEXT, time_created INTEGER, time_updated INTEGER,"
        " time_archived INTEGER, idle_outcome TEXT);"
        "CREATE TABLE session_message (session_id TEXT, type TEXT,"
        " time_created INTEGER, data TEXT);")
    for session_id, _started, last in sessions:
        conn.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?)",
                     (session_id, "E:/my-projects/demo", None, "purpose " + session_id,
                      None, _ms(_started), _ms(last), None, None))
        conn.execute("INSERT INTO session_message VALUES (?,?,?,?)",
                     (session_id, "assistant", _ms(last),
                      '{"model": {"id": "m1"}, "content": []}'))
    conn.commit()
    conn.close()
    return path


def _make_journal(directory):
    """A real, empty `harness.db` built by the writer, so a pass has somewhere to write."""
    path = os.path.join(directory, "harness.db")
    problems = []
    conn = ingest_target.connect(path, problems)
    assert conn is not None and not problems, problems
    ingest_target.close(conn)
    return path


def _counts(journal_path):
    """`(sessions, spans, cursor)` read straight from the written journal."""
    conn = sqlite3.connect(journal_path)
    try:
        sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        spans = conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0]
        row = conn.execute("SELECT value FROM telemetry_meta WHERE key = ?",
                           (CURSOR_KEY,)).fetchone()
        return sessions, spans, (row[0] if row else None)
    finally:
        conn.close()


class IngestTests(unittest.TestCase):
    """One temp directory per test; the store and the journal are its only files."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-ingest-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ingest(self, journal_path, **kwargs):
        """One pass over `journal_path`, with the shipped halves and a fixed clock."""
        return ingest(journal_path, now=NOW, **dict(HALVES, **kwargs))

    def test_two_passes_over_one_window_do_not_change_the_row_counts(self):
        """Idempotency is the acceptance: a re-run rewrites, it never duplicates."""
        store = _make_store(self.tmp, [("ses_a", "2026-11-22T10:00:00Z", "2026-11-22T10:30:00Z")])
        journal = _make_journal(self.tmp)

        first = self.ingest(journal, store=store)
        second = self.ingest(journal, store=store)

        self.assertEqual(first["problems"], [])
        self.assertEqual(first["sessions"], 1)
        self.assertEqual(second["sessions"], 0, "the second pass found nothing new")
        self.assertEqual(second["problems"], [])
        sessions, spans, _ = _counts(journal)
        self.assertEqual((sessions, spans), (1, 0))
        self.assertEqual(first["cursor"], second["cursor"], "the window did not move")

    def test_a_record_landing_after_the_first_pass_is_picked_up(self):
        """A second store row newer than the cursor is written by the next pass."""
        store = _make_store(self.tmp, [("ses_a", "2026-11-22T10:00:00Z", "2026-11-22T10:30:00Z")])
        journal = _make_journal(self.tmp)
        self.ingest(journal, store=store)

        conn = sqlite3.connect(store)
        conn.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?)",
                     ("ses_b", "E:/my-projects/demo", None, "late",
                      None, _ms("2026-11-22T10:40:00Z"), _ms("2026-11-22T11:00:00Z"), None, None))
        conn.commit()
        conn.close()

        late = self.ingest(journal, store=store)

        self.assertEqual(late["problems"], [])
        self.assertEqual(late["sessions"], 1, "only the late row is new")
        self.assertEqual(_counts(journal)[0], 2)
        self.assertEqual(late["cursor"], "2026-11-22T11:00:00Z")

    def test_a_missing_database_is_a_problem_and_creates_no_file(self):
        """The timer must never be handed a traceback, and never a stray empty DB."""
        missing = os.path.join(self.tmp, "absent", "harness.db")
        summary = self.ingest(missing, store=_make_store(self.tmp))

        self.assertEqual(summary["sessions"], 0)
        self.assertEqual(summary["spans"], 0)
        self.assertTrue(summary["problems"], "a missing database names a problem")
        self.assertIn("db-missing", summary["problems"][0])
        self.assertFalse(os.path.exists(missing), "the pass must not create the journal")
        self.assertFalse(os.path.exists(os.path.dirname(missing)), "not even its folder")

    def test_a_missing_store_reads_zero_sessions_and_names_the_problem(self):
        """No store is an empty window with a reason, not an exception."""
        journal = _make_journal(self.tmp)
        summary = self.ingest(journal, store=os.path.join(self.tmp, "no-such-store.db"))

        self.assertEqual(summary["sessions"], 0)
        self.assertEqual(summary["spans"], 0)
        self.assertIsNone(summary["cursor"], "nothing written, so nothing advanced")
        self.assertTrue(any("store-unavailable" in problem for problem in summary["problems"]))

    def test_the_cursor_advances_to_the_newest_record_not_to_now(self):
        """A record older than the pass's clock is not skipped by the next run.

        The pass runs at `NOW`; the newest record is an hour earlier. If the
        cursor were `now`, the record that landed between the two would be
        silently lost - so it must be the record's own stamp.
        """
        store = _make_store(self.tmp, [("ses_a", "2026-11-22T10:00:00Z", "2026-11-22T10:30:00Z")])
        journal = _make_journal(self.tmp)

        first = self.ingest(journal, store=store, since="2026-11-22T00:00:00Z")

        self.assertEqual(first["cursor"], "2026-11-22T10:30:00Z",
                         "the cursor is the written record, never `now` (%s)" % NOW)
        self.assertNotEqual(first["cursor"], NOW)

        # A record that lands between the last pass and the pass's clock, but
        # *before* `NOW`: it is newer than the cursor, so it is not skipped.
        conn = sqlite3.connect(store)
        conn.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?)",
                     ("ses_gap", "E:/my-projects/demo", None, "gap",
                      None, _ms("2026-11-22T10:35:00Z"), _ms("2026-11-22T11:00:00Z"), None, None))
        conn.commit()
        conn.close()

        second = self.ingest(journal, store=store)  # cursor-driven, not `since`

        self.assertEqual(second["sessions"], 1, "the gap record was not skipped")
        self.assertEqual(_counts(journal)[0], 2)

    def test_the_registry_upgrades_but_never_invents_a_session(self):
        """An available adapter raises the capability; an unavailable one leaves the floor.

        Both shipped adapters are unavailable stubs, so a pass over an ordinary
        fact writes an `envelope` row. A planted available adapter for the same
        runtime lifts the capability to `transcript` - the pass reads a runtime
        from the registry, and never special-cases one by name.
        """
        store = _make_store(self.tmp, [("ses_r", "2026-11-22T10:00:00Z", "2026-11-22T10:30:00Z")])
        journal = _make_journal(self.tmp)

        from harness.sources.runtimes import Adapter, Probe

        class Available:
            name = "planted"
            capability = {}

            def probe(self):
                return Probe(available=True)

            def sessions(self, since):
                return []

            def spans(self, session):
                return []

        class Unavailable(Available):
            def probe(self):
                return Probe(available=False, reason="planted stub")

        self.assertIsInstance(Available(), Adapter)
        for instance, expected in ((Available(), "transcript"), (Unavailable(), "envelope")):
            registry = dict(runtimes.REGISTRY)
            registry["opencode"] = instance
            # A transcript adapter means the reader's capability is lifted; the
            # unavailable one leaves the fact exactly as the envelope floor made it.
            if expected == "transcript":
                instance.capability = {"tokens": "direct"}
            summary = self.ingest(journal, store=store, registry=registry,
                                  since="2026-11-22T00:00:00Z")
            self.assertEqual(summary["problems"], [], instance.probe().reason)
            conn = sqlite3.connect(journal)
            try:
                row = conn.execute("SELECT capability FROM sessions WHERE id = ?",
                                   ("opencode:ses_r",)).fetchone()
            finally:
                conn.close()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
