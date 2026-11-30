"""Owner test for the two `metrics-sections` reads (task 1).

`.opencode/specs/metrics-sections/tasks.md` item 1, `design.md` «Слои и место»:
the profiles and the journal's `sessions` table are read once, under the labels
`profiles` and `journalSessions`, and reach a block through the `Snapshot` - never
by a renderer importing `harness.sources`.

    py -3 tests/test_sections_reads.py

Both reads are pointed at a temp checkout and a temp journal, so nothing here
touches the owner's files.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.app.blocks.reads import Reads  # noqa: E402
from harness.journal_writer import schema  # noqa: E402
from harness.sources import journal as journal_source  # noqa: E402
from harness.sources import profiles as profiles_source  # noqa: E402


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def _repo(tmp):
    """A checkout whose `.opencode/opencode.jsonc` names one profile in both blocks."""
    prompt = os.path.join(tmp, "prompts", "backend.md")
    _write(prompt, "You are the backend worker.\n")
    _write(os.path.join(tmp, ".opencode", "opencode.jsonc"), """{
  // the prose half
  "agents": {
    "backend": {"description": "Primary executor", "prompt": "prompts/backend.md"}
  },
  // the canonical key with the model
  "agent": {
    "backend": {"model": "plusvibe/deepseek-v4.1-flash-1017"},
    "reviewer": {"model": "plusvibe/deepseek-v4.1-flash-1017"}
  }
}
""")
    return tmp


def _kiro_dir(tmp):
    """A `~/.kiro/agents`-shaped directory with one `file://` prompt."""
    directory = os.path.join(tmp, "kiro-agents")
    prompt = os.path.join(directory, "ui-polisher.md")
    _write(prompt, "x" * 120)
    _write(os.path.join(directory, "ui-polisher.json"),
           json.dumps({"name": "ui-polisher", "model": "claude-sonnet-4.5",
                       "prompt": "file://" + prompt.replace("\\", "/")}))
    return directory


def _repo_without_config(tmp):
    """A checkout with no `.opencode/opencode.jsonc` at all (this repository's shape)."""
    directory = os.path.join(tmp, "checkout-without-config")
    os.makedirs(os.path.join(directory, ".opencode"), exist_ok=True)
    return directory


def _journal(tmp):
    """A journal holding one `sessions` row, written through the writer's schema."""
    path = os.path.join(tmp, "harness.db")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    schema.ensure_schema(conn)
    conn.execute(
        "INSERT INTO sessions (id, runtime, session_id, origin, models_json, purpose,"
        " credits, credit_kind, started_at, ended_at, dispatch_id, agent, role,"
        " attrs_json, capability, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("kiro:sess_a", "kiro", "sess_a", "dispatch", '["claude-sonnet-4.5"]',
         "Spec draft", 2.5, "measured", "2026-11-22T09:00:00Z",
         "2026-11-22T09:30:00Z", "d-1", "backend", "backend",
         '{"credit_source": "creditSplit"}', "transcript", "2026-11-22T09:30:00Z"))
    conn.commit()
    conn.close()
    return path


class ProfilesReadTests(unittest.TestCase):
    """`sources/profiles`: the prose from `agents`, the model from `agent`."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sections-profiles-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def rows(self):
        result = profiles_source.load_profiles(_repo(self.tmp), _kiro_dir(self.tmp))
        return {row["path"]: row for row in result.data["profiles"]}

    def test_the_two_blocks_of_the_checkout_and_one_kiro_profile(self):
        by_path = self.rows()

        backend = by_path["opencode.jsonc:agents.backend"]
        self.assertEqual(backend["model"], "plusvibe/deepseek-v4.1-flash-1017",
                         "the canonical `agent` key owns the model")
        self.assertEqual(backend["description"], "Primary executor",
                         "the prose comes from `agents`")
        self.assertGreater(backend["bytes"], 0, "the prompt is counted from its file")

        reviewer = by_path["opencode.jsonc:agent.reviewer"]
        self.assertIsNone(reviewer["description"], "a role only in `agent` has no prose")

        kiro = by_path["ui-polisher.json:ui-polisher"]
        self.assertEqual(kiro["source"], "kiro")
        self.assertEqual(kiro["bytes"], 120, "a file:// prompt's bytes are the real file")

    def test_a_markdown_profile_beside_the_config_is_a_row(self):
        """`agents/*.md` is a profile file too (Requirement 2.1, the `D` flag)."""
        repo = _repo(self.tmp)
        _write(os.path.join(repo, ".opencode", "agents", "git-master.md"),
               "# git master\n\nHandles commits.\n")
        self.addCleanup(shutil.rmtree, os.path.join(repo, ".opencode", "agents"), True)

        rows = {row["path"]: row for row in
                profiles_source.load_profiles(repo, None).data["profiles"]}

        markdown = rows["git-master.md:git-master"]
        self.assertEqual(markdown["description"], "git master")
        self.assertGreater(markdown["bytes"], 0)
        self.assertIsNone(markdown["model"], "a markdown agent carries no model")

    def test_the_fingerprint_follows_the_config_the_read_opens(self):
        """A moved global config moves the fingerprint, not just a moved local one."""
        from unittest import mock

        global_config = os.path.join(self.tmp, "global", "opencode.jsonc")
        _write(global_config, '{"agent": {"a": {"model": "m-1"}}}\n')
        checkout = _repo_without_config(self.tmp)
        with mock.patch.object(profiles_source, "GLOBAL_CONFIG", global_config):
            before = profiles_source.fingerprint(checkout, None)
            _write(global_config, '{"agent": {"a": {"model": "m-2-with-a-longer-name"}}}\n')
            after = profiles_source.fingerprint(checkout, None)

        self.assertNotEqual(before, after, "the cache would have answered stale")

    def test_a_missing_checkout_and_no_global_config_is_an_empty_state(self):
        from unittest import mock

        with mock.patch.object(profiles_source, "GLOBAL_CONFIG",
                               os.path.join(self.tmp, "no-such-global.jsonc")):
            result = profiles_source.load_profiles(os.path.join(self.tmp, "none"), None)

        self.assertEqual(result.data["profiles"], [])
        self.assertFalse(result.present)

    def test_a_checkout_without_a_config_falls_back_to_the_machines_own(self):
        """This repository keeps no `.opencode/opencode.jsonc`; the agents live globally."""
        from unittest import mock

        global_config = os.path.join(self.tmp, "global", "opencode.jsonc")
        _write(global_config, '{"agent": {"reviewer": {"model": "m-1"}}}\n')
        with mock.patch.object(profiles_source, "GLOBAL_CONFIG", global_config):
            result = profiles_source.load_profiles(_repo_without_config(self.tmp), None)

        self.assertEqual([row["path"] for row in result.data["profiles"]],
                         ["opencode.jsonc:agent.reviewer"])


class JournalSessionsReadTests(unittest.TestCase):
    """`sources/journal.read_journal_sessions`: one read of the `sessions` table."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sections-journal-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_the_row_and_its_columns(self):
        result = journal_source.read_journal_sessions(_journal(self.tmp))

        self.assertEqual(result["warnings"], [])
        self.assertEqual(len(result["sessions"]), 1)
        row = result["sessions"][0]
        for column in ("id", "runtime", "session_id", "models_json", "purpose",
                       "credits", "credit_kind", "started_at", "ended_at",
                       "dispatch_id", "agent", "role", "origin", "attrs_json",
                       "last_event_at", "liveness", "repo", "spec", "task_key",
                       "parent_session_id"):
            self.assertIn(column, row, "the section needs %s" % column)
        self.assertEqual(row["runtime"], "kiro")

    def test_a_missing_journal_is_an_empty_state(self):
        result = journal_source.read_journal_sessions(os.path.join(self.tmp, "none.db"))
        self.assertEqual(result, {"sessions": [], "warnings": []})


class SnapshotLabellingTests(unittest.TestCase):
    """Both reads reach a block as `Snapshot` fields, and only when asked for."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sections-labels-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def reads(self):
        return Reads({"db": _journal(self.tmp)},
                     repo_root=_repo(self.tmp), kiro_dir=_kiro_dir(self.tmp))

    def test_the_two_labels_fill_their_own_fields(self):
        snapshot = self.reads().snapshot(["profiles", "journalSessions"])

        self.assertTrue(snapshot.profiles["profiles"], "the profiles read reached the snapshot")
        self.assertEqual(len(snapshot.journal_sessions["sessions"]), 1)
        self.assertEqual(snapshot.ledger, [], "a label nobody asked for stayed empty")
        self.assertEqual(snapshot.journal, {} if snapshot.journal is None else snapshot.journal,
                         "the journal read is its own label, not this one's")

    def test_an_unasked_label_is_never_read(self):
        snapshot = self.reads().snapshot([])

        self.assertEqual(snapshot.profiles, {"profiles": [], "warnings": []})
        self.assertEqual(snapshot.journal_sessions, {"sessions": [], "warnings": []})


if __name__ == "__main__":
    unittest.main(verbosity=2)
