#!/usr/bin/env python3
"""Owner test for the block registry and the read guard.

`.opencode/specs/live-dashboard/tasks.md` task 2, the registry half:

    py -3 tests/test_blocks_registry.py

Four behaviours, one test each:

1. **the id grammar and duplicates** - an id outside `^[a-z]+\\.[a-z][a-z0-9-]*$`
   and a repeated id are both refused at import (design, "Data Models");
2. **one path has one owner** - equal and nested `carries` are refused, across
   two blocks and inside one (`summary` against `summary.counts`), and the
   positive case proves the check is not rejecting every pair;
3. **every collector module is empty or exactly its design list**, and the
   partial registry is the seven blocks this task ships;
4. **`UndeclaredRead`** - a read and a derived value outside the block's `needs`
   closure carry `code == "undeclared_read"` and the missing labels.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app.blocks import registry  # noqa: E402
from harness.app.blocks.descriptor import BlockDescriptor  # noqa: E402
from harness.app.blocks.guarded import GuardedReads, UndeclaredRead, closure  # noqa: E402
from harness.app.blocks.reads import DEPENDS  # noqa: E402


def descriptor(block_id, carries=(), needs=()):
    """A descriptor with the one field a rule reads and a do-nothing collector."""
    return BlockDescriptor(id=block_id, carries=tuple(carries), needs=tuple(needs),
                           collector=lambda ctx: None)


class FakeReads:
    """The `Reads` surface a `GuardedReads` uses, with a per-label call count.

    `stamped` is the one method the guard really calls (`read` and
    `fingerprint` are its two halves), and `snapshot`/`derived` take the keyword
    the guard passes - a double that lags the interface it doubles hides the
    guard's behaviour instead of pinning it.
    """

    def __init__(self):
        self.calls = []

    def stamped(self, label):
        self.calls.append(label)
        return (("fingerprint:" + label, None), ("data:" + label, ()))

    def read(self, label):
        return self.stamped(label)[1]

    def derived(self, name, view=None, key=None):
        self.calls.append("derived:" + name)
        return name

    def snapshot(self, labels=(), read=None):
        self.calls.append(("snapshot", tuple(labels)))
        return None

    def now(self):
        return None


class GrammarAndDuplicateTests(unittest.TestCase):
    """1. The id is the client's key, so import refuses a malformed one."""

    def test_an_id_outside_the_grammar_is_refused(self):
        for bad in ("Meta.shell", "meta", "meta..shell", "meta.Shell", "meta."):
            with self.assertRaises(ValueError, msg=bad):
                registry.build([descriptor(bad)])

    def test_a_duplicate_id_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            registry.build([descriptor("meta.shell"), descriptor("meta.shell")])
        self.assertIn("duplicate block id", str(caught.exception))

    def test_the_design_ids_build(self):
        table = registry.build([descriptor("meta.shell", carries=("sources",)),
                                descriptor("overview.kpi", carries=("summary.counts",))])
        self.assertEqual(sorted(table), ["meta.shell", "overview.kpi"])


class PathConflictTests(unittest.TestCase):
    """2. `carries` is exclusive: equal and dot-nested paths are refused."""

    def test_equal_paths_across_two_blocks_are_refused(self):
        with self.assertRaises(ValueError) as caught:
            registry.build([descriptor("meta.shell", carries=("sources",)),
                            descriptor("overview.kpi", carries=("sources",))])
        self.assertIn("path conflict", str(caught.exception))

    def test_a_nested_path_across_two_blocks_is_refused(self):
        with self.assertRaises(ValueError):
            registry.build([descriptor("a.one", carries=("summary",)),
                            descriptor("b.two", carries=("summary.counts",))])

    def test_a_nested_path_inside_one_block_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            registry.build([descriptor("a.one",
                                       carries=("summary", "summary.counts"))])
        self.assertIn("path conflict", str(caught.exception))

    def test_a_dot_boundary_is_not_a_prefix(self):
        """`summary.counts` and `summary.countsByKind` are two paths, not a nest."""
        table = registry.build([descriptor("a.one", carries=("summary.counts",)),
                                descriptor("b.two", carries=("summary.countsByKind",))])
        self.assertEqual(sorted(table), ["a.one", "b.two"])

    def test_conflict_returns_the_two_owners(self):
        found = registry.conflict([("a.one", "summary"), ("b.two", "summary.counts")])
        self.assertEqual(found, ("a.one", "summary", "b.two", "summary.counts"))
        self.assertIsNone(registry.conflict([("a.one", "summary"), ("b.two", "ledger")]))


class ModuleCoverageTests(unittest.TestCase):
    """3. A module is empty or exactly the design's list; the union is the registry."""

    def test_every_module_is_empty_or_exactly_its_design_list(self):
        import importlib

        for name in registry.COLLECTOR_MODULES:
            module = importlib.import_module("harness.app.blocks.collectors." + name)
            blocks = tuple(getattr(module, "BLOCKS", ()) or ())
            expected = registry.EXPECTED[name]
            if blocks:
                self.assertEqual(tuple(block.id for block in blocks), expected,
                                 "module %s ships an unexpected list" % name)
            else:
                self.assertEqual(blocks, (), name)

    def test_the_partial_registry_is_the_union_of_the_filled_modules(self):
        """The registry is every filled module's design list, in module order.

        A module is either empty or exactly its design list (the test above), so
        the union is the design's own registry as far as the landed tasks have
        filled it: after task 2 the seven `meta.shell` + `overview.*` blocks,
        plus whatever a later wave added. "Exactly 14" is task 18's test; pinning
        a count here would turn every wave-3 task into an edit of this file.
        """
        expected = []
        import importlib

        for name in registry.COLLECTOR_MODULES:
            module = importlib.import_module("harness.app.blocks.collectors." + name)
            if tuple(getattr(module, "BLOCKS", ()) or ()):
                expected.extend(registry.EXPECTED[name])
        self.assertEqual(registry.ids(), expected)
        # The boot block and the socket's warm set stay what the design says:
        # only `meta.shell` and the six `overview.*` blocks.
        warm = ["meta.shell"] + list(registry.EXPECTED["overview"])
        self.assertEqual(registry.inline_ids(), warm)
        self.assertEqual(registry.warm_ids(), warm)

    def test_every_registered_block_has_a_collector_and_a_grammar_legal_id(self):
        for block_id in registry.ids():
            block = registry.get(block_id)
            self.assertTrue(callable(block.collector), block_id)
            self.assertRegex(block_id, registry.ID_PATTERN)
            self.assertIn(block.clock, ("none", "day", "minute"))
        self.assertIsNone(registry.get("nope.nope"))


class GuardedReadTests(unittest.TestCase):
    """4. The needs closure is the boundary; a derived value obeys it too."""

    def test_the_closure_follows_the_declared_dependencies(self):
        labels = closure(("journal",))
        self.assertIn("journal", labels)
        for dependency in DEPENDS["journal"]:
            self.assertIn(dependency, labels)
        self.assertNotIn("overhead", labels)

    def test_a_read_outside_the_closure_is_undeclared(self):
        reads = FakeReads()
        guarded = GuardedReads(reads, ("ledger",))
        with self.assertRaises(UndeclaredRead) as caught:
            guarded.read("overhead")
        self.assertEqual(caught.exception.code, "undeclared_read")
        self.assertEqual(caught.exception.labels, ("overhead",))
        self.assertNotIn("overhead", reads.calls, "the refused read still happened")

    def test_a_read_of_a_dependency_is_allowed(self):
        reads = FakeReads()
        guarded = GuardedReads(reads, ("journal",))
        self.assertEqual(guarded.read("ledger")[0], "data:ledger")

    def test_a_derived_value_outside_the_closure_names_the_missing_labels(self):
        guarded = GuardedReads(FakeReads(), ("ledger", "journal"))
        with self.assertRaises(UndeclaredRead) as caught:
            guarded.derived("spend")
        self.assertEqual(caught.exception.code, "undeclared_read")
        self.assertIn("rules", caught.exception.labels)
        self.assertIn("overhead", caught.exception.labels)

    def test_a_derived_value_inside_the_closure_is_built(self):
        reads = FakeReads()
        guarded = GuardedReads(reads, ("ledger", "journal"))
        self.assertEqual(guarded.derived("rows"), "rows")
        self.assertIn("derived:rows", reads.calls)

    def test_the_snapshot_reads_only_the_closure(self):
        reads = FakeReads()
        guarded = GuardedReads(reads, ("ledger", "journal", "account"))
        guarded.snapshot()
        requested = [call[1] for call in reads.calls if isinstance(call, tuple)][0]
        self.assertIn("account", requested)
        self.assertNotIn("reviews", requested)


if __name__ == "__main__":
    unittest.main(verbosity=2)
