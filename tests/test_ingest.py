#!/usr/bin/env python3
"""Owner test for one telemetry ingest pass and its cursor.

`.opencode/specs/telemetry-plane/tasks.md` task 5 (requirements 7.5, 7.6, 2.2):

    py -3 tests/test_ingest.py

Five properties of the pass, and each is a case the brief names:

* two passes over the same window leave the same row counts, and the second
  reports zero new sessions;
* a record that lands after the first pass is picked up by the second;
* a missing database -> a summary with a problem, no exception, and the pass
  creates no file;
* a missing store -> sessions zero, the problem named, no exception;
* the cursor advances to the newest record written, not to `now`, so a record
  older than the pass's clock is not skipped on the next run.

And the `spans` table, one clause per test since `metrics-kiro-ingest` task 3
turned `SPANS_WRITABLE` on: a pass writes an adapter's spans beside the `sessions`
rows, a second pass rewrites the same rows instead of duplicating them, a stored
history is never deleted, and with the switch forced back off the same pass writes
no span at all - so the switch is pinned as the mechanism, not assumed.

And the reconcile the pass ends with (`ReconcileWiringTests`): a `running`
dispatch whose task is merged settles, an aged one settles only when the
live-terminal list can be read, and the returned summary counts each rule. Those
cases exist because the function was covered while nothing called it.

The pass is exercised over throwaway SQLite fixtures in a temp directory: a
minimal `session_v2` / `session_message` store, and a real `harness.db` built by
the writer's own `ingest_target`. Nothing here touches the owner's store or
journal, and no test writes outside its temp dir.

Stdlib only, no network.
"""

from __future__ import annotations

import datetime as dt
import builtins
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.journal_writer import backfill, ingest_target, schema, tables  # noqa: E402
from harness.sources import runtimes  # noqa: E402
from harness.sources import sessions as sessions_module  # noqa: E402
from harness.telemetry.ingest import CURSOR_KEY, ingest  # noqa: E402
# The three halves the layer table keeps off the ingest module: passed
# explicitly, exactly as the app-level entry point does it.
HALVES = {"journal": ingest_target, "reader": sessions_module,
          "registry": runtimes.REGISTRY}

# A fixed clock well after every fixture stamp, so "the cursor is not `now`" is a
# real distinction rather than a coincidence. The reconcile at the end of a pass
# reads it as a datetime (`parse_ts`), which the `Z` form does not parse - so this
# constant carries the journal's own `...%fZ` shape.
NOW = "2026-11-22T12:00:00.000000Z"


def _ms(stamp):
    """An ISO stamp as epoch milliseconds (the store's own unit)."""
    return int(dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() * 1000)


def _make_store(directory, sessions=(), tools=0):
    """A minimal `session_v2` + `session_message` store holding `sessions`.

    Each entry is `(session_id, started_iso, last_event_iso)`; the start half is
    the session row and the last half is one `assistant` message, so the fact
    reader's `last_event` is that message's time - the field the cursor tracks.
    `tools` tool parts are folded into that one message, so the OpenCode adapter
    reads one `turn` span plus `tools` `tool` spans from it.
    """
    path = os.path.join(directory, "opencode.db")
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, parent_id TEXT,"
        " title TEXT, model TEXT, time_created INTEGER, time_updated INTEGER,"
        " time_archived INTEGER, idle_outcome TEXT);"
        "CREATE TABLE session_message (session_id TEXT, type TEXT,"
        " time_created INTEGER, data TEXT);")
    for session_id, started, last in sessions:
        conn.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?)",
                     (session_id, "E:/my-projects/demo", None, "purpose " + session_id,
                      None, _ms(started), _ms(last), None, None))
        parts = [{"type": "tool", "id": "prt_%s_%d" % (session_id, n),
                  "name": "bash", "state": {"status": "ok"}} for n in range(tools)]
        conn.execute("INSERT INTO session_message VALUES (?,?,?,?)",
                     (session_id, "assistant", _ms(last),
                      json.dumps({"model": {"id": "m1"},
                                  "time": {"created": _ms(last), "completed": _ms(last)},
                                  "content": parts})))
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
        """Idempotency is the acceptance: a re-run rewrites, it never duplicates.

        The first pass writes the session and its one turn span; the second, with
        the cursor on the record it just wrote, finds nothing new and adds nothing
        - and the span it already holds is not rewritten either.
        """
        store = _make_store(self.tmp, [("ses_a", "2026-11-22T10:00:00Z", "2026-11-22T10:30:00Z")])
        journal = _make_journal(self.tmp)

        first = self.ingest(journal, store=store)
        second = self.ingest(journal, store=store)

        self.assertEqual(first["problems"], [])
        self.assertEqual(first["sessions"], 1)
        self.assertEqual(first["spans"], 1, "one turn span for the one message")
        self.assertEqual(second["sessions"], 0, "the second pass found nothing new")
        self.assertEqual(second["spans"], 0, "and wrote no span either")
        self.assertEqual(second["problems"], [])
        sessions, spans, _ = _counts(journal)
        self.assertEqual((sessions, spans), (1, 1), "the re-run added no row")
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

    def test_a_session_older_than_the_block_window_is_still_ingested(self):
        """The pass reads the store's history, never the block's thirty days.

        Rebuilt or empty journal, a store whose sessions are old: the ingest is
        not the block, so the window must not be its default. With the window as
        the default this pass writes zero sessions and the history is dropped
        silently - which is the regression this case pins.
        """
        store = _make_store(self.tmp, [("ses_old", "2026-10-01T09:00:00Z",
                                        "2026-10-01T09:30:00Z")])
        journal = _make_journal(self.tmp)

        summary = self.ingest(journal, store=store)

        self.assertEqual(summary["problems"], [])
        self.assertEqual(summary["sessions"], 1, "a fifty-day-old session was dropped")
        self.assertEqual(_counts(journal)[0], 1)
        self.assertEqual(summary["cursor"], "2026-10-01T09:30:00Z")

    def test_the_registry_upgrades_but_never_invents_a_session(self):
        """An available adapter raises the capability; an unavailable one leaves the floor.

        Both shipped adapters are unavailable stubs, so a pass over an ordinary
        fact writes an `envelope` row. A planted available adapter for the same
        runtime lifts the capability to `transcript` - the pass reads a runtime
        from the registry, and never special-cases one by name. The available
        adapter is asked for spans, but the table is frozen, so nothing lands in
        it either way.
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
            self.assertEqual(summary["spans"], 0, "the frozen table takes no span")
            conn = sqlite3.connect(journal)
            try:
                row = conn.execute("SELECT capability FROM sessions WHERE id = ?",
                                   ("opencode:ses_r",)).fetchone()
            finally:
                conn.close()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], expected)


def _kind_counts(journal_path):
    """`{kind: n}` of the spans already in the journal, read straight from it."""
    conn = sqlite3.connect(journal_path)
    try:
        return dict(conn.execute("SELECT kind, COUNT(*) FROM spans GROUP BY kind").
                    fetchall())
    finally:
        conn.close()


def _seed_spans(journal_path, rows):
    """Put a frozen historical row per `(span_id, session_id, kind)` straight in.

    A pass must leave these rows exactly as they are, so the fixture plants them
    before the pass runs - the way the owner's journal already holds rows from
    the days the table was still written.
    """
    conn = sqlite3.connect(journal_path)
    try:
        conn.executemany(
            "INSERT INTO spans (span_id, session_id, kind, capability, updated_at)"
            " VALUES (?,?,?,?,?)",
            [(span_id, session_id, kind, "transcript", "2026-11-22T09:00:00Z")
             for span_id, session_id, kind in rows])
        conn.commit()
    finally:
        conn.close()


def _span_rows(journal_path):
    """The whole `spans` table as a tuple of named columns, ordered by id.

    Comparing this before and after a pass proves the freeze at column level:
    not one row added, changed or removed.
    """
    conn = sqlite3.connect(journal_path)
    try:
        return conn.execute(
            "SELECT span_id, session_id, kind, status, capability FROM spans "
            "ORDER BY span_id").fetchall()
    finally:
        conn.close()


def _seed_dispatch(journal_path, dispatch_id, task_key, started_at, task_status=None):
    """A `running` dispatch row, plus its task row when `task_status` names one.

    Written straight into the journal, then closed: the pass opens its own
    connection to it, and the reconcile reads the rows the hook and the backfill
    would have written, not a dict handed to a helper.
    """
    conn = sqlite3.connect(journal_path)
    try:
        if task_status:
            conn.execute("INSERT INTO tasks (key, status, updated_at) VALUES (?,?,?)",
                         (task_key, task_status, started_at))
        conn.execute("INSERT INTO dispatches (id, task_key, status, started_at, updated_at)"
                     " VALUES (?,?,?,?,?)",
                     (dispatch_id, task_key, "running", started_at, started_at))
        conn.commit()
    finally:
        conn.close()


def _dispatch_rows(journal_path):
    """Every dispatch as `(id, status, finished_at)`, ordered by id."""
    conn = sqlite3.connect(journal_path)
    try:
        return conn.execute("SELECT id, status, finished_at FROM dispatches "
                            "ORDER BY id").fetchall()
    finally:
        conn.close()


def _reconciled_events(journal_path):
    """Every `dispatch-reconciled` event as `(task_key, reason)`, oldest first."""
    conn = sqlite3.connect(journal_path)
    try:
        rows = conn.execute("SELECT task_key, payload FROM events "
                            "WHERE kind = 'dispatch-reconciled' ORDER BY id").fetchall()
    finally:
        conn.close()
    return [(task_key, json.loads(payload)["reason"]) for task_key, payload in rows]



    """The whole `spans` table as a tuple of named columns, ordered by id.

    Comparing this before and after a pass proves the freeze at column level:
    not one row added, changed or removed.
    """
    conn = sqlite3.connect(journal_path)
    try:
        return conn.execute(
            "SELECT span_id, session_id, kind, status, capability FROM spans "
            "ORDER BY span_id").fetchall()
    finally:
        conn.close()


def _session_row(journal_path, session_id):
    """One `sessions` row as a tuple, or None - what the pass should move."""
    conn = sqlite3.connect(journal_path)
    try:
        return conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    finally:
        conn.close()


def _session_count(journal_path):
    """How many `sessions` rows the journal holds."""
    conn = sqlite3.connect(journal_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    finally:
        conn.close()


class SpansWriteTests(unittest.TestCase):
    """The `spans` table moves again: `SPANS_WRITABLE` is on (`metrics-kiro-ingest` 3).

    The pass reads a real store whose adapter produces spans for every session; a
    pass over it must write them beside the `sessions` rows, keyed by the
    adapter's own `span_id`, so a re-run rewrites the same rows instead of adding
    a duplicate set. Each test is one clause of that contract.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-ingest-spans-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def store(self, sessions=(), tools=0):
        """A store whose one session per entry carries `tools` tool parts per turn."""
        return _make_store(self.tmp, sessions, tools=tools)

    def run_pass(self, store, **kwargs):
        """One wired pass, the real registry pointed at this test's store."""
        return ingest(self.journal, store=store, now=NOW,
                      journal=ingest_target, reader=sessions_module,
                      registry=_bound(store, self.tmp), **kwargs)

    def setUp_journal(self):
        self.journal = _make_journal(self.tmp)
        return self.journal

    def test_a_pass_writes_the_adapter_spans_beside_the_session_row(self):
        """Clause 1: one turn and its `tools` tool spans land, and the session is written."""
        store = self.store([("ses_a", "2026-11-22T10:00:00Z", "2026-11-22T10:00:00Z")],
                           tools=2)
        journal = self.setUp_journal()

        summary = self.run_pass(store)

        self.assertEqual(summary["problems"], [])
        self.assertEqual(summary["sessions"], 1)
        self.assertEqual(summary["spans"], 3, "one turn and its two tool parts")
        self.assertEqual(_counts(journal)[1], 3, "the spans reached the table")
        self.assertEqual(_kind_counts(journal), {"turn": 1, "tool": 2})

    def test_the_same_pass_still_updates_its_session_row(self):
        """Clause 2: `sessions` is written by the same pass that writes spans."""
        store = self.store([("ses_a", "2026-11-22T10:00:00Z", "2026-11-22T10:00:00Z")],
                           tools=1)
        journal = self.setUp_journal()

        summary = self.run_pass(store)

        self.assertEqual(summary["sessions"], 1)
        row = _session_row(journal, "opencode:ses_a")
        self.assertIsNotNone(row, "the session the pass should touch was written")
        self.assertIn("opencode:ses_a", row, "the row carries its runtime:session key")
        self.assertEqual(summary["cursor"], "2026-11-22T10:00:00Z",
                         "and the cursor advanced to what it wrote")

    def test_a_second_pass_changes_neither_spans_nor_sessions(self):
        """Clause 3: a re-run adds no span and no duplicate session."""
        store = self.store([("ses_a", "2026-11-22T10:00:00Z", "2026-11-22T10:00:00Z"),
                            ("ses_b", "2026-11-22T11:00:00Z", "2026-11-22T11:00:00Z")],
                           tools=1)
        journal = self.setUp_journal()

        self.run_pass(store)
        written = _span_rows(journal)
        sessions = _session_count(journal)

        second = self.run_pass(store)

        self.assertEqual(second["spans"], 0)
        self.assertEqual(_span_rows(journal), written, "not one span row moved")
        self.assertEqual(_session_count(journal), sessions, "no duplicate session row")

    def test_the_rows_survive_and_a_stored_history_is_kept(self):
        """Clause 4: the history a read holds is untouched, and the new spans are read."""
        store = self.store([("ses_a", "2026-11-22T10:00:00Z", "2026-11-22T10:00:00Z")],
                           tools=1)
        journal = self.setUp_journal()
        _seed_spans(journal, [("opencode:ses_a:turn:0", "opencode:ses_a", "turn")])
        before = _span_rows(journal)

        self.run_pass(store)

        after = _span_rows(journal)
        self.assertTrue(set(before) <= set(after), "a stored row is never deleted")
        self.assertGreater(len(after), len(before), "and the pass's own spans are read")
        self.assertEqual(_kind_counts(journal).get("turn"), 2,
                         "the stored turn and the pass's own")

    def test_a_new_record_advances_the_byte_offset_and_not_the_session(self):
        """The offset invariant that outlived the removed spans test.

        The stored cursor is a record's byte position in the store - its own
        `time_created` in epoch ms, the store's clock unit - so a second pass
        that sees a newer record moves the cursor to that record's stamp and
        reports exactly one session written. It must not move to `now`, and it
        must not re-report the record the first pass already wrote: that is
        "read only the tail", not a second read of the whole store.
        """
        store = self.store([("ses_a", "2026-11-22T10:00:00Z", "2026-11-22T10:30:00Z")])
        journal = self.setUp_journal()

        first = self.run_pass(store)

        self.assertEqual(first["sessions"], 1)
        self.assertEqual(first["cursor"], "2026-11-22T10:30:00Z",
                         "the cursor is the record's newest byte position, not its start")
        self.assertNotEqual(first["cursor"], "2026-11-22T10:00:00Z",
                            "the cursor was left at the record's start")
        self.assertNotEqual(first["cursor"], NOW, "and never to the pass's clock")

        _append_session(store, "ses_b", "2026-11-22T11:00:00Z", "2026-11-22T11:20:00Z")
        second = self.run_pass(store)

        self.assertEqual(second["sessions"], 1, "the new record only, never the first twice")
        self.assertEqual(second["cursor"], "2026-11-22T11:20:00Z",
                         "the cursor moved to the new byte position")
        self.assertNotEqual(second["cursor"], first["cursor"],
                            "a pass that did not advance the offset would keep the old one")
        self.assertGreater(int(_ms(second["cursor"])), int(_ms(first["cursor"])),
                           "the offset moved forward in the store's clock unit")
        self.assertNotEqual(second["cursor"], NOW, "and never to the pass's clock")
        self.assertEqual(_session_count(journal), 2, "two sessions, one per record")


def _append_session(store, session_id, started, last, tools=0):
    """One more `session_v2` row plus its one assistant message, into `store`."""
    conn = sqlite3.connect(store)
    try:
        conn.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?)",
                     (session_id, "E:/my-projects/demo", None, "purpose " + session_id,
                      None, _ms(started), _ms(last), None, None))
        parts = [{"type": "tool", "id": "prt_%s_%d" % (session_id, n),
                  "name": "bash", "state": {"status": "ok"}} for n in range(tools)]
        conn.execute("INSERT INTO session_message VALUES (?,?,?,?)",
                     (session_id, "assistant", _ms(last),
                      json.dumps({"model": {"id": "m1"},
                                  "time": {"created": _ms(last), "completed": _ms(last)},
                                  "content": parts})))
        conn.commit()
    finally:
        conn.close()


class ReconcileWiringTests(unittest.TestCase):
    """The pass runs the reconcile, and a merge settles a dispatch without terminals.

    `metrics-reconcile` task 1, fix round 2: `backfill.reconcile` is covered on its
    own, but nothing called it from the ingest. These cases fail if the wiring
    goes away again - the dispatch stays `running` and the summary has no count.

    The two rules in one journal: a `running` dispatch whose task is `merged`
    settles on the task rule, and one older than an hour with no task settles on
    the age rule *only* when the live-terminal list is readable. With no list the
    age rule is off, the task rule still fires, and the aged row is reported as
    unverifiable instead of guessed at.
    """

    MERGED = "d-20261122100000000-merged"
    AGED = "d-20261122100000001-aged"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-ingest-reconcile-")
        self.journal = _make_journal(self.tmp)
        self.store = _make_store(self.tmp, [("ses_a", "2026-11-22T10:00:00Z",
                                             "2026-11-22T10:30:00Z")])
        # The merged dispatch is an hour and a half old, so its own age would make
        # it a stale candidate too: the task rule has to win, and the reason says so.
        _seed_dispatch(self.journal, self.MERGED, "demo/merged",
                       "2026-11-22T10:30:00.000000Z", task_status="merged")
        # Two hours old and no task row: only the age rule can close it.
        _seed_dispatch(self.journal, self.AGED, "demo/aged", "2026-11-22T10:00:00.000000Z")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_pass(self, titles):
        """One real `ingest()` with the reconcile's lookup pinned to `titles`.

        Only the subprocess lookup is replaced; the reconcile itself is the
        writer's (`journal.reconcile`), reached through the journal half the pass
        is given, exactly as the timer reaches it.
        """
        saved = ingest_target.terminals.live_terminal_titles
        ingest_target.terminals.live_terminal_titles = lambda: titles
        try:
            return self.ingest()
        finally:
            ingest_target.terminals.live_terminal_titles = saved

    def ingest(self):
        """The wired pass over the fixture journal, at the fixed clock `NOW`."""
        return ingest(self.journal, store=self.store, now=NOW, **HALVES)

    def by_id(self):
        """`{id: (status, finished_at)}` read straight from the journal."""
        return {row[0]: (row[1], row[2]) for row in _dispatch_rows(self.journal)}

    def test_a_pass_settles_a_merged_dispatch_and_an_aged_one_with_titles(self):
        """Both rules fire, each with its own reason, and the summary counts them."""
        summary = self.run_pass([])

        self.assertEqual(summary["problems"], [])
        self.assertEqual(summary["sessions"], 1)
        rows = self.by_id()
        self.assertEqual(rows[self.MERGED][0], "unknown", "the merged task settles it")
        self.assertEqual(rows[self.AGED][0], "unknown", "two hours with no terminal is stale")
        self.assertEqual(
            sorted(_reconciled_events(self.journal)),
            sorted([("demo/merged", "task-merged"), ("demo/aged", "stale")]))
        self.assertEqual(summary["reconciled"], 2, "the pass reports what it settled")
        self.assertEqual(summary["reconcileReasons"],
                         {"task-merged": 1, "stale": 1})
        self.assertEqual(summary["reconcileUnverifiable"], 0, "the list was readable")

    def test_without_titles_only_the_age_rule_is_disabled(self):
        """An unreadable terminal list keeps the merged rule and leaves the aged row."""
        summary = self.run_pass(None)

        self.assertEqual(
            [problem for problem in summary["problems"]
             if not problem.startswith("terminals-unverifiable:")], [],
            "an unreadable list is not a problem of its own")
        rows = self.by_id()
        self.assertEqual(rows[self.MERGED][0], "unknown",
                         "a merged task settles regardless of terminals")
        self.assertEqual(rows[self.AGED][0], "running",
                         "no list means no age rule, never a guess")
        self.assertEqual(sorted(_reconciled_events(self.journal)),
                         [("demo/merged", "task-merged")])
        self.assertEqual(summary["reconciled"], 1)
        self.assertEqual(summary["reconcileReasons"], {"task-merged": 1})
        self.assertEqual(summary["reconcileUnverifiable"], 1,
                         "the aged row is named, not silently kept")
        self.assertIn("terminals-unverifiable:1", summary["problems"],
                      "the design's marker names the count beside the counter")

    def test_a_list_whose_titles_claim_no_id_publishes_the_marker(self):
        """A list that claims nothing leaves the aged row unverifiable, so the marker is written."""
        summary = self.run_pass(["Terminal 1"])

        self.assertEqual(summary["reconcileUnverifiable"], 1,
                         "the counter stays as it was")
        self.assertIn("terminals-unverifiable:1", summary["problems"],
                      "the design's marker names the count beside the counter")
        self.assertEqual(self.by_id()[self.AGED][0], "running",
                         "no claiming title means no blind close")


class FrozenSwitchTests(unittest.TestCase):
    """The switch still decides: forced off, the same pass writes no span at all.

    `SpansWriteTests` proves the table moves with the switch on. Alone that is not
    evidence the switch is the mechanism - a pass writing spans down a second path
    would pass those clauses too. Here `SPANS_WRITABLE` is set to `False` for the
    duration of one test and restored afterwards, and the same pass must write its
    `sessions` rows and no span: if a second write path existed, this stays red.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-ingest-frozen-")
        self._saved = ingest_target.SPANS_WRITABLE
        ingest_target.SPANS_WRITABLE = False

    def tearDown(self):
        ingest_target.SPANS_WRITABLE = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_pass(self, store, journal, **kwargs):
        """One wired pass with the switch forced off, pointed at this store."""
        return ingest(journal, store=store, now=NOW, journal=ingest_target,
                      reader=sessions_module, registry=_bound(store, self.tmp),
                      **kwargs)

    def test_the_switch_off_writes_no_span(self):
        """The same run that writes three spans with the switch on writes none."""
        store = _make_store(self.tmp, [("ses_a", "2026-11-22T10:00:00Z",
                                        "2026-11-22T10:00:00Z")], tools=2)
        journal = _make_journal(self.tmp)

        summary = self.run_pass(store, journal)

        self.assertEqual(summary["problems"], [], "a frozen writer is not a problem")
        self.assertEqual(summary["sessions"], 1, "the session row still lands")
        self.assertEqual(summary["spans"], 0, "and no span does")
        self.assertEqual(_counts(journal)[1], 0, "the table stayed untouched")

    def test_a_seeded_history_is_never_touched_while_the_switch_is_off(self):
        """No row is added, changed or removed: the history reads as it was."""
        store = _make_store(self.tmp, [("ses_a", "2026-11-22T10:00:00Z",
                                        "2026-11-22T10:00:00Z")], tools=1)
        journal = _make_journal(self.tmp)
        _seed_spans(journal, [("opencode:ses_a:turn:0", "opencode:ses_a", "turn")])
        before = _span_rows(journal)

        self.run_pass(store, journal)

        self.assertEqual(_span_rows(journal), before, "not one span row moved")


def _bound(store, state_dir):
    """The shipped registry, its store-reading adapters pointed at `store`.

    `store` is the path the pass reads its facts from. When it is not named the
    facts come from `sources.sessions.resolve_store`'s own chain: a
    `HARNESS_OPENCODE_DB` override, else `<state_dir>/opencode.db`, else the
    live store. The adapters are rebound to the same answer, so a pass over a copy
    never asks the live store for its spans.
    """
    return runtimes.REGISTRY.bind(store=store or _resolved(state_dir),
                                  state_dir=state_dir)


def _resolved(state_dir):
    """The store a pass with no explicit `store` reads, as the reader resolves it."""
    if os.environ.get(HARNESS_ENV):
        return os.environ[HARNESS_ENV]
    if state_dir and os.path.isfile(os.path.join(state_dir, "opencode.db")):
        return os.path.join(state_dir, "opencode.db")
    return None


# The override variable the store reader honours (`sources/sessions.py`).
HARNESS_ENV = "HARNESS_OPENCODE_DB"


# ---------------------------------------------------------------------------
# Kiro sessions: `.opencode/specs/metrics-kiro-ingest/design.md`, «Сессия».
#
# One `sessions` row per session directory, keyed `kiro:<bare id>` so a second
# pass writes zero new rows; `origin` from the join (a `.harness/dispatch.json`
# marker makes it `dispatch`, its absence `interactive`); a store root that is
# not there is the `kiro-store-missing` warning and no row, never a raise.
# ---------------------------------------------------------------------------

# Two session directories: the first is joined by a marker in its workspace, the
# second is an interactive session with no marker.
KIRO_JOINED = "sess_aaaaaaaa-1111-4111-8111-111111111111"
KIRO_PLAIN = "sess_bbbbbbbb-2222-4222-8222-222222222222"


def _kiro_session(root, session_id, title, model, created, modified, workspace=None):
    """One `<root>/<session_id>/` directory: a `session.json` and an empty stream."""
    directory = os.path.join(root, session_id)
    os.makedirs(directory)
    row = {"id": session_id, "title": title, "agentMode": "vibe",
           "modelId": model, "createdAt": created, "lastModifiedAt": modified}
    if workspace:
        row["workspacePaths"] = [workspace]
    with open(os.path.join(directory, "session.json"), "w", encoding="utf-8") as handle:
        json.dump(row, handle)
    open(os.path.join(directory, "messages.jsonl"), "w", encoding="utf-8").close()
    return directory


def _kiro_store(tmp):
    """The two-session store, its first session joined by a launcher marker."""
    root = os.path.join(tmp, "kiro-sessions")
    workspace = os.path.join(tmp, "repo")
    os.makedirs(os.path.join(workspace, ".harness"), exist_ok=True)
    with open(os.path.join(workspace, ".harness", "dispatch.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"dispatchId": "d-20261127091916278-fe9293",
                   "taskKey": "kiro-demo/1", "role": "backend",
                   "agent": "backend"}, handle)
    _kiro_session(root, KIRO_JOINED, "Joined worker", "claude-sonnet-5.5",
                  "2026-11-22T09:00:00.000Z", "2026-11-22T09:30:00.000Z", workspace)
    _kiro_session(root, KIRO_PLAIN, "A hand-run chat", "claude-sonnet-4.5",
                  "2026-11-22T10:00:00.000Z", "2026-11-22T10:20:00.000Z")
    return root


class _KiroTarget:
    """The `args`-shaped carrier `schema.connect` reads one path from."""

    def __init__(self, path):
        self.db = path
        self._persisted_db = path
        self.outbox = None


def _kiro_args():
    """The plan's args: no ledger/overhead/state, so the plan is the Kiro half alone.

    The store root is not an attribute here: `plan_backfill(…, kiro_root=…)` carries
    it, which is the adapter's own `KiroAdapter(root=...)` override and no new CLI flag.
    """
    return type("_KiroArgs", (), {"ledger": None, "overhead": None, "state": None})()


def _kiro_rows(journal_path):
    """Every `sessions` row of `runtime='kiro'`, keyed by `id`, as dicts."""
    conn = sqlite3.connect(journal_path)
    conn.row_factory = sqlite3.Row
    try:
        return {row["id"]: dict(row) for row in conn.execute(
            "SELECT * FROM sessions WHERE runtime = 'kiro' ORDER BY id").fetchall()}
    finally:
        conn.close()


class KiroSessionTests(unittest.TestCase):
    """Requirements 1.1, 1.2, 1.6, 1.8: the design's «Сессия» table, idempotent, a
    missing store a warning rather than a failure."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-ingest-kiro-")
        self.journal = _make_journal(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_plan(self, store_root):
        """One backfill pass over `store_root`; `(touched session ids, warnings)`."""
        args = _kiro_args()
        plan, warnings = backfill.plan_with_warnings(args, kiro_root=str(store_root))
        conn = schema.connect(_KiroTarget(self.journal))
        try:
            _tasks, _costs, _dispatches, sessions = backfill.apply_plan(
                conn, plan, tables.insert_missing_task)
        finally:
            schema.shutdown(conn)
        return sessions, warnings

    def test_two_sessions_carry_the_designs_table(self):
        """One row each: prefixed `id`, bare `session_id`, the model, title, origin.

        Both fixture streams are empty, so the pass carries one aggregated
        `kiro-spans-empty:2` - Requirement 2.1 names a count, not one line per
        session - and that is a fact, not an error.
        """
        touched, warnings = self.run_plan(_kiro_store(self.tmp))

        self.assertEqual(warnings, ["kiro-spans-empty:2"],
                         "two empty streams, one counted fact")
        self.assertEqual(touched, {"kiro:" + KIRO_JOINED, "kiro:" + KIRO_PLAIN})
        rows = _kiro_rows(self.journal)
        self.assertEqual(set(rows), touched)

        joined, plain = rows["kiro:" + KIRO_JOINED], rows["kiro:" + KIRO_PLAIN]
        for row, session_id in ((joined, KIRO_JOINED), (plain, KIRO_PLAIN)):
            self.assertEqual(row["session_id"], session_id, "the bare id, no prefix")
            self.assertEqual(row["runtime"], "kiro")
            self.assertTrue(row["started_at"] and row["ended_at"], "both stamps land")
        self.assertEqual(joined["origin"], "dispatch", "the marker made the join")
        self.assertEqual(plain["origin"], "interactive", "no marker, no dispatch")
        self.assertEqual(json.loads(joined["models_json"]), ["claude-sonnet-5.5"])
        self.assertEqual(json.loads(plain["models_json"]), ["claude-sonnet-4.5"])
        self.assertEqual(joined["purpose"], "Joined worker")
        self.assertEqual(plain["purpose"], "A hand-run chat")
        self.assertEqual((joined["started_at"], joined["ended_at"]),
                         ("2026-11-22T09:00:00.000Z", "2026-11-22T09:30:00.000Z"))

    def test_a_second_pass_writes_no_new_row(self):
        """The key is `runtime:session_id`: a re-plan upserts the same two ids."""
        store = _kiro_store(self.tmp)
        self.run_plan(store)
        before = _session_count(self.journal)

        touched, _warnings = self.run_plan(store)

        self.assertEqual(len(touched), 2, "the second plan is the same two keys")
        self.assertEqual(_session_count(self.journal), before, "no row was added")

    def test_a_missing_store_is_a_warning_and_writes_nothing(self):
        """`kiro-store-missing`, zero rows, and the plan never raises."""
        args = _kiro_args()
        missing = os.path.join(self.tmp, "no-such-store")

        plan, warnings = backfill.plan_with_warnings(args, kiro_root=missing)

        self.assertEqual([entry for entry in plan if entry[0] == "sessions"], [])
        self.assertEqual(warnings, ["kiro-store-missing"])
        self.assertEqual(_session_count(self.journal), 0)

    # --- task 2: role, credits and the by-key merge of `attrs_json` ---------

    def run_pass(self):
        """One **incremental** pass: the plan is read against the journal it writes to."""
        args = _kiro_args()
        conn = schema.connect(_KiroTarget(self.journal))
        try:
            plan, warnings = backfill.plan_with_warnings(
                args, kiro_root=str(self.store), conn=conn)
            _tasks, _costs, _dispatches, sessions = backfill.apply_plan(
                conn, plan, tables.insert_missing_task)
        finally:
            schema.shutdown(conn)
        return sessions, warnings

    def setUp_two_sessions(self):
        """A store a task-2 pass can measure: a marker, a plain session, two streams."""
        root = os.path.join(self.tmp, "kiro-sessions")
        workspace = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(workspace, ".harness"), exist_ok=True)
        with open(os.path.join(workspace, ".harness", "dispatch.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"dispatchId": "d-20261127091916278-fe9293", "taskKey": "kiro-demo/2",
                       "role": "backend", "agent": "backend", "run": "run-42"}, handle)
        marked = _kiro_session(root, KIRO_JOINED, "Joined worker", "claude-sonnet-5.5",
                               "2026-11-22T09:00:00.000Z", "2026-11-22T09:30:00.000Z",
                               workspace)
        plain = _kiro_session(root, KIRO_PLAIN, "A hand-run chat", "claude-sonnet-4.5",
                              "2026-11-22T10:00:00.000Z", "2026-11-22T10:20:00.000Z")
        _write_stream(marked, _credit_split_events(0.5, 2.0))
        _write_stream(plain, _usage_summary_events(0.25, 0.75))
        self.store = root
        return marked, plain

    def test_marker_and_agent_mode_name_the_agent_differently(self):
        """A marker carries the profile and the role; `agentMode` is not a role."""
        self.setUp_two_sessions()

        self.run_pass()
        rows = _kiro_rows(self.journal)

        joined = _attrs(rows["kiro:" + KIRO_JOINED])
        plain = _attrs(rows["kiro:" + KIRO_PLAIN])
        self.assertEqual(joined["agentSource"], "marker", "the marker named it")
        self.assertEqual(plain["agentSource"], "agentMode", "the mode named it")
        self.assertEqual((rows["kiro:" + KIRO_JOINED]["agent"],
                          rows["kiro:" + KIRO_JOINED]["role"]), ("backend", "backend"))
        self.assertEqual(rows["kiro:" + KIRO_PLAIN]["agent"], "vibe")
        self.assertIsNone(rows["kiro:" + KIRO_PLAIN]["role"], "a role exists only for a dispatch")
        self.assertEqual(joined["run"], "run-42", "the marker's own launch")
        self.assertEqual(plain["run"], "chat:" + KIRO_PLAIN, "a session nobody launched")

    def test_credits_come_from_their_anchor_and_say_which(self):
        """`creditSplit` last-wins, else the `usage_summary` sum; `measured` both ways."""
        self.setUp_two_sessions()

        self.run_pass()
        rows = _kiro_rows(self.journal)

        joined = rows["kiro:" + KIRO_JOINED]
        plain = rows["kiro:" + KIRO_PLAIN]
        self.assertAlmostEqual(joined["credits"], 2.0, msg="the last creditSplit.main wins")
        self.assertEqual((joined["credit_kind"], _attrs(joined)["credit_source"]),
                         ("measured", "creditSplit"))
        self.assertAlmostEqual(plain["credits"], 1.0, msg="the usage_summary sum")
        self.assertEqual((plain["credit_kind"], _attrs(plain)["credit_source"]),
                         ("measured", "usageSummary"))

    def test_a_foreign_key_survives_the_pass(self):
        """`attrs_json` is merged by key: a key this pass does not own is never lost."""
        _marked, plain = self.setUp_two_sessions()
        self.run_pass()
        self._seed_attrs("kiro:" + KIRO_PLAIN, {"someone_else": 1})
        # A moved file is the only reason a stored row is written again, so the
        # merge is proved on a pass that really rewrites it.
        _touch(plain, "2026-11-22T10:40:00.000Z")

        self.run_pass()
        attrs = _attrs(_kiro_rows(self.journal)["kiro:" + KIRO_PLAIN])

        self.assertEqual(attrs["someone_else"], 1, "the foreign key was wiped")
        self.assertEqual(attrs["kiroModifiedAt"], "2026-11-22T10:40:00.000Z")
        self.assertEqual(attrs["credit_source"], "usageSummary")

    def test_a_session_whose_file_moved_is_planned_again(self):
        """Only the moved session gets a row: an unchanged one is not written again.

        That is Requirement 1.6 in the writer's terms - an unchanged row keeps its
        `updated_at`, because the plan carries no row for it at all - and the plan
        is where the promise is kept, not in a comparison inside `upsert`.
        """
        _marked, plain = self.setUp_two_sessions()
        self.run_pass()
        _touch(plain, "2026-11-22T10:40:00.000Z")

        conn = _conn(self.journal)
        try:
            plan, _warnings = backfill.plan_with_warnings(
                _kiro_args(), kiro_root=str(self.store), conn=conn)
        finally:
            conn.close()

        planned = [entry[2]["id"] for entry in plan if entry[0] == "sessions"]
        self.assertEqual(planned, ["kiro:" + KIRO_PLAIN],
                         "the moved session only: an unchanged row is not rewritten")

    def test_a_second_pass_leaves_updated_at_alone(self):
        """Requirement 1.6: no second row, and the stored row is not touched."""
        self.setUp_two_sessions()
        self.run_pass()
        before = {key: row["updated_at"] for key, row in _kiro_rows(self.journal).items()}

        self.run_pass()

        after = {key: row["updated_at"] for key, row in _kiro_rows(self.journal).items()}
        self.assertEqual(after, before, "an unchanged session moved its updated_at")

    def test_a_session_without_a_stamp_is_read_on_every_pass(self):
        """`None == None` is not a stamp: a session with no `lastModifiedAt` is read.

        Without the guard the first pass would take an unstamped session for one it
        had already read, skip the stream and write its credits as `None`.
        """
        root = os.path.join(self.tmp, "kiro-sessions")
        plain = _kiro_session(root, KIRO_PLAIN, "No stamp", "claude-sonnet-4.5",
                              "2026-11-22T10:00:00.000Z", None)
        _write_stream(plain, _usage_summary_events(0.25, 0.75))
        self.store = root

        first, _result = _opens_during(self.journal, self.store, lambda: self.run_pass())
        row = _kiro_rows(self.journal)["kiro:" + KIRO_PLAIN]
        self.assertAlmostEqual(row["credits"], 1.0, msg="the stream was read")
        self.assertEqual(_attrs(row)["credit_source"], "usageSummary")
        self.assertGreater(first, 0, "the first pass read the stream")

        second, _result = _opens_during(self.journal, self.store, lambda: self.run_pass())
        self.assertEqual(second, first, "read every pass: no stamp, no skip")

    def test_a_stamped_session_is_not_opened_again(self):
        """With a stamp, the second pass opens no stream at all."""
        self.setUp_two_sessions()
        self.run_pass()

        opens, _result = _opens_during(self.journal, self.store, lambda: self.run_pass())

        self.assertEqual(opens, 0, "a stamped, unchanged session was re-read")

    def test_the_second_pass_does_not_open_an_unchanged_stream(self):
        """`kiroModifiedAt` skips the stream, so a re-pass opens no `messages.jsonl`."""
        self.setUp_two_sessions()
        self.run_pass()

        opens, _result = _opens_during(self.journal, self.store,
                                       lambda: self.run_pass())

        self.assertEqual(opens, 0, "the second pass re-read an unchanged stream")

    def test_a_moved_session_is_read_whole(self):
        """A new `lastModifiedAt` re-reads the stream and moves the row."""
        _marked, plain = self.setUp_two_sessions()
        self.run_pass()
        _touch(plain, "2026-11-22T10:40:00.000Z")
        _write_stream(plain, _usage_summary_events(0.25, 1.75))

        self.run_pass()
        row = _kiro_rows(self.journal)["kiro:" + KIRO_PLAIN]

        self.assertAlmostEqual(row["credits"], 2.0, "the re-read saw the new stream")
        self.assertEqual(_attrs(row)["kiroModifiedAt"], "2026-11-22T10:40:00.000Z")

    def _seed_attrs(self, session_id, attrs):
        """Put `attrs` on one stored row, the way another reader of the journal would."""
        conn = sqlite3.connect(self.journal)
        try:
            conn.execute("UPDATE sessions SET attrs_json = ? WHERE id = ?",
                         (json.dumps(attrs), session_id))
            conn.commit()
        finally:
            conn.close()


def _attrs(row):
    """One stored row's `attrs_json` as a dict."""
    return json.loads(row["attrs_json"] or "{}")


def _conn(journal_path):
    """A read-only-minded connection to the journal, closed by the caller."""
    return sqlite3.connect(journal_path)


def _credit_split_events(*values):
    """`session_metadata creditSplit` events - Kiro's running total, one per turn."""
    return [{"id": "split_%d" % n, "timestamp": "2026-11-22T09:0%d:00.000Z",
             "payload": {"type": "session_metadata", "key": "creditSplit",
                         "value": {"main": value, "delegated": 0.0, "auxiliary": 0.006}}}
            for n, value in enumerate(values, start=1)]


def _usage_summary_events(*values):
    """One `usage_summary` event per value, for a session with no running total."""
    return [{"id": "usage_%d" % n, "timestamp": "2026-11-22T10:0%d:00.000Z",
             "payload": {"type": "usage_summary", "promptTurnSummaries": [{"usage": value}]}}
            for n, value in enumerate(values, start=1)]


def _write_stream(directory, events):
    """Write `events` as `messages.jsonl` of one session directory."""
    with open(os.path.join(directory, "messages.jsonl"), "w", encoding="utf-8") as handle:
        for event in events:
            handle.write(json.dumps(event) + "\n")


def _touch(directory, modified):
    """Move a session's `lastModifiedAt` in its `session.json`."""
    path = os.path.join(directory, "session.json")
    with open(path, "r", encoding="utf-8") as handle:
        row = json.load(handle)
    row["lastModifiedAt"] = modified
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(row, handle)


def _opens_during(journal, store, action):
    """`(opens of messages.jsonl, action's result)` - every stream open counted.

    The count is taken by patching `builtins.open`, which is the one call the
    adapter's `read_stream` makes, without replacing the reader itself: a pass over
    an unchanged store must open nothing, a pass over a new one opens each once.
    """
    real = builtins.open
    seen = []

    def counting(path, *args, **kwargs):
        if str(path).replace("\\", "/").endswith("/messages.jsonl"):
            seen.append(str(path))
        return real(path, *args, **kwargs)

    builtins.open = counting
    try:
        result = action()
    finally:
        builtins.open = real
    return len(seen), result


# The committed Kiro fixtures (`tests/fixtures/kiro`, cut from real streams): two
# sessions, one with a running credit total, both with turns and tools.
KIRO_FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "kiro")


def _fixture_turn_starts():
    """Every `turn_start` stamp of the fixture store, read from the files themselves."""
    stamps = []
    for name in os.listdir(KIRO_FIXTURES):
        path = os.path.join(KIRO_FIXTURES, name, "messages.jsonl")
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                event = json.loads(line)
                if (event.get("payload") or {}).get("type") == "turn_start":
                    stamps.append(event["timestamp"])
    return stamps


class KiroSpansTests(unittest.TestCase):
    """Requirements 2.1-2.5: an ingested Kiro session's spans, end to end.

    The pass is the real one (`plan_with_warnings` + `apply_plan`), the store is the
    committed fixture, and every assertion is a clause of Requirement 2: one `turn`
    row per `turn_start`, the writer's own `runtime` column, a stable key so a
    repeat adds nothing, and `max(started_at)` of the turn rows equal to the last
    `turn_start` of the stream.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-ingest-kiro-spans-")
        self.journal = _make_journal(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_pass(self, store=KIRO_FIXTURES):
        """One plan applied to the journal; `(rows written, warnings)`."""
        conn = schema.connect(_KiroTarget(self.journal))
        try:
            plan, warnings = backfill.plan_with_warnings(
                _kiro_args(), kiro_root=str(store), conn=conn)
            _tasks, _costs, _dispatches, sessions = backfill.apply_plan(
                conn, plan, tables.insert_missing_task)
        finally:
            schema.shutdown(conn)
        return sessions, warnings

    def spans(self):
        """Every stored span row, as dicts, oldest first."""
        conn = sqlite3.connect(self.journal)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM spans ORDER BY started_at, span_id")]
        finally:
            conn.close()

    def test_one_turn_row_per_turn_start_and_the_writers_own_runtime(self):
        """2.1 + 2.5: N `turn_start` events give N `turn` rows carrying `runtime='kiro'`."""
        self.run_pass()

        turns = [row for row in self.spans() if row["kind"] == "turn"]
        self.assertEqual(len(turns), len(_fixture_turn_starts()),
                         "one turn row per fixture turn_start")
        for row in turns:
            self.assertEqual(row["runtime"], "kiro", "the writer states the runtime column")
            self.assertTrue(row["session_id"].startswith("kiro:"),
                            "a span's session_id is the record id")

    def test_the_last_turn_row_equals_the_streams_last_turn_start(self):
        """2.5: `max(started_at)` over `runtime='kiro' AND kind='turn'` is the last turn."""
        self.run_pass()

        conn = sqlite3.connect(self.journal)
        try:
            newest = conn.execute(
                "SELECT max(started_at) FROM spans WHERE runtime = 'kiro' AND kind = 'turn'"
            ).fetchone()[0]
        finally:
            conn.close()

        self.assertIsNotNone(newest, "the fixture has turns to compare")
        self.assertEqual(newest, max(_fixture_turn_starts()))

    def test_a_tool_event_becomes_a_row_and_one_without_a_name_does_not(self):
        """2.3: tool rows carry `tool_name`; an event with none creates no row."""
        self.run_pass()

        tools = [row for row in self.spans() if row["kind"] == "tool"]
        self.assertTrue(tools, "the fixture has tool calls")
        for row in tools:
            self.assertTrue(row["tool_name"], "a tool row without a name says nothing")

    def test_a_second_pass_adds_no_span(self):
        """2.4: the adapter's `span_id` is the key, so a repeat rewrites the same rows."""
        self.run_pass()
        before = len(self.spans())

        self.run_pass()

        self.assertEqual(len(self.spans()), before, "a repeat duplicated spans")

    def test_a_session_with_no_turn_start_is_a_warning_not_an_error(self):
        """2.1: zero turn rows, `kiro-spans-empty:1`, and the rest of the pass stands."""
        root = os.path.join(self.tmp, "kiro-sessions")
        plain = _kiro_session(root, KIRO_PLAIN, "No turns", "claude-sonnet-4.5",
                              "2026-11-22T10:00:00.000Z", "2026-11-22T10:20:00.000Z")
        _write_stream(plain, _usage_summary_events(0.25, 0.75))

        sessions, warnings = self.run_pass(root)

        self.assertEqual(len(sessions), 1, "the session row is still written")
        self.assertEqual(warnings, ["kiro-spans-empty:1"])
        self.assertEqual([row for row in self.spans() if row["kind"] == "turn"], [],
                         "no turn, no turn row")

    def test_the_iterator_decodes_only_what_it_is_asked_for(self):
        """`iter_sessions` is lazy: taking one record decodes one stream, not the store."""
        from unittest import mock

        from harness.sources.runtimes import kiro as kiro_module

        store = os.path.join(self.tmp, "kiro-copy-lazy")
        shutil.copytree(KIRO_FIXTURES, store)
        adapter = kiro_module.KiroAdapter(root=store)
        real = kiro_module.events
        calls = []

        def counting(directory):
            calls.append(directory)
            return real(directory)

        with mock.patch.object(kiro_module, "events", counting):
            walk = adapter.iter_sessions(None, stored={})
            first = next(walk)

        self.assertTrue(first.id, "the first record is a session")
        self.assertEqual(len(calls), 1, "the rest of the store is still undecoded")

    def test_one_changed_session_is_opened_exactly_once(self):
        """Credits and spans come from **one** open of the stream, not two."""
        store = os.path.join(self.tmp, "kiro-copy")
        shutil.copytree(KIRO_FIXTURES, store)
        session_dir = next(name for name in os.listdir(store)
                           if os.path.isdir(os.path.join(store, name)))
        self.run_pass(store)                      # the first pass stores the stamps
        moved = os.path.join(store, session_dir, "session.json")
        with open(moved, "r", encoding="utf-8") as handle:
            row = json.load(handle)
        row["lastModifiedAt"] = "2026-11-20T00:00:00.000Z"
        with open(moved, "w", encoding="utf-8") as handle:
            json.dump(row, handle)

        opens, _result = _opens_during(self.journal, store, lambda: self.run_pass(store))

        self.assertEqual(opens, 1, "one changed session, one open of its stream")

    def test_the_span_statement_names_every_column_of_the_table(self):
        """`REPLACE` writes the row whole: the two lists are the table's columns."""
        from harness.journal_writer import schema as journal_schema

        written = set(tables.SPAN_COLUMNS) | set(tables.SPAN_COLUMNS_EXTRA)
        # `span_id` is the conflict key, so the schema's column list leaves it out.
        self.assertEqual(written - {"span_id"}, set(schema.COLUMNS["spans"]),
                         "a span column the statement omits keeps the previous row's value")

class KiroBackfillWiringTests(unittest.TestCase):
    """`telemetry_wiring.backfill_kiro`: the Kiro half the timer never called.

    `metrics-kiro-ingest` 1-4 built `plan_with_warnings` + `apply_plan`, and nothing
    on the 15-minute timer called them, so a fresh machine's journal never saw a Kiro
    row and the store's turns never became spans. The wiring is one function; this is
    its owner test: two session rows (with `runtime='kiro'`) plus their spans from a
    temp store, and a second call adding none.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-ingest-wiring-")
        self.journal = _make_journal(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def spans(self):
        """Every `runtime='kiro'` span row, as `(kind, session_id)` pairs."""
        conn = sqlite3.connect(self.journal)
        try:
            return conn.execute(
                "SELECT kind, session_id FROM spans WHERE runtime = 'kiro'").fetchall()
        finally:
            conn.close()

    def test_two_sessions_and_their_spans_from_a_temp_store(self):
        """One call writes both rows (`runtime='kiro'`) and the turns beside them."""
        from harness.telemetry_wiring import backfill_kiro

        result = backfill_kiro(self.journal, kiro_root=KIRO_FIXTURES)

        self.assertNotIn("problems", result, result)
        self.assertEqual(result["sessions"], 2, "one row per fixture session")
        self.assertGreater(result["spans"], 0, "the store's turns became spans")
        rows = _kiro_rows(self.journal)
        self.assertEqual(len(rows), 2)
        for row in rows.values():
            self.assertEqual(row["runtime"], "kiro", "the writer's own runtime column")
        self.assertTrue(self.spans(), "no span carries runtime='kiro'")
        self.assertEqual({session for _kind, session in self.spans()}, set(rows),
                         "every span names a session this pass wrote")

    def test_a_second_call_adds_no_row(self):
        """Incremental by `kiroModifiedAt`: the same two rows, the same spans."""
        from harness.telemetry_wiring import backfill_kiro

        backfill_kiro(self.journal, kiro_root=KIRO_FIXTURES)
        sessions_before = _session_count(self.journal)
        spans_before = self.spans()

        second = backfill_kiro(self.journal, kiro_root=KIRO_FIXTURES)

        self.assertNotIn("problems", second, second)
        self.assertEqual(second["sessions"], 0, "an unchanged store is not re-planned")
        self.assertEqual(second["spans"], 0, "and restates no span")
        self.assertEqual(_session_count(self.journal), sessions_before, "no row added")
        self.assertEqual(sorted(self.spans()), sorted(spans_before), "no span added")

    def test_a_missing_store_is_a_warning_not_a_problem(self):
        """A store that is not there is `kiro-store-missing`; the call still returns."""
        from harness.telemetry_wiring import backfill_kiro

        result = backfill_kiro(self.journal, kiro_root=os.path.join(self.tmp, "gone"))

        self.assertNotIn("problems", result, result)
        self.assertEqual(result["sessions"], 0)
        self.assertEqual(result["warnings"], ["kiro-store-missing"])
        self.assertEqual(_session_count(self.journal), 0, "nothing was written")


class IngestRouteTests(unittest.TestCase):
    """`/api/ingest/*` over a real socket: the eight checks and their codes.

    `harness-in-vm` task 8. The server is the real `DashboardServer` in a thread
    on the OS-picked port; the journal is a throwaway file in the test's temp
    dir, so "the database changed / did not change" is a real row count rather
    than a mock's bookkeeping.
    """

    TOKEN = "s3cr3t-token-that-must-not-leak"

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="harness-ingest-route-")
        self.db = os.path.join(self.dir, "harness.db")
        self.servers = []
        self.port = self.serve(web.IngestConfig(
            token=self.TOKEN, max_body_bytes=1024,
            presence_ttl_seconds=900, db_path=self.db))

    def tearDown(self):
        for server, thread in self.servers:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)
        shutil.rmtree(self.dir, ignore_errors=True)

    def serve(self, ingest):
        """One server over `ingest`, on a fresh port; returns the port."""
        context = web.context_for({}, ingest=ingest)
        server = web.make_server("127.0.0.1", 0, context)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.servers.append((server, thread))
        return server.server_address[1]

    # -- helpers ------------------------------------------------------------ #

    def request(self, method, path, headers=None, body=b"", length="auto",
                port=None):
        """(status, headers, body) for one request over a fresh loopback socket."""
        port = self.port if port is None else port
        if isinstance(body, str):
            body = body.encode("utf-8")
        head = ["%s %s HTTP/1.1" % (method, path),
                "Host: 127.0.0.1:%d" % port, "Connection: close"]
        for name, value in (headers or {}).items():
            head.append("%s: %s" % (name, value))
        if length == "auto":
            if body:
                head.append("Content-Length: %d" % len(body))
        elif length is not None:
            head.append("Content-Length: %d" % length)
        raw = ("\r\n".join(head) + "\r\n\r\n").encode("latin-1") + body
        with socket.create_connection(("127.0.0.1", port), timeout=30) as sock:
            sock.sendall(raw)
            chunks = []
            while True:
                piece = sock.recv(65536)
                if not piece:
                    break
                chunks.append(piece)
        head_bytes, _, payload = b"".join(chunks).partition(b"\r\n\r\n")
        lines = head_bytes.decode("latin-1").split("\r\n")
        status = int(lines[0].split()[1])
        found = {}
        for line in lines[1:]:
            if ":" in line:
                name, _, value = line.partition(":")
                found[name.strip().lower()] = value.strip()
        return status, found, payload

    def authorized(self, extra=None):
        """The two headers every accepted request carries."""
        headers = {"X-Harness-Token": self.TOKEN, "Content-Type": "application/json"}
        headers.update(extra or {})
        return headers

    def post(self, path, body, headers=None, **kwargs):
        headers = self.authorized(headers)
        if not isinstance(body, str):
            body = json.dumps(body)
        return self.request("POST", path, headers, body, **kwargs)

    def sql(self, query, params=()):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in conn.execute(query, params).fetchall()]
        finally:
            conn.close()

    def count(self, table):
        return self.sql("SELECT COUNT(*) AS n FROM %s" % table)[0]["n"]

    def snapshot(self, pushed_at="2026-12-02T09:15:00Z", dispatch_id=None,
                 handle="t-17"):
        terminal = {"handle": handle, "title": "backend · harness-dashboard/dd-2-1",
                    "status": "running", "lastOutputAt": "2026-12-02T09:14:31Z"}
        if dispatch_id is not None:
            terminal["dispatchId"] = dispatch_id
        return {"pushedAt": pushed_at, "source": "harness-watchdog",
                "terminals": [terminal]}

    @staticmethod
    def batch(ids=("evt-1", "evt-2")):
        return {"source": "harness-watchdog",
                "events": [{"id": event_id, "kind": "killed",
                            "at": "2026-12-02T09:15:00Z",
                            "payload": {"kind": event_id}} for event_id in ids]}

    # -- the write that works ----------------------------------------------- #

    def test_a_valid_snapshot_is_accepted_and_stored(self):
        """202 with the echo, and the row in the journal the first push created."""
        self.assertFalse(os.path.exists(self.db), "the store starts absent")
        status, _headers, payload = self.post("/api/ingest/presence", self.snapshot())
        self.assertEqual(status, 202, payload)
        self.assertEqual(json.loads(payload), {"accepted": 1,
                                               "pushedAt": "2026-12-02T09:15:00Z"})
        self.assertTrue(os.path.exists(self.db), "the first push creates the store")
        rows = self.sql("SELECT * FROM presence")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["handle"], rows[0]["title"], rows[0]["source"]),
                         ("t-17", "backend · harness-dashboard/dd-2-1",
                          "harness-watchdog"))
        self.assertEqual(rows[0]["dispatch_known"], 0)
        self.assertEqual(rows[0]["received_at"], "2026-12-02T09:15:00.000000Z")

    def test_the_same_snapshot_again_is_stale_and_writes_nothing(self):
        """409 `{"stale": true}`, and not one column of the stored row moves."""
        self.assertEqual(self.post("/api/ingest/presence", self.snapshot())[0], 202)
        before = self.sql("SELECT * FROM presence")
        status, _headers, payload = self.post("/api/ingest/presence", self.snapshot())
        self.assertEqual(status, 409, payload)
        self.assertEqual(json.loads(payload), {"stale": True})
        self.assertEqual(self.sql("SELECT * FROM presence"), before)

    def test_a_batch_sent_twice_is_one_row_per_event(self):
        """`accepted`/`duplicate` count the batch, and the journal holds one row each."""
        first = self.post("/api/ingest/events", self.batch())
        self.assertEqual(first[0], 202, first[2])
        self.assertEqual(json.loads(first[2]),
                         {"accepted": 2, "duplicate": 0, "cursor": "evt-2"})
        second = self.post("/api/ingest/events", self.batch())
        self.assertEqual(second[0], 202, second[2])
        self.assertEqual(json.loads(second[2]),
                         {"accepted": 0, "duplicate": 2, "cursor": "evt-2"})
        self.assertEqual(self.count("events"), 2)
        self.assertEqual([row["external_id"] for row in
                          self.sql("SELECT external_id FROM events ORDER BY id")],
                         ["evt-1", "evt-2"])

    def test_the_event_key_keeps_its_type_and_the_sender_id_is_unique(self):
        """`events.id` stays the journal's integer; `external_id` carries the index."""
        self.assertEqual(self.post("/api/ingest/events", self.batch())[0], 202)
        types = {row["name"]: row["type"] for row in
                 self.sql("PRAGMA table_info(events)")}
        self.assertEqual(types["id"], "INTEGER")
        self.assertEqual(types["external_id"], "TEXT")
        index = self.sql("PRAGMA index_list(events)")
        unique = {row["name"] for row in index if row["unique"]}
        self.assertIn("events_external", unique)

    def test_a_dispatch_outside_the_journal_is_accepted_as_unknown(self):
        """202 and `dispatchKnown: false`: the sender's id is not trusted as a link."""
        self.assertEqual(self.post("/api/ingest/presence", self.snapshot())[0], 202)
        status, _headers, payload = self.post("/api/ingest/presence", self.snapshot(
            pushed_at="2026-12-02T09:16:00Z", dispatch_id="d-outside-the-journal"))
        self.assertEqual(status, 202, payload)
        row = self.sql("SELECT * FROM presence")[0]
        self.assertEqual(row["dispatch_known"], 0)
        self.assertEqual(row["dispatch_id"], "d-outside-the-journal")
        self.assertEqual(self.count("dispatches"), 0, "no dispatch row was invented")

    def test_a_dispatch_inside_the_journal_and_the_title_is_known(self):
        """The only rule: the id is in the title and the journal has the row."""
        self.assertEqual(self.post("/api/ingest/presence", self.snapshot())[0], 202)
        conn = sqlite3.connect(self.db)
        try:
            conn.execute("INSERT INTO dispatches (id, task_key, updated_at)"
                         " VALUES ('dd-2-1', 'demo/dd-2-1', '2026-12-02T00:00:00Z')")
            conn.commit()
        finally:
            conn.close()
        status, _headers, payload = self.post("/api/ingest/presence", self.snapshot(
            pushed_at="2026-12-02T09:16:00Z", dispatch_id="dd-2-1"))
        self.assertEqual(status, 202, payload)
        self.assertEqual(self.sql("SELECT dispatch_known FROM presence")[0]
                         ["dispatch_known"], 1)

    # -- the negative cases -------------------------------------------------- #

    def test_missing_token_is_401_and_writes_nothing(self):
        headers = {"Content-Type": "application/json"}
        status, _headers, payload = self.request(
            "POST", "/api/ingest/presence", headers, json.dumps(self.snapshot()))
        self.assertEqual(status, 401, payload)
        self.assertEqual(json.loads(payload), {"error": "unauthorized"})
        self.assertFalse(os.path.exists(self.db), "an unauthorized push wrote a file")

    def test_a_foreign_token_is_401(self):
        status, _headers, payload = self.post(
            "/api/ingest/presence", self.snapshot(),
            headers={"X-Harness-Token": self.TOKEN + "-other"})
        self.assertEqual(status, 401, payload)
        self.assertFalse(os.path.exists(self.db))

    def test_a_body_over_the_limit_is_413_and_writes_nothing(self):
        """The limit is judged on the header: no body is read, no row lands."""
        headers = self.authorized()
        status, _headers, payload = self.request(
            "POST", "/api/ingest/presence", headers, body=b"", length=2000)
        self.assertEqual(status, 413, payload)
        self.assertEqual(json.loads(payload), {"error": "body too large"})
        self.assertFalse(os.path.exists(self.db))

    def test_a_post_without_content_length_is_411(self):
        status, _headers, payload = self.request(
            "POST", "/api/ingest/events", self.authorized(), body=b"", length=None)
        self.assertEqual(status, 411, payload)
        self.assertFalse(os.path.exists(self.db))

    def test_get_on_presence_is_405_with_allow(self):
        status, headers, payload = self.request(
            "GET", "/api/ingest/presence", {"X-Harness-Token": self.TOKEN})
        self.assertEqual(status, 405, payload)
        self.assertEqual(headers.get("allow"), "POST")

    def test_ingest_off_is_404_on_all_three_routes(self):
        port = self.serve(web.IngestConfig(db_path=self.db))
        for method, path in (("POST", "/api/ingest/presence"),
                             ("POST", "/api/ingest/events"),
                             ("GET", "/api/ingest/queries/sessions")):
            with self.subTest(path=path):
                status, _headers, payload = self.request(
                    method, path, {"X-Harness-Token": self.TOKEN}, port=port)
                self.assertEqual(status, 404, payload)
        self.assertFalse(os.path.exists(self.db))

    def test_non_json_is_400(self):
        status, _headers, payload = self.request(
            "POST", "/api/ingest/presence", self.authorized(), "not json")
        self.assertEqual(status, 400, payload)
        self.assertIn("JSON", json.loads(payload)["error"])
        self.assertFalse(os.path.exists(self.db))

    def test_an_unavailable_store_is_503_not_500(self):
        """A directory where the file should be: "retry later", never "my fault"."""
        port = self.serve(web.IngestConfig(token=self.TOKEN, db_path=self.dir))
        status, _headers, payload = self.request(
            "POST", "/api/ingest/presence", self.authorized(),
            json.dumps(self.snapshot()), port=port)
        self.assertEqual(status, 503, payload)
        self.assertEqual(json.loads(payload), {"error": "store unavailable"})
        read, _headers, read_payload = self.request(
            "GET", "/api/ingest/queries/sessions", {"X-Harness-Token": self.TOKEN},
            port=port)
        self.assertEqual(read, 503, read_payload)

    def test_the_token_never_appears_in_a_response_body(self):
        """Every answer this channel can give is free of the secret (R4.5)."""
        bodies = [self.post("/api/ingest/presence", self.snapshot())[2],
                  self.post("/api/ingest/presence", self.snapshot())[2],
                  self.request("POST", "/api/ingest/presence",
                               {"Content-Type": "application/json"},
                               json.dumps(self.snapshot()))[2],
                  self.request("POST", "/api/ingest/presence", self.authorized(),
                               "not json")[2],
                  self.request("GET", "/api/ingest/presence",
                               {"X-Harness-Token": self.TOKEN})[2]]
        for body in bodies:
            self.assertNotIn(self.TOKEN.encode("utf-8"), body, body)

    # -- the one read -------------------------------------------------------- #

    def test_sessions_reads_the_journal_by_dispatch(self):
        """200 with `{dispatchId, turns, tokens}`, filtered by the query string."""
        self.assertEqual(self.post("/api/ingest/presence", self.snapshot())[0], 202)
        conn = sqlite3.connect(self.db)
        try:
            conn.execute("INSERT INTO sessions (id, runtime, session_id, origin,"
                         " capability, dispatch_id, turns, tokens_in, tokens_out,"
                         " updated_at) VALUES ('opencode:ses_1', 'opencode',"
                         " 'ses_1', 'dispatch', 'direct', 'dd-2-1', 41, 800000,"
                         " 12034, '2026-12-02T00:00:00Z')")
            conn.execute("INSERT INTO sessions (id, runtime, session_id, origin,"
                         " capability, dispatch_id, turns, tokens_in, tokens_out,"
                         " updated_at) VALUES ('opencode:ses_2', 'opencode',"
                         " 'ses_2', 'dispatch', 'direct', 'dd-9-9', 3, NULL,"
                         " NULL, '2026-12-02T00:00:00Z')")
            conn.commit()
        finally:
            conn.close()
        status, _headers, payload = self.request(
            "GET", "/api/ingest/queries/sessions?dispatchId=dd-2-1",
            {"X-Harness-Token": self.TOKEN})
        self.assertEqual(status, 200, payload)
        self.assertEqual(json.loads(payload),
                         {"sessions": [{"dispatchId": "dd-2-1", "turns": 41,
                                        "tokens": 812034}]})
        _status, _headers, everything = self.request(
            "GET", "/api/ingest/queries/sessions", {"X-Harness-Token": self.TOKEN})
        self.assertEqual(len(json.loads(everything)["sessions"]), 2)
        self.assertIsNone(json.loads(everything)["sessions"][1]["tokens"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

