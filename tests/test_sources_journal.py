#!/usr/bin/env python3
"""Owner test for the journal source: `harness/sources/journal.py`.

    py -3 tests/test_sources_journal.py

Proves the four things every source test proves against
``tests/fixtures/state-dir/harness.db``. The journal is the one source that is
not a text file: its fingerprint is `MAX(events.id)`, and a missing file is the
files fallback rather than an error. Copies for the write checks are made in
``tempfile``; the fixture database is never opened for writing.

Stdlib only, no network.
"""

from __future__ import annotations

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

from harness.sources.journal import (  # noqa: E402
    db_available, db_rows, fingerprint, load_db_state, open_db)

DB = ROOT / "tests" / "fixtures" / "state-dir" / "harness.db"


def broken_db(directory):
    """A journal whose `tasks` table is missing: a read that must not raise."""
    path = Path(directory) / "harness.db"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE schema_meta (version INTEGER)")
    conn.execute("INSERT INTO schema_meta VALUES (1)")
    conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, at TEXT)")
    conn.commit()
    conn.close()
    return path


class JournalSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """The fixture journal reads as three tasks with their lifecycle rows."""
        info = db_available(str(DB))
        self.assertTrue(info["present"])
        self.assertEqual(info["tasks"], 3)
        self.assertEqual(info["dispatches"], 2)
        result = load_db_state(str(DB))
        self.assertTrue(result.present)
        self.assertEqual(result.problems, [])
        self.assertEqual([row["key"] for row in result.data["rows"]],
                         ["demo-showcase/1.1", "demo-showcase/1.2", "demo-showcase/2.2"])
        self.assertEqual(result.data["claims"]["demo-showcase/2.2"]["specMarker"], "~")

    def test_db_rows_selects_dicts(self):
        """`db_rows` is the one SELECT helper: named columns, not tuples."""
        conn = open_db(str(DB))
        try:
            rows = db_rows(conn, "SELECT key FROM tasks ORDER BY key")
        finally:
            conn.close()
        self.assertEqual(rows, [{"key": "demo-showcase/1.1"},
                                {"key": "demo-showcase/1.2"},
                                {"key": "demo-showcase/2.2"}])

    def test_missing_file_is_an_empty_state(self):
        """No journal is the files fallback: `present=False`, empty, no problem."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness.db"
            info = db_available(str(path))
            result = load_db_state(str(path))
        self.assertFalse(info["present"])
        self.assertFalse(result.present)
        self.assertEqual(result.problems, [])
        self.assertEqual(result.data["rows"], [])

    def test_broken_journal_is_one_problem_and_no_rows(self):
        """A journal missing a table is one `db-unreadable`, not an exception."""
        with tempfile.TemporaryDirectory() as tmp:
            result = load_db_state(str(broken_db(tmp)))
        self.assertTrue(result.present)
        self.assertEqual(result.data["rows"], [])
        self.assertEqual([p.code for p in result.problems], ["db-unreadable"])
        self.assertIn("db-unreadable: no such table", result.problems[0].render())

    def test_version_one_journal_is_still_readable(self):
        """A v1 file predates the trace tables: it has no trace rows, not a problem.

        The fixture journal is a version 1 file, so this is the real backward
        compatibility check: v2's `DB_SCHEMA_VERSION` must not reject it.
        """
        result = load_db_state(str(DB))
        self.assertEqual(result.data["info"]["schemaVersion"], 1)
        self.assertEqual(result.problems, [])
        self.assertTrue(result.data["rows"], "the v1 fixture rendered no rows")
        for table in ("sessions", "spans", "judgements"):
            self.assertEqual(result.data[table], [], table)

    def test_unknown_version_is_schema_unsupported(self):
        """A journal from a newer writer than this one is one problem, not a guess."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness.db"
            shutil.copyfile(DB, path)
            conn = sqlite3.connect(str(path))
            conn.execute("UPDATE schema_meta SET version = 99")
            conn.commit()
            conn.close()
            result = load_db_state(str(path))
        self.assertTrue(result.present)
        self.assertEqual([p.code for p in result.problems], ["schema-unsupported"])
        self.assertIn("version 99", result.problems[0].render())
        self.assertEqual(result.data["rows"], [])
        self.assertIn("schema-unsupported", result.data["warning"])

    def test_fingerprint_follows_the_events(self):
        """The fingerprint is `MAX(events.id)`: it moves on a new event only."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness.db"
            shutil.copyfile(DB, path)
            before = fingerprint(str(path))
            self.assertEqual(before, 3)
            self.assertEqual(fingerprint(str(path)), before)
            conn = sqlite3.connect(str(path))
            conn.execute("INSERT INTO events (id, at, kind) VALUES (4, '2026-11-20', 'x')")
            conn.commit()
            conn.close()
            self.assertEqual(fingerprint(str(path)), 4)
        self.assertIsNone(fingerprint(str(ROOT / "no-such-harness.db")))

    def test_two_calls_on_an_unchanged_journal_read_the_same_id(self):
        """The stamp gate: an untouched file answers the same id, from the cache."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness.db"
            shutil.copyfile(DB, path)
            self.assertEqual(fingerprint(str(path)), 3)
            self.assertEqual(fingerprint(str(path)), 3)

    def test_a_wal_append_moves_the_id_without_moving_the_database_file(self):
        """The one way this fix can be wrong: a WAL append never touches the file.

        With a writer connection open in WAL mode the insert lands in
        `harness.db-wal`, and the database's own `(mtime_ns, size)` does not
        move - so a stamp pair that forgot the WAL would freeze the id forever
        and the board would look healthy while nothing framed.
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "harness.db"
            shutil.copyfile(DB, path)
            conn = sqlite3.connect(str(path))
            try:
                self.assertEqual(
                    conn.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
                self.assertEqual(fingerprint(str(path)), 3)
                before = (os.stat(path).st_mtime_ns, os.stat(path).st_size)
                conn.execute("INSERT INTO events (id, at, kind) VALUES "
                             "(4, '2026-11-21', 'x')")
                conn.commit()
                self.assertTrue(Path(str(path) + "-wal").exists(),
                                "the append did not land in a WAL")
                self.assertEqual((os.stat(path).st_mtime_ns, os.stat(path).st_size),
                                 before, "the database file itself moved")
                self.assertEqual(fingerprint(str(path)), 4)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
