"""`app/blocks/registry.py` - every block, and the checks an import may not skip.

The registry is assembled from the collector modules: each module owns its own
`BLOCKS` tuple (`.opencode/specs/live-dashboard/design.md`, "Реестр блоков"),
and this module holds `COLLECTOR_MODULES` plus the union of those tuples. A
module that no task has filled yet declares `BLOCKS = ()`, so the registry is
**partial by design** while the later tasks land: after task 2 it holds seven
blocks (`meta.shell` and the six `overview.*`), and "exactly 14" is task 18's
test, not this module's.

Three properties are refused at import, because each one is a client-visible
ambiguity rather than a coding mistake:

* the id grammar `^[a-z]+\\.[a-z][a-z0-9-]*$` - the id is the socket's key and
  the client's block dict key;
* a duplicate id - one block would silently shadow another;
* a path conflict - two `carries` entries equal, or one a dot-boundary prefix
  of the other (`summary` against `summary.counts`). One path has one owner; a
  nested pair would let two frames race over the same document key.

`EXPECTED` is the design's per-module list. A module is legal when its `BLOCKS`
is empty (not yet built) or exactly that list, so a half-filled module cannot
pass as "the design changed".

Read-only by construction: this module imports code and opens no file.
"""
from __future__ import annotations

import importlib
import re

# The id grammar of the protocol (design, "Data Models").
ID_PATTERN = re.compile(r"^[a-z]+\.[a-z][a-z0-9-]*$")

# The collector modules, in registry order: the boot block and the socket's
# `hello` list blocks in this order.
COLLECTOR_MODULES = ("meta", "overview", "projects", "tasks", "specs", "money",
                     "rules", "review", "evals", "sessions", "agents", "presence",
                     "stall", "kiro", "spec_budget")

# The design's "Реестр блоков", module by module. A module's `BLOCKS` is either
# empty (its task has not landed) or exactly this tuple.
EXPECTED = {
    "meta": ("meta.shell",),
    "overview": ("overview.kpi", "overview.violations", "overview.money",
                 "overview.specs", "overview.trend", "overview.activity"),
    "projects": ("projects.list",),
    "tasks": ("tasks.rows",),
    "specs": ("specs.in-flight",),
    "money": ("money.by-project",),
    "rules": ("rules.list",),
    "review": ("review.list",),
    "evals": ("evals.runs", "evals.setup"),
    "sessions": ("sessions.summary",),
    "agents": ("agents.summary",),
    "presence": ("agents.presence",),
    "stall": ("stall.summary",),
    "kiro": ("kiro.summary",),
    "spec_budget": ("budget.summary",),
}

_MODULE = "harness.app.blocks.collectors."
_BLOCKS = None


def _nested(first, second):
    """True when two document paths are equal or nested at a dot boundary."""
    if first == second:
        return True
    shorter, longer = sorted((first, second), key=len)
    return longer.startswith(shorter + ".")


def conflict(pairs):
    """The first conflicting `(owner, path)` pair, or `None`.

    `pairs` is every `(block id, carried path)` in the order blocks declare
    them, so a conflict inside one block (`summary` and `summary.counts` in the
    same `carries`) is found by the same scan as a conflict across two.
    """
    seen = []
    for owner, path in pairs:
        for other_owner, other_path in seen:
            if _nested(path, other_path):
                return (other_owner, other_path, owner, path)
        seen.append((owner, path))
    return None


def build(descriptors):
    """A `{id: descriptor}` table, refusing a bad id, a duplicate or a conflict."""
    table = {}
    pairs = []
    for descriptor in descriptors:
        block_id = getattr(descriptor, "id", "")
        if not ID_PATTERN.match(block_id or ""):
            raise ValueError("block id outside the grammar: %r" % (block_id,))
        if block_id in table:
            raise ValueError("duplicate block id: %s" % block_id)
        table[block_id] = descriptor
        pairs.extend((block_id, path) for path in descriptor.carries)

    clash = conflict(pairs)
    if clash is not None:
        raise ValueError("path conflict: %s owns %r, %s also carries it"
                         % (clash[0], clash[1], clash[2]))
    return table


def all():
    """The registry table: the union of every collector module's `BLOCKS`."""
    global _BLOCKS
    if _BLOCKS is None:
        descriptors = []
        for name in COLLECTOR_MODULES:
            module = importlib.import_module(_MODULE + name)
            blocks = tuple(getattr(module, "BLOCKS", ()) or ())
            expected = EXPECTED.get(name, ())
            if blocks and tuple(block.id for block in blocks) != expected:
                raise ValueError("collector module %s must be empty or exactly %r"
                                 % (name, expected))
            descriptors.extend(blocks)
        _BLOCKS = build(descriptors)
    return _BLOCKS


def get(block_id):
    """The descriptor for `block_id`, or `None` when no module owns it."""
    return all().get(block_id)


def ids():
    """Every registered block id, in registry order."""
    return list(all())


def warm_ids():
    """The blocks built with no subscriber (`meta.shell` and `overview.*`)."""
    return [block_id for block_id, descriptor in all().items() if descriptor.warm]


def inline_ids():
    """The blocks the boot block embeds, in registry order."""
    return [block_id for block_id, descriptor in all().items() if descriptor.inline]
