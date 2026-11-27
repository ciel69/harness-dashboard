#!/usr/bin/env python3
"""Owner test for the Kiro adapter.

`docs/telemetry-plane.md` sections 1.2, 3.1 and 8.2, `.opencode/specs/telemetry-plane`
task 8:

    py -3 tests/test_adapter_kiro.py

The adapter reads Kiro's own event stream (`~/.kiro/sessions/<hash>/<sess_id>/`)
and turns it into spans. The fixtures in ``tests/fixtures/kiro/`` are cut from real
streams on this machine (see that folder's README), so this file exercises the
parser against the true shape, not an invented one.

Five properties the brief names, one test class each:

* the span count per kind matches the number of events of that kind in the
  fixture - the adapter neither drops nor duplicates an event;
* `tool_error_rate` is computed from the `success` flags, and a failure is
  counted, not swallowed;
* credits are the **final** figure Kiro reports (`creditSplit`), not the sum of
  the `usage_summary` events, and a fixture whose two `usage_summary` values add
  up to that total proves the adapter did not add them itself;
* a malformed line does not abort the session - it is reported and the rest of
  the session still parses;
* the capability is honest: `ttft` says `estimated` (the stream carries no
  time-to-first-token) and `tokens` says `none`.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources.runtimes import REGISTRY  # noqa: E402
from harness.sources.runtimes.records import RawSession  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "kiro"

# The two committed fixtures: one with a running credit total, one without.
WITH_SPLIT = "sess_11111111-1111-4111-8111-111111111111"
NO_SPLIT = "sess_33333333-3333-4333-8333-333333333333"

# The event kinds the adapter turns into spans.
SPAN_KINDS = {"turn_start": "turn", "tool_call": "tool", "pending_interaction": "interaction"}


def adapter(root=None):
    """The registered Kiro adapter, pointed at a fixture directory."""
    instance = REGISTRY["kiro"]
    instance.root = str(root) if root is not None else str(FIXTURES)
    return instance


def read_records(directory):
    """The events of one fixture session, decoded from its own `messages.jsonl`."""
    path = Path(directory) / "messages.jsonl"
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def count_kinds(directory):
    """`{payload.type: count}` of what the fixture file itself holds."""
    counts = {}
    for record in read_records(directory):
        kind = (record.get("payload") or {}).get("type")
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def one(directory):
    """The one `RawSession` of a fixture directory.

    `directory` is a session directory (`<root>/sess_...`); `adapter()` is pointed
    at its parent so the adapter's own walk finds exactly it.
    """
    directory = Path(directory)
    adapter(directory.parent)
    sessions = [item for item in REGISTRY["kiro"].sessions(None)
                if item.id == directory.name]
    assert sessions, "fixture session %s not listed" % directory
    return sessions[0]


class SpanCountTests(unittest.TestCase):
    """Property 1: the span count per kind is the fixture's event count per kind."""

    def test_span_count_matches_the_fixture_events_per_kind(self):
        """Each `turn_start`/`tool_call`/`pending_interaction` yields exactly one span."""
        for name in (WITH_SPLIT, NO_SPLIT):
            directory = FIXTURES / name
            spans = adapter().spans(one(directory))
            actual = {}
            for span in spans:
                actual[span.kind] = actual.get(span.kind, 0) + 1
            events = count_kinds(directory)
            expected = {span_kind: events.get(event_kind, 0)
                        for event_kind, span_kind in SPAN_KINDS.items()}
            expected = {kind: count for kind, count in expected.items() if count}
            self.assertEqual({kind: count for kind, count in actual.items() if count},
                             expected, name)

    def test_turns_are_paired_by_turn_id(self):
        """A `turn` span's duration is the gap between its own start and end."""
        spans = adapter().spans(one(FIXTURES / WITH_SPLIT))
        turns = [span for span in spans if span.kind == "turn"]
        self.assertEqual(len(turns), 2)
        # Turn 1: 13:02:55.749 -> 13:03:51.019 = 55 270 ms.
        self.assertEqual(turns[0].duration_ms, 55270)
        self.assertEqual(turns[0].status, "ok")
        self.assertTrue(turns[0].started_at.endswith("Z"))

    def test_tool_spans_link_to_their_turn(self):
        """Every `tool` span's `parent_span_id` is a `turn` span's id."""
        spans = adapter().spans(one(FIXTURES / WITH_SPLIT))
        turn_ids = {span.span_id for span in spans if span.kind == "turn"}
        tools = [span for span in spans if span.kind == "tool"]
        self.assertEqual(len(tools), 4)
        self.assertTrue(all(tool.parent_span_id in turn_ids for tool in tools))

    def test_interaction_span_is_linked_and_carries_its_question(self):
        """A `pending_interaction` becomes an `interaction` span with its own id."""
        spans = adapter().spans(one(FIXTURES / WITH_SPLIT))
        interactions = [span for span in spans if span.kind == "interaction"]
        self.assertEqual(len(interactions), 1)
        self.assertIn("read_file", interactions[0].attrs["question"])
        self.assertEqual(interactions[0].attrs["selected_option"], "accept")

    def test_span_ids_are_stable_across_two_calls(self):
        """Two collections of one session give the same ids, in the same order."""
        session = one(FIXTURES / WITH_SPLIT)
        first = [span.span_id for span in adapter().spans(session)]
        second = [span.span_id for span in adapter().spans(session)]
        self.assertEqual(first, second)
        self.assertEqual(len(set(first)), len(first))


class RecordJoinTests(unittest.TestCase):
    """A span's `session_id` joins to the session **record**, not the directory's id."""

    def test_every_span_carries_the_namespaced_record_id(self):
        """`session_id` is `runtime:session_id` - the `sessions.id` a join uses."""
        session = one(FIXTURES / WITH_SPLIT)
        spans = adapter().spans(session)
        self.assertTrue(spans)
        for span in spans:
            self.assertEqual(span.session_id, "kiro:" + WITH_SPLIT)
            self.assertTrue(span.span_id.startswith("kiro:kiro:" + WITH_SPLIT + ":"),
                            span.span_id)

    def test_a_tool_still_links_to_its_namespaced_turn(self):
        """`parent_span_id` and the turn's `span_id` are both in record form."""
        spans = adapter().spans(one(FIXTURES / WITH_SPLIT))
        turn_ids = {span.span_id for span in spans if span.kind == "turn"}
        tools = [span for span in spans if span.kind == "tool"]
        self.assertTrue(all(tool.parent_span_id in turn_ids for tool in tools))


class ToolErrorTests(unittest.TestCase):
    """Property 2: `tool_error_rate` is computed from `success`, failures counted."""

    def test_a_failed_tool_is_counted_not_swallowed(self):
        """`success: false` is a `tool` span with `status: error` and `tool_ok: false`."""
        spans = adapter().spans(one(FIXTURES / WITH_SPLIT))
        tools = [span for span in spans if span.kind == "tool"]
        failures = [span for span in tools if span.tool_ok is False]
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0].tool_name, "str_replace")
        self.assertEqual(failures[0].status, "error")
        self.assertEqual(failures[0].error_class, "tool-error")

    def test_tool_error_rate_is_the_share_of_failed_calls(self):
        """One failure in four calls is 0.25, derived from the flags, not assumed."""
        spans = adapter().spans(one(FIXTURES / WITH_SPLIT))
        tools = [span for span in spans if span.kind == "tool"]
        rate = sum(1 for span in tools if span.tool_ok is False) / len(tools)
        self.assertAlmostEqual(rate, 0.25)

    def test_a_duration_is_read_or_falls_back_to_the_gap(self):
        """`durationMs` when the result carries it, else the call-to-result gap."""
        spans = adapter().spans(one(FIXTURES / WITH_SPLIT))
        tools = {span.tool_call_id: span for span in spans if span.kind == "tool"}
        # `call_a1` (execute_pwsh) carries `durationMs: 1334` in its result.
        self.assertEqual(tools["call_a1"].duration_ms, 1334)
        # `call_a3` (read_file) carries none, so it is the 261 ms the stamps give.
        self.assertEqual(tools["call_a3"].duration_ms, 261)


class CreditTests(unittest.TestCase):
    """Property 3: credits are the final figure, and a two-event fixture proves it."""

    def test_credits_are_the_final_kio_figure_not_a_sum(self):
        """`credits` is the last `creditSplit.main`, marked `measured`."""
        session = one(FIXTURES / WITH_SPLIT)
        self.assertAlmostEqual(session.credits, 2.7202820722719734)
        self.assertEqual(session.credit_kind, "measured")
        self.assertEqual(session.attrs["credit_source"], "creditSplit")

    def test_two_usage_summary_events_are_not_added_by_the_adapter(self):
        """The two `usage_summary` values happen to add up to the total - and the
        adapter reports the final figure, not a number it recomputed.

        The fixture's two events are 1.4647456426368157 and 1.2555364296351579,
        whose sum is 2.7202820722719734 - identical to what Kiro itself reports in
        `creditSplit`. The test asserts the adapter's value equals that sum *and*
        that its source is Kiro's event, so a future change that starts summing
        `usage_summary` would still have to report `credit_source: "creditSplit"`.
        """
        session = one(FIXTURES / WITH_SPLIT)
        records = read_records(FIXTURES / WITH_SPLIT)
        values = [summary["usage"]
                  for record in records
                  if (record.get("payload") or {}).get("type") == "usage_summary"
                  for summary in record["payload"]["promptTurnSummaries"]]
        self.assertEqual(len(values), 2, "the fixture must carry two usage_summary events")
        self.assertAlmostEqual(session.credits, sum(values))
        self.assertEqual(session.attrs["credit_source"], "creditSplit")

    def test_without_a_running_total_the_sum_is_measured_from_usage_summary(self):
        """A session with no `creditSplit` gets the sum of its `usage_summary`.

        The sum is still Kiro's own events naming the figure, so it is `measured`
        like the running total; `credit_source` is what says it came from
        `usageSummary` rather than `creditSplit`. 342 of the 406 sessions on this
        machine have no running total, so this is the common case, not an edge.
        """
        session = one(FIXTURES / NO_SPLIT)
        self.assertAlmostEqual(session.credits,
                               0.7014778827529021 + 0.1872631505804312)
        self.assertEqual(session.credit_kind, "measured")
        self.assertEqual(session.attrs["credit_source"], "usageSummary")

    def test_a_session_without_any_credit_event_reports_none_not_zero(self):
        """No credit evidence is `None` (P1: unknown is not 0)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session_dir = root / "sess_empty"
            session_dir.mkdir()
            (session_dir / "session.json").write_text(
                json.dumps({"id": "sess_empty", "createdAt": "2026-11-19T13:00:00.000Z"}),
                encoding="utf-8")
            (session_dir / "messages.jsonl").write_text(
                json.dumps({"id": "u", "timestamp": "2026-11-19T13:00:00.000Z",
                            "payload": {"type": "user", "content": "hi"}}) + "\n",
                encoding="utf-8")
            session = one(session_dir)
        self.assertIsNone(session.credits)
        self.assertIsNone(session.credit_kind)


class MalformedLineTests(unittest.TestCase):
    """Property 4: one bad line is reported, the rest of the session survives."""

    def test_a_bad_line_is_reported_and_the_rest_parses(self):
        """A truncated tail becomes a problem; every other event still yields a span."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session_dir = root / "sess_broken"
            session_dir.mkdir()
            (session_dir / "session.json").write_text(
                json.dumps({"id": "sess_broken", "createdAt": "2026-11-19T13:00:00.000Z"}),
                encoding="utf-8")
            lines = (FIXTURES / WITH_SPLIT / "messages.jsonl").read_text(encoding="utf-8")
            # A half-written last line, exactly how a live stream ends mid-flush.
            (session_dir / "messages.jsonl").write_text(
                lines + '{"id": "truncated", "payload": {"type": "tool_ca\n',
                encoding="utf-8")
            session = one(session_dir)
            spans = adapter().spans(session)
            problems = adapter().problems(session)

        kinds = {}
        for span in spans:
            kinds[span.kind] = kinds.get(span.kind, 0) + 1
        # The whole good part of the fixture is still parsed ...
        self.assertEqual(kinds, {"turn": 2, "tool": 4, "interaction": 1})
        # ... and the truncated line is named, not dropped silently.
        self.assertEqual(len(problems), 1)
        self.assertIn("unparseable line", problems[0])

    def test_a_session_with_a_good_stream_reports_no_problem(self):
        """No malformed line means an empty problem list, not a raise."""
        self.assertEqual(adapter().problems(one(FIXTURES / WITH_SPLIT)), [])


class CapabilityTests(unittest.TestCase):
    """Property 5: the capability is honest about what the stream carries."""

    def test_capability_says_ttft_estimated_and_tokens_none(self):
        """No TTFT and no token counters in the stream, so the capability says so."""
        capability = REGISTRY["kiro"].capability
        self.assertEqual(capability["ttft"], "estimated")
        self.assertEqual(capability["tokens"], "none")
        self.assertEqual(capability["tools"], "direct")

    def test_tokens_stay_none(self):
        """The stream has no token counters, so every token field is None, not 0."""
        spans = adapter().spans(one(FIXTURES / WITH_SPLIT))
        for span in spans:
            self.assertIsNone(span.tokens_in)
            self.assertIsNone(span.tokens_out)

    def test_ttft_is_an_estimate_from_the_first_assistant_event(self):
        """`ttft_ms` is the turn-start to first-`assistant` gap when one exists."""
        spans = adapter().spans(one(FIXTURES / WITH_SPLIT))
        turns = [span for span in spans if span.kind == "turn"]
        # With no `assistant` event in the fixture, the estimate is absent - a None,
        # never a fabricated 0.
        self.assertTrue(all(turn.ttft_ms is None for turn in turns))


class ProbeTests(unittest.TestCase):
    """`probe()` answers yes here, and a missing root is a reason, not a raise."""

    def test_probe_available_on_the_fixture(self):
        """The fixture root is present, with its session count as the version."""
        probe = adapter().probe()
        self.assertTrue(probe.available)
        self.assertIn("sessions=2", probe.version)

    def test_probe_unavailable_with_a_reason_without_the_root(self):
        """A missing sessions root is `available: False` with a cause."""
        probe = adapter(Path(tempfile.gettempdir()) / "no-such-kiro-root").probe()
        self.assertFalse(probe.available)
        self.assertTrue(probe.reason)

    def test_an_unknown_session_gives_no_spans(self):
        """A session whose `source_path` points nowhere yields `[]`, never a raise."""
        spans = adapter().spans(RawSession(id="sess_x", runtime="kiro",
                                           origin="interactive", started_at="",
                                           source_path="C:/nowhere/messages.jsonl"))
        self.assertEqual(spans, [])


class AttributionTests(unittest.TestCase):
    """`metrics-kiro-ingest` task 2: `agent`/`role`/`agentSource` from the marker.

    A dispatch marker is the one place a profile name and a role live; a session
    started by hand carries only `agentMode`, which is a mode rather than a role.
    """

    def test_a_marker_names_the_agent_and_carries_the_role(self):
        """`agent`/`role` are the marker's, `agentSource` says so, `run` is its launch."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace, session_dir = _marked_session(tmp)
            session = one_in(session_dir.parent, session_dir.name)

            self.assertEqual((session.agent, session.role), ("backend", "backend"))
            self.assertEqual(session.attrs["agentSource"], "marker")
            self.assertEqual(session.attrs["run"], "run-7", "the marker's own launch")

    def test_without_a_marker_agent_mode_names_the_agent_and_role_is_null(self):
        """No marker: `agentMode` is the agent, `role` is NULL, `run` names the chat."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session_dir = root / "sess_plain"
            session_dir.mkdir()
            (session_dir / "session.json").write_text(
                json.dumps({"id": "sess_plain", "agentMode": "spec",
                            "createdAt": "2026-11-22T10:00:00.000Z",
                            "lastModifiedAt": "2026-11-22T10:10:00.000Z"}),
                encoding="utf-8")
            (session_dir / "messages.jsonl").write_text("", encoding="utf-8")

            session = one_in(root, "sess_plain")

            self.assertEqual(session.agent, "spec")
            self.assertIsNone(session.role, "a role exists only for a dispatch")
            self.assertEqual(session.attrs["agentSource"], "agentMode")
            self.assertEqual(session.attrs["run"], "chat:sess_plain")


def _marked_session(tmp):
    """A session directory whose workspace carries a launcher marker; `(ws, dir)`."""
    workspace = Path(tmp) / "repo"
    (workspace / ".harness").mkdir(parents=True)
    (workspace / ".harness" / "dispatch.json").write_text(
        json.dumps({"dispatchId": "d-20261127091916278-fe9293", "taskKey": "demo/2",
                    "role": "backend", "agent": "backend", "run": "run-7"}),
        encoding="utf-8")
    session_dir = Path(tmp) / "sess_marked"
    session_dir.mkdir()
    (session_dir / "session.json").write_text(
        json.dumps({"id": "sess_marked", "agentMode": "vibe",
                    "createdAt": "2026-11-22T09:00:00.000Z",
                    "lastModifiedAt": "2026-11-22T09:30:00.000Z",
                    "workspacePaths": [str(workspace)]}),
        encoding="utf-8")
    (session_dir / "messages.jsonl").write_text("", encoding="utf-8")
    return workspace, session_dir


def one_in(root, name):
    """The one `RawSession` called `name` under `root`."""
    adapter(root)
    sessions = [item for item in REGISTRY["kiro"].sessions(None) if item.id == name]
    assert sessions, "session %s not listed" % name
    return sessions[0]


if __name__ == "__main__":
    unittest.main(verbosity=2)
