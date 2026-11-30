#!/usr/bin/env python3
"""Owner test for the opencode adapter, the join ladder and the token check.

`docs/telemetry-plane.md` sections 1.4, 3.1, 3.2 and 13 (P1):

    py -3 tests/test_adapter_opencode.py

Six properties the brief names, one test class each, plus the reconciliation:

* the turn-span token sum equals the session's own token blocks on a synthetic
  store this file builds (`tests/fixtures/opencode_store.py`);
* span ids are stable across two calls - a re-ingest upserts, it never duplicates;
* a tool part yields a `tool` span whose `parent_span_id` its turn's id;
* a directory with `.harness/dispatch.json` gives `join_kind = session-id` and
  the dispatch id the launcher wrote;
* a directory without it falls back to `dir`/`none`, not to an exception;
* a message with an error record surfaces `status: "error"` and its class.

`ReconcileTests` is the `token-drift` half: `sources/telemetry.py` is arithmetic,
so a drifted store is a deliberate fixture rather than a broken one. `StoreGapTests`
is its sibling: the store's own column disagreeing with its own rows - ahead or
behind - is a printed finding with exit 0, never a fatal `token-drift`.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import contextlib
import io
import json
import importlib.util
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
for path in (str(ROOT), str(FIXTURES)):
    if path not in sys.path:
        sys.path.insert(0, path)

import opencode_store  # noqa: E402  (the synthetic store builder)
from harness.sources import telemetry  # noqa: E402
from harness.sources.runtimes import REGISTRY  # noqa: E402
from harness.sources.runtimes import opencode as opencode_adapter  # noqa: E402
from harness.sources.runtimes.join import (  # noqa: E402
    JOIN_DIR,
    JOIN_NONE,
    JOIN_SESSION_ID,
    join_of,
    read_marker,
)
from harness.sources.runtimes.records import RawSession  # noqa: E402
from harness.sources.sessions import read_session_facts  # noqa: E402
from harness.sources.transcript import per_turn_counters, read_transcript  # noqa: E402

# The acceptance script, loaded as a module so a test can call its `main` with a
# fixture store. Loaded per test rather than once: importing it reads nothing, but
# a shared module would make the order of two tests observable.
CHECK = ROOT / "scripts" / "harness-telemetry-check.py"


def check_module():
    """The telemetry check script as a fresh module object."""
    spec = importlib.util.spec_from_file_location("harness_telemetry_check", CHECK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

# The worktree this repository's own dispatches use; the marker's `taskKey` is
# what a real launcher writes (`orca-orch.ps1 start`).
MARKER = {"dispatchId": "d-20261122043536606-7d9266",
          "taskKey": "harness-dashboard/tp-6", "role": "backend",
          "agent": "backend", "runtime": "opencode", "model": "plusvibe/x",
          "startedAt": "2026-11-22T04:35:36Z"}

# Three assistant messages whose counters are the store's own per-request shape:
# the second and third repeat the block twice, exactly as the live store writes a
# message and its anchor, so the sum is not twice the request.
TOKENS = [
    opencode_store.tokens(inn=29030, out=83, read=0),
    opencode_store.tokens(inn=1676, out=63, read=29056),
    opencode_store.tokens(inn=193, out=78, read=30720),
]


def session(identifier, directory, messages, **extra):
    """One session row for `opencode_store.build`."""
    row = {"id": identifier, "directory": directory,
           "time_created": 1794000000000, "time_updated": 1794000009000,
           "messages": messages}
    row.update(extra)
    return row


def chat(prefix, tokens, created=1794000000000, tools=(), error=None, drop=()):
    """A run of assistant messages and one `user` row, in the store's order.

    `drop` names the indices of `tokens` whose row is left out of the store, so a
    test can build a store the adapter can never reach in full.
    """
    messages = [{"id": prefix + "-user", "type": "user", "time_created": created,
                 "data": {"text": "hi"}}]
    for index, block in enumerate(tokens):
        if index in drop:
            continue
        messages.append(opencode_store.assistant(
            "%s-%d" % (prefix, index), block, created + index * 1000,
            content=list(tools[index]) if index < len(tools) else [],
            error=error if index == 0 else None))
    return messages


class StoreCase(unittest.TestCase):
    """A temp store per test, and an adapter pointed at it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = self.root / "opencode.db"

    def tearDown(self):
        self.tmp.cleanup()

    def adapter(self, **kwargs):
        instance = REGISTRY["opencode"]
        instance.store = kwargs.get("store", str(self.store))
        instance.state_dir = kwargs.get("state_dir")
        return instance


class ProbeTests(StoreCase):
    def test_probe_available_when_the_store_exists(self):
        """`probe()` answers yes with the store as its root and a version."""
        opencode_store.build(self.store, [session("ses_a", None, [])])
        probe = self.adapter().probe()
        self.assertTrue(probe.available)
        self.assertEqual(probe.root, str(self.store))
        self.assertTrue(probe.version)

    def test_probe_unavailable_with_a_reason_without_the_store(self):
        """A missing store is `available: False` with a cause, never a raise."""
        probe = self.adapter().probe()
        self.assertFalse(probe.available)
        self.assertTrue(probe.reason)

    def test_capability_is_honest_about_ttft(self):
        """`tokens`/`tools`/`ttft` are direct - TTFT is read from the store's own stamps."""
        capability = REGISTRY["opencode"].capability
        self.assertEqual(capability["tokens"], "direct")
        self.assertEqual(capability["tools"], "direct")
        self.assertEqual(capability["ttft"], "direct")


class TurnSpanTests(StoreCase):
    def test_one_turn_span_per_assistant_message(self):
        """Every assistant row is a turn, with the message's own counters."""
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        spans = self.adapter().spans(RawSession(id="ses_a", runtime="opencode",
                                                origin="interactive", started_at=""))
        turns = [span for span in spans if span.kind == "turn"]
        self.assertEqual(len(turns), 3)
        self.assertEqual([turn.tokens_in for turn in turns], [29030, 1676, 193])
        self.assertEqual(turns[0].tokens_cache_read, 0)
        self.assertEqual(turns[2].tokens_cache_read, 30720)

    def test_turn_sum_equals_the_sum_of_the_sessions_token_blocks(self):
        """The span sum is the store's own counters, read once per message."""
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        adapter = self.adapter()
        spans = adapter.spans(RawSession(id="ses_a", runtime="opencode",
                                         origin="interactive", started_at=""))
        implied = telemetry.turn_sum(spans)
        self.assertEqual(implied["input"], 29030 + 1676 + 193)
        self.assertEqual(implied["output"], 83 + 63 + 78)
        self.assertEqual(implied["cached"], 0 + 29056 + 30720)
        block = {"input": 29030 + 1676 + 193, "output": 83 + 63 + 78,
                 "cache": {"read": 0 + 29056 + 30720, "write": 0}}
        self.assertTrue(telemetry.compare_tokens(spans, block))

    def test_turn_carries_model_times_and_finish_reason(self):
        """A turn reads the message's model, its clocks and its `finish`."""
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        turn = self.adapter().spans(RawSession(id="ses_a", runtime="opencode",
                                               origin="interactive", started_at=""))[0]
        self.assertEqual(turn.model, "deepseek-v4.1-flash-1017")
        self.assertEqual(turn.finish_reason, "tool-calls")
        self.assertEqual(turn.status, "ok")
        self.assertTrue(turn.started_at.endswith("Z"))
        self.assertEqual(turn.duration_ms, 500)

    def test_spans_of_an_unknown_session_are_empty(self):
        """A session the store does not have gives `[]`, not an exception."""
        opencode_store.build(self.store, [session("ses_a", None, [])])
        spans = self.adapter().spans(RawSession(id="ses_missing", runtime="opencode",
                                                origin="interactive", started_at=""))
        self.assertEqual(spans, [])

    def test_spans_do_not_publish_ttft(self):
        """`ttft_ms` stays `None` on every span: the probe's artifact is the one path.

        R2.3: `direct` names how the number is obtained, not a promise to put it
        into a recorded span - a filled field would reach the journal and the
        bundle sums, which is a different unit with its own gate.
        """
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        spans = self.adapter().spans(RawSession(id="ses_a", runtime="opencode",
                                                origin="interactive", started_at=""))
        self.assertTrue(spans)
        self.assertTrue(all(span.ttft_ms is None for span in spans))


class StabilityTests(StoreCase):
    def test_span_ids_are_stable_across_two_calls(self):
        """Two collections of one session give the same ids, in the same order."""
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        adapter = self.adapter()
        call = lambda: adapter.spans(RawSession(id="ses_a", runtime="opencode",
                                                origin="interactive", started_at=""))
        first, second = call(), call()
        self.assertEqual([span.span_id for span in first],
                         [span.span_id for span in second])
        self.assertEqual(len({span.span_id for span in first}), len(first))

    def test_a_reingest_upserts_instead_of_duplicating(self):
        """A span id written twice into a primary-key table is one row."""
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        adapter = self.adapter()
        spans = adapter.spans(RawSession(id="ses_a", runtime="opencode",
                                         origin="interactive", started_at=""))
        rows = {}
        for _round in range(2):
            for span in adapter.spans(RawSession(id="ses_a", runtime="opencode",
                                                 origin="interactive", started_at="")):
                rows[span.span_id] = span.kind
        self.assertEqual(len(rows), len(spans))

    def test_span_id_names_the_runtime_session_and_kind(self):
        """Section 3.1's shape, with the record's namespaced session: `<rt>:<rt>:<id>:<kind>`."""
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        turn = self.adapter().spans(RawSession(id="ses_a", runtime="opencode",
                                               origin="interactive", started_at=""))[0]
        self.assertEqual(turn.span_id.split(":")[:4],
                         ["opencode", "opencode", "ses_a", "turn"])
        self.assertEqual(turn.kind, "turn")
        self.assertEqual(turn.session_id, "opencode:ses_a",
                         "the record id the sessions table keys on, not the store's raw id")


class ToolSpanTests(StoreCase):
    def test_a_tool_part_yields_a_span_linked_to_its_turn(self):
        """`parent_span_id` is the turn's id, and the call is named and ok."""
        part = opencode_store.tool_part("call_1", "read")
        messages = chat("m", TOKENS, tools=[[part], [], []])
        opencode_store.build(self.store, [session("ses_a", None, messages)])
        spans = self.adapter().spans(RawSession(id="ses_a", runtime="opencode",
                                                origin="interactive", started_at=""))
        turn = [span for span in spans if span.kind == "turn"][0]
        tools = [span for span in spans if span.kind == "tool"]
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0].parent_span_id, turn.span_id)
        self.assertEqual(tools[0].tool_name, "read")
        self.assertEqual(tools[0].tool_call_id, "call_1")
        self.assertTrue(tools[0].tool_ok)

    def test_a_failed_tool_part_is_ok_false(self):
        """`state.status == "error"` is `tool_ok=False` and a `tool-error` class."""
        part = opencode_store.tool_part("call_2", "shell", status="error")
        messages = chat("m", TOKENS, tools=[[part], [], []])
        opencode_store.build(self.store, [session("ses_a", None, messages)])
        spans = self.adapter().spans(RawSession(id="ses_a", runtime="opencode",
                                                origin="interactive", started_at=""))
        tool = [span for span in spans if span.kind == "tool"][0]
        self.assertFalse(tool.tool_ok)
        self.assertEqual(tool.status, "error")
        self.assertEqual(tool.error_class, "unknown")

    def test_tool_count_matches_the_store_fact(self):
        """The spans reproduce `tool_calls` the fact reader counted."""
        parts = [[opencode_store.tool_part("c1", "read"),
                  opencode_store.tool_part("c2", "shell")], [], []]
        messages = chat("m", TOKENS, tools=parts)
        opencode_store.build(self.store, [session("ses_a", None, messages)])
        adapter = self.adapter()
        facts = read_session_facts(adapter.store)["sessions"]
        spans = adapter.spans(RawSession(id="ses_a", runtime="opencode",
                                         origin="interactive", started_at=""))
        self.assertEqual(telemetry.work_totals(spans), (3, 2, 0))
        self.assertTrue(telemetry.compare_work(spans, facts[0]))


class ErrorStatusTests(StoreCase):
    def test_an_error_record_surfaces_status_and_class(self):
        """A message carrying `error` is `status: "error"` with its own type."""
        messages = chat("m", TOKENS[:1],
                        error={"type": "provider.error", "message": "no models loaded"})
        opencode_store.build(self.store, [session("ses_a", None, messages)])
        turn = self.adapter().spans(RawSession(id="ses_a", runtime="opencode",
                                               origin="interactive", started_at=""))[0]
        self.assertEqual(turn.status, "error")
        self.assertEqual(turn.error_class, "provider.error")

    def test_an_error_without_a_type_is_class_unknown(self):
        """`error: {}` is still an error, and its class is not invented."""
        messages = chat("m", TOKENS[:1], error={})
        opencode_store.build(self.store, [session("ses_a", None, messages)])
        turn = self.adapter().spans(RawSession(id="ses_a", runtime="opencode",
                                               origin="interactive", started_at=""))[0]
        self.assertEqual(turn.status, "error")
        self.assertEqual(turn.error_class, "unknown")


class JoinTests(unittest.TestCase):
    """The ladder of section 3.2, against a real directory on disk."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name) / "worktree"
        self.directory.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def marker(self, payload=None, raw=None):
        """Write `.harness/dispatch.json` under the worktree."""
        target = self.directory / ".harness"
        target.mkdir(exist_ok=True)
        (target / "dispatch.json").write_text(
            raw if raw is not None else json.dumps(payload or MARKER), encoding="utf-8")

    def test_a_marker_raises_the_join_to_session_id(self):
        """`.harness/dispatch.json` gives `session-id` at 1.0 and the dispatch id."""
        self.marker()
        joined = join_of(str(self.directory))
        self.assertEqual(joined["join_kind"], JOIN_SESSION_ID)
        self.assertEqual(joined["join_confidence"], 1.0)
        self.assertEqual(joined["dispatch_id"], MARKER["dispatchId"])
        self.assertEqual(joined["task_key"], MARKER["taskKey"])

    def test_a_session_row_carries_the_marker_join(self):
        """The adapter's `RawSession` is `origin: dispatch` with the marker's ids."""
        self.marker()
        with tempfile.TemporaryDirectory() as tmp:
            store = opencode_store.build(
                Path(tmp) / "opencode.db",
                [session("ses_a", str(self.directory), chat("m", TOKENS))])
            adapter = REGISTRY["opencode"]
            adapter.store, adapter.state_dir = str(store), None
            raw = [item for item in adapter.sessions(None) if item.id == "ses_a"][0]
        self.assertEqual(raw.join_kind, "session-id")
        self.assertEqual(raw.join_confidence, 1.0)
        self.assertEqual(raw.dispatch_id, MARKER["dispatchId"])
        self.assertEqual(raw.task_key, MARKER["taskKey"])
        self.assertEqual(raw.origin, "dispatch")

    def test_without_a_marker_the_join_falls_through(self):
        """No marker is `dir` inside a repository and `none` outside one."""
        inside = join_of("E:/my-projects/cinderhold/worktree-a")
        self.assertEqual(inside["join_kind"], JOIN_DIR)
        self.assertEqual(inside["join_confidence"], 0.5)
        self.assertIsNone(inside["dispatch_id"])
        outside = join_of("C:/Users/alex4/AppData/Local/Temp/scratch")
        self.assertEqual(outside["join_kind"], JOIN_NONE)
        self.assertEqual(outside["join_confidence"], 0.0)

    def test_a_damaged_marker_is_treated_as_absent(self):
        """A marker without a `dispatchId`, or not JSON, does not raise."""
        for raw, payload in (("not json", None), (json.dumps({}), None),
                             (json.dumps({"dispatchId": "  "}), None)):
            self.marker(payload=payload, raw=raw)
            joined = join_of("E:/my-projects/cinderhold/worktree-a")
            self.assertEqual(joined["join_kind"], JOIN_DIR, raw)
            self.assertIsNone(joined["dispatch_id"], raw)

    def test_read_marker_of_a_missing_directory_is_none(self):
        """A directory that is not there answers `None`, never `FileNotFoundError`."""
        self.assertIsNone(read_marker(str(Path(self.tmp.name) / "nope")))
        self.assertIsNone(read_marker(None))


class RecordJoinTests(StoreCase):
    """The span's `session_id` joins to the session **record**, not the raw store id.

    Found in the live journal on 22 Nov 2026: 4 701 spans were written under the
    store's bare id, and `select count(*) from spans where session_id in
    (select id from sessions)` returned 0 - the drill-down, the tool-error count
    and the TTFT column all read that join. The session is written by the real
    adapter through `REGISTRY.raw_session`; the join key is the record id the
    session fact carries (`opencode:ses_a`), which is what the frozen span rows
    from before the freeze were written against.

    The `spans` table is now frozen, so an ingest pass writes none: the first two
    cases below plant the spans the old writer produced and read them back
    through the same join, and the third asserts the freeze from the pass itself.
    """

    def write_pass(self, messages):
        """One ingest pass over a store holding `ses_a`; returns the journal path."""
        from harness.journal_writer import ingest_target
        from harness.sources import runtimes, sessions as sessions_module
        from harness.telemetry.ingest import ingest

        opencode_store.build(self.store, [session("ses_a", None, messages)])
        journal = self.root / "harness.db"
        problems = []
        conn = ingest_target.connect(str(journal), problems)
        self.assertEqual(problems, [])
        ingest_target.close(conn)
        summary = ingest(str(journal), store=str(self.store), now="2026-11-22T12:00:00Z",
                         journal=ingest_target, reader=sessions_module,
                         registry=runtimes.REGISTRY.bind(store=str(self.store)))
        self.assertEqual(summary["problems"], [])
        return journal, summary

    def plant_spans(self, journal):
        """Frozen history: two span rows keyed to the record id, planted with SQL.

        The real span ids an adapter produces for this session: a `turn` and its
        `tool` nested under it by `parent_span_id`, attached to `opencode:ses_a`
        - the record id, never the store's bare `ses_a`.
        """
        conn = sqlite3.connect(str(journal))
        try:
            conn.executemany(
                "INSERT INTO spans (span_id, session_id, kind, parent_span_id, tool_name,"
                " capability, updated_at) VALUES (?,?,?,?,?,?,?)",
                [("opencode:ses_a:turn:0", "opencode:ses_a", "turn", None, None,
                  "transcript", "2026-11-22T09:00:00Z"),
                 ("opencode:ses_a:tool:1", "opencode:ses_a", "tool",
                  "opencode:ses_a:turn:0", "read", "transcript",
                  "2026-11-22T09:00:00Z")])
            conn.commit()
        finally:
            conn.close()

    def test_a_span_joins_its_session_by_session_id(self):
        """Acceptance: `session_id = sessions.id` returns the session's spans."""
        journal, summary = self.write_pass(chat("m", TOKENS, tools=[[opencode_store.tool_part("call_1", "read")]]))
        self.plant_spans(journal)
        conn = sqlite3.connect(str(journal))
        try:
            joined = conn.execute(
                "SELECT COUNT(*) FROM spans JOIN sessions ON spans.session_id = sessions.id"
            ).fetchone()[0]
            total = conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0]
            record = conn.execute("SELECT id FROM sessions").fetchone()[0]
        finally:
            conn.close()
        # `metrics-kiro-ingest` 3 turned the span freeze off (`ingest_target.SPANS_WRITABLE`):
        # a pass now writes the adapter's own spans beside the planted history.
        self.assertGreater(summary["spans"], 0, "the pass wrote the adapter's spans")
        self.assertEqual(total, joined, "every planted span joins its session record")
        self.assertGreater(total, 0, "the planted history is there to join")
        self.assertEqual(record, "opencode:ses_a")

    def test_the_tree_query_returns_the_turns_and_their_tools(self):
        """The join yields one turn with its tool - read off the journal, no view.

        The spans are frozen history planted by `plant_spans`; the pass writes
        none of them, so this reads exactly those two rows over the join. The
        drill-down view that used to render the tree (`views/session_detail.py`)
        is deleted by otel-metrics item 18, so the join is asserted where it
        lives: the spans a session's record id owns and the turn a tool hangs
        under.
        """
        journal, _summary = self.write_pass(
            chat("m", TOKENS, tools=[[opencode_store.tool_part("call_1", "read")]]))
        self.plant_spans(journal)
        conn = sqlite3.connect(str(journal))
        conn.row_factory = sqlite3.Row
        try:
            spans = [dict(row) for row in conn.execute(
                "SELECT * FROM spans WHERE session_id = ? ORDER BY kind, span_id",
                ("opencode:ses_a",))]
        finally:
            conn.close()
        self.assertEqual({span["kind"] for span in spans}, {"turn", "tool"})
        turn = next(span for span in spans if span["kind"] == "turn")
        tool = next(span for span in spans if span["kind"] == "tool")
        self.assertEqual(tool["parent_span_id"], turn["span_id"],
                         "the tool does not hang under its turn")
        self.assertEqual(tool["tool_name"], "read")
        self.assertEqual({span["capability"] for span in spans}, {"transcript"})

    def test_a_span_without_its_session_record_still_joins_later(self):
        """A span of an un-ingested session is written under the record id."""
        from harness.sources.runtimes import opencode as opencode_adapter

        opencode_store.build(self.store, [session("ses_orphan", None, chat("m", TOKENS[:1]))])
        spans = self.adapter().spans(RawSession(id="ses_orphan", runtime="opencode",
                                                origin="interactive", started_at=""))
        self.assertTrue(spans)
        prefix = "opencode:opencode:ses_orphan:"
        for span in spans:
            self.assertEqual(span.session_id, "opencode:ses_orphan")
            self.assertTrue(span.span_id.startswith(prefix), span.span_id)
            # The form is idempotent: applying it again changes nothing.
            self.assertEqual(opencode_adapter._form(span.span_id), span.span_id)


class ReconcileTests(unittest.TestCase):
    """`token-drift` is the fatal half: a broken store really exits 1."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = self.root / "opencode.db"

    def tearDown(self):
        self.tmp.cleanup()

    def adapter(self):
        instance = REGISTRY["opencode"]
        instance.store, instance.state_dir = str(self.store), None
        return instance

    def spans(self):
        return self.adapter().spans(RawSession(id="ses_a", runtime="opencode",
                                               origin="interactive", started_at=""))

    def test_a_faithful_store_agrees(self):
        """Spans and the store's own work counters agree on an honest store."""
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        fact = read_session_facts(str(self.store))["sessions"][0]
        self.assertTrue(telemetry.compare_work(self.spans(), fact))

    def test_a_session_row_with_fewer_turns_is_token_drift(self):
        """A store whose `turn_count` the spans do not reach is a drift."""
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        fact = dict(read_session_facts(str(self.store))["sessions"][0])
        fact["turn_count"] = fact["turn_count"] + 1
        self.assertFalse(telemetry.compare_work(self.spans(), fact))

    def test_a_broken_store_exits_one(self):
        """The script returns 1 on a store the adapter can no longer reproduce."""
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        script = ROOT / "scripts" / "harness-telemetry-check.py"
        self.assertTrue(script.is_file())
        spec = importlib.util.spec_from_file_location("harness_telemetry_check", script)
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
        # The store is honest, so the check passes ...
        self.assertEqual(check.main(["--store", str(self.store)]), 0)
        # ... and a store fact the spans no longer reproduce (a turn the adapter
        # cannot reach) is exactly the drift the check exists for: the session
        # fact's `turn_count` moves and the spans do not describe it.
        original = check._sessions_by_id

        def extra_turn(store, state_dir):
            facts = original(store, state_dir)
            facts["ses_a"] = dict(facts["ses_a"], turn_count=facts["ses_a"]["turn_count"] + 1)
            return facts

        check._sessions_by_id = extra_turn
        try:
            self.assertEqual(check.main(["--store", str(self.store)]), 1)
        finally:
            check._sessions_by_id = original

    def test_rate_drift_never_fails_the_check(self):
        """A rate finding is printed; `rate_verdict` has no failing exit path."""
        verdict, detail = telemetry.rate_verdict(
            [("a", 1.0, 1.0), ("b", 40.0, 1.0)])
        self.assertEqual(verdict, telemetry.RATE_DRIFT)
        self.assertIn("spread", detail)
        unavailable, _detail = telemetry.rate_verdict([("a", 1.0, 1.0)])
        self.assertEqual(unavailable, telemetry.RATE_UNAVAILABLE)

    def test_the_row_sum_comparison_is_exact_on_a_store_we_build(self):
        """The span sum and the row sum are one number over a store with rows.

        Both sides read the same rows through the same reader, so the adapter's
        own comparison is exact, not merely inside the tolerance.
        """
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        transcript = read_transcript(str(self.store))
        self.assertEqual(check_module().drift_rows(self.adapter(), transcript),
                         [("ses_a", telemetry.AGREE)])
        messages = transcript["sessions"]["ses_a"]["messages"]
        row_sum = telemetry.row_token_sum(
            per_turn_counters([row for row in messages if row[2] == "assistant"]))
        self.assertEqual(telemetry.turn_sum(self.spans()), row_sum)
        self.assertEqual(row_sum["cached"], 0 + 29056 + 30720)

    def test_a_dropped_row_is_token_drift_and_exits_one(self):
        """A message the store holds and the adapter cannot turn into a span.

        The drop is built into the adapter (its span list loses one turn), never
        into the store's column: the column is untouched, so the failure can only
        come from the adapter's own consistency check.
        """
        opencode_store.build(self.store, [session("ses_a", None, chat("m", TOKENS))])
        check = check_module()
        original = check._spans
        self.assertEqual(check.main(["--store", str(self.store)]), 0)

        def dropping(instance, session_id, transcript=None):
            spans = original(instance, session_id, transcript)
            turns = [span for span in spans if span.kind == "turn"][1:]
            return turns + [span for span in spans if span.kind == "tool"]

        check._spans = dropping
        try:
            self.assertEqual(check.main(["--store", str(self.store)]), 1)
        finally:
            check._spans = original

    def test_a_lost_input_under_a_heavy_cache_read_is_drift(self):
        """A turn whose `input` vanished while another turn's `cache_read` is huge.

        This is what the old `max(2 % * rows, largest_row)` tolerance let through:
        the single largest counter in the session was a `cache_read` of 40 000, and
        that number excused a *whole* `input` turn being lost on every counter. With
        both sides built from one read the comparison is an exact equality, so the
        lost `input` is a `token-drift` and the check exits 1.
        """
        tokens = [
            opencode_store.tokens(inn=1, out=1, read=30000),
            opencode_store.tokens(inn=20000, out=1, read=10000),
            opencode_store.tokens(inn=2, out=1, read=40000),
        ]
        opencode_store.build(self.store, [session("ses_a", None, chat("m", tokens))])
        check = check_module()
        original = check._spans
        self.assertEqual(check.main(["--store", str(self.store)]), 0)

        def losing_input(instance, session_id, transcript=None):
            spans = original(instance, session_id, transcript)
            turn = [span for span in spans if span.kind == "turn"][1]
            turn.tokens_in = 0
            return spans

        check._spans = losing_input
        try:
            self.assertEqual(check.main(["--store", str(self.store)]), 1)
        finally:
            check._spans = original


class StoreGapTests(unittest.TestCase):
    """The store's column against its own rows: a printed finding, exit 0."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = self.root / "opencode.db"
        self.check = check_module()

    def tearDown(self):
        self.tmp.cleanup()

    def adapter(self):
        instance = REGISTRY["opencode"]
        instance.store, instance.state_dir = str(self.store), None
        return instance

    def build(self, **column):
        """One honest session, with the store's column set to `column`."""
        opencode_store.build(self.store, [session(
            "ses_a", None, chat("m", TOKENS), **column)])

    def test_a_column_matching_its_rows_is_no_gap(self):
        """A store whose column is exactly its row sum produces no gap."""
        self.build(tokens_input=29030 + 1676 + 193, tokens_output=83 + 63 + 78,
                   tokens_cache_read=0 + 29056 + 30720)
        self.assertEqual(self.check.main(["--store", str(self.store)]), 0)

    def test_a_column_ahead_of_its_rows_is_printed_and_exits_zero(self):
        """A column that counted a row the store did not keep is a gap, not a drift.

        The store is ahead by 18 494 input tokens; the adapter reproduced every
        row it was given, so `token-drift` stays clean and the exit code stays 0.
        """
        self.build(tokens_input=29030 + 1676 + 193 + 18494)
        transcript = read_transcript(str(self.store))
        self.assertEqual(telemetry.store_gaps(self.check.gap_rows(self.adapter(), transcript)),
                         [("ses_a", {"input": 18494}, {})])
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(self.check.main(["--store", str(self.store)]), 0)
        report = printed.getvalue()
        self.assertIn("store-token-gap: 1 session(s)", report)
        self.assertIn("ses_a", report)
        self.assertIn("18494 tokens missing", report)
        self.assertIn("telemetry-check: OK", report)

    def test_a_column_behind_its_rows_is_printed_as_its_own_direction(self):
        """A column short of its rows is reported too, in the `behind` direction.

        This is the session the one-sided report hid: the column never counted
        7 000 input tokens its own rows carry. It is a finding about the store,
        so it is printed and the exit code stays 0, but it is counted separately
        from the sessions where the column is ahead.
        """
        self.build(tokens_input=29030 + 1676 + 193 - 7000)
        transcript = read_transcript(str(self.store))
        self.assertEqual(telemetry.store_gaps(self.check.gap_rows(self.adapter(), transcript)),
                         [("ses_a", {}, {"input": 7000})])
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(self.check.main(["--store", str(self.store)]), 0)
        report = printed.getvalue()
        self.assertIn("0 session(s) where session_v2 tokens_* exceeds", report)
        self.assertIn("1 session(s) where it is below", report)
        self.assertIn("ses_a behind: rows exceed column by input +7000", report)
        self.assertIn("telemetry-check: OK", report)

    def test_the_gap_report_names_the_session_and_the_missing_tokens(self):
        """`store_gaps` carries the session and both per-counter directions."""
        gaps = telemetry.store_gaps([
            ("ses_a", {"input": 100, "output": 10, "cached": 0, "reasoning": 0},
             {"input": 160, "output": 10, "cached": 0, "reasoning": 0}),
            ("ses_b", {"input": 100, "output": 10, "cached": 0, "reasoning": 0},
             {"input": 100, "output": 10, "cached": 0, "reasoning": 0}),
            ("ses_c", {"input": 160, "output": 10, "cached": 0, "reasoning": 0},
             {"input": 100, "output": 10, "cached": 0, "reasoning": 0}),
        ])
        self.assertEqual(gaps, [("ses_a", {"input": 60}, {}),
                                ("ses_c", {}, {"input": 60})])

    def test_a_column_matching_its_rows_is_not_a_gap(self):
        """A column equal to its rows is no finding, in either direction."""
        self.assertEqual(telemetry.store_gaps([
            ("ses_a", {"input": 160, "output": 10, "cached": 0, "reasoning": 0},
             {"input": 160, "output": 10, "cached": 0, "reasoning": 0})]), [])


class GrowthTests(unittest.TestCase):
    """With one read there is no growth to forgive: the comparison is equality."""

    def test_equal_sums_agree_and_any_shortfall_is_drift(self):
        """`spans_cover_rows` is `==`, in both directions, with no tolerance."""
        self.assertTrue(telemetry.spans_cover_rows(100, 100))
        self.assertTrue(telemetry.spans_cover_rows(0, 0))
        # One token either way is drift: no 2 %, no one-turn allowance.
        self.assertFalse(telemetry.spans_cover_rows(100, 140))
        self.assertFalse(telemetry.spans_cover_rows(140, 100))
        self.assertFalse(telemetry.spans_cover_rows(1000, 2000))

    def test_a_missing_side_is_not_an_agreement(self):
        """`None` is "not comparable", never a pass that would raise the percentage."""
        self.assertFalse(telemetry.spans_cover_rows(None, 0))
        self.assertFalse(telemetry.spans_cover_rows(0, None))


class TranscriptReaderTests(StoreCase):
    def test_read_transcript_narrows_to_one_session(self):
        """`session_id` reads that session's rows and no other session's."""
        opencode_store.build(self.store, [
            session("ses_a", None, chat("a", TOKENS)),
            session("ses_b", None, chat("b", TOKENS)),
        ])
        narrowed = read_transcript(self.store, session_id="ses_a")
        self.assertEqual(list(narrowed["sessions"]), ["ses_a"])
        self.assertEqual({row[1] for row in narrowed["sessions"]["ses_a"]["messages"]},
                         {"ses_a"})
        whole = read_transcript(self.store)
        self.assertEqual(sorted(whole["sessions"]), ["ses_a", "ses_b"])

    def test_a_missing_store_is_a_warning_not_a_raise(self):
        """No store is `{}` and `sessions-unavailable`, exactly like the fact reader."""
        transcript = read_transcript(str(self.root / "nope.db"))
        self.assertEqual(transcript["sessions"], {})
        self.assertTrue(transcript["warnings"])

    def test_the_store_token_columns_are_the_comparable_total(self):
        """`session_v2.tokens_*` travels with the session row for the check."""
        opencode_store.build(self.store, [session(
            "ses_a", None, chat("m", TOKENS),
            tokens_input=30899, tokens_output=224, tokens_cache_read=59776)])
        totals = read_transcript(self.store)["sessions"]["ses_a"]["session"]["token_totals"]
        self.assertEqual(totals["input"], 30899)
        self.assertEqual(totals["cache_read"], 59776)


if __name__ == "__main__":
    unittest.main(verbosity=2)
