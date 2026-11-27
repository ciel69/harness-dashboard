#!/usr/bin/env python3
"""Owner test for the `evals.runs` and `evals.setup` blocks: `collectors/evals.py`.

`.opencode/specs/live-dashboard/tasks.md` task 8:

    py -3 tests/test_blocks_evals.py

Four behaviours, one test each:

1. **parity** - on `tests/fixtures/state-dir` with `NOW = 2026-11-20T12:00:00Z`
   (the fixture and clock `tests/test_state_parity.py` uses) every carried path
   holds the old `app/payload.build_payload` document's value. `orcaSpaces` and
   `evalTasks` are machine-local values the golden cannot carry, so the
   comparison runs after `views.volatile.normalize`, which masks both; `evals`
   and `summary.evals` are compared as they are. The blocks' `warnings` are the
   old list as a set - the fixture's one `repo-missing` comes from `evals.setup`.
2. **the picker's own file** - `evalTasks` is the `eval-tasks` read, i.e. the
   `tasks.json` beside `EVAL_SCRIPT`; rewriting that file moves the read's
   fingerprint and the next build carries the new list. The block revision does
   **not** move: both carried paths are listed in `views.volatile.VOLATILE` as
   machine-local fields, and `blocks.revision` masks through that same table.
   The task line asks for a revision move; the mask table forbids it, so the
   mask table's behaviour is what this test pins (raised as a question to the
   coordinator, not silently changed here).
3. **the spaces' own file** - `orcaSpaces` is `load_orca_spaces` over the Orca
   state file the block's `paths` name, so a `harness-lab-fixture` task in that
   file is one space.
4. **a changed source frames the runs block** - appending an eval row to a copy
   of the fixture moves `evals.runs`'s revision (unmasked) and grows the
   `summary.evals` counters.

Stdlib only, no network, no writes outside temp dirs.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.app.blocks import reads as reads_mod, registry  # noqa: E402
from harness.app.blocks.descriptor import BlockContext  # noqa: E402
from harness.app.blocks.guarded import GuardedReads  # noqa: E402
from harness.app.blocks.reads import Reads  # noqa: E402
from harness.app.blocks.revision import block_revision  # noqa: E402
from harness.app.payload import _revision_roots, build_payload  # noqa: E402
from harness.config import resolve_paths  # noqa: E402
from harness.views import volatile  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
STATE_DIR = ROOT / "tests" / "fixtures" / "state-dir"
EVALS = STATE_DIR / "harness-evals.jsonl"

RUNS = ["evals.runs", "evals.setup"]


def at_path(document, path):
    """The value at a dotted document path, or a marker when it is not there."""
    current = document
    for step in path.split("."):
        if not isinstance(current, dict) or step not in current:
            return "<missing>"
        current = current[step]
    return current


def paths_map(state_dir=STATE_DIR):
    return resolve_paths(str(state_dir), str(Path(state_dir) / EVALS.name), None)


def build(block_id, paths, now=NOW):
    """`(revision, BlockResult)` for one block over `paths`, one fresh build."""
    block = registry.get(block_id)
    context = BlockContext(reads=GuardedReads(Reads(paths, clock=lambda: now),
                                             block.needs),
                           now=now, paths=paths, allow_run=False)
    result = block.collector(context)
    return block_revision(result.data), result


class RegistryTests(unittest.TestCase):
    """The module is filled, and importing the union of every module succeeds."""

    def test_both_blocks_are_registered_with_the_design_contract(self):
        for block_id in RUNS:
            self.assertIn(block_id, registry.ids())
        runs = registry.get("evals.runs")
        self.assertEqual(runs.carries, ("evals", "summary.evals"))
        self.assertEqual(runs.needs, ("evals",))
        self.assertEqual(runs.clock, "none")
        setup = registry.get("evals.setup")
        self.assertEqual(setup.carries, ("evalTasks", "orcaSpaces"))
        self.assertEqual(setup.needs, ("repos", "eval-tasks"))
        self.assertEqual(setup.clock, "none")


class ParityTests(unittest.TestCase):
    """1. Every carried path is the old document's value, masks applied."""

    @classmethod
    def setUpClass(cls):
        cls.paths = paths_map()
        context = web.context_for(cls.paths,
                                  revision_roots=_revision_roots(str(STATE_DIR)),
                                  allow_run=False, now=NOW)
        cls.old = volatile.normalize(build_payload(context))
        cls.results = {block_id: build(block_id, cls.paths)[1]
                       for block_id in RUNS}

    def test_every_carried_path_equals_the_old_document(self):
        produced = {}
        for block_id in RUNS:
            produced.update(self.results[block_id].data)
        masked = volatile.normalize(produced)
        for block_id in RUNS:
            for path in registry.get(block_id).carries:
                with self.subTest(block=block_id, path=path):
                    self.assertEqual(at_path(masked, path),
                                     at_path(self.old, path))

    def test_the_warnings_are_the_old_list_as_a_set(self):
        union = set()
        for block_id in RUNS:
            union.update(self.results[block_id].warnings)
        self.assertEqual(union, set(self.old["warnings"]))

    def test_summary_evals_counts_the_eval_rows_only(self):
        summary = self.results["evals.runs"].data["summary"]["evals"]
        self.assertEqual(summary, self.old["summary"]["evals"])


class PickerFileTests(unittest.TestCase):
    """2. The picker is the file the read names; its content rides a rebuild."""

    def setUp(self):
        self.holder = tempfile.TemporaryDirectory(prefix="blocks-evals-")
        self.lab = Path(self.holder.name)
        (self.lab / "tasks.json").write_text(
            json.dumps({"tasks": ["a.1"]}), encoding="utf-8")
        self.original = reads_mod.EVAL_SCRIPT
        reads_mod.EVAL_SCRIPT = str(self.lab / "run_eval.ps1")

    def tearDown(self):
        reads_mod.EVAL_SCRIPT = self.original
        self.holder.cleanup()

    def test_a_changed_tasks_file_rebuilds_the_block_with_the_new_list(self):
        before_revision, before = build("evals.setup", paths_map())
        (self.lab / "tasks.json").write_text(
            json.dumps({"tasks": ["a.1", "b.2"]}), encoding="utf-8")
        after_revision, after = build("evals.setup", paths_map())
        self.assertEqual(before.data["evalTasks"], ["a.1"])
        self.assertEqual(after.data["evalTasks"], ["a.1", "b.2"])
        # Both carried paths are masked (machine-local values), so the block
        # revision cannot move on this file: the read re-runs, and the next
        # rebuild carries the list without a frame of its own.
        self.assertEqual(before_revision, after_revision)


class SpacesFileTests(unittest.TestCase):
    """3. `orcaSpaces` reads the Orca state file the block's paths name."""

    def test_a_fixture_task_in_the_named_file_is_one_space(self):
        with tempfile.TemporaryDirectory(prefix="blocks-evals-orca-") as tmp:
            record = Path(tmp) / "orca-orch.json"
            record.write_text(json.dumps({"tasks": {"ld-1": {
                "repo": "harness-lab-fixture", "task": "1.1", "status": "open",
                "branch": "ld-1", "path": tmp}}}), encoding="utf-8")
            paths = paths_map()
            paths["orca"] = str(record)
            _, result = build("evals.setup", paths)
        self.assertEqual([space["key"] for space in result.data["orcaSpaces"]],
                         ["ld-1"])
        self.assertTrue(result.data["orcaSpaces"][0]["exists"])


class RunsSourceTests(unittest.TestCase):
    """4. A new eval row is a new revision of `evals.runs`."""

    def test_a_changed_evals_file_moves_the_runs_revision(self):
        with tempfile.TemporaryDirectory(prefix="blocks-evals-state-") as tmp:
            state = Path(tmp) / "state"
            shutil.copytree(STATE_DIR, state)
            paths = paths_map(state)
            before_revision, before = build("evals.runs", paths)
            row = json.loads((state / "harness-evals.jsonl")
                             .read_text(encoding="utf-8").splitlines()[0])
            row["run"] = "run_second"
            with open(state / "harness-evals.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
            after_revision, after = build("evals.runs", paths)
        self.assertNotEqual(before_revision, after_revision)
        self.assertEqual(before.data["summary"]["evals"]["rows"], 1)
        self.assertEqual(after.data["summary"]["evals"]["rows"], 2)
        self.assertEqual(after.data["summary"]["evals"]["runs"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
