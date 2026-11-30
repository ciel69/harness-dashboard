#!/usr/bin/env python3
"""Owner test for the role-calls source: `harness/sources/role_calls.py`.

    py -3 tests/test_sources_role_calls.py

`harness-role-calls.jsonl` is written outside the repository (`orca-orch.ps1`);
`sif-writer` fixes the canon of a line and this reader returns it without a
second shape. The behaviours, one test each:

1. a known line normalizes to the canon (integer `durationSec`, derived `specName`);
2. a garbage line is a problem, not a crash, and its neighbours still read;
3. a missing file is the empty state, not a problem;
4. a `kind: "spec"` row without `spec` reads with `specName: null` and `gaps: null`;
5. a `converge` row with `GAPS 3` gives `verdict: "GAPS"` and `gaps: 3`;
6. a line's fields outside the canon are dropped, not carried;
7. an unknown `kind` is read, not discarded;
8. `caller: "agent:backend"` arrives unchanged (no `<name> (role call)`);
9. the label reaches the consumer through `Reads.read("roleCalls")`.

Stdlib only, no network; the copy for each check lives in `tempfile`.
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

from harness.app.blocks.guarded import GuardedReads  # noqa: E402
from harness.app.blocks.reads import Reads  # noqa: E402
from harness.sources.cache import SourceCache  # noqa: E402
from harness.sources.role_calls import (  # noqa: E402
    ROLE_CALLS_FILE, load_role_calls, read_role_calls)

SPEC = "E:\\my-projects\\harness-dashboard\\.opencode\\specs\\sif-block\\tasks.md"


def base(**overrides):
    """A canon-shaped `converge` line, with the fields a case changes."""
    record = {"at": "2026-11-30T09:41:12Z", "kind": "converge", "role": "spec-converge",
              "caller": "conductor", "spec": SPEC, "verdict": "GAPS", "gaps": 2,
              "status": "ok", "exit": 0, "runtime": "opencode", "model": "google/gemini-4",
              "durationSec": 74, "dir": "E:\\my-projects\\harness-dashboard"}
    record.update(overrides)
    return record


def load(lines):
    """`(rows, problems)` for the given lines, read from a temporary file."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, ROLE_CALLS_FILE)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(json.dumps(line) for line in lines) + "\n")
        return load_role_calls(SourceCache(), path)


class NormalizationTests(unittest.TestCase):
    """1. The canon, plus `specName`; a dropped field never reaches a row."""

    def test_a_known_line_normalizes_to_the_canon(self):
        rows, problems = load([base(durationSec=74.6, credits=0.43, sessionId="ses_x")])
        self.assertEqual(problems, [])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["at"], "2026-11-30T09:41:12Z")
        self.assertEqual(row["kind"], "converge")
        self.assertEqual(row["role"], "spec-converge")
        self.assertEqual(row["caller"], "conductor")
        self.assertEqual(row["spec"], SPEC)
        self.assertEqual(row["specName"], "sif-block")
        self.assertEqual(row["verdict"], "GAPS")
        self.assertEqual(row["gaps"], 2)
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["exit"], 0)
        self.assertEqual(row["model"], "google/gemini-4")
        self.assertEqual(row["runtime"], "opencode")
        self.assertEqual(row["durationSec"], 75, "durationSec is an integer, rounded")
        self.assertIsInstance(row["durationSec"], int)
        self.assertEqual(row["dir"], "E:\\my-projects\\harness-dashboard")
        self.assertNotIn("credits", row)
        self.assertNotIn("sessionId", row)

    def test_fields_outside_the_canon_are_dropped(self):
        rows, _ = load([base(colour="blue", tokensIn=100, fallback=True)])
        self.assertEqual(sorted(rows[0]), sorted(
            ["at", "kind", "role", "caller", "spec", "specName", "verdict", "gaps",
             "status", "exit", "model", "runtime", "durationSec", "dir"]))


class ToleranceTests(unittest.TestCase):
    """2-3. A bad line is a problem; an absent file is the empty state."""

    def test_a_garbage_line_is_a_problem_and_the_rest_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ROLE_CALLS_FILE)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(base(gaps=1)) + "\n{not json\n"
                            + json.dumps(base(gaps=3)) + "\n")
            rows, problems = load_role_calls(SourceCache(), path)
        self.assertEqual([row["gaps"] for row in rows], [1, 3], "both good lines survive")
        self.assertEqual(len(problems), 1)
        self.assertIn("role-calls-row-2", problems[0].code)

    def test_a_missing_file_is_an_empty_list_with_no_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ROLE_CALLS_FILE)
            result = read_role_calls(SourceCache(), path)
        self.assertFalse(result.present)
        self.assertEqual(result.data, {"rows": [], "warnings": []})
        self.assertEqual(result.problems, [])


class FieldMeaningTests(unittest.TestCase):
    """4-8. `specName`, `gaps`, unknown kinds and the verbatim `caller`."""

    def test_a_spec_row_without_spec_has_no_pair_and_no_gaps(self):
        rows, problems = load([{"kind": "spec", "role": "spec-check", "verdict": "APPROVED"}])
        self.assertEqual(problems, [])
        self.assertIsNone(rows[0]["specName"])
        self.assertIsNone(rows[0]["gaps"])

    def test_a_converge_row_with_gaps_three_carries_the_verdict_and_the_count(self):
        rows, _ = load([base(verdict="GAPS", gaps=3)])
        self.assertEqual(rows[0]["verdict"], "GAPS")
        self.assertEqual(rows[0]["gaps"], 3)
        self.assertIsInstance(rows[0]["gaps"], int)

    def test_a_spec_kind_row_never_carries_gaps(self):
        rows, _ = load([base(kind="spec", verdict="APPROVED", gaps=0)])
        self.assertIsNone(rows[0]["gaps"], "gaps belongs to converge only")

    def test_an_unknown_kind_is_read_not_discarded(self):
        rows, problems = load([base(kind="future", verdict=None, gaps=None)])
        self.assertEqual(problems, [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "future")
        self.assertIsNone(rows[0]["gaps"])

    def test_caller_agent_backend_arrives_verbatim(self):
        rows, _ = load([base(caller="agent:backend")])
        self.assertEqual(rows[0]["caller"], "agent:backend")
        self.assertNotIn("role call", rows[0]["caller"])


class DeliveryTests(unittest.TestCase):
    """9. The label hands its value to a collector that declared it."""

    def test_the_label_reaches_the_consumer_through_the_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ROLE_CALLS_FILE)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(base(gaps=3)) + "\n")
            reads = Reads({"state_dir": tmp, "roleCalls": path})
            data = reads.read("roleCalls").data
            guarded = GuardedReads(reads, ("roleCalls",))
            through = guarded.read("roleCalls").data
        self.assertEqual([row["gaps"] for row in data["rows"]], [3])
        self.assertEqual(data["warnings"], [])
        self.assertEqual([row["gaps"] for row in through["rows"]], [3],
                         "the collector boundary must carry the same read")


if __name__ == "__main__":
    unittest.main(verbosity=2)
