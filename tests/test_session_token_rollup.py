#!/usr/bin/env python3
"""Owner test for the session token rollup (`.opencode/specs/token-rollup`).

Task 2 of that spec: the six required behaviours R1-R6, one test each.

    py -3 tests/test_session_token_rollup.py

The contract is one statement (`backfill.rollup_tokens`): the five token columns
of a `sessions` row become the `SUM` of the same column over that session's
`kind='turn'` spans, a replacement and never an increment. What the cases pin:

* R1 - the five columns equal the sums over the `turn` spans; a `tool` and an
  `interaction` span with large numbers do not enter them;
* R5 - three turns rolled up, then two more, is the sum of five; rewriting the
  same `span_id`s leaves that sum where it was;
* R3 - two rollups in a row are byte-identical (only `updated_at` may move), a
  corrected span gives the new sum rather than old-plus-new, and a session whose
  columns were nulled by hand gets the correct sum back - the value never
  depends on how many times it was called;
* R4 - a session with no `turn` span is not touched, and a column whose turn
  spans are all NULL stays NULL rather than becoming `0`;
* R2.3 - a real live pass (`telemetry.ingest.ingest` with the shipped
  `ingest_target`) fills the session row, so the `journal.rollup` call really
  sits in `_pass`, and reports `rolledUp` as the number of rows it changed;
* R6.4 - `cmd_backfill --dry-run` over a journal that already holds spans plans
  and returns without calling `apply_plan`, so no token column moves.

Everything runs on throwaway SQLite files in a temp directory: a real
`harness.db` built by the writer's own `ingest_target` and, for the live pass,
the minimal `session_v2` / `session_message` store `test_ingest.py` uses.
Nothing here reads the owner's store or journal. Stdlib only, no network.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.journal_writer import backfill, commands, ingest_target  # noqa: E402
from harness.sources import runtimes  # noqa: E402
from harness.sources import sessions as sessions_module  # noqa: E402
from harness.telemetry.ingest import ingest  # noqa: E402

# The five columns the rollup owns, in the order every assertion reads them.
COLUMNS = ("tokens_in", "tokens_out", "cache_read", "cache_write", "reasoning_tokens")

# A fixed clock well after every fixture stamp (the `...%fZ` shape the journal
# uses), so the live pass's reconcile parses it and nothing depends on today.
NOW = "2026-12-03T12:00:00.000000Z"


def _ms(stamp):
    """An ISO stamp as epoch milliseconds (the store's own unit)."""
    return int(dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() * 1000)


def _journal(directory):
    """A real, empty `harness.db` built by the writer (`test_ingest._make_journal`)."""
    path = os.path.join(directory, "harness.db")
    problems = []
    conn = ingest_target.connect(path, problems)
    assert conn is not None and not problems, problems
    ingest_target.close(conn)
    return path


def _make_store(directory, sessions=()):
    """A minimal `session_v2` + `session_message` store holding `sessions`.

    Each entry is `(session_id, started_iso, last_event_iso, turns)` and each
    turn is the `tokens` block of its own `assistant` message - the counters the
    OpenCode adapter turns into one `turn` span apiece. The shape is
    `test_ingest._make_store`'s, with two differences: that one folds tool parts
    into a single message and no numbers, this one writes one message per turn
    with numbers and no tools, and the messages carry their own `id`, because the
    adapter's `span_id` is built from it - a NULL id would make every turn of a
    session one span.
    """
    path = os.path.join(directory, "opencode.db")
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, parent_id TEXT,"
        " title TEXT, model TEXT, time_created INTEGER, time_updated INTEGER,"
        " time_archived INTEGER, idle_outcome TEXT);"
        "CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, type TEXT,"
        " time_created INTEGER, data TEXT);")
    for session_id, started, last, turns in sessions:
        conn.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?)",
                     (session_id, "E:/my-projects/demo", None, "purpose " + session_id,
                      None, _ms(started), _ms(last), None, None))
        for index, tokens in enumerate(turns):
            moment = _ms(last) + index
            conn.execute("INSERT INTO session_message VALUES (?,?,?,?,?)",
                         ("msg_%s_%d" % (session_id, index), session_id, "assistant",
                          moment,
                          json.dumps({"model": {"id": "m1"},
                                      "time": {"created": moment, "completed": moment + 1},
                                      "tokens": tokens, "content": []})))
    conn.commit()
    conn.close()
    return path


def _session(journal_path, session_id):
    """The five token columns of one session row, in `COLUMNS` order."""
    conn = sqlite3.connect(journal_path)
    try:
        return conn.execute(
            "SELECT %s FROM sessions WHERE id = ?" % ", ".join(COLUMNS),
            (session_id,)).fetchone()
    finally:
        conn.close()


def _put_spans(conn, session_id, spans):
    """Plant or rewrite spans by their own `span_id`, the way `_write_one` does.

    `spans` entries are `(span_id, kind, (tokens_in, tokens_out, cache_read,
    cache_write, reasoning_tokens))`; a `None` is a NULL column, which is the
    "nothing recorded" case R4 distinguishes from `0`. `INSERT OR REPLACE` on the
    primary key is what makes rewriting the same ids one row, not two.
    """
    conn.executemany(
        "INSERT OR REPLACE INTO spans (span_id, session_id, kind, capability,"
        " updated_at, tokens_in, tokens_out, cache_read, cache_write,"
        " reasoning_tokens) VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(span_id, session_id, kind, "transcript", NOW) + tuple(values)
         for span_id, kind, values in spans])


def _seeded_session(journal_path, session_id, spans):
    """One `sessions` row plus its spans, planted straight in before the rollup."""
    conn = sqlite3.connect(journal_path)
    try:
        conn.execute(
            "INSERT INTO sessions (id, runtime, session_id, origin, capability,"
            " updated_at) VALUES (?,?,?,?,?,?)",
            (session_id, "opencode", session_id.split(":")[-1], "dispatch",
             "transcript", NOW))
        _put_spans(conn, session_id, spans)
        conn.commit()
    finally:
        conn.close()


def _append_spans(journal_path, session_id, spans):
    """A later batch of spans for a session already in the journal (R5)."""
    conn = sqlite3.connect(journal_path)
    try:
        _put_spans(conn, session_id, spans)
        conn.commit()
    finally:
        conn.close()


def _set_span(journal_path, span_id, values):
    """Correct one span's counters in place (R3.3)."""
    conn = sqlite3.connect(journal_path)
    try:
        conn.execute("UPDATE spans SET %s WHERE span_id = ?"
                     % ", ".join("%s = ?" % column for column in COLUMNS),
                     tuple(values) + (span_id,))
        conn.commit()
    finally:
        conn.close()


def _set_session_tokens(journal_path, session_id, values):
    """Overwrite (or null) the five columns the way a broken history left them."""
    conn = sqlite3.connect(journal_path)
    try:
        conn.execute("UPDATE sessions SET %s WHERE id = ?"
                     % ", ".join("%s = ?" % column for column in COLUMNS),
                     tuple(values) + (session_id,))
        conn.commit()
    finally:
        conn.close()


def _rollup(journal_path, session_ids=None):
    """One `backfill.rollup_tokens` through the journal's own connection."""
    problems = []
    conn = ingest_target.connect(journal_path, problems)
    assert conn is not None and not problems, problems
    try:
        return backfill.rollup_tokens(conn, session_ids)
    finally:
        ingest_target.close(conn)


class SessionTokenRollupTests(unittest.TestCase):
    """One temp directory per test; the store and the journal are its only files."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-rollup-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_each_column_is_the_sum_of_the_turn_spans_only(self):
        """R1: five columns = the `SUM` over `turn` spans; tool/interaction stay out."""
        journal = _journal(self.tmp)
        _seeded_session(journal, "opencode:ses_a", [
            ("turn-1", "turn", (100, 40, 200, 10, 5)),
            ("turn-2", "turn", (20, 8, 30, 2, 1)),
            ("turn-3", "turn", (3, 2, 4, None, None)),
            ("tool-1", "tool", (9999, 9999, 9999, 9999, 9999)),
            ("interaction-1", "interaction", (9999, 9999, 9999, 9999, 9999)),
        ])

        self.assertEqual(_rollup(journal), 1)
        # `cache_write`/`reasoning_tokens` are 12 and 6: a NULL turn is skipped by
        # `SUM`, not counted as zero, and the 9999s never came in.
        self.assertEqual(_session(journal, "opencode:ses_a"), (123, 50, 234, 12, 6))

    def test_two_batches_add_up_and_a_rewrite_does_not_double(self):
        """R5: three turns then two is the sum of five; same ids rewrite one row."""
        journal = _journal(self.tmp)
        _seeded_session(journal, "opencode:ses_a", [
            ("turn-1", "turn", (10, 1, 100, 1, 2)),
            ("turn-2", "turn", (20, 2, 200, 2, 3)),
            ("turn-3", "turn", (30, 3, 300, 3, 4)),
        ])
        self.assertEqual(_rollup(journal), 1)

        _append_spans(journal, "opencode:ses_a", [
            ("turn-4", "turn", (40, 4, 400, 4, 5)),
            ("turn-5", "turn", (50, 5, 500, 5, 6)),
        ])
        self.assertEqual(_rollup(journal), 1)
        self.assertEqual(_session(journal, "opencode:ses_a"), (150, 15, 1500, 15, 20))

        # R5.2: the same `span_id`s written again are the same five rows.
        _append_spans(journal, "opencode:ses_a", [
            ("turn-1", "turn", (10, 1, 100, 1, 2)),
            ("turn-2", "turn", (20, 2, 200, 2, 3)),
        ])
        self.assertEqual(_rollup(journal), 1)
        self.assertEqual(_session(journal, "opencode:ses_a"), (150, 15, 1500, 15, 20))

    def test_a_repeat_replaces_the_value_and_ignores_call_history(self):
        """R3: an idempotent replacement, a corrected sum, and a value not memory."""
        journal = _journal(self.tmp)
        _seeded_session(journal, "opencode:ses_a", [
            ("turn-1", "turn", (10, 1, 100, 1, 2)),
            ("turn-2", "turn", (20, 2, 200, 2, 3)),
        ])
        self.assertEqual(_rollup(journal), 1)
        first = _session(journal, "opencode:ses_a")
        self.assertEqual(first, (30, 3, 300, 3, 5))

        # R3.2: a second call without new spans writes the same five columns.
        self.assertEqual(_rollup(journal), 1)
        self.assertEqual(_session(journal, "opencode:ses_a"), first)

        # R3.3: a corrected span gives the new sum, never the old one plus it.
        _set_span(journal, "turn-1", (1000, 1, 100, 1, 2))
        self.assertEqual(_rollup(journal), 1)
        self.assertEqual(_session(journal, "opencode:ses_a"), (1020, 3, 300, 3, 5))

        # R3.4: nulled by hand, the next rollup restores the correct sum.
        _set_session_tokens(journal, "opencode:ses_a", (None,) * 5)
        self.assertEqual(_session(journal, "opencode:ses_a"), (None,) * 5)
        self.assertEqual(_rollup(journal), 1)
        self.assertEqual(_session(journal, "opencode:ses_a"), (1020, 3, 300, 3, 5))

    def test_a_session_without_turns_and_an_all_null_turn_stay_null(self):
        """R4: no `turn` span means no touch; an all-NULL turn means NULL, not 0."""
        journal = _journal(self.tmp)
        # R4.1: a session that owns only a `tool` span is left alone - it is not
        # even counted as changed.
        _seeded_session(journal, "opencode:ses_none", [
            ("tool-1", "tool", (9, 9, 9, 9, 9)),
        ])
        # R4.2: one turn span, every counter NULL -> the five columns stay NULL.
        _seeded_session(journal, "opencode:ses_null", [
            ("turn-1", "turn", (None, None, None, None, None)),
        ])

        self.assertEqual(_rollup(journal), 1, "only the session with a turn is rewritten")
        self.assertEqual(_session(journal, "opencode:ses_none"), (None,) * 5)
        self.assertEqual(_session(journal, "opencode:ses_null"), (None,) * 5)

    def test_the_live_pass_fills_the_session_row_and_counts_the_rollup(self):
        """R2.3: `_pass` calls the rollup; without that call this case goes red."""
        store = _make_store(self.tmp, [
            ("ses_a", "2026-12-03T10:00:00Z", "2026-12-03T10:30:00Z", [
                {"input": 100, "output": 40,
                 "cache": {"read": 200, "write": 10}, "reasoning": 5},
                {"input": 20, "output": 8,
                 "cache": {"read": 30, "write": 2}, "reasoning": 1},
            ]),
        ])
        journal = _journal(self.tmp)

        summary = ingest(journal, now=NOW, journal=ingest_target,
                         reader=sessions_module, registry=runtimes.REGISTRY,
                         store=store)

        self.assertEqual(summary["problems"], [])
        self.assertEqual(summary["sessions"], 1)
        self.assertEqual(summary["spans"], 2, "one turn span per assistant message")
        # The row moved because the pass rolled up the two turn spans it wrote.
        self.assertEqual(_session(journal, "opencode:ses_a"), (120, 48, 230, 12, 6))
        self.assertIsInstance(summary["rolledUp"], int)
        self.assertEqual(summary["rolledUp"], 1, "one session row was rewritten")

    def test_a_dry_run_backfill_plans_and_never_touches_a_token_column(self):
        """R6.4: the dry run returns a plan and never reaches `apply_plan`."""
        journal = _journal(self.tmp)
        _seeded_session(journal, "opencode:ses_a", [
            ("turn-1", "turn", (10, 1, 100, 1, 2)),
            ("turn-2", "turn", (20, 2, 200, 2, 3)),
        ])
        # Stored numbers deliberately wrong, so a rollup that ran would show.
        _set_session_tokens(journal, "opencode:ses_a", (999, 999, 999, 999, 999))
        ledger = os.path.join(self.tmp, "empty-ledger.jsonl")
        with open(ledger, "w", encoding="utf-8"):
            pass
        args = SimpleNamespace(ledger=ledger, overhead=None, state=None, dry_run=True)
        before = _session(journal, "opencode:ses_a")

        problems = []
        conn = ingest_target.connect(journal, problems)
        self.assertEqual(problems, [])
        try:
            # The plan's Kiro half would read the owner's `~/.kiro/sessions`; the
            # subject here is the dry-run branch, and "no Kiro store" is a state
            # the writer already answers with a warning, so the test states it.
            with mock.patch.object(backfill, "_kiro_sessions",
                                   return_value=([], False, None)), \
                    mock.patch.object(commands, "apply_plan") as apply_plan:
                result = commands.cmd_backfill(conn, args)
        finally:
            ingest_target.close(conn)

        self.assertTrue(result["dryRun"])
        self.assertIn("plan", result)
        self.assertEqual(result["plan"], [], "an empty ledger plans no row")
        apply_plan.assert_not_called()
        self.assertEqual(before, (999, 999, 999, 999, 999))
        self.assertEqual(_session(journal, "opencode:ses_a"), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
