#!/usr/bin/env python3
"""Owner test for the snapshot and session-read caches (`snapshot cache`).

    py -3 tests/test_snapshot_cache.py

`/api/state` used to re-read and re-parse the owner's OpenCode store on every
request: two passes over `session_message` (measured 11.8 s + 7.2 s, 724 011
`json.loads`). The task this file owns is that a request whose inputs did not
move must not pay that again, and that a request whose inputs did move must not
answer from the memo. Four properties:

* **a hit does not re-read** - the second read over an unchanged store opens no
  connection, and a warm payload build does not call the readers at all;
* **a changed store invalidates** - an appended message reaches
  `summary.spendByProject` without `?refresh=1`;
* **a deleted store drops out** - a missing file is the unavailable answer, never
  the rows of the answer it used to be;
* **cached equals uncached** - the memo's payload is byte for byte the document a
  forced `refresh` builds (`json.dumps(..., sort_keys=True)`).

Stdlib only. The fixture store is copied into a temporary directory and mutated
there, so the committed fixture is never written to.
"""
import contextlib
import datetime as dt
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATE_DIR = HERE / "fixtures" / "state-dir"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_sessions_origin as origin  # noqa: E402  (the store writer and its clock)

from harness.app import payload, server  # noqa: E402
from harness.app.handlers import state as state_handler  # noqa: E402
from harness.config import resolve_paths  # noqa: E402
from harness.sources import session_cache  # noqa: E402
from harness.sources import sessions as sessions_source  # noqa: E402
from harness.sources.sessions import read_session_facts, read_sessions  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.timezone.utc)


def dumps(value):
    """The document as bytes a client would compare: sorted, no clock tolerance."""
    return json.dumps(value, sort_keys=True)


def append_message(store, session="ses_a", cost=10.0, provider="deepseek"):
    """Append one priced message row to `store` and commit it (a real change)."""
    connection = sqlite3.connect(store)
    try:
        connection.execute(
            "insert into session_message (id, session_id, type, seq, time_created, data)"
            " values (?, ?, ?, ?, ?, ?)",
            ("msg_cache_probe", session, "assistant", 9001,
             int(NOW.timestamp() * 1000),
             json.dumps({"cost": cost, "model": {"providerID": provider}})))
        connection.commit()
    finally:
        connection.close()


@contextlib.contextmanager
def counted_reads():
    """Count the scans behind the two readers while the block runs."""
    calls = []
    real_reads = sessions_source._read_sessions
    real_facts = sessions_source._facts_core

    def read(path, *args, **kwargs):
        calls.append(("sessions", path))
        return real_reads(path, *args, **kwargs)

    def facts(path, *args, **kwargs):
        calls.append(("facts", path))
        return real_facts(path, *args, **kwargs)

    with mock.patch.object(sessions_source, "_read_sessions", read):
        with mock.patch.object(sessions_source, "_facts_core", facts):
            yield calls


class ReaderCacheTests(unittest.TestCase):
    """The two store readers answer from one pass per store generation."""

    def setUp(self):
        session_cache.forget()

    def _store(self, root):
        return origin.make_store(
            root, [{"id": "ses_a", "directory": "E:/my-projects/demo",
                    "time_created": int(NOW.timestamp() * 1000),
                    "time_updated": int(NOW.timestamp() * 1000)}],
            [("ses_a", "assistant", int(NOW.timestamp() * 1000),
              {"cost": 1.5, "model": {"providerID": "deepseek"}})])

    def test_a_second_read_is_not_read_again(self):
        """A hit is a stamp, not a scan: one pass for two reads."""
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            with counted_reads() as calls:
                first = read_sessions(store=store)
                second = read_sessions(store=store)
                facts = read_session_facts(store=store, now=NOW)
                facts2 = read_session_facts(store=store, now=NOW)
            self.assertEqual(len(calls), 2,
                             "a reader scanned the store a second time: %r" % calls)
            self.assertEqual(first, second)
            self.assertEqual(second["rows"][0]["cost"], 1.5)
            self.assertEqual(facts, facts2)
            self.assertEqual(calls[0][0], "sessions")
            self.assertEqual(calls[1][0], "facts")

    def test_a_changed_store_is_read_again(self):
        """An appended message moves the generation, so the answer is rebuilt."""
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            before = read_sessions(store=store)
            append_message(store)
            with counted_reads() as calls:
                after = read_sessions(store=store)
            self.assertEqual(len(calls), 1, "a changed store was not re-read")
            self.assertEqual(before["rows"][0]["cost"], 1.5)
            self.assertEqual(after["rows"][0]["cost"], 11.5)

    def test_a_deleted_store_drops_out(self):
        """The rows of a file that no longer exists are never served."""
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp)
            self.assertEqual(read_sessions(store=store)["rows"][0]["cost"], 1.5)
            os.remove(store)
            gone = read_sessions(store=store)
            self.assertEqual(gone["rows"], [])
            self.assertEqual(gone["warnings"], [sessions_source.UNAVAILABLE])
            facts = read_session_facts(store=store, now=NOW)
            self.assertEqual(facts["sessions"], [])
            self.assertEqual(facts["warnings"], [sessions_source.UNAVAILABLE])

    def test_the_cache_is_bounded(self):
        """Past `CACHE_MAX` entries the least recently used answer is evicted."""
        builds = []

        def build(number):
            builds.append(number)
            return number

        for number in range(session_cache.CACHE_MAX):
            session_cache.cached(("probe", number), ("stamp", number),
                                 lambda number=number: build(number))
        # Touch the oldest: it becomes the most recently used.
        session_cache.cached(("probe", 0), ("stamp", 0), lambda: build(0))
        session_cache.cached(("probe", 999), ("stamp", 999), lambda: build(999))
        self.assertEqual(session_cache.cached(("probe", 0), ("stamp", 0),
                                              lambda: build(0)), 0)
        self.assertEqual(builds.count(0), 1, "the touched entry was evicted")
        session_cache.cached(("probe", 1), ("stamp", 1), lambda: build(1))
        self.assertEqual(builds.count(1), 2, "the untouched oldest entry survived")


class SnapshotMemoTests(unittest.TestCase):
    """`build_payload` answers from the memo exactly while its inputs hold."""

    def setUp(self):
        session_cache.forget()
        payload._MEMO.clear()

    def _state_dir(self, tmp):
        """A private copy of the fixture state dir, store included."""
        target = os.path.join(tmp, "state")
        shutil.copytree(str(STATE_DIR), target)
        return target

    def _ctx(self, state_dir):
        paths = resolve_paths(state_dir, os.path.join(state_dir, "harness-evals.jsonl"))
        return server.context_for(paths, now=NOW)

    @contextlib.contextmanager
    def _own_store(self, state_dir):
        """Pin the readers to this copy's store: no fallback to the owner's home one."""
        with mock.patch.dict(os.environ, {
                sessions_source.STORE_ENV: os.path.join(state_dir, "opencode.db")}):
            yield

    def test_a_warm_build_does_not_re_read_and_equals_the_uncached_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = self._state_dir(tmp)
            with self._own_store(state_dir):
                ctx = self._ctx(state_dir)
                cold = payload.build_payload(ctx)
                with counted_reads() as calls:
                    warm = payload.build_payload(ctx)
                self.assertEqual(calls, [], "a warm build scanned the store again")
                fresh = payload.build_payload(ctx, refresh=True)
            self.assertEqual(dumps(warm), dumps(cold))
            self.assertEqual(dumps(fresh), dumps(cold),
                             "refresh built a different document")

    def test_an_appended_message_reaches_the_payload(self):
        """A moved store is a miss: the spend follows the new row, no `refresh`."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = self._state_dir(tmp)
            with self._own_store(state_dir):
                ctx = self._ctx(state_dir)
                before = payload.build_payload(ctx)
                append_message(os.path.join(state_dir, "opencode.db"),
                               session="ses_fx_cinderhold")
                after = payload.build_payload(ctx)
                fresh = payload.build_payload(ctx, refresh=True)
            self.assertNotEqual(dumps(before["summary"]["spendByProject"]),
                                dumps(after["summary"]["spendByProject"]),
                                "the memo served the store's old rows")
            self.assertEqual(dumps(after["summary"]["spendByProject"]),
                             dumps(fresh["summary"]["spendByProject"]),
                             "the rebuilt document disagrees with a forced refresh")

    def test_a_deleted_store_drops_out_of_the_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = self._state_dir(tmp)
            with self._own_store(state_dir):
                ctx = self._ctx(state_dir)
                before = payload.build_payload(ctx)
                os.remove(os.path.join(state_dir, "opencode.db"))
                after = payload.build_payload(ctx)
                fresh = payload.build_payload(ctx, refresh=True)
            self.assertNotEqual(dumps(before["summary"]["sessions"]),
                                dumps(after["summary"]["sessions"]),
                                "the memo served a store that is gone")
            self.assertEqual(dumps(after["summary"]["sessions"]),
                             dumps(fresh["summary"]["sessions"]),
                             "the rebuild disagrees with a forced refresh")


class RefreshWordTests(unittest.TestCase):
    """`?refresh=1` is the bypass, and it is not a section name."""

    def test_the_flag_and_its_spelling(self):
        self.assertTrue(state_handler.requested_refresh("/api/state?refresh=1"))
        self.assertFalse(state_handler.requested_refresh("/api/state?refresh=0"))
        self.assertFalse(state_handler.requested_refresh("/api/state"))
        self.assertEqual(
            state_handler.selection("/api/state?refresh=1&sections=summary.cost"),
            "summary.cost")


if __name__ == "__main__":
    unittest.main(verbosity=2)
