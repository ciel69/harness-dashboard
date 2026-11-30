#!/usr/bin/env python3
"""Owner test for `agents.presence`: `views/presence.py` + its collector.

`.opencode/specs/agents-live/tasks.md` task 1 (wave 0):

    py -3 tests/test_views_presence.py

One test per behaviour the spec names for this block:

1. **the boundary** - a session nine minutes old is active, eleven minutes old
   is idle, and the age is printed exactly (requirements 2.2, 2.3);
2. **a subagent is its own row** - a non-empty `parent_session_id` marks it and
   carries the parent (2.4);
3. **the catalog row** - an empty `repo` prints `(catalog)` (5.2);
4. **no stamp, no age** - `ageMinutes: null`, `active: false`, sorted last, and
   a stamp ahead of `now` is a dash too, never "-5 минут" (design, error table);
5. **the matrix is one pass** - every session appears in exactly one cell and
   `live` counts the active rows (5.1, 5.3);
6. **a stable order** - the same sessions in another input order print the same
   list: age, then agent, then the session id (2.7);
7. **an empty journal is an empty block**, not an exception (design, error
   table);
8. **`liveness` is the journal's fact** - printed as-is and never allowed to
   move `active` (2.6);
9. **the descriptor** - `carries=("summary.presence",)`,
   `needs=("journalSessions",)`, `clock="minute"`, not slow, not inline (7.1);
10. **the collector builds from the journal read its descriptor names** - the
    guarded read of `journalSessions` reaches `sessions`, and the age, the
    liveness and the project survive it (`7.1`).

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app.blocks import registry  # noqa: E402
from harness.app.blocks.descriptor import BlockContext  # noqa: E402
from harness.app.blocks.guarded import GuardedReads  # noqa: E402
from harness.app.blocks.reads import Reads  # noqa: E402
from harness.config import resolve_paths  # noqa: E402
from harness.journal_writer import schema  # noqa: E402
from harness.views import presence  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
BLOCK_ID = "agents.presence"
STATE_DIR = ROOT / "tests" / "fixtures" / "state-dir"
EVALS = STATE_DIR / "harness-evals.jsonl"


def session(session_id, minutes_ago=None, **fields):
    """One journal `sessions` row: an id, an age in minutes, and its columns."""
    row = {"id": session_id, "session_id": "ses_" + session_id,
           "agent": "backend", "role": "backend", "runtime": "opencode",
           "models_json": '["deepseek-v4.1-flash"]', "repo": "harness-dashboard",
           "spec": "agents-live", "task_key": None, "last_event_at": None,
           "liveness": "live", "parent_session_id": None}
    if minutes_ago is not None:
        stamp = NOW - dt.timedelta(minutes=minutes_ago)
        row["last_event_at"] = stamp.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    row.update(fields)
    return row


def build(rows):
    return presence.build_block(rows, NOW)


class BoundaryTests(unittest.TestCase):
    """1. `active` is exactly `ageMinutes <= thresholdMinutes`, age printed."""

    def test_nine_minutes_is_active_and_eleven_is_idle(self):
        block = build([session("young", 9), session("old", 11)])
        self.assertEqual(len(block["rows"]), 2)
        young, old = block["rows"][0], block["rows"][1]
        self.assertEqual(block["thresholdMinutes"], 10)
        self.assertEqual(young["ageMinutes"], 9)
        self.assertTrue(young["active"])
        self.assertEqual(old["ageMinutes"], 11)
        self.assertFalse(old["active"])

    def test_ten_minutes_is_still_active(self):
        block = build([session("edge", 10)])
        self.assertEqual(block["rows"][0]["ageMinutes"], 10)
        self.assertTrue(block["rows"][0]["active"], "the threshold is inclusive")

    def test_an_idle_session_stays_in_the_list(self):
        block = build([session("idle", 40)])
        self.assertEqual(len(block["rows"]), 1, "an idle session vanished")


class SubagentTests(unittest.TestCase):
    """2. A subagent is its own row, marked, with its parent."""

    def test_a_subagent_is_marked_and_carries_its_parent(self):
        block = build([session("parent", 2),
                       session("child", 3, parent_session_id="ses_parent")])
        child = next(row for row in block["rows"] if row["subagent"])
        self.assertEqual(child["parentSessionId"], "ses_parent")
        parent = next(row for row in block["rows"] if not row["subagent"])
        self.assertIsNone(parent["parentSessionId"])
        self.assertEqual(len(block["rows"]), 2, "the subagent was folded into its parent")


class CatalogTests(unittest.TestCase):
    """3. A session outside every project prints the catalog label."""

    def test_an_empty_repo_is_the_catalog_line(self):
        block = build([session("catalog", 1, repo=None)])
        self.assertEqual(block["rows"][0]["repo"], presence.CATALOG_LABEL)
        self.assertEqual(block["matrix"][0]["repo"], presence.CATALOG_LABEL)


class NullIdentityTests(unittest.TestCase):
    """3b. A session with no `agent`/`role` keeps a null identity, not a probe."""

    def test_a_row_without_agent_or_role_keeps_null_identity(self):
        # The implementation prints `_text(None)` as `None` for both columns and
        # still counts the row in its own `("", repo)` cell (agent `None`); a
        # row is never dropped or relabelled for lacking an identity.
        block = build([session("ghost", 3, agent=None, role=None)])
        self.assertEqual(len(block["rows"]), 1, "an identity-less session vanished")
        row = block["rows"][0]
        self.assertIsNone(row["agent"])
        self.assertIsNone(row["role"])
        self.assertEqual(row["ageMinutes"], 3)
        self.assertTrue(row["active"])
        self.assertIn({"agent": None, "repo": "harness-dashboard",
                       "sessions": 1, "live": 1}, block["matrix"])


class MissingStampTests(unittest.TestCase):
    """4. No stamp means no age: a dash, inactive, last in the list."""

    def test_a_row_without_a_stamp_has_no_age_and_is_last(self):
        block = build([session("unknown"), session("fresh", 4)])
        self.assertEqual(block["rows"][0]["ageMinutes"], 4)
        last = block["rows"][1]
        self.assertIsNone(last["ageMinutes"])
        self.assertFalse(last["active"])

    def test_a_stamp_ahead_of_now_is_a_dash_not_a_negative_age(self):
        block = build([session("future", -5)])
        self.assertIsNone(block["rows"][0]["ageMinutes"])
        self.assertFalse(block["rows"][0]["active"])


class MatrixTests(unittest.TestCase):
    """5. The matrix is built from the same rows and counts them all."""

    def test_the_matrix_and_the_rows_are_one_pass(self):
        # One cell holds both an active and an idle row, so a mis-wired `live`
        # (counting every row, or none) cannot pass: `sessions` and `live` differ.
        rows = [session("a", 2), session("b", 30),
                session("c", 30, agent="architect"), session("d", 6, repo=None)]
        block = build(rows)
        self.assertEqual(sum(cell["sessions"] for cell in block["matrix"]),
                         len(block["rows"]))
        self.assertEqual(sum(cell["live"] for cell in block["matrix"]),
                         len([row for row in block["rows"] if row["active"]]))
        self.assertEqual(block["matrix"], [
            {"agent": "architect", "repo": "harness-dashboard",
             "sessions": 1, "live": 0},
            {"agent": "backend", "repo": presence.CATALOG_LABEL,
             "sessions": 1, "live": 1},
            {"agent": "backend", "repo": "harness-dashboard",
             "sessions": 2, "live": 1},
        ], "a cell counted the wrong live rows")


class OrderTests(unittest.TestCase):
    """6. A determinate order: age, then agent, then the session id."""

    def test_a_shuffled_input_prints_the_same_order(self):
        rows = [session("c", 3), session("a", 1), session("b", 3, agent="ui-polisher"),
                session("d", 3, agent="aaa")]
        self.assertEqual(build(rows)["rows"], build(list(reversed(rows)))["rows"])
        ids = [row["agent"] for row in build(rows)["rows"]]
        self.assertEqual(ids, ["backend", "aaa", "backend", "ui-polisher"])

    def test_rows_tied_on_age_and_agent_are_ordered_by_id(self):
        # R1.6's third key: these two rows share age and agent and differ only in
        # `id` ("a" < "b"). `spec` is printed but not sorted on, so it keeps the
        # rows distinguishable in the output; dropping or inverting the `id` key
        # reorders them (the build is otherwise stable on input order).
        rows = [session("b", 5, spec="second"), session("a", 5, spec="first")]
        block = build(rows)
        self.assertEqual([row["spec"] for row in block["rows"]],
                         ["first", "second"])
        self.assertEqual(build(list(reversed(rows)))["rows"], block["rows"])


class EmptyTests(unittest.TestCase):
    """7. An empty journal is an empty block."""

    def test_no_sessions_is_an_empty_block(self):
        block = build([])
        self.assertEqual(block, {"thresholdMinutes": 10, "rows": [], "matrix": []})


class LivenessTests(unittest.TestCase):
    """8. `liveness` is the journal's fact, printed as-is."""

    def test_liveness_is_printed_and_never_moves_active(self):
        block = build([session("stale", 40, liveness="live")])
        row = block["rows"][0]
        self.assertEqual(row["liveness"], "live")
        self.assertFalse(row["active"], "liveness decided active")


class DescriptorTests(unittest.TestCase):
    """9. The block's registration contract."""

    def test_the_registry_carries_the_block_and_its_contract(self):
        block = registry.get(BLOCK_ID)
        self.assertIsNotNone(block, "agents.presence is not registered")
        self.assertEqual(block.carries, ("summary.presence",))
        self.assertEqual(block.needs, ("journalSessions",))
        self.assertEqual(block.clock, "minute")
        self.assertFalse(block.slow)
        self.assertFalse(block.inline)
        self.assertFalse(block.warm)


class CollectorTests(unittest.TestCase):
    """10. The collector builds the block from the journal read its descriptor names."""

    def test_the_collector_builds_the_section_from_the_fixture(self):
        paths = resolve_paths(str(STATE_DIR), str(EVALS), None)
        reads = Reads(paths, clock=lambda: NOW)
        block = registry.get(BLOCK_ID)
        context = BlockContext(reads=GuardedReads(reads, block.needs), now=reads.now(),
                               paths=paths, allow_run=False)
        result = block.collector(context)
        section = result.data["summary"]["presence"]
        self.assertEqual(section["thresholdMinutes"], 10)
        self.assertIsInstance(section["rows"], list)
        self.assertIsInstance(section["matrix"], list)
        self.assertIsInstance(result.warnings, tuple)

    def test_the_age_and_the_project_come_through_the_declared_read(self):
        """`needs` names `journalSessions`, so that read is the one that must carry
        `last_event_at`, `liveness` and `repo`: a collector pointed at another
        label raises `UndeclaredRead`, and a projection without those columns
        prints a row with no age."""
        holder = tempfile.TemporaryDirectory(prefix="presence-collector-")
        self.addCleanup(holder.cleanup)
        db = os.path.join(holder.name, "harness.db")
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        try:
            schema.ensure_schema(conn)
            conn.execute(
                "INSERT INTO sessions (id, runtime, session_id, origin, agent, role,"
                " repo, liveness, last_event_at, capability, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ("opencode:ses_a", "opencode", "ses_a", "dispatch", "backend", "backend",
                 "harness-dashboard", "live", "2026-11-20T11:55:00Z", "transcript",
                 "2026-11-20T11:55:00Z"))
            conn.commit()
        finally:
            conn.close()
        reads = Reads({"db": db}, clock=lambda: NOW)
        block = registry.get(BLOCK_ID)
        context = BlockContext(reads=GuardedReads(reads, block.needs), now=reads.now(),
                               paths=reads.resolved_paths(), allow_run=False)
        row = block.collector(context).data["summary"]["presence"]["rows"][0]
        self.assertEqual(row["ageMinutes"], 5)
        self.assertTrue(row["active"])
        self.assertEqual(row["repo"], "harness-dashboard")
        self.assertEqual(row["liveness"], "live")


if __name__ == "__main__":
    unittest.main(verbosity=2)
