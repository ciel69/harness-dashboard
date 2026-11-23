"""The 15-minute producer must read the plugin spool, not only the store.

Task 7's whole point was a live layer: the plugin writes one line per tool call
and the ingest turns those lines into `spans`. The reader and the pass were
tested; the wiring between them and the CLI was not, and it was absent - the
wired live pass had no caller at all, so the spool could never reach the journal.
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "scripts", "harness-ingest.py")
sys.path.insert(0, ROOT)


def _load_cli():
    spec = importlib.util.spec_from_file_location("harness_ingest_cli", CLI)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _journal(directory):
    from harness.journal_writer import ingest_target
    path = os.path.join(directory, "harness.db")
    problems = []
    conn = ingest_target.connect(path, problems)
    assert conn is not None and not problems, problems
    ingest_target.close(conn)
    return path


def _empty_store(directory):
    path = os.path.join(directory, "store.db")
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS session_v2 (id TEXT PRIMARY KEY)")
        conn.commit()
    finally:
        conn.close()
    return path


class IngestCliLiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-ingest-cli-")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _spool(self, **fields):
        line = {
            "event": "message.part.updated",
            "session_id": "ses_live",
            "runtime": "opencode",
            "span_id": "opencode:ses_live:tool:call_1",
            "kind": "tool",
            "tool_name": "shell",
            "tool_call_id": "call_1",
            "status": "ok",
            "duration_ms": 12,
            "started_at": "2026-11-23T04:00:00Z",
            "ts": "2026-11-23T04:00:00Z",
        }
        line.update(fields)
        path = os.path.join(self.state, "harness-spans.jsonl")
        with io.open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(line) + "\n")
        return path

    def _run(self, journal, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = _load_cli().main(["--db", journal, "--state-dir", self.state,
                                     "--store", _empty_store(self.tmp), *extra])
        return code, json.loads(out.getvalue().strip())

    def test_the_cli_reads_the_spool_and_the_span_lands(self):
        """One plugin line -> one `spans` row, reported under `live`."""
        journal = _journal(self.tmp)
        self._spool()

        code, summary = self._run(journal)

        self.assertEqual(code, 0)
        self.assertIn("live", summary, "the live pass is not wired into the CLI")
        self.assertEqual(summary["live"]["spans"], 1)
        self.assertEqual(summary["live"]["problems"], [])
        conn = sqlite3.connect(journal)
        try:
            rows = conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(rows, 1, "the plugin's span never reached the journal")

    def test_a_second_run_over_one_spool_writes_nothing_new(self):
        """The byte offset is the idempotency: same spool, one row."""
        journal = _journal(self.tmp)
        self._spool()
        self._run(journal)

        _code, second = self._run(journal)

        self.assertEqual(second["live"]["spans"], 0, "the offset did not hold")
        conn = sqlite3.connect(journal)
        try:
            rows = conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(rows, 1)

    def test_no_live_skips_the_pass_and_the_summary_has_no_live_key(self):
        """`--no-live` is the transcript-only pass, and it says nothing about it."""
        journal = _journal(self.tmp)
        self._spool()

        code, summary = self._run(journal, "--no-live")

        self.assertEqual(code, 0)
        self.assertNotIn("live", summary)


if __name__ == "__main__":
    unittest.main(verbosity=2)
