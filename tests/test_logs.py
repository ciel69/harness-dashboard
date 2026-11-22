#!/usr/bin/env python3
"""Owner test for the log source: `harness/sources/logs.py`.

    py -3 tests/test_logs.py

`docs/telemetry-plane.md` 5.5 and `.opencode/specs/telemetry-plane` requirement
10.1/2.3. The six things the brief names, each against a **synthetic** log the
test writes into `tempfile`: the real `opencode.log` is 48 MB and read-only, so
a test that opened it would be slow and would prove nothing about the rules.

Every case pins one contract:

* each `error_class` is counted once, and only the line it belongs to;
* a `MCP` `ECONNRESET` lands in `mcp`, never in `provider-5xx` - the rule the
  whole classification exists for;
* a `429` and a `retrying` line are two numbers, not one;
* a line with no `directory` and no `run` is `without-session` - no address is
  invented by the timestamp;
* a missing log directory is an empty state (`present=False`), not an error and
  not a zero that looks measured;
* a malformed line increments `malformed` and the parse continues.

Plus the pieces the classification is built from (`parse_line`, `logfmt`), so a
regression in the splitter is a failing test rather than a wrong number on the
screen. Stdlib only, no network, no writes outside `tempfile`.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources import logfmt  # noqa: E402
from harness.sources import logs  # noqa: E402


def logfmt_line(message, level="WARN", run="r1", directory=None, **extra):
    """One opencode-style logfmt line, the fields the reader cares about."""
    parts = [
        'timestamp=2026-11-22T06:34:37.375Z',
        "level=%s" % level,
        "run=%s" % run if run else None,
        'message="%s"' % message,
    ]
    if directory:
        parts.append('directory="%s"' % directory.replace("\\", "\\\\"))
    for key, value in extra.items():
        if value is None:
            continue
        if isinstance(value, str) and " " in value:
            parts.append('%s="%s"' % (key, value))
        else:
            parts.append("%s=%s" % (key, value))
    return " ".join(part for part in parts if part)


def json_line(message, level="error", **extra):
    """One kiro-style JSON line."""
    record = {"timestamp": "2026-11-22T06:34:37.375Z", "level": level,
              "message": message}
    record.update(extra)
    return json.dumps(record)


# One line per class, each carrying only its own signal.
EVERY_CLASS = "\n".join([
    # provider-5xx: a 5xx status in a status key
    logfmt_line("upstream failed", level="ERROR", **{"http.status": 503}),
    # usage-limit: a 429
    logfmt_line("refused", level="ERROR", **{"http.status": 429}),
    # timeout
    logfmt_line("request failure", level="ERROR",
                error="TimeoutError: Operation timed out after '10s'"),
    # transport, outside MCP
    logfmt_line("fetch failed", level="ERROR",
                error="ECONNREFUSED: Unable to connect", ),
    # mcp
    logfmt_line("mcp connect failed", error="ECONNREFUSED: Unable"),
    # catalog
    logfmt_line("Failed to fetch models.dev", level="ERROR",
                cause="Fail(TimeoutError)"),
]) + "\n"


class EveryClassTests(unittest.TestCase):
    def test_every_error_class_counted_once(self):
        """The six classes of the brief, one line each, one count each."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "opencode.log"
            path.write_text(EVERY_CLASS, encoding="utf-8")
            report = logs.read_log(str(path))
        self.assertTrue(report["present"])
        self.assertEqual(report["malformed"], 0)
        self.assertEqual(report["errors"], 6)
        expected = {name: 1 for name in logs.ERROR_CLASSES}
        self.assertEqual(report["counts"], {**expected, "unknown": 0})
        self.assertEqual(sum(report["counts"].values()), report["errors"])

    def test_each_line_maps_to_its_own_class(self):
        """A lone line of each class classifies to exactly that class."""
        cases = {
            "provider-5xx": logfmt_line("boom", level="ERROR", **{"http.status": 502}),
            "usage-limit": logfmt_line("slow down", level="ERROR", **{"http.status": 429}),
            "timeout": logfmt_line("x", level="ERROR", error="ETIMEDOUT: nope"),
            "transport": logfmt_line("x", level="ERROR", error="ECONNRESET: closed"),
            "mcp": logfmt_line("mcp transport error", error="boom"),
            "catalog": logfmt_line("Failed to fetch models.dev", level="ERROR"),
        }
        for expected, line in cases.items():
            record = logs.parse_line(line)
            self.assertEqual(logs.classify(record), expected, line)


class McpResetTests(unittest.TestCase):
    def test_mcp_econnreset_is_mcp_not_provider_5xx(self):
        """`ECONNRESET` raised by an MCP server is `mcp` - the core rule."""
        line = logfmt_line(
            "mcp transport error",
            error="SSE stream disconnected: TypeError: ECONNRESET: The socket "
                  "connection was closed unexpectedly.",
            server="wiki",
            directory="C:\\work")
        report_from([line])
        record = logs.parse_line(line)
        self.assertEqual(logs.classify(record), "mcp")

    def test_mcp_reset_never_reaches_provider_5xx(self):
        """Even with a 5xx status on the line, the MCP branch wins."""
        line = logfmt_line("mcp http request failed", level="ERROR",
                           server="mcp-obsidian",
                           error="ECONNRESET: closed", **{"http.status": 502})
        self.assertEqual(logs.classify(logs.parse_line(line)), "mcp")

    def test_reset_outside_mcp_stays_transport(self):
        """A reset with no MCP signal is the connection, not the provider."""
        line = logfmt_line("fetch failed", level="ERROR",
                           error="ECONNRESET: closed by peer")
        self.assertEqual(logs.classify(logs.parse_line(line)), "transport")


def report_from(lines, name="opencode.log"):
    """Parse a list of lines as one file and hand the report back."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return logs.read_log(str(path))


class RetryAndLimitTests(unittest.TestCase):
    def test_429_and_retrying_are_counted_apart(self):
        """A 429 is the provider refusing; a retry is it working - two numbers."""
        lines = [
            logfmt_line("throttled", level="ERROR", **{"http.status": 429}),
            logfmt_line("retrying MCP connect", server="wiki"),
            logfmt_line("retrying MCP connect", server="wiki"),
        ]
        report = report_from(lines)
        self.assertEqual(report["counts"]["usage-limit"], 1)
        self.assertEqual(report["retries"], 2)
        # A retry is not an error class of its own, and an MCP retry is `mcp`.
        self.assertEqual(report["counts"]["mcp"], 2)

    def test_a_429_line_is_not_counted_as_a_retry(self):
        """The two numbers cannot double-count one event."""
        line = logfmt_line("retrying after 429", level="ERROR",
                           **{"http.status": 429})
        report = report_from([line])
        self.assertEqual(report["counts"]["usage-limit"], 1)
        self.assertEqual(report["retries"], 0)

    def test_is_retry_reads_a_retry_word(self):
        """`retrying` in the message is a retry; a plain warn is not."""
        self.assertTrue(logs.is_retry(logs.parse_line(
            logfmt_line("retrying list MCP tools", server="wiki"))))
        self.assertFalse(logs.is_retry(logs.parse_line(
            logfmt_line("watcher started"))))


class AddressTests(unittest.TestCase):
    def test_line_without_directory_and_run_is_without_session(self):
        """No address means the honest bucket - never a guessed session."""
        line = logfmt_line("TimeoutError: timed out", level="ERROR", run=None)
        report = report_from([line])
        self.assertEqual(report["counts"]["timeout"], 1)
        self.assertEqual(report["without_session"], 1)
        self.assertIn(logs.WITHOUT_SESSION, report["sessions"])
        self.assertNotIn("timeout", report["sessions"])

    def test_addressed_line_lands_on_its_run(self):
        """A line with a run is attributed to it, not to the bucket."""
        line = logfmt_line("TimeoutError: timed out", level="ERROR",
                           run="abcd1234", directory="C:\\repo")
        report = report_from([line])
        self.assertEqual(report["without_session"], 0)
        self.assertEqual(report["sessions"]["abcd1234"], {"timeout": 1})

    def test_a_session_id_outranks_the_run_and_the_day_map_keeps_every_line(self):
        """`sessionID` is the address a panel row can open; the day map is not capped like `events`."""
        from harness.util.timeutil import UNDATED_DAY
        line = logfmt_line("TimeoutError: timed out", level="ERROR", run="proc1", sessionID="ses_a")
        self.assertEqual(logs.address_of(logs.parse_line(line)), "ses_a")
        undated = logfmt_line("TimeoutError: x", level="ERROR", run=None).replace(
            "timestamp=2026-11-22T06:34:37.375Z ", "")
        report = report_from([line, line.replace("2026-11-22", "2026-11-21"), undated])
        self.assertEqual(report["days"]["2026-11-22"]["ses_a"], {"timeout": 1})
        self.assertEqual(report["days"]["2026-11-21"]["ses_a"], {"timeout": 1})
        self.assertEqual(report["days"][UNDATED_DAY][logs.WITHOUT_SESSION], {"timeout": 1})

    def test_directory_alone_is_an_address(self):
        """A directory with no run still names where the line happened."""
        line = logfmt_line("TimeoutError: timed out", level="ERROR",
                           run=None, directory="C:\\repo")
        self.assertEqual(logs.address_of(logs.parse_line(line)), "C:\\repo")

    def test_retries_without_a_session_are_counted_apart(self):
        """A retry with no address is a number of its own, not a made-up one."""
        line = logfmt_line("retrying provider request", level="ERROR", run=None)
        report = report_from([line])
        self.assertEqual(report["retries"], 1)
        self.assertEqual(report["retries_without_session"], 1)


class EmptyAndMalformedTests(unittest.TestCase):
    def test_missing_log_directory_is_an_empty_state(self):
        """No logs on disk is `present=False`, no problem, no invented figure."""
        with tempfile.TemporaryDirectory() as tmp:
            absent = Path(tmp) / "no-logs-here"
            result = logs.collect(opencode_path=str(absent),
                                  kiro_root=str(absent))
            probe = logs.probe(str(absent), str(absent))
        self.assertFalse(result.present)
        self.assertEqual(result.problems, [])
        self.assertEqual(result.data["lines"], 0)
        self.assertEqual(result.data["errors"], 0)
        self.assertEqual(result.data["counts"], {name: 0 for name in
                                                 logs.ERROR_CLASSES + ("unknown",)})
        self.assertFalse(probe["available"])
        self.assertEqual(probe["paths"], [])

    def test_read_log_of_a_missing_file_does_not_raise(self):
        """The single-file reader is an empty state too, not an exception."""
        report = logs.read_log(str(Path(os.sep) / "no" / "such" / "opencode.log"))
        self.assertFalse(report["present"])
        self.assertEqual(report["lines"], 0)

    def test_malformed_line_is_counted_and_the_parse_continues(self):
        """One broken line costs the `malformed` counter, not the other lines.

        The planted line carries an error marker, so the reader tries to split
        it and fails - which is exactly the case the counter exists for (a line
        with no marker at all is skipped before the split and never parsed).
        """
        good = logfmt_line("upstream failed", level="ERROR", **{"http.status": 500})
        # A marker makes the reader attempt the line; a JSON record that never
        # closes is what the attempt cannot parse.
        lines = [good, '{"level":"error", "message":"broken', good]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "opencode.log"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            report = logs.read_log(str(path))
        self.assertEqual(report["lines"], 3)
        self.assertEqual(report["malformed"], 1)
        self.assertEqual(report["counts"]["provider-5xx"], 2)

    def test_a_key_with_no_value_is_not_malformed(self):
        """`error=` is an empty value, not a broken record: it still counts."""
        record = logs.parse_line("error= level=ERROR")
        self.assertEqual(record, {"error": "", "level": "ERROR"})
        self.assertEqual(logs.classify(record), logs.ERROR_CLASS_UNKNOWN)

    def test_unparseable_json_line_is_malformed(self):
        """A JSON-shaped line that is not valid JSON counts, and parsing goes on."""
        good = logfmt_line("upstream failed", level="ERROR", **{"http.status": 500})
        lines = [good, '{"level":"error", broken', good]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "opencode.log"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            report = logs.read_log(str(path))
        self.assertEqual(report["malformed"], 1)
        self.assertEqual(report["counts"]["provider-5xx"], 2)

    def test_blank_line_is_not_malformed(self):
        """A trailing blank line is not a broken record."""
        report = report_from([logfmt_line("x", level="ERROR", **{"http.status": 500}), ""])
        self.assertEqual(report["malformed"], 0)
        self.assertEqual(report["counts"]["provider-5xx"], 1)


class KiroShapeTests(unittest.TestCase):
    def test_kiro_json_line_parses_and_classifies(self):
        """The kiro log is JSON per line; the same reader must serve it."""
        line = json_line(
            "Failed to stream response chunks (inputSize=111794, "
            "historyMessages=2) {\"errno\":-4077,\"code\":\"ECONNRESET\","
            "\"syscall\":\"read\",\"name\":\"TimeoutError\"}",
            conversationId="sess_6088105e")
        record = logs.parse_line(line)
        # The error name outranks the transport code: a timeout ended the read.
        self.assertEqual(logs.classify(record), "timeout")
        self.assertEqual(logs.address_of(record), "sess_6088105e")

    def test_kiro_reset_without_a_timeout_name_is_transport(self):
        """A bare reset from kiro, with no timeout name, stays `transport`."""
        line = json_line(
            "Failed to stream response chunks {\"code\":\"ECONNRESET\"}",
            conversationId="sess_c")
        self.assertEqual(logs.classify(logs.parse_line(line)), "transport")

    def test_kiro_connection_reset_name_is_transport(self):
        """Kiro names the class (`ServerConnectionResetError`), not the code."""
        line = json_line("ServerConnectionResetError: aborted",
                         conversationId="sess_d")
        self.assertEqual(logs.classify(logs.parse_line(line)), "transport")

    def test_kiro_limit_with_a_400_status_is_still_a_limit(self):
        """A quota refusal arrives as 400; the error *name* is the reason."""
        line = json_line(
            "Failed to stream response chunks {\"$metadata\":{\"httpStatusCode\":400},"
            "\"name\":\"UsageLimitReachedError\"}",
            conversationId="sess_e")
        self.assertEqual(logs.classify(logs.parse_line(line)), "usage-limit")

    def test_kiro_quota_is_usage_limit(self):
        """Kiro's `MONTHLY_REQUEST_COUNT` refusal is a usage limit, not a 5xx."""
        line = json_line(
            "Failed to stream response chunks {\"$fault\":\"client\","
            "\"$metadata\":{\"httpStatusCode\":402},\"name\":"
            "\"ServiceQuotaExceededException\",\"reason\":\"MONTHLY_REQUEST_COUNT\"}",
            conversationId="sess_a")
        self.assertEqual(logs.classify(logs.parse_line(line)), "usage-limit")

    def test_kiro_log_directory_is_collected(self):
        """`<root>/<id>/kiro.log` is found under a directory, siblings ignored."""
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "20261122T040349194-50648"
            runtime.mkdir()
            (runtime / "kiro.log").write_text(
                json_line("UsageLimitReachedError: Usage limit reached",
                          conversationId="sess_b") + "\n", encoding="utf-8")
            result = logs.collect(opencode_path="", kiro_root=tmp)
        self.assertTrue(result.present)
        self.assertEqual(result.data["counts"]["usage-limit"], 1)
        self.assertEqual(result.data["sessions"]["sess_b"], {"usage-limit": 1})


class SplitterTests(unittest.TestCase):
    def test_quoted_value_keeps_its_spaces(self):
        """A message with spaces is one value, not five broken pairs."""
        record = logfmt.parse_line(
            'level=WARN message="mcp transport error" server=wiki', keys=None)
        self.assertEqual(record["message"], '"mcp transport error"')
        self.assertEqual(record["server"], "wiki")

    def test_escaped_quote_does_not_end_the_value(self):
        """`args="[\\"api\\",\\"get\\"]"` is one value with its escapes intact."""
        record = logfmt.parse_line(
            'message="cli starting" args="[\\"api\\",\\"get\\"]" role=cli', keys=None)
        self.assertEqual(record["args"], '"[\\"api\\",\\"get\\"]"')
        self.assertEqual(record["role"], "cli")

    def test_dotted_key_is_read(self):
        """`http.span` and `status.error` are keys, not a prefix and a word."""
        record = logfmt.parse_line(
            'message="x" http.span=429 status.error="boom"', keys=None)
        self.assertEqual(record["http.span"], "429")
        self.assertEqual(record["status.error"], '"boom"')

    def test_a_dotted_key_in_the_source_set_is_kept(self):
        """`http.status` is a dotted key the classifier needs, and it survives."""
        record = logfmt.parse_line('message="x" http.status=503')
        self.assertEqual(record["http.status"], "503")

    def test_a_key_glued_to_a_value_is_not_a_pair(self):
        """A `=` inside an unquoted value (`texts---query`) is not a new key."""
        record = logfmt.parse_line("level=ERROR note=abc---query", keys=None)
        self.assertEqual(record, {"level": "ERROR", "note": "abc---query"})

    def test_json_object_is_read_as_a_record(self):
        """A `{`-opening line goes through the JSON reader."""
        record = logfmt.parse_line('{"level":"error","message":"m"}')
        self.assertEqual(record, {"level": "error", "message": "m"})

    def test_line_with_no_pair_is_malformed(self):
        """No `key=value` anywhere is None, which the reader counts."""
        self.assertIsNone(logfmt.parse_logfmt("just some words"))
        self.assertIsNone(logfmt.parse_line(""))


class ReportShapeTests(unittest.TestCase):
    def test_sessions_map_sums_to_the_counts(self):
        """Every error lands in exactly one address and one class."""
        lines = [
            logfmt_line("x", level="ERROR", run="a", **{"http.status": 500}),
            logfmt_line("x", level="ERROR", run="a", **{"http.status": 503}),
            logfmt_line("timeout", level="ERROR", run="b"),
            logfmt_line("timeout", level="ERROR", run=None),
        ]
        report = report_from(lines)
        per_class = {}
        for bucket in report["sessions"].values():
            for name, count in bucket.items():
                per_class[name] = per_class.get(name, 0) + count
        self.assertEqual(per_class, {k: v for k, v in report["counts"].items() if v})
        self.assertEqual(report["without_session"], 1)

    def test_merge_sums_two_logs(self):
        """Two runtimes merge into one report: counts add, addresses stay."""
        first = {"present": True, "lines": 2, "malformed": 0, "errors": 1,
                 "retries": 0, "counts": {"timeout": 1}, "without_session": 0,
                 "retries_without_session": 0, "sessions": {"a": {"timeout": 1}},
                 "events": [], "events_truncated": False}
        second = {"present": True, "lines": 3, "malformed": 1, "errors": 1,
                  "retries": 1, "counts": {"mcp": 1}, "without_session": 1,
                  "retries_without_session": 1,
                  "sessions": {logs.WITHOUT_SESSION: {"mcp": 1}},
                  "events": [], "events_truncated": False}
        merged = logs.merge([first, second])
        self.assertTrue(merged["present"])
        self.assertEqual(merged["lines"], 5)
        self.assertEqual(merged["malformed"], 1)
        self.assertEqual(merged["retries"], 1)
        self.assertEqual(merged["counts"]["timeout"], 1)
        self.assertEqual(merged["counts"]["mcp"], 1)
        self.assertEqual(merged["without_session"], 1)
        self.assertIn("a", merged["sessions"])
        self.assertIn(logs.WITHOUT_SESSION, merged["sessions"])

    def test_collect_reads_an_opencode_file(self):
        """`collect` on one file returns it as a `SourceResult`, no problem."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "opencode.log"
            path.write_text(EVERY_CLASS, encoding="utf-8")
            result = logs.collect(opencode_path=str(path), kiro_root="")
        self.assertTrue(result.present)
        self.assertEqual(result.problems, [])
        self.assertEqual(result.data["errors"], 6)

    def test_resolve_prefers_the_state_dirs_own_log_over_the_owners(self):
        """A state dir with its own `opencode.log` is read alone, never beside the real one."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            own = Path(tmp) / logs.OPENCODE_LOG_NAME
            own.write_text(EVERY_CLASS, encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(logs.LOGS_ENV, None)
                self.assertEqual(logs.resolve_logs(tmp), (str(own), ""))
                self.assertEqual(logs.resolve_logs(str(Path(tmp) / "none")),
                                 (logs.OPENCODE_LOG, logs.KIRO_LOGS))
            with mock.patch.dict(os.environ, {logs.LOGS_ENV: "x.log"}):
                self.assertEqual(logs.resolve_logs(tmp), ("x.log", ""))

    def test_collect_with_a_cache_parses_once_until_the_file_moves(self):
        """The 1.4 s parse is kept under the fingerprint: same file, one parse."""
        from unittest import mock
        from harness.sources.cache import SourceCache
        cache = SourceCache()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "opencode.log"
            path.write_text(EVERY_CLASS, encoding="utf-8")
            with mock.patch.object(logs, "read_log", wraps=logs.read_log) as spy:
                first = logs.collect(str(path), "", cache=cache)
                again = logs.collect(str(path), "", cache=cache)
                self.assertEqual(spy.call_count, 1)
                self.assertIs(first, again)
                path.write_text(EVERY_CLASS + EVERY_CLASS, encoding="utf-8")
                self.assertEqual(logs.collect(str(path), "", cache=cache).data["errors"], 12)
                self.assertEqual(spy.call_count, 2)

    def test_classify_ignores_a_plain_info_line(self):
        """A line that is not an error is None, so it never inflates a count."""
        record = logs.parse_line(
            'timestamp=2026-11-22T06:34:37.375Z level=INFO run=r1 '
            'message="cli starting" role=cli')
        self.assertIsNone(logs.classify(record))


if __name__ == "__main__":
    unittest.main(verbosity=2)
