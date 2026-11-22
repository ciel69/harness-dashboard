#!/usr/bin/env python3
"""Owner test for the analyst bundle: `harness/telemetry/bundle.py`.

    py -3 tests/test_bundle.py

`docs/telemetry-plane.md` 9.1 and `.opencode/specs/telemetry-plane` requirements
10.2-10.4 / task 17. The bundle is the one artefact the analyst reads instead of
20 MB of transcripts, so each case pins one property of the contract the brief
names:

* two runs over one window are **byte-identical** (`json.dumps(sort_keys=True)`
  of both, plus a shuffled input order);
* `inventory` carries **paths and hashes only** - a known file's content is
  scanned for and not found;
* an **over-budget** input trims `evidence` only: `inventory` and `numbers`
  keep their full size and `truncated` is set;
* a bundle for `reviewer` carries the **three required evidence kinds** (tool
  errors, retries at three levels, top-ten worst sessions);
* an **empty window** is a valid bundle with empty parts, not an exception.

Every case builds its data in the test: the fixture is the specification, so a
regression is a failing assertion and not a changed number on a screen. Stdlib
only, no network, no writes outside `tempfile`.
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

from harness.telemetry import bundle  # noqa: E402

WINDOW = {"start": "2026-11-21T00:00:00Z", "end": "2026-11-22T00:00:00Z"}


def session(sid, repo="E:/my-projects/harness", cost=0.0, turns=2, tools=3,
            started="2026-11-21T10:00:00Z", dispatch=None, kind="report"):
    """One session fact in the shape `sources/session_facts` produces."""
    return {
        "id": sid,
        "runtime": "opencode",
        "agent": "reviewer",
        "repo": repo,
        "purpose": "a review",
        "turn_count": turns,
        "tool_calls": tools,
        "started_at": started,
        "ended_at": "2026-11-21T10:30:00Z",
        "cost_rub": cost,
        "cost_kind": kind,
        "tokens_in": 1000,
        "tokens_out": 200,
        "cache_read": 5000,
        "reasoning_tokens": 50,
        "dispatch_id": dispatch,
    }


def turn(sid, ordinal, duration=1000, **extra):
    """One `turn` span."""
    row = {"session_id": sid, "kind": "turn", "ordinal": ordinal,
           "span_id": "%s-turn-%d" % (sid, ordinal), "duration_ms": duration,
           "status": "ok", "ttft_ms": 300}
    row.update(extra)
    return row


def tool(sid, ordinal, name="grep", ok=True, duration=50, **extra):
    """One `tool` span."""
    row = {"session_id": sid, "kind": "tool", "ordinal": ordinal,
           "span_id": "%s-tool-%d" % (sid, ordinal), "tool_name": name,
           "tool_ok": 1 if ok else 0, "duration_ms": duration,
           "status": "ok" if ok else "error"}
    row.update(extra)
    return row


def one_session_spans(sid):
    """A small session: two turns, a good tool and a failed tool."""
    return [turn(sid, 1), tool(sid, 2, "read", ok=True), tool(sid, 3, "grep", ok=False)]


def base_facts():
    """Three sessions over one window, each with its own spans."""
    return [session("s1", cost=1.5, dispatch="d1"),
            session("s2", cost=0.5, dispatch="d2"),
            session("s3", cost=2.0, dispatch="d2")]


def base_spans():
    """Every session's spans, plus one retry at each level."""
    spans = []
    for sid in ("s1", "s2", "s3"):
        spans.extend(one_session_spans(sid))
    spans.append(turn("s1", 9, finish_reason="retry"))           # turn retry
    spans.append(tool("s2", 9, status="retried"))               # provider retry
    spans.append({"session_id": "s3", "kind": "tool", "ordinal": 9,
                  "span_id": "s3-retry", "tool_name": "bash", "tool_ok": 1,
                  "retry_of": "sp-old"})                        # dispatch retry
    return spans


def scoped_report(counts, retries, address="s1", day="2026-11-21"):
    """A report with the day map `sources/logs` keeps: the counts of one session on one day."""
    return {"counts": counts, "retries": retries, "present": True,
            "days": {day: {address: dict(counts)}}, "retry_days": {day: {address: retries}}}


def base_logs():
    """A `logs` report the way `sources/logs.collect` returns it."""
    return {"data": scoped_report({"provider-5xx": 2, "mcp": 1}, 4), "present": True}


def build(**overrides):
    """`build_bundle` over the fixture, with any input overridden."""
    inputs = {"agent": "reviewer", "window": WINDOW,
              "session_facts": base_facts(), "spans": base_spans(),
              "log_report": base_logs(), "history": base_history(),
              "inventory_files": base_inventory()}
    inputs.update(overrides)
    return bundle.build_bundle(**inputs)


def base_history():
    """Two registry rows: one adopted, one reverted."""
    return [
        {"id": "stop-30min", "status": "active", "metric": "violations:slow",
         "text": "stop a worker past 30 minutes", "adopted": "2026-11-01"},
        {"id": "no-continue", "status": "reverted", "metric": "manual",
         "text": "no continue after a gate", "reverted": "2026-11-10"},
    ]


def base_inventory(directory=None):
    """The inventory of one temp dir with two files; a base makes paths relative."""
    directory = Path(directory) if directory else Path(tempfile.mkdtemp())
    rules = directory / "harness-rules.jsonl"
    rules.write_text('{"id":"stop-30min"}\n', encoding="utf-8")
    skills = directory / "skills" / "review.md"
    skills.parent.mkdir(parents=True, exist_ok=True)
    skills.write_text("SKILL TEXT THAT MUST NEVER LEAK\n", encoding="utf-8")
    return [("rules", str(rules), str(directory)),
            ("skills", str(skills), str(directory))]


class DeterminismTests(unittest.TestCase):
    def test_two_runs_are_byte_identical(self):
        """Requirement 10.2: the same window gives the same file, twice."""
        directory = tempfile.mkdtemp()
        first = bundle.to_json(build(inventory_files=base_inventory(directory)))
        second = bundle.to_json(build(inventory_files=base_inventory(directory)))
        self.assertEqual(first, second)

    def test_input_order_does_not_change_the_file(self):
        """The writer sorts; a shuffled input list is the same file."""
        directory = tempfile.mkdtemp()
        ordered = bundle.to_json(build(inventory_files=base_inventory(directory)))
        shuffled = bundle.to_json(build(
            session_facts=list(reversed(base_facts())),
            spans=list(reversed(base_spans())),
            history=list(reversed(base_history())),
            inventory_files=list(reversed(base_inventory(directory))),
        ))
        self.assertEqual(ordered, shuffled)

    def test_no_absolute_path_reaches_the_bundle(self):
        """A repo and an inventory path are relative, so two checkouts agree."""
        directory = tempfile.mkdtemp()
        text = bundle.to_json(build(inventory_files=base_inventory(directory)))
        self.assertNotIn(directory.replace("\\", "/"), text)
        self.assertNotIn("E:/my-projects", text)


class InventoryTests(unittest.TestCase):
    def test_inventory_is_paths_and_hashes_only(self):
        """Requirement 10.4: scan the file for a known content string - absent."""
        directory = tempfile.mkdtemp()
        data = build(inventory_files=base_inventory(directory))
        text = bundle.to_json(data)
        self.assertIn("skills/review.md", text)
        self.assertNotIn("SKILL TEXT THAT MUST NEVER LEAK", text)
        self.assertEqual(len(data["inventory"]), 2)
        for row in data["inventory"]:
            self.assertEqual(len(row["sha256"]), 64)
            self.assertFalse(row["missing"])

    def test_missing_file_is_listed_without_a_hash(self):
        """An absent file is a fact in the inventory, not an exception."""
        data = build(inventory_files=[("rules", str(Path(tempfile.mkdtemp()) / "nope.jsonl"))])
        self.assertEqual(len(data["inventory"]), 1)
        self.assertTrue(data["inventory"][0]["missing"])
        self.assertIsNone(data["inventory"][0]["sha256"])


class ReviewerEvidenceTests(unittest.TestCase):
    def test_reviewer_bundle_carries_the_three_kinds(self):
        """Task 17: tool errors, retries at three levels, top-ten worst sessions."""
        data = build()
        evidence = data["evidence"]
        self.assertIn("tool-errors", evidence["kinds"])
        self.assertIn("retries", evidence["kinds"])
        self.assertIn("worst-sessions", evidence["kinds"])
        self.assertTrue(evidence["toolErrors"], "no tool errors in the evidence")
        # Evidence counts the spans; numbers fold the log's four provider
        # retries in on top, so the two blocks cannot disagree by construction.
        self.assertEqual(evidence["retries"]["levels"],
                         {"dispatch": 1, "turn": 1, "provider": 1})
        self.assertEqual(data["numbers"]["retries"],
                         {"dispatch": 1, "turn": 1, "provider": 5})
        self.assertTrue(1 <= len(evidence["worstSessions"]) <= 10)

    def test_evidence_rows_carry_names_not_content(self):
        """A tool error names the tool and its status; it carries no message."""
        evidence = build()["evidence"]
        error = evidence["toolErrors"][0]
        self.assertEqual(set(error), {"session", "tool", "status", "errorClass",
                                      "durationMs"})
        self.assertEqual(error["tool"], "grep")


class LogReportShapeTests(unittest.TestCase):
    def test_source_result_is_unwrapped(self):
        """A `logs.collect` `SourceResult` is read, not silently skipped."""
        from harness.sources.base import SourceResult
        result = SourceResult(data=scoped_report({"mcp": 7}, 3), present=True)
        data = build(log_report=result, spans=[])
        self.assertEqual(data["numbers"]["errorClass"]["mcp"], 7)
        self.assertEqual(data["numbers"]["retries"]["provider"], 3)

    def test_bare_report_dict_is_read(self):
        """The bare report dict works too, so a caller need not wrap it."""
        data = build(log_report=scoped_report({"timeout": 2}, 1), spans=[])
        self.assertEqual(data["numbers"]["errorClass"]["timeout"], 2)


class BudgetTests(unittest.TestCase):
    def test_over_budget_trims_evidence_only(self):
        """Requirement 10.3: `numbers` and `inventory` keep full size; `truncated`."""
        big = build()
        full_numbers = bundle.size_of(big)
        self.assertFalse(big["meta"]["truncated"])
        budget = max(1, big["meta"]["tokens"] - 50)
        trimmed = build(budget=budget)
        self.assertTrue(trimmed["meta"]["truncated"])
        self.assertGreater(trimmed["meta"]["dropped"], 0)
        self.assertLess(len(trimmed["evidence"]["items"]),
                        len(big["evidence"]["items"]))
        self.assertEqual(bundle.to_json(trimmed["numbers"]),
                         bundle.to_json(big["numbers"]))
        self.assertEqual(bundle.to_json(trimmed["inventory"]),
                         bundle.to_json(big["inventory"]))
        self.assertEqual(bundle.to_json(trimmed["history"]),
                         bundle.to_json(big["history"]))
        self.assertGreater(full_numbers[0], 0)

    def test_numbers_survive_a_tiny_budget(self):
        """Even at a budget under the fixed parts, the parts are not cut."""
        trimmed = build(budget=1)
        self.assertTrue(trimmed["meta"]["truncated"])
        self.assertEqual(trimmed["evidence"]["items"], [])
        self.assertTrue(trimmed["numbers"]["sessions"] == 3)
        self.assertEqual(len(trimmed["inventory"]), 2)


class EmptyWindowTests(unittest.TestCase):
    def test_empty_window_is_a_valid_bundle(self):
        """No sessions, no spans, no logs: empty parts, no exception."""
        data = bundle.build_bundle(agent="reviewer",
                                   window={"start": "2026-01-01T00:00:00Z",
                                           "end": "2026-01-02T00:00:00Z"})
        self.assertEqual(data["scope"]["sessions"], 0)
        self.assertEqual(data["scope"]["dispatches"], 0)
        self.assertEqual(data["numbers"]["turns"], 0)
        self.assertEqual(data["evidence"]["items"], [])
        self.assertEqual(data["evidence"]["kinds"], [])
        self.assertEqual(data["inventory"], [])
        self.assertEqual(data["history"], [])
        self.assertFalse(data["meta"]["truncated"])
        json.loads(bundle.to_json(data))

    def test_no_arguments_at_all(self):
        """Calling with nothing is the empty bundle, not a TypeError."""
        data = bundle.build_bundle()
        self.assertEqual(set(data), {"scope", "numbers", "evidence", "inventory",
                                     "history", "meta"})
        for part in bundle.PARTS:
            self.assertIn(part, data)

    def test_rows_outside_the_window_are_dropped(self):
        """A session started before the window is not counted."""
        data = build(session_facts=[session("old", started="2026-01-01T00:00:00Z")],
                     spans=[])
        self.assertEqual(data["scope"]["sessions"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
