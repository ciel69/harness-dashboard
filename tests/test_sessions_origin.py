#!/usr/bin/env python3
"""Owner test for the session fact: one row per session (telemetry-plane 1.1-1.6).

    py -3 tests/test_sessions_origin.py

`.opencode/specs/telemetry-plane/requirements.md` requirement 1: every session
earns an `origin`, a `repo`, a `purpose`, a `models[]` and a `liveness` read from
the store's own idle signals. The reader is `sources/sessions.read_session_facts`
(one row per session) beside the money reader `read_sessions` (one row per
(session, provider)), which this file leaves alone.

Every case is hermetic: the reader is handed a tiny store this file builds in a
temporary directory, so the owner's real 15 GB store is never opened. `NOW` is a
frozen clock, so a `live`/`stale` split is a property of the stamps, not of when
the suite ran.

The marker **configuration** (harness-in-vm 10.3/10.4) is the same subject one
step up: `PROJECT_MARKERS` is built from `HARNESS_PROJECT_MARKERS`, and a source
whose paths do not exist in this environment (the `E:\\...` worktrees a Windows
`orca-orch.json` carries) reports a problem while `/health` and the block socket
keep answering. The last three classes own that half.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib
import io
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import cli, server as web  # noqa: E402
from harness.app.blocks import registry as blocks  # noqa: E402
from harness.app.blocks.descriptor import BlockContext  # noqa: E402
from harness.app.blocks.guarded import GuardedReads  # noqa: E402
from harness.app.blocks.reads import Reads  # noqa: E402
from harness.config import resolve_paths  # noqa: E402
from harness.selftest import sessions as window_guard  # noqa: E402
from harness.sources import sessions as sessions_source  # noqa: E402
from harness.sources.sessions import (  # noqa: E402
    dispatch_of, liveness_of, origin_of, purpose_of, read_session_facts, WINDOW_DAYS)
from harness.domain.money import currency_for_provider  # noqa: E402
from harness.views.sessions import build_sessions_block  # noqa: E402

# The reference clock every `live`/`stale` case is measured against.
NOW = dt.datetime(2026, 11, 22, 12, 0, tzinfo=dt.timezone.utc)
MINUTE = 60 * 1000
DAY = 24 * 60 * MINUTE


def ms(moment):
    """An aware datetime as the store's millisecond stamp."""
    return int(moment.timestamp() * 1000)


# The full live schema of `session_v2` the reader may read; a store missing a
# column is a separate case below, so this one carries every column.
SCHEMA = (
    "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, directory TEXT, parent_id TEXT,"
    " title TEXT, model TEXT, time_created INTEGER, time_updated INTEGER,"
    " time_archived INTEGER, idle_outcome TEXT)",
    "CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, type TEXT,"
    " seq INTEGER, time_created INTEGER, data TEXT)",
)


def make_store(root, sessions, messages=()):
    """Write a store the fact reader can read, from row dicts.

    `sessions` is a list of dicts keyed by the columns above (absent -> NULL);
    `messages` is a list of `(session, type, time_ms, data)`, where `data` is
    dumped as JSON unless it is already a string, which is stored verbatim (a
    bare string, a double-encoded object, a blob that is not JSON).
    """
    path = Path(root) / "opencode.db"
    connection = sqlite3.connect(str(path))
    try:
        for statement in SCHEMA:
            connection.execute(statement)
        columns = ("id", "directory", "parent_id", "title", "model",
                   "time_created", "time_updated", "time_archived", "idle_outcome")
        for row in sessions:
            connection.execute(
                "insert into session_v2 (%s) values (%s)"
                % (", ".join(columns), ", ".join("?" for _ in columns)),
                tuple(row.get(name) for name in columns))
        for index, (session, kind, when, data) in enumerate(messages):
            connection.execute(
                "insert into session_message (id, session_id, type, seq,"
                " time_created, data) values (?, ?, ?, ?, ?, ?)",
                ("msg_%d" % index, session, kind, index, when,
                 data if isinstance(data, str) else json.dumps(data)))
        connection.commit()
    finally:
        connection.close()
    return str(path)


def facts_of(store, now=NOW, window_days=None):
    """The reader's rows, keyed by `session_id`.

    `window_days` is the caller's own choice: `None` (the default here, and the
    reader's) is all time, which is what every case but the window's expects.
    """
    return {row["session_id"]: row
            for row in read_session_facts(store=store, now=now,
                                          window_days=window_days)["sessions"]}


class OriginTests(unittest.TestCase):
    """Requirement 1.1/1.2: an origin for every session, parent -> subagent."""

    def test_every_row_has_one_of_the_five_origins(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "directory": "E:/my-projects/x"}])
            row = facts_of(store)["ses_a"]
        self.assertIn(row["origin"], ("dispatch", "interactive", "automation",
                                      "subagent", "probe"))

    def test_no_parent_and_no_dispatch_is_interactive(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "directory": "E:/my-projects/x",
                                      "time_updated": ms(NOW)}])
            row = facts_of(store)["ses_a"]
        self.assertEqual(row["origin"], "interactive")

    def test_a_parent_makes_it_a_subagent(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "parent_id": "ses_root",
                                      "directory": "E:/my-projects/x"}])
            row = facts_of(store)["ses_a"]
        self.assertEqual(row["origin"], "subagent")
        self.assertEqual(row["parent_session_id"], "ses_root")

    def test_origin_of_is_a_pure_rule(self):
        self.assertEqual(origin_of(None), "interactive")
        self.assertEqual(origin_of("ses_parent"), "subagent")

    def test_a_parent_wins_over_a_dispatch_marker(self):
        """The precedence (tp-10a r3): dispatch id, then parent, then directory.

        A session with both a `parent_id` and a launcher marker in its own
        directory is a **subagent**. A subagent runs in its parent's worktree,
        which carries the parent's marker; inheriting it would report work the
        agent delegated as work the agent did, and `sessions.counted` with it.
        """
        parent = dispatch_of("worktree", "harness-dashboard", "ses_root")
        self.assertEqual(parent["origin"], "subagent")
        child = dispatch_of("worktree", "harness-dashboard", None)
        self.assertEqual(child["join_kind"], "dir", "this is the anti-vacuity cell")
        self.assertEqual(child["origin"], "interactive")


class RepoTests(unittest.TestCase):
    """Requirement 1.3: the money-truth 2.1 rule, and null for the unknown."""

    def test_a_project_marker_names_the_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [
                {"id": "ses_a", "directory": "E:/my-projects/kanji-flow/src"},
                {"id": "ses_b", "directory": "C:/x/orca/workspaces/harness-dashboard/wt"},
            ])
            facts = facts_of(store)
        self.assertEqual(facts["ses_a"]["repo"], "kanji-flow")
        self.assertEqual(facts["ses_b"]["repo"], "harness-dashboard")

    def test_an_unknown_directory_is_null_not_invented(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a",
                                      "directory": "C:/Users/x/AppData/Local/Temp/y"}])
            self.assertIsNone(facts_of(store)["ses_a"]["repo"])

    def test_a_missing_directory_is_null(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "directory": None}])
            self.assertIsNone(facts_of(store)["ses_a"]["repo"])


class PurposeTests(unittest.TestCase):
    """Requirement 1.4: the normalised title, else the first user text, cut to 120."""

    def test_the_title_is_the_purpose(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "title": "  Metrics   of the  system "}])
            self.assertEqual(facts_of(store)["ses_a"]["purpose"], "Metrics of the system")

    def test_no_title_falls_back_to_the_first_user_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(
                tmp, [{"id": "ses_a"}],
                messages=[("ses_a", "user", 1000, {"text": "explain the harness"}),
                          ("ses_a", "user", 2000, {"text": "a later prompt"})])
            self.assertEqual(facts_of(store)["ses_a"]["purpose"], "explain the harness")

    def test_the_fallback_is_cut_to_120_characters(self):
        long_text = "x" * 200
        self.assertEqual(purpose_of(None, long_text), "x" * 120)
        self.assertIsNone(purpose_of(None, None))


class ModelsTests(unittest.TestCase):
    """Requirement 1.5: every model in `models[]`, the last in `model`."""

    def test_a_switch_carries_both_models_and_the_last_is_the_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(
                tmp, [{"id": "ses_a", "time_created": ms(NOW) - 60 * MINUTE}],
                messages=[
                    ("ses_a", "assistant", 1000,
                     {"model": {"providerID": "deepseek", "id": "deepseek-flash"}}),
                    ("ses_a", "model-switched", 1500,
                     {"model": {"providerID": "plusvibe",
                                "id": "deepseek-v4.1-flash-1017"}}),
                    ("ses_a", "assistant", 2000,
                     {"model": {"providerID": "plusvibe",
                                "id": "deepseek-v4.1-flash-1017"}}),
                ])
            row = facts_of(store)["ses_a"]
        self.assertEqual(row["models"], ["deepseek-flash", "deepseek-v4.1-flash-1017"])
        self.assertEqual(row["model"], "deepseek-v4.1-flash-1017")

    def test_a_single_model_session_lists_it_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(
                tmp, [{"id": "ses_a"}],
                messages=[("ses_a", "assistant", 1000,
                           {"model": {"providerID": "deepseek", "id": "deepseek-flash"}})])
            row = facts_of(store)["ses_a"]
        self.assertEqual(row["models"], ["deepseek-flash"])
        self.assertEqual(row["model"], "deepseek-flash")


class LivenessTests(unittest.TestCase):
    """Requirement 1.6: live within five minutes and not stopped, else stale."""

    def test_a_fresh_unstopped_session_is_live(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{
                "id": "ses_a", "time_updated": ms(NOW) - 2 * MINUTE}])
            row = facts_of(store)["ses_a"]
        self.assertEqual(row["liveness"], "live")
        self.assertAlmostEqual(row["liveness_age_minutes"], 2.0, places=1)

    def test_an_old_session_is_stale_with_its_age(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{
                "id": "ses_a", "time_updated": ms(NOW) - 30 * MINUTE}])
            row = facts_of(store)["ses_a"]
        self.assertEqual(row["liveness"], "stale")
        self.assertAlmostEqual(row["liveness_age_minutes"], 30.0, places=1)

    def test_a_terminal_idle_outcome_is_stale_even_when_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{
                "id": "ses_a", "time_updated": ms(NOW) - MINUTE,
                "idle_outcome": "succeeded"}])
            self.assertEqual(facts_of(store)["ses_a"]["liveness"], "stale")

    def test_an_archived_session_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{
                "id": "ses_a", "time_updated": ms(NOW) - MINUTE,
                "time_archived": ms(NOW)}])
            self.assertEqual(facts_of(store)["ses_a"]["liveness"], "stale")

    def test_a_missing_time_updated_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "time_updated": None}])
            row = facts_of(store)["ses_a"]
        self.assertEqual(row["liveness"], "unknown")
        self.assertIsNone(row["liveness_age_minutes"])

    def test_liveness_of_is_a_pure_rule(self):
        self.assertEqual(liveness_of(ms(NOW) - MINUTE, None, None, now=NOW)[0], "live")
        self.assertEqual(liveness_of(ms(NOW) - 6 * MINUTE, None, None, now=NOW)[0], "stale")
        self.assertEqual(liveness_of(None, None, None, now=NOW), ("unknown", None))


class RowShapeTests(unittest.TestCase):
    """The row carries every field the brief names, and capability is envelope."""

    def test_a_row_has_the_whole_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(
                tmp, [{"id": "ses_a", "directory": "E:/my-projects/x",
                       "time_created": 1794000000000, "time_updated": ms(NOW)}],
                messages=[("ses_a", "assistant", 1794000000001,
                           {"model": {"id": "deepseek-flash"},
                            "content": [{"type": "tool"}, {"type": "text"}]})])
            row = facts_of(store)["ses_a"]
        for field in ("id", "runtime", "session_id", "origin", "repo", "purpose",
                      "model", "models", "started_at", "ended_at", "last_event_at",
                      "turn_count", "tool_calls", "parent_session_id", "liveness",
                      "liveness_age_minutes", "capability"):
            self.assertIn(field, row)
        self.assertEqual(row["id"], "opencode:ses_a")
        self.assertEqual(row["runtime"], "opencode")
        self.assertEqual(row["capability"], "envelope")
        self.assertEqual(row["turn_count"], 1)
        self.assertEqual(row["tool_calls"], 1)

    def test_one_row_per_session_not_per_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(
                tmp, [{"id": "ses_a", "directory": "E:/my-projects/x"}],
                messages=[("ses_a", "assistant", 1, {"model": {"id": "a"}}),
                          ("ses_a", "assistant", 2, {"model": {"id": "b"}}),
                          ("ses_a", "user", 3, {"text": "hi"})])
            self.assertEqual(len(read_session_facts(store=store)["sessions"]), 1)

    def test_only_an_assistant_row_whose_payload_is_an_object_is_a_turn(self):
        """`turn_count` counts the assistant rows whose `data` is a JSON object.

        The store also carries payloads that are not an object: a bare string, a
        double-encoded object (`"\\"{...}\\""`) and a blob that is not JSON. All
        three are payloads the reader cannot read as a message, so none is a
        turn - and the double-encoded one is the case a decode applied on both
        sides of `_fold_message` would silently count, which is how a fact's
        `turn_count` would drift away from the store's own rows.
        """
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(
                tmp, [{"id": "ses_a", "directory": "E:/my-projects/x",
                       "time_created": ms(NOW) - MINUTE, "time_updated": ms(NOW)}],
                messages=[
                    ("ses_a", "assistant", ms(NOW) - 4 * MINUTE,
                     {"model": {"id": "deepseek-flash"}}),
                    ("ses_a", "assistant", ms(NOW) - 3 * MINUTE, '"a bare string"'),
                    ("ses_a", "assistant", ms(NOW) - 2 * MINUTE,
                     json.dumps(json.dumps({"model": {"id": "deepseek-flash"}}))),
                    ("ses_a", "assistant", ms(NOW) - MINUTE, "not json at all")])
            row = facts_of(store)["ses_a"]
        self.assertEqual(row["turn_count"], 1)
        self.assertEqual(row["tool_calls"], 0)
        self.assertEqual(row["models"], ["deepseek-flash"])


class JoinTests(unittest.TestCase):
    """tp-10a: the join and aggregation fields are mapped, not invented."""

    def _store(self, tmp, directory, messages=()):
        return make_store(tmp, [{"id": "ses_a", "directory": directory,
                                 "time_created": 1794000000000,
                                 "time_updated": ms(NOW)}], messages=messages)

    def _marker(self, tmp):
        """A launcher marker in a worktree of its own, and that worktree's path."""
        worktree = Path(tmp) / "worktree-a"
        (worktree / ".harness").mkdir(parents=True)
        (worktree / ".harness" / "dispatch.json").write_text(json.dumps(
            {"dispatchId": "d-1", "taskKey": "repo/tp-1", "agent": "backend",
             "runtime": "opencode"}), encoding="utf-8")
        return str(worktree)

    def test_a_marker_makes_a_dispatch_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = facts_of(self._store(tmp, self._marker(tmp)))["ses_a"]
        self.assertEqual(row["origin"], "dispatch")
        self.assertEqual(row["dispatch_id"], "d-1")
        self.assertEqual(row["task_key"], "repo/tp-1")
        self.assertEqual(row["agent"], "backend")
        self.assertEqual(row["join_kind"], "session-id")
        self.assertEqual(row["join_confidence"], 1.0)

    def test_without_a_marker_the_join_is_the_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = facts_of(self._store(tmp, "E:/my-projects/x/worktree"))
        self.assertEqual(rows["ses_a"]["origin"], "interactive")
        self.assertIsNone(rows["ses_a"]["dispatch_id"])
        self.assertEqual(rows["ses_a"]["join_kind"], "dir")
        self.assertAlmostEqual(rows["ses_a"]["join_confidence"], 0.5)

    def test_a_directory_outside_every_repo_joins_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = facts_of(self._store(tmp, "C:/Users/x/AppData/Local/Temp/y"))
        self.assertEqual(rows["ses_a"]["join_kind"], "none")
        self.assertEqual(rows["ses_a"]["join_confidence"], 0.0)

    def test_a_tool_part_that_failed_is_counted_as_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp, "E:/my-projects/x", messages=[
                ("ses_a", "assistant", 1, {"content": [
                    {"type": "tool", "id": "t1", "state": {"status": "completed"}},
                    {"type": "tool", "id": "t2", "state": {"status": "error"}}]})])
            row = facts_of(store)["ses_a"]
        self.assertEqual(row["tool_calls"], 2)
        self.assertEqual(row["tool_errors"], 1)

    def test_cost_is_the_sum_of_the_priced_message_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp, "E:/my-projects/x", messages=[
                ("ses_a", "assistant", 1, {"cost": 1.5,
                                           "model": {"providerID": "plusvibe", "id": "m"}}),
                ("ses_a", "user", 2, {"text": "no money here"})])
            row = read_session_facts(
                store=store, currency_of=currency_for_provider)["sessions"][0]
        self.assertEqual(row["cost_rub"], 1.5)
        self.assertEqual(row["cost_kind"], "measured")

    def test_an_unpriced_session_carries_no_cost(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = facts_of(self._store(tmp, "E:/my-projects/x"))["ses_a"]
        self.assertIsNone(row["cost_rub"])
        self.assertIsNone(row["cost_kind"])

    def test_a_dispatch_is_priced_by_the_money_read_when_it_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp, self._marker(tmp), messages=[
                ("ses_a", "assistant", 1, {"cost": 99.0,
                                           "model": {"providerID": "plusvibe", "id": "m"}})])
            priced = read_session_facts(store=store, now=NOW, costs={"ses_a": 4.0})
            unpriced = read_session_facts(store=store, now=NOW, costs={})
        self.assertEqual(priced["sessions"][0]["cost_rub"], 4.0)
        self.assertIsNone(unpriced["sessions"][0]["cost_rub"],
                          "a dispatch the money read does not carry was priced from elsewhere")

    def test_a_dispatch_the_money_read_leaves_out_is_unpriced(self):
        """A rubric-zero row is a missing price, never a free dispatch (tp-10a r3).

        The money read sums the same rows, and a dispatch whose sum is `0.0` is
        one nobody priced. Keeping the zero would enter it into
        `cost_per_merged`, and the average would report an agent cheaper than it
        is - the exact lie the KPI excludes.
        """
        with tempfile.TemporaryDirectory() as tmp:
            row = read_session_facts(store=self._store(tmp, self._marker(tmp)),
                                     now=NOW, costs={"ses_a": 0.0})["sessions"][0]
        self.assertIsNone(row["cost_rub"], "a zero-priced dispatch was counted as a price")
        self.assertIsNone(row["cost_kind"])

    def test_a_sibling_of_a_dispatch_stays_out_of_it(self):
        """Origin precedence, end to end: a child session in a marked worktree.

        The subagent shares its parent's directory, so the launcher's marker is
        right there. It is still not a dispatch: counting it would inflate the
        agent with work it delegated.
        """
        with tempfile.TemporaryDirectory() as tmp:
            directory = self._marker(tmp)
            store = make_store(tmp, [
                {"id": "ses_a", "directory": directory,
                 "time_created": 1794000000000, "time_updated": ms(NOW)},
                {"id": "ses_child", "directory": directory, "parent_id": "ses_a",
                 "time_created": 1794000000001, "time_updated": ms(NOW)}])
            rows = facts_of(store)
        self.assertEqual(rows["ses_a"]["origin"], "dispatch")
        self.assertEqual(rows["ses_child"]["origin"], "subagent")
        self.assertIsNone(rows["ses_child"]["dispatch_id"],
                          "the parent's marker was inherited by its subagent")
        self.assertEqual(rows["ses_child"]["join_kind"], "none")


class WindowTests(unittest.TestCase):
    """The read is cut to the thirty days **a caller asks for** (`WINDOW_DAYS`).

    The store is fifteen gigabytes of message payload, so a session no block
    would print must not be read when the block reads: the block places a fact
    by its start (`views/agents_window.row_stamp`), and this is the same rule at
    the SQL. The window is the block's own request - `window_days=None` (the
    default) is the whole history, so the ingest and the telemetry check keep
    what the block would drop.
    """

    def test_the_default_is_all_time(self):
        """No `window_days`: a session older than thirty days is still returned."""
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [
                {"id": "ses_old", "time_created": ms(NOW) - 40 * DAY}])
            unwindowed = read_session_facts(store=store, now=NOW)["sessions"]
            windowed = read_session_facts(store=store, now=NOW,
                                          window_days=WINDOW_DAYS)["sessions"]
        self.assertEqual([row["session_id"] for row in unwindowed], ["ses_old"])
        self.assertEqual(windowed, [], "the window was asked for and ignored")

    def test_only_the_sessions_of_the_window_are_read(self):
        """A start older than the window is absent, and its messages unread."""
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [
                {"id": "ses_recent", "time_created": ms(NOW) - DAY},
                {"id": "ses_old", "time_created": ms(NOW) - 40 * DAY},
                {"id": "ses_undated"}],
                messages=[("ses_old", "assistant", ms(NOW) - 40 * DAY,
                           {"cost": 99.0, "model": {"providerID": "plusvibe", "id": "m"}})])
            rows = facts_of(store, window_days=WINDOW_DAYS)
        self.assertEqual(sorted(rows), ["ses_recent", "ses_undated"])

    def test_a_session_without_a_start_is_placed_by_its_update(self):
        """No start: the update places the session; no stamp at all stays."""
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [
                {"id": "ses_touched", "time_updated": ms(NOW) - DAY},
                {"id": "ses_idle", "time_updated": ms(NOW) - 40 * DAY}])
            rows = facts_of(store, window_days=WINDOW_DAYS)
        self.assertIn("ses_touched", rows)
        self.assertNotIn("ses_idle", rows)

    def test_the_window_moves_with_the_callers_clock(self):
        """The boundary is `now`: twenty days old is inside it, thirty-one behind."""
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "time_created": ms(NOW) - 20 * DAY}])
            edge = [row["session_id"] for row in
                    read_session_facts(store=store, now=NOW + dt.timedelta(days=10),
                                       window_days=WINDOW_DAYS)["sessions"]]
            gone = [row["session_id"] for row in
                    read_session_facts(store=store, now=NOW + dt.timedelta(days=11),
                                       window_days=WINDOW_DAYS)["sessions"]]
        self.assertEqual(edge, ["ses_a"])
        self.assertEqual(gone, [])

    def test_a_session_inside_the_window_keeps_its_money(self):
        """The money panels' total for a session the window holds is unchanged."""
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "time_created": ms(NOW) - DAY}],
                               messages=[
                ("ses_a", "assistant", ms(NOW) - DAY,
                 {"cost": 1.5, "model": {"providerID": "plusvibe", "id": "m"}}),
                ("ses_a", "assistant", ms(NOW) - DAY + 1000,
                 {"cost": 0.25, "model": {"providerID": "plusvibe", "id": "m"}})])
            row = read_session_facts(store=store, now=NOW, window_days=WINDOW_DAYS,
                                     currency_of=currency_for_provider)["sessions"][0]
        self.assertEqual(row["cost_rub"], 1.75)


class WindowGuardTests(unittest.TestCase):
    """`selftest.sessions.session_window` is `--selftest`'s guard on the read."""

    def test_the_guard_passes_a_windowed_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "time_created": ms(NOW) - DAY},
                                     {"id": "ses_old", "time_created": ms(NOW) - 40 * DAY}])
            with contextlib.redirect_stdout(io.StringIO()):
                code = window_guard.session_window(store=store, now=NOW)
        self.assertEqual(code, 0)

    def test_the_guard_fails_a_store_big_enough_for_a_full_scan_to_matter(self):
        """No `session_id` index: the window's query is planned as a table scan."""
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "time_created": ms(NOW) - DAY}])
            connection = sqlite3.connect(store)
            connection.executemany(
                "insert into session_message (id, session_id, type, seq, time_created,"
                " data) values (?, 'ses_a', 'idle', ?, ?, '{}')",
                (("m%d" % index, index, ms(NOW)) for index in range(20001)))
            connection.commit()
            connection.close()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = window_guard.session_window(store=store, now=NOW)
        self.assertEqual(code, 1)
        self.assertIn("SCAN session_message", out.getvalue())

    def test_the_guard_fails_a_reader_that_reads_past_the_window(self):
        """The recall arm: a reader that returns the whole store is not bounded."""
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, [{"id": "ses_a", "time_created": ms(NOW) - DAY}])
            wide = {"sessions": [{"session_id": "ses_a"}, {"session_id": "ses_old"}],
                    "warnings": []}
            with mock.patch.object(window_guard, "read_session_facts",
                                   lambda **kwargs: wide), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = window_guard.session_window(store=store, now=NOW)
        self.assertEqual(code, 1)


class StoreTests(unittest.TestCase):
    """A foreign store may vanish: one warning, no rows, never a crash."""

    def test_a_missing_store_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = read_session_facts(store=str(Path(tmp) / "absent.db"))
        self.assertEqual(result, {"sessions": [], "warnings": ["sessions-unavailable"]})

    def test_a_store_without_the_table_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "opencode.db"
            connection = sqlite3.connect(str(path))
            connection.execute("create table other (id integer)")
            connection.commit()
            connection.close()
            result = read_session_facts(store=str(path))
        self.assertEqual(result, {"sessions": [], "warnings": ["sessions-unavailable"]})

    def test_a_store_missing_columns_reads_what_it_has(self):
        """The parity fixture's `session_v2` has five columns; the reader survives it."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "opencode.db"
            connection = sqlite3.connect(str(path))
            connection.execute("create table session_v2 (id TEXT PRIMARY KEY,"
                               " directory TEXT, model TEXT, cost REAL,"
                               " time_created INTEGER)")
            connection.execute("create table session_message (id TEXT PRIMARY KEY,"
                               " session_id TEXT, type TEXT, seq INTEGER,"
                               " time_created INTEGER, data TEXT)")
            connection.execute("insert into session_v2 values"
                               " ('ses_a', 'E:/my-projects/x', NULL, 0.0, 1794000000000)")
            connection.commit()
            connection.close()
            row = facts_of(str(path))["ses_a"]
        self.assertEqual(row["repo"], "x")
        self.assertEqual(row["liveness"], "unknown")
        self.assertIsNone(row["parent_session_id"])


class BlockTests(unittest.TestCase):
    """The `summary.sessions` block: counts by origin, live/stale, the catalog row."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        store = make_store(self.tmp.name, [
            {"id": "ses_proj", "directory": "E:/my-projects/kanji-flow",
             "time_updated": ms(NOW) - MINUTE},
            {"id": "ses_sub", "parent_id": "ses_proj", "directory": "E:/my-projects/kanji-flow",
             "time_updated": ms(NOW) - MINUTE},
            {"id": "ses_catalog", "directory": "C:/Users/x",
             "time_updated": ms(NOW) - 30 * MINUTE},
        ])
        self.block = build_sessions_block(read_session_facts(store=store, now=NOW))

    def test_counts_by_origin_name_all_five(self):
        self.assertEqual(self.block["byOrigin"],
                         {"dispatch": 0, "interactive": 2, "automation": 0,
                          "subagent": 1, "probe": 0})

    def test_the_live_stale_split(self):
        self.assertEqual(self.block["liveness"], {"live": 2, "stale": 1, "unknown": 0})

    def test_the_catalog_sessions_are_their_own_row(self):
        self.assertEqual(self.block["catalog"]["repo"], None)
        self.assertEqual(self.block["catalog"]["sessions"], 1)
        repos = [row["repo"] for row in self.block["byRepo"]]
        self.assertIn(None, repos)
        self.assertIn("kanji-flow", repos)

    def test_the_count_is_the_number_of_sessions(self):
        self.assertEqual(self.block["count"], 3)

    def test_an_empty_read_is_an_empty_block(self):
        block = build_sessions_block({"sessions": [], "warnings": ["sessions-unavailable"]})
        self.assertEqual(block["count"], 0)
        self.assertEqual(block["warnings"], ["sessions-unavailable"])


MARKERS_ENV = "HARNESS_PROJECT_MARKERS"
DEFAULT_MARKERS = ("/my-projects/", "/orca/workspaces/")

# What a Windows `orca-orch.json` records and a VM cannot resolve: a worktree of
# a project nobody created there. The path is never rewritten into one that does.
FOREIGN_TASKS = {"tasks": {"t1": {"repo": "absent-project-77",
                                  "path": "E:\\my-projects\\absent-project-77\\wt\\dd-2-1"}}}


def foreign_state(root):
    """A state dir whose `orca-orch.json` names a worktree that does not exist."""
    with open(os.path.join(root, "orca-orch.json"), "w", encoding="utf-8") as handle:
        json.dump(FOREIGN_TASKS, handle)
    return resolve_paths(root, os.path.join(root, "harness-evals.jsonl"), None)


@contextlib.contextmanager
def markers(value=None):
    """`sources/sessions` rebuilt with `HARNESS_PROJECT_MARKERS` set to `value`.

    The markers are read once, at import, because a container's environment does
    not change under its process; so a case that changes them reloads the module,
    and the original environment is put back - and the module re-read - on exit.
    `value=None` is the variable unset, which is what the default case is about.
    """
    saved = os.environ.pop(MARKERS_ENV, None)
    if value is not None:
        os.environ[MARKERS_ENV] = value
    try:
        yield importlib.reload(sessions_source)
    finally:
        os.environ.pop(MARKERS_ENV, None)
        if saved is not None:
            os.environ[MARKERS_ENV] = saved
        importlib.reload(sessions_source)


class MarkerConfigTests(unittest.TestCase):
    """harness-in-vm 10.3: the markers are configuration, the rule is not."""

    def test_without_the_variable_the_two_defaults_stay(self):
        with markers() as module:
            self.assertEqual(module.PROJECT_MARKERS, DEFAULT_MARKERS)
            self.assertEqual(module.project_of("/home/orca/src/harness-dashboard"),
                             "(unattributed)")

    def test_an_empty_variable_means_unset(self):
        with markers("") as module:
            self.assertEqual(module.PROJECT_MARKERS, DEFAULT_MARKERS)
            self.assertEqual(module.project_of("/home/orca/src/harness-dashboard"),
                             "(unattributed)")

    def test_the_variable_replaces_the_defaults_and_spaces_are_stripped(self):
        with markers(" /my-projects/ , /orca/workspaces/ , /src/ ") as module:
            self.assertEqual(module.PROJECT_MARKERS,
                             ("/my-projects/", "/orca/workspaces/", "/src/"))
            self.assertEqual(module.project_of("/home/orca/src/harness-dashboard"),
                             "harness-dashboard")
            self.assertEqual(module.project_of("/my-projects/x"), "x")

    def test_a_marker_the_variable_omits_names_nothing(self):
        with markers("/src/") as module:
            self.assertEqual(module.project_of("/home/orca/src/harness-dashboard"),
                             "harness-dashboard")
            self.assertEqual(module.project_of("/my-projects/x"), "(unattributed)")

    def test_a_windows_path_under_the_unset_default_reads_without_translation(self):
        """The negative case: `E:\\my-projects\\x` is read as written, never rewritten."""
        with markers() as module:
            with tempfile.TemporaryDirectory() as tmp:
                store = make_store(tmp, [{"id": "ses_a",
                                          "directory": "E:\\my-projects\\x"}],
                                   [("ses_a", "assistant", 0,
                                     {"cost": 1.0, "tokens": {}})])
                rows = module.read_sessions(store=store)["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["directory"], "E:\\my-projects\\x")
        self.assertEqual(rows[0]["project"], "x")


class MissingSourceTests(unittest.TestCase):
    """harness-in-vm 10.4: a path that does not exist is a problem, not a crash."""

    def test_the_block_reports_the_missing_repository_and_still_answers(self):
        with tempfile.TemporaryDirectory() as tmp:
            reads = Reads(foreign_state(tmp), clock=lambda: NOW)
            descriptor = blocks.get("specs.in-flight")
            result = descriptor.collector(BlockContext(
                reads=GuardedReads(reads, descriptor.needs), now=NOW,
                paths=reads.resolved_paths(), allow_run=False))
        self.assertEqual(result.data["summary"]["specsInFlight"]["cards"], [])
        self.assertIn("repo-missing:absent-project-77", result.warnings)


class HealthOverForeignPathsTests(unittest.TestCase):
    """`/health` and the block socket answer while the state names dead paths.

    One server on an OS-picked port, as `tests/test_http.py` does: "a broken
    source takes no route down" is a property of the process, so it is asserted
    over a socket rather than by calling a handler.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        context = cli.server_context(foreign_state(cls.tmp.name), "127.0.0.1", False)
        cls.server = web.make_server("127.0.0.1", 0, context)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=10)

    def get(self, path):
        raw = ("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n\r\n"
               % (path, self.port)).encode("latin-1")
        with socket.create_connection(("127.0.0.1", self.port), timeout=30) as sock:
            sock.sendall(raw)
            chunks = []
            while True:
                piece = sock.recv(65536)
                if not piece:
                    break
                chunks.append(piece)
        head, _, body = b"".join(chunks).partition(b"\r\n\r\n")
        return int(head.split()[1]), body

    def test_health_answers(self):
        status, body = self.get("/health")
        self.assertEqual(status, 200)
        self.assertIs(json.loads(body)["ok"], True)

    def test_the_block_socket_answers(self):
        """A plain GET is the socket's own 426, never a 500 from the broken source."""
        status, body = self.get("/api/live")
        self.assertEqual(status, 426)
        self.assertIn(b"/api/live", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
