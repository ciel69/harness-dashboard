#!/usr/bin/env python3
"""Owner test for the live layer's spool reader and its byte offset.

`.opencode/specs/telemetry-plane/tasks.md` task 7 (requirements 8.1-8.5, 4.1):

    py -3 tests/test_live_spans.py

Six properties, and each is a case the brief names:

* a spool with three lines reads as three spans, and a second read from the
  stored offset yields zero;
* a truncated final line is not parsed, and is picked up once completed;
* an MCP call yields `mcp.server` and `mcp.tool` as two fields, not one string;
* a `permission.asked` with no `replied` is reported open, not closed;
* a malformed line is counted, not raised;
* a missing spool is an empty result, not an error.

Plus the pass's own acceptance: the lines are read from the spool and the
watermark moves past them, while the frozen `spans` table takes no row
(`ingest_target.SPANS_WRITABLE` is false), and a repeated tool event keeps one
span id before the writer drops it.

Everything runs over throwaway files in a temp directory: a spool and a real
`harness.db` built by the writer. No test touches the owner's state dir.

Stdlib only, no network.
"""

from __future__ import annotations

import json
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

from harness.journal_writer import ingest_target  # noqa: E402
from harness.telemetry import live  # noqa: E402


def _line(**fields):
    """One spool line as the plugin writes it: a JSON object plus `\\n`."""
    base = {"event": "session.next.tool.called", "session_id": "ses_a",
            "runtime": "opencode", "tool_name": "shell", "status": "ok",
            "duration_ms": 12, "tool_call_id": "call_1"}
    base.update(fields)
    return json.dumps(base, sort_keys=True) + "\n"


def _write_spool(directory, lines, name=live.SPOOL_FILE):
    """Write `lines` (strings, exactly as given) into the spool; return its path."""
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write("".join(lines))
    return path


def _append(path, text):
    """Append `text` to the spool the way the plugin does: one write, one tail."""
    with open(path, "a", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _make_journal(directory):
    """A real, empty `harness.db` built by the writer, so a pass has somewhere to write."""
    path = os.path.join(directory, "harness.db")
    problems = []
    conn = ingest_target.connect(path, problems)
    assert conn is not None and not problems, problems
    ingest_target.close(conn)
    return path


def _rows(journal_path):
    """`(span rows, offset)` read straight from the written journal."""
    conn = sqlite3.connect(journal_path)
    try:
        rows = conn.execute(
            "SELECT span_id, kind, status, tool_name, duration_ms, attrs_json "
            "FROM spans ORDER BY span_id").fetchall()
        row = conn.execute("SELECT value FROM telemetry_meta WHERE key = ?",
                           (live.OFFSET_KEY,)).fetchone()
        return rows, (row[0] if row else None)
    finally:
        conn.close()


class SpoolReadTests(unittest.TestCase):
    """Only the reader: `read()` over a spool, no journal."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-live-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_three_lines_read_as_three_spans_and_reread_is_empty(self):
        """The offset is what makes a tick cheap: a second read finds nothing new."""
        _write_spool(self.tmp, [_line(tool_call_id="call_1"),
                                _line(tool_call_id="call_2", tool_name="bash"),
                                _line(tool_call_id="call_3", status="error")])

        first = live.read(self.tmp, 0)

        self.assertEqual(first["count"], 3)
        self.assertEqual(first["bad"], 0)
        self.assertEqual(first["problems"], [])
        self.assertEqual([span["tool_name"] for span in first["spans"]],
                         ["shell", "bash", "shell"])
        second = live.read(self.tmp, first["offset"])
        self.assertEqual(second["count"], 0)
        self.assertEqual(second["offset"], first["offset"], "the offset did not move back")

    def test_a_truncated_final_line_waits_and_is_picked_up_when_completed(self):
        """The half line is left behind the offset, never parsed as garbage."""
        whole = _line(tool_call_id="call_1")
        tail = _line(tool_call_id="call_2", tool_name="write")
        path = _write_spool(self.tmp, [whole, tail[: len(tail) // 2]])

        partial = live.read(self.tmp, 0)
        self.assertEqual(partial["count"], 1, "only the closed line is read")
        self.assertEqual(partial["bad"], 0, "an unfinished line is not malformed")
        self.assertEqual(partial["offset"], len(whole.encode("utf-8")))

        _append(path, tail[len(tail) // 2:])
        completed = live.read(self.tmp, partial["offset"])
        self.assertEqual(completed["count"], 1)
        self.assertEqual(completed["spans"][0]["tool_name"], "write")
        self.assertEqual(live.read(self.tmp, completed["offset"])["count"], 0)

    def test_an_mcp_call_yields_server_and_tool_as_two_fields(self):
        """Requirement 8.2: `mcp.server` and `mcp.tool` apart, never one dotted name."""
        _write_spool(self.tmp, [_line(tool_name="mcp__codegraph__explore",
                                      mcp={"server": "codegraph", "tool": "explore"})])

        span = live.read(self.tmp, 0)["spans"][0]

        self.assertEqual(span["attrs"]["mcp.server"], "codegraph")
        self.assertEqual(span["attrs"]["mcp.tool"], "explore")
        self.assertNotIn("codegraph.explore", json.dumps(span["attrs"]))

    def test_a_permission_asked_without_replied_stays_open(self):
        """Requirement 8.3: an unanswered prompt is `open`, never silently closed."""
        _write_spool(self.tmp, [_line(event="permission.asked", request_id="req_1",
                                      status=None, tool_call_id=None)])

        asked = live.read(self.tmp, 0)["spans"][0]

        self.assertEqual(asked["kind"], "interaction")
        self.assertEqual(asked["status"], "open")
        self.assertTrue(asked["span_id"].endswith(":req_1"))

    def test_a_replied_with_no_explicit_status_lands_on_replied(self):
        """The reply carries the same request id, so it rewrites one interaction row."""
        _write_spool(self.tmp, [_line(event="permission.asked", request_id="req_1",
                                      status=None),
                                _line(event="permission.replied", request_id="req_1",
                                      status=None)])

        spans = live.read(self.tmp, 0)["spans"]

        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0]["span_id"], spans[1]["span_id"], "two ids, two rows")
        self.assertEqual(spans[0]["status"], "open")
        self.assertEqual(spans[1]["status"], "replied")

    def test_a_malformed_line_is_counted_not_raised(self):
        """One bad line names a problem and the pass goes on to the good ones."""
        _write_spool(self.tmp, [_line(tool_call_id="call_1"), "{not json\n",
                                _line(tool_call_id="call_2")])

        result = live.read(self.tmp, 0)

        self.assertEqual(result["count"], 2)
        self.assertEqual(result["bad"], 1)
        self.assertTrue(any("spool-line" in problem for problem in result["problems"]))
        self.assertFalse(any("not JSON" in problem and "call_2" in problem
                             for problem in result["problems"]))

    def test_a_missing_spool_is_empty_not_an_error(self):
        """No spool is an empty result: the plane falls back to the transcript."""
        result = live.read(self.tmp, 0)

        self.assertEqual(result["spans"], [])
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["offset"], 0)
        self.assertEqual(result["problems"], [])

    def test_a_shrunk_spool_is_read_from_the_beginning(self):
        """A rotated file is smaller than the stored offset: read it afresh."""
        path = _write_spool(self.tmp, [_line(tool_call_id="call_1"),
                                       _line(tool_call_id="call_2")])
        before = live.read(self.tmp, 0)["offset"]

        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(_line(tool_call_id="call_9"))

        after = live.read(self.tmp, before)
        self.assertEqual(after["count"], 1)
        self.assertEqual(after["spans"][0]["span_id"].rsplit(":", 1)[-1], "call_9")

    def test_a_message_updated_that_is_not_a_tool_part_is_skipped(self):
        """`message.updated` is a span only when `part.type == "tool"`."""
        _write_spool(self.tmp, [_line(event="message.updated",
                                      part={"type": "text", "text": "hi"})])

        self.assertEqual(live.read(self.tmp, 0)["count"], 0)


class SpoolIngestTests(unittest.TestCase):
    """The whole live pass: the spool read, and the frozen `spans` table it cannot fill.

    That table is frozen (`journal_writer.ingest_target.SPANS_WRITABLE`): the live
    pass reads its spool and hands every span to the writer, and the writer stores
    none of them. These cases keep the pass's own contract - the spool is read in
    full, a bad line is still counted, a missing spool is still an empty result -
    and assert the freeze at the row level.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-live-ingest-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def pass_once(self, journal, **kwargs):
        """One live pass with the shipped writer, over a fixed state dir."""
        return live.ingest_spans(journal, state_dir=self.tmp, journal=ingest_target, **kwargs)

    def test_lines_are_read_but_the_frozen_table_takes_none(self):
        """Requirement 8.5/7.6: the spool is read; the frozen `spans` stays put."""
        _write_spool(self.tmp, [_line(tool_call_id="call_1"),
                                _line(tool_call_id="call_2", tool_name="read")])
        journal = _make_journal(self.tmp)

        first = self.pass_once(journal)
        second = self.pass_once(journal)

        self.assertEqual(first["problems"], [])
        self.assertEqual(first["spans"], 0, "the writer froze the table")
        self.assertEqual(first["read"], 2, "the two lines were read from the spool")
        self.assertEqual(second["spans"], 0)
        rows, _offset = _rows(journal)
        self.assertEqual(rows, [], "no live span reached the frozen table")

    def test_the_spool_is_read_in_full_across_ticks(self):
        """The freeze is not a stall: both ticks read their lines and write none."""
        path = _write_spool(self.tmp, [_line(tool_call_id="call_1")])
        journal = _make_journal(self.tmp)

        first = self.pass_once(journal)
        _append(path, _line(tool_call_id="call_2", tool_name="bash"))
        second = self.pass_once(journal)

        self.assertEqual(first["spans"], 0)
        self.assertEqual(first["read"], 1)
        self.assertEqual(second["spans"], 0, "frozen on the second tick too")
        self.assertGreaterEqual(second["read"], 1, "the appended tail was read")
        self.assertEqual(_rows(journal)[0], [], "and the table is still empty")

    def test_an_updated_tool_event_upserts_the_one_row(self):
        """A called line and a progressed line share an id, so the row is rewritten.

        With the table frozen, the upsert is unobservable through `spans`; what
        stays observable is that both lines map to one span id.
        """
        _write_spool(self.tmp, [_line(tool_call_id="call_1", status=None, duration_ms=None),
                                _line(event="session.next.tool.progress",
                                      tool_call_id="call_1", status="ok", duration_ms=42)])
        journal = _make_journal(self.tmp)

        summary = self.pass_once(journal)

        self.assertEqual(summary["read"], 2)
        spans = live.read(self.tmp, 0)["spans"]
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0]["span_id"], spans[1]["span_id"], "two lines, one id")
        self.assertEqual(_rows(journal)[0], [], "and the frozen table took neither")

    def test_the_mcp_fields_reach_the_writer(self):
        """`attrs` carries the two MCP fields apart, before the frozen writer drops them."""
        _write_spool(self.tmp, [_line(mcp={"server": "codegraph", "tool": "explore"})])
        journal = _make_journal(self.tmp)

        self.pass_once(journal)

        span = live.read(self.tmp, 0)["spans"][0]
        self.assertEqual(span["attrs"]["mcp.server"], "codegraph")
        self.assertEqual(span["attrs"]["mcp.tool"], "explore")
        self.assertEqual(_rows(journal)[0], [], "the frozen table took no row")

    def test_a_malformed_line_is_a_problem_and_the_pass_continues(self):
        """A bad line is counted and named, and the pass itself stays healthy."""
        # The bad line stands alone, so this file holds no valid line the pass
        # could mistake for its own fixture.
        _write_spool(self.tmp, ["garbage\n"], name="bad-spans.jsonl")
        journal = _make_journal(self.tmp)

        summary = live.ingest_spans(journal, state_dir=self.tmp, journal=ingest_target,
                                    spool=os.path.join(self.tmp, "bad-spans.jsonl"))

        self.assertEqual(summary["bad"], 1)
        self.assertEqual(summary["spans"], 0)
        self.assertTrue(any("spool-line" in problem for problem in summary["problems"]))
        self.assertEqual(int(_rows(journal)[1] or 0), summary["offset"],
                         "the watermark still moved past the line it could not parse")

    def test_a_missing_spool_writes_nothing_and_fails_softly(self):
        """No spool and a real journal: zero rows, no problem, offset unmoved."""
        journal = _make_journal(self.tmp)

        summary = self.pass_once(journal)

        self.assertEqual(summary["spans"], 0)
        self.assertEqual(summary["problems"], [])
        self.assertEqual(_rows(journal)[0], [])
        self.assertIsNone(_rows(journal)[1], "nothing read, so no offset stored")


class SpanOfTests(unittest.TestCase):
    """`span_of` on its own: the id's stability and the runtime-agnostic default."""

    def test_a_line_without_a_runtime_is_not_attributed_to_one(self):
        """The core names no runtime: a line that names none is `unknown`."""
        span = live.span_of({"event": "session.next.tool.called", "session_id": "ses_a",
                             "tool_call_id": "call_1"})

        self.assertEqual(span["runtime"], "unknown")
        self.assertEqual(span["span_id"], "unknown:ses_a:tool:call_1")

    def test_the_span_id_is_the_transcript_key_shape(self):
        """Requirement 8.5: `<runtime>:<session>:tool:<callID>` matches the adapter."""
        span = live.span_of({"event": "session.next.tool.called", "session_id": "ses_a",
                             "runtime": "any-runtime", "tool_call_id": "call_1"})

        self.assertEqual(span["span_id"], "any-runtime:ses_a:tool:call_1")

    def test_an_unknown_event_names_no_span(self):
        """A line this build does not interpret is skipped, not guessed at."""
        self.assertIsNone(live.span_of({"event": "session.next.turn.finished",
                                        "session_id": "ses_a"}))
        self.assertIsNone(live.span_of({"event": "session.next.tool.called"}))

    def test_no_request_body_or_header_is_copied(self):
        """Requirement 8: a token or a body in a line never reaches the span."""
        span = live.span_of({"event": "session.next.tool.called", "session_id": "ses_a",
                             "tool_call_id": "call_1",
                             "headers": {"Authorization": "Bearer secret"},
                             "body": {"prompt": "secret"}})

        stored = json.dumps(span)
        self.assertNotIn("secret", stored)
        self.assertNotIn("Authorization", stored)


if __name__ == "__main__":
    unittest.main(verbosity=2)
