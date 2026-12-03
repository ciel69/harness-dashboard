#!/usr/bin/env python3
"""Owner test for the SQLite snapshot (harness-in-vm 9.1-9.8).

    py -3 tests/test_sqlite_snapshot.py

One module owns every read of a SQLite file: `sources/sqlite_snapshot.py`. Two
things about it can break silently and are therefore proven here side by side
(R9.6):

* a commit that is still in `-wal` is visible through the snapshot and **not**
  through `?immutable=1` - which is why `immutable` is refused;
* a copy is accepted only while the main file's stamp and the WAL header hold
  still, so a torn copy ends in `OperationalError("snapshot-torn")`, a missing
  source in the same `OperationalError` the direct read always raised.

The rest is the mode rule (R9.2): the mode is a parameter of the call, the
environment is only its default, and `direct` never writes under
`HARNESS_SNAPSHOT_DIR` (R6.2). Every case is hermetic: a store this file builds
in a temporary directory, and the owner's real one is never opened.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import itertools
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources import sqlite_snapshot as snapshot  # noqa: E402


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.snap = str(self.tmp / "snapshots")
        snapshot._STATE.clear()
        self.env = mock.patch.dict(
            os.environ, {snapshot.SNAPSHOT_DIR_ENV: self.snap,
                         snapshot.MODE_ENV: snapshot.SNAPSHOT})
        self.env.start()
        self.writer = None

    def tearDown(self):
        if self.writer is not None:
            self.writer.close()
        self.env.stop()
        snapshot._STATE.clear()
        self._tmp.cleanup()

    def wal_store(self, name="source.db"):
        """A WAL database whose commit sits in `-wal`, not in the main file.

        The writer stays open for the duration of the case: closing it would
        checkpoint the WAL into the main file and prove nothing.
        """
        path = str(self.tmp / name)
        connection = sqlite3.connect(path)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute("INSERT INTO items (name) VALUES ('wal-only')")
        connection.commit()
        self.writer = connection
        return path

    def snapshot_names(self, path):
        connection = snapshot.open_readonly(path, mode=snapshot.SNAPSHOT)
        try:
            return [row[0] for row in connection.execute("SELECT name FROM items")]
        finally:
            connection.close()

    def test_a_commit_still_in_the_wal_is_visible_through_the_snapshot(self):
        """R9.1/9.6: the copy carries `-wal`, so an uncheckpointed commit shows."""
        self.assertEqual(self.snapshot_names(self.wal_store()), ["wal-only"])

    def test_immutable_does_not_see_that_commit(self):
        """R9.2/9.6, negative: `?immutable=1` ignores `-wal` and loses the commit."""
        path = self.wal_store()
        uri = "file:%s?immutable=1" % snapshot.db_uri(path)
        seen = []
        connection = sqlite3.connect(uri, uri=True)
        try:
            seen = [row[0] for row in connection.execute("SELECT name FROM items")]
        except sqlite3.Error:
            seen = []                    # no schema either: the WAL holds it all
        finally:
            connection.close()
        self.assertEqual(seen, [], "immutable=1 saw a commit that only the WAL holds")

    def test_direct_mode_copies_nothing(self):
        """R6.2: our own database is read in place - no file under the copy dir."""
        path = self.wal_store()
        connection = snapshot.open_readonly(path, mode=snapshot.DIRECT)
        try:
            names = [row[0] for row in connection.execute("SELECT name FROM items")]
        finally:
            connection.close()
        self.assertEqual(names, ["wal-only"])
        self.assertEqual(snapshot.copies(path), 0)
        self.assertFalse(os.path.exists(self.snap), "direct mode created a copy dir")

    def test_a_torn_copy_ends_in_snapshot_torn(self):
        """R9.3: a stamp that keeps moving is never accepted, after three tries."""
        path = self.wal_store()
        ticks = itertools.count()

        def moving_stamp(_path):
            return (next(ticks), next(ticks))

        with mock.patch.object(snapshot, "_stamp", side_effect=moving_stamp):
            with self.assertRaises(sqlite3.OperationalError) as caught:
                snapshot.open_readonly(path, mode=snapshot.SNAPSHOT)
        self.assertEqual(str(caught.exception), "snapshot-torn")
        self.assertEqual(snapshot.copies(path), snapshot.ATTEMPTS)

    def test_a_missing_source_raises_operational_error(self):
        """R9.8: a missing source is `sqlite3.OperationalError`, as it always was."""
        missing = str(self.tmp / "absent.db")
        for mode in (snapshot.SNAPSHOT, snapshot.DIRECT):
            with self.assertRaises(sqlite3.OperationalError):
                snapshot.open_readonly(missing, mode=mode)

    def test_an_unchanged_stamp_reuses_the_main_copy(self):
        """R9.4: the main file is copied once; a later WAL append re-copies `-wal`."""
        path = self.wal_store()
        self.assertEqual(self.snapshot_names(path), ["wal-only"])
        self.writer.execute("INSERT INTO items (name) VALUES ('wal-only-again')")
        self.writer.commit()
        self.assertEqual(self.snapshot_names(path), ["wal-only", "wal-only-again"])
        self.assertEqual(snapshot.copies(path), 1,
                         "the main file was copied again although its stamp held")

    def test_a_write_outside_the_snapshot_dir_is_refused(self):
        """R9.3: the reader's one write lives under `HARNESS_SNAPSHOT_DIR`, nowhere else."""
        path = self.wal_store()
        outside = str(self.tmp / "outside.db")
        self.assertFalse(snapshot._inside(outside, self.snap))
        with self.assertRaises(sqlite3.OperationalError):
            snapshot._copy(path, outside)
        self.assertFalse(os.path.exists(outside))
        self.assertTrue(snapshot._inside(os.path.join(self.snap, "x", "copy.db"), self.snap))

    def test_the_mode_comes_from_the_environment(self):
        """R9.2: `None` reads the variable, and the call's own mode wins over it."""
        path = self.wal_store()
        with mock.patch.dict(os.environ, {snapshot.MODE_ENV: snapshot.SNAPSHOT}):
            self.assertEqual(self.snapshot_names_for(path, None), ["wal-only"])
        self.assertEqual(snapshot.copies(path), 1)
        with mock.patch.dict(os.environ, {snapshot.MODE_ENV: snapshot.DIRECT}):
            self.assertEqual(self.snapshot_names_for(path, None), ["wal-only"])
        self.assertEqual(snapshot.copies(path), 1, "the environment was not read")
        self.assertEqual(self.snapshot_names_for(path, snapshot.DIRECT), ["wal-only"])
        self.assertEqual(snapshot.copies(path), 1, "an explicit mode did not win")

    def test_a_mode_that_is_not_a_mode_is_refused(self):
        """R9.2: a typo in the variable fails loudly instead of reading direct."""
        path = self.wal_store()
        with self.assertRaises(ValueError):
            snapshot.open_readonly(path, mode="snapshot-ish")

    def snapshot_names_for(self, path, mode):
        connection = snapshot.open_readonly(path, mode=mode)
        try:
            return [row[0] for row in connection.execute("SELECT name FROM items")]
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
