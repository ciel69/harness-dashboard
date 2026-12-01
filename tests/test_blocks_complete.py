#!/usr/bin/env python3
"""Owner test for the complete block registry: exactly the fourteen blocks `design.md` names.

`.opencode/specs/live-dashboard/tasks.md` task 18:

    py -3 tests/test_blocks_complete.py

Task 2 shipped the registry able to hold a partial table while later tasks
filled their modules; this file is the task that closes it. Three behaviours:

1. **the design's list, in order** - `registry.ids()` is the design's list, in the
   design's order, with no duplicate. A further block is a new table row and a new
   owner, not something a collector may add on its own;
2. **the configuration is `design.md`'s** - for every row, `carries`, `needs`,
   `clock`, `slow` and `inline` are read back out of the "Реестр блоков" table
   and compared with the descriptor; the warm set is written out of the "Тёплое
   множество" sentence (`meta.shell` and every `overview.*`), and the inline set
   follows the table's `inline` column;
3. **`--dump-state` is the new form, not a snapshot** - `app/blocks/dump.py`
   merges the blocks and does not import the deleted `/api/state` payload, and the
   old selector is gone: the module and the names are absent.

The table is parsed from the committed document, so a block whose row and
descriptor disagree fails here instead of only on the wire.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import importlib.util
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app.blocks import registry  # noqa: E402

DESIGN = ROOT / ".opencode" / "specs" / "live-dashboard" / "design.md"

# The heading the table sits under, and the sentence that names the warm set.
TABLE_HEADING = "### Реестр блоков"
WARM_HEADING = "Тёплое множество"

# The task-18 deletion list: names and modules no code may still reach for.
REMOVED_MODULES = ("harness.app.payload", "harness.views.sections",
                   "harness.app.handlers.state", "harness.app.service",
                   "harness.app.container")


def _cells(line):
    """The cells of one markdown table row, trimmed, outer pipes dropped."""
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _names(cell):
    """The backticked names in one table cell, in the order written."""
    return re.findall(r"`([^`]+)`", cell)


def _labels(cell):
    """A `needs` cell: bare read labels, comma-separated, in the order written."""
    return [part.strip().strip("`") for part in cell.split(",") if part.strip()]


def table_rows(text):
    """The "Реестр блоков" rows as `{id: row}` plus the id order.

    A row is recognised by starting with a backticked id; the header, the
    separator and every later section are skipped by starting at the heading and
    stopping at the first line that is not a table row.
    """
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith(TABLE_HEADING))
    rows, order = {}, []
    for line in lines[start + 1:]:
        if line.startswith("|"):
            cells = _cells(line)
            names = _names(cells[0]) if cells else []
            if not names:
                continue                       # the header row
            block_id = names[0]
            rows[block_id] = cells
            order.append(block_id)
            continue
        if rows:
            break                              # the table ended
    return rows, order


def warm_ids_from_design(text, order=()):
    """The warm set the design's sentence names: `meta.shell` and `overview.*`."""
    line = next(line for line in text.splitlines() if WARM_HEADING in line)
    # The sentence also names the pages that subscribe nothing; a block id is
    # the only name shaped `<area>.<name>` (or `<area>.*`).
    named = [name for name in _names(line) if re.fullmatch(r"[a-z]+\.[a-z*][a-z0-9.*-]*", name)]
    warm = set()
    for name in named:
        if name.endswith(".*"):
            warm.update(block_id for block_id in order
                        if block_id.startswith(name[:-1]))
        else:
            warm.add(name)
    return warm


class CompleteRegistryTests(unittest.TestCase):
    """Exactly the design's table of blocks, configured exactly as it says.

    Fourteen rows came from `live-dashboard`; `sessions.summary` is the fifteenth,
    added by `metrics-sections` 1 + `metrics-caller` 1-2 for the `summary.sessions`
    section that lost its owner when the snapshot was deleted, `agents.summary`
    is the sixteenth, added by `metrics-sections` 2 for `summary.agents`, and
    `stall.summary` is the seventeenth, added by `metrics-sections` 3 for
    `summary.stall`, `kiro.summary` is the eighteenth, added by
    `metrics-sections` 4 for `summary.kiro`, `budget.summary` is the nineteenth,
    added by `spec-budget` 2 for `summary.specBudget`, `agents.presence` is the
    twentieth, added by `agents-live` for `summary.presence`, and
    `specs.in-flight` is the twenty-first, added by `sif-block` 1 for
    `summary.specsInFlight` (all rows are in the design table with the same
    note).
    """

    @classmethod
    def setUpClass(cls):
        cls.text = DESIGN.read_text(encoding="utf-8")
        cls.rows, cls.order = table_rows(cls.text)

    def test_the_design_table_has_twenty_one_rows(self):
        self.assertEqual(len(self.order), 21, "the design's table moved")
        self.assertEqual(len(set(self.order)), len(self.order), "a row is written twice")

    def test_the_registry_is_exactly_the_design_list_in_order(self):
        self.assertEqual(registry.ids(), self.order)

    def test_every_descriptor_matches_its_design_row(self):
        for block_id in self.order:
            cells = self.rows[block_id]
            descriptor = registry.get(block_id)
            with self.subTest(block=block_id):
                self.assertIsNotNone(descriptor, "%s is not registered" % block_id)
                # | id | carries | needs | clock | slow | inline | subscribers |
                self.assertEqual(list(descriptor.carries), _names(cells[1]))
                self.assertEqual(list(descriptor.needs), _labels(cells[2]))
                self.assertEqual(descriptor.clock, cells[3].strip("` "))
                self.assertEqual(descriptor.slow, cells[4].strip("*") == "да")
                self.assertEqual(descriptor.inline, cells[5].startswith("да"))

    def test_the_warm_and_inline_sets_are_the_design_s(self):
        warm = warm_ids_from_design(self.text, self.order)
        self.assertEqual(set(registry.warm_ids()), warm)
        inline = {block_id for block_id in self.order
                  if self.rows[block_id][5].startswith("да")}
        self.assertEqual(set(registry.inline_ids()), inline)

    def test_the_dump_does_not_reach_for_the_deleted_snapshot(self):
        """`--dump-state` is the union of blocks; the payload module is gone."""
        for module in REMOVED_MODULES:
            with self.subTest(module=module):
                self.assertIsNone(importlib.util.find_spec(module),
                                  "%s still exists after live-dashboard 18" % module)
        from harness.app.blocks import dump
        source = Path(dump.__file__).read_text(encoding="utf-8")
        self.assertNotIn("app.payload", source)
        self.assertNotIn("app.handlers.state", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
