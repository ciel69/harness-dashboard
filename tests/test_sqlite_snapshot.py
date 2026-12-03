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
  source in the same `OperationalError` the direct read always raised;
* the stamp carries the inode and the ctime, so a change a coarse filesystem
  hides from `(mtime_ns, size)` still forces a re-copy;
* every copy gets its own `mkstemp` name in the target directory and is renamed
  into place, so two processes sharing the snapshot directory never clobber one
  another - and a link that points out of that directory is refused, not
  followed;
* a typo in `HARNESS_SQLITE_MODE` is a deployment problem, not a crash: a reader
  degrades to `sessions-unavailable` instead of raising `ValueError` into the
  board.

`session_rows` is the fourth read path and takes the same copy: the `session_v2`
header it reads off `opencode.db` goes through `open_readonly(..., mode=
"snapshot")`, so no reader of a foreign store opens it directly (R9.1, R9.5).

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

    def test_the_session_headers_read_through_the_snapshot(self):
        """harness-in-vm task 19 (R9.1, R9.5): `session_rows` snapshots the store.

        The fourth read path: `sources/session_rows.py` reads `opencode.db`'s
        `session_v2` header, and it goes through `open_readonly(..., mode=
        "snapshot")` - so the copy appears under `HARNESS_SNAPSHOT_DIR`, the rows
        are a direct read's own, and a `direct` default in the environment does
        not turn this call back into the cross-boundary WAL read.
        """
        from harness.sources import session_rows

        path = str(self.tmp / "opencode.db")
        writer = sqlite3.connect(path)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute(
            "CREATE TABLE session_v2 (id TEXT, time_updated INTEGER, "
            "time_archived INTEGER, idle_outcome TEXT)")
        writer.execute("INSERT INTO session_v2 VALUES ('s1', 1764500000000, 0, NULL)")
        writer.commit()
        self.writer = writer

        with mock.patch.dict(os.environ, {snapshot.MODE_ENV: snapshot.DIRECT}):
            headers = session_rows._headers(path)

        self.assertEqual(snapshot.copies(path), 1,
                         "the header read did not go through the snapshot copy")
        self.assertTrue(os.path.isdir(self.snap), "no copy directory was created")
        direct = sqlite3.connect("file:%s?mode=ro" % snapshot.db_uri(path), uri=True)
        try:
            wanted = ("id",) + session_rows.HEADER_COLUMNS
            rows = {row[0]: dict(zip(wanted, row)) for row in direct.execute(
                "select %s from session_v2" % ", ".join(wanted))}
        finally:
            direct.close()
        self.assertEqual(headers, rows)

    def test_a_mode_that_is_not_a_mode_is_refused(self):
        """R9.2: a typo in the variable fails loudly instead of reading direct."""
        path = self.wal_store()
        with self.assertRaises(ValueError):
            snapshot.open_readonly(path, mode="snapshot-ish")

    def test_a_bogus_mode_in_the_environment_degrades_a_reader(self):
        """R9.1/9.2: a bad `HARNESS_SQLITE_MODE` is a problem, not a `ValueError`.

        An explicit bad mode is a caller's bug (`ValueError`); the same typo in
        the environment is a deployment problem, so it takes the reader's own
        unavailable path and the board keeps answering.
        """
        from harness.sources import sessions

        path = str(self.tmp / "store.db")
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE session_v2 (id TEXT, directory TEXT, time_created INTEGER)")
        connection.execute("CREATE TABLE session_message (session_id TEXT, data TEXT)")
        connection.execute("INSERT INTO session_v2 VALUES ('s1', '/my-projects/board', 1)")
        connection.commit()
        connection.close()

        with mock.patch.dict(os.environ, {snapshot.MODE_ENV: snapshot.DIRECT}):
            self.assertEqual(sessions.read_sessions(store=path)["warnings"], [],
                             "the fixture store must be readable first")
        with mock.patch.dict(os.environ, {snapshot.MODE_ENV: "bogus"}):
            result = sessions.read_sessions(store=path)
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["warnings"], [sessions.UNAVAILABLE],
                         "a bad mode must record the source as unavailable")

    def test_two_copies_do_not_share_a_partial_name(self):
        """R9.3: each copy gets its own `mkstemp` name; the fixed `.partial` is gone."""
        source_a = self.tmp / "a.bin"
        source_b = self.tmp / "b.bin"
        source_a.write_bytes(b"A" * 4096)
        source_b.write_bytes(b"B" * 4096)
        directory = os.path.join(self.snap, "shared")
        os.makedirs(directory)
        destination = os.path.join(directory, "copy.db")
        legacy = destination + ".partial"
        with open(legacy, "wb") as stream:
            stream.write(b"stale")

        seen = []
        real_mkstemp = tempfile.mkstemp

        def recording(*args, **kwargs):
            descriptor, name = real_mkstemp(*args, **kwargs)
            seen.append(name)
            return descriptor, name

        with mock.patch.object(tempfile, "mkstemp", side_effect=recording):
            snapshot._copy(str(source_a), destination)
            snapshot._copy(str(source_b), destination)

        self.assertEqual(len(seen), 2)
        self.assertNotEqual(seen[0], seen[1], "two copies shared one temporary name")
        self.assertNotIn(legacy, seen, "the fixed `.partial` name is still used")
        with open(legacy, "rb") as stream:
            self.assertEqual(stream.read(), b"stale", "the fixed `.partial` was written")
        with open(destination, "rb") as stream:
            self.assertEqual(stream.read(), b"B" * 4096, "the copy is not whole")
        self.assertEqual(sorted(os.listdir(directory)), ["copy.db", "copy.db.partial"],
                         "a temporary file was left behind")

    def test_a_link_out_of_the_snapshot_dir_is_refused(self):
        """R9.3: a symlink or junction pointing out is refused, not followed."""
        os.makedirs(self.snap)
        outside = self.tmp / "outside"
        outside.mkdir()
        link = os.path.join(self.snap, "escape")
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), link)
        else:
            os.symlink(str(outside), link, target_is_directory=True)

        source = self.tmp / "source.bin"
        source.write_bytes(b"payload")
        with self.assertRaises(sqlite3.OperationalError):
            snapshot._copy(str(source), os.path.join(link, "copy.db"))
        self.assertFalse((outside / "copy.db").exists(),
                         "the copy escaped through the link")
        with self.assertRaises(sqlite3.OperationalError):
            snapshot._copy(str(source), os.path.join(self.snap, "..", "escape.db"))

    def test_a_change_invisible_to_mtime_and_size_re_copies(self):
        """R9.4: a same-size replacement with the old mtime still re-copies."""
        fixed = 1_600_000_000_123_456_700
        path = self.plain_store("coarse.db", "aaaa")
        os.utime(path, ns=(fixed, fixed))
        before = snapshot._stamp(path)
        self.assertEqual(self.plain_values(path), ["aaaa"])
        self.assertEqual(snapshot.copies(path), 1)

        replacement = self.plain_store("coarse-new.db", "bbbb")
        os.utime(replacement, ns=(fixed, fixed))
        os.replace(replacement, path)
        after = snapshot._stamp(path)
        self.assertEqual((after[0], after[1]), (before[0], before[1]),
                         "the replacement must be invisible to (mtime_ns, size)")
        self.assertNotEqual(after, before, "the inode and ctime missed the change")

        self.assertEqual(self.plain_values(path), ["bbbb"])
        self.assertEqual(snapshot.copies(path), 2,
                         "a stale copy was reused for a changed database")

    def plain_store(self, name, value):
        """A plain (rollback-journal) database with one four-byte value in `t`."""
        path = str(self.tmp / name)
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE t (v TEXT)")
        connection.execute("INSERT INTO t VALUES (?)", (value,))
        connection.commit()
        connection.close()
        return path

    def plain_values(self, path):
        connection = snapshot.open_readonly(path, mode=snapshot.SNAPSHOT)
        try:
            return [row[0] for row in connection.execute("SELECT v FROM t")]
        finally:
            connection.close()

    def snapshot_names_for(self, path, mode):
        connection = snapshot.open_readonly(path, mode=mode)
        try:
            return [row[0] for row in connection.execute("SELECT name FROM items")]
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
