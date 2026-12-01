#!/usr/bin/env python3
"""Owner test for the disk spec source: `harness/sources/specs_on_disk.py`.

    py -3 tests/test_sources_specs.py

Proves the four things every source test proves against
``tests/fixtures/repos/demo-showcase/`` and ``tests/fixtures/specs/``. The scan
reads `tasks.md` as text and never executes it, so a broken plan is a warning
and the rest of the board still renders. Read-only; the copy for the mtime check
lives in ``tempfile``.

Stdlib only, no network.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources.cache import SourceCache  # noqa: E402
from harness.sources.specs_on_disk import (  # noqa: E402
    apply_journal_markers, fingerprint, scan_spec_dir, scan_specs)

DEMO = ROOT / "tests" / "fixtures" / "repos" / "demo-showcase"
PLANS = ROOT / "tests" / "fixtures" / "specs"


class SpecSourceTests(unittest.TestCase):
    def test_fixture_yields_today_shape(self):
        """The demo repository's two specs keep their names, counts and mode."""
        result = scan_specs([("demo-showcase", str(DEMO))], cache=SourceCache())
        self.assertTrue(result.present)
        # `demo-broken` is the fixture's deliberately undecodable plan: it still
        # gets an entry with zeros and one `spec-unreadable`, so the board renders.
        self.assertEqual([p.code for p in result.problems], ["spec-unreadable"])
        self.assertEqual([entry["spec"] for entry in result.data],
                         ["demo-broken", "demo-green"])
        green = result.data[1]
        self.assertEqual(green["repo"], "demo-showcase")
        self.assertEqual(green["mode"], "stabilize")
        self.assertEqual((green["open"], green["done"]), (3, 0))

    def test_one_plan_counts_checkboxes_only(self):
        """A `tasks.md` counts checkbox lines: `x` done, `~` running, `*` optional."""
        with tempfile.TemporaryDirectory() as tmp:
            specs = Path(tmp) / ".opencode" / "specs"
            specs.mkdir(parents=True)
            shutil.copytree(PLANS, specs, dirs_exist_ok=True)
            result = scan_specs([("demo", tmp)], cache=SourceCache())
        plans = {entry["spec"]: entry for entry in result.data}
        self.assertIsNone(plans["with-tasks"]["mode"])
        self.assertEqual(plans["with-tasks"]["total"], 7)
        self.assertEqual(plans["with-tasks"]["done"], 3)
        self.assertEqual(plans["with-tasks"]["inProgress"], 1)
        # `open` counts every unchecked line - the plain `[ ]` and the optional
        # `[ ]*` alike - while `optional` counts the flagged ones separately.
        self.assertEqual(plans["with-tasks"]["open"], 3)
        self.assertEqual(plans["with-tasks"]["optional"], 2)
        self.assertEqual(plans["empty"]["total"], 0)

    def test_missing_plan_is_an_empty_state(self):
        """A directory with no spec dir contributes nothing and reports nothing."""
        with tempfile.TemporaryDirectory() as tmp:
            entry, found = scan_spec_dir(SourceCache(), "demo", tmp, "absent")
            result = scan_specs([("demo", tmp)], cache=SourceCache())
        self.assertIsNone(entry)
        self.assertFalse(found.present)
        self.assertFalse(result.present)
        self.assertEqual(result.data, [])
        self.assertEqual(result.problems, [])
        self.assertIsNone(fingerprint([("demo", tmp)]))

    def test_unreadable_plan_is_one_problem_and_zeros(self):
        """A plan that cannot be decoded is one `spec-unreadable` with zero counts."""
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "demo-bad"
            plan.mkdir()
            (plan / "tasks.md").write_bytes(b"\xff\xfe- [x] not utf-8\x00\x81")
            entry, found = scan_spec_dir(SourceCache(), "demo", tmp, "demo-bad")
        self.assertEqual(entry["total"], 0)
        self.assertEqual(entry["spec"], "demo-bad")
        self.assertEqual([p.code for p in found.problems], ["spec-unreadable"])
        self.assertIn("spec-unreadable:", found.problems[0].render())

    def test_dotted_number_keeps_its_title(self):
        """A line like `- [ ] 1.1 First sub-item` parses as num `1.1`, not `1`."""
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "dotted"
            spec.mkdir(parents=True)
            (spec / "tasks.md").write_text("- [ ] 1.1 First sub-item\n")
            entry, _ = scan_spec_dir(SourceCache(), "demo", tmp, "dotted")
        self.assertEqual(entry["tasks"], [{"num": "1.1", "marker": " ",
                                           "title": "First sub-item"}])

    def test_journal_markers_are_a_floor(self):
        """A journal marker raises the count, never lowers the file's own."""
        items = [{"repo": "demo", "spec": "demo-green", "done": 1, "inProgress": 0}]
        merged = apply_journal_markers(items, [
            {"repo": "demo", "spec": ".opencode/specs/demo-green/tasks.md",
             "num": "1", "marker": "x"},
            {"repo": "demo", "spec": ".opencode/specs/demo-green/tasks.md",
             "num": "2", "marker": "~"},
            {"repo": "demo", "spec": ".opencode/specs/demo-green/tasks.md",
             "num": "3", "marker": "~"},
        ])
        self.assertEqual((merged[0]["done"], merged[0]["inProgress"]), (1, 2))

    def test_fingerprint_follows_the_plan(self):
        """The spec fingerprint names each plan and moves when one is touched."""
        with tempfile.TemporaryDirectory() as tmp:
            specs = Path(tmp) / ".opencode" / "specs"
            specs.mkdir(parents=True)
            shutil.copytree(PLANS / "with-tasks", specs / "with-tasks")
            before = fingerprint([("demo", tmp)])
            self.assertIsNotNone(before)
            self.assertEqual([part[0] for part in before[0][1]],
                             ["with-tasks/tasks.md"])
            self.assertEqual(fingerprint([("demo", tmp)]), before)
            target = specs / "with-tasks" / "tasks.md"
            stat = os.stat(target)
            os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(fingerprint([("demo", tmp)]), before)
        self.assertIsNone(fingerprint([("demo", str(ROOT / "no-such-repo"))]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
