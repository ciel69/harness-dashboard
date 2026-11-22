#!/usr/bin/env python3
"""Owner test for the adapter contract, the registry and `envelope()`.

`docs/telemetry-plane.md` section 8.2 (the contract) and 8.3 (a runtime with no
adapter):

    py -3 tests/test_adapter_contract.py

Four properties, one test class each:

* the registry holds `claude` and `codex` and nothing invented at import time;
* both stubs are unavailable with a non-empty reason and answer empty lists
  without raising;
* `envelope()` turns any session - even one carrying only an id - into a record
  with `capability: "envelope"`, no spans and no exception;
* the runtime-agnostic assertion (requirement in the task brief): no module under
  `harness/telemetry/` or `sources/runtimes/base.py` names a concrete runtime
  outside the registry file. Proof it can fail is a planted name in a temp module.

A fifth property pins what a duplicate `name` does, so "last registration wins"
is a decided rule rather than an accident a future reader has to rediscover.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources.runtimes import (  # noqa: E402
    REGISTRY,
    Adapter,
    Probe,
    RawSession,
    Span,
    adapter,
    envelope,
)
from harness.sources.runtimes.base import CAPABILITY_ENVELOPE  # noqa: E402

# Names the core must not know: a runtime is data to it, never a code path.
CONCRETE_RUNTIMES = frozenset({"opencode", "kiro", "claude", "codex"})

# The files that must stay runtime-agnostic. `harness/telemetry/` does not exist
# yet (task 4 precedes it), so a missing directory is an empty scan, not a fail.
AGNOSTIC_DIRS = (ROOT / "harness" / "telemetry",)
AGNOSTIC_FILES = (ROOT / "harness" / "sources" / "runtimes" / "base.py",)


def _runtime_names(tree: ast.AST) -> list[tuple[str, int]]:
    """Every string constant in a module that names a concrete runtime.

    Read from the parsed tree, not the text: a docstring or a comment that
    mentions `claude` is not a reference, while a call `load("claude")`, a
    comparison, or a dict key `"kiro"` is. A docstring is skipped because it is
    the module's own prose describing the runtimes this module must not special
    case; every other `ast.Constant(str)` is a value the code acts on.
    """
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                docstrings.add(id(body[0].value))
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in docstrings:
            continue
        for runtime in CONCRETE_RUNTIMES:
            if runtime in node.value.lower():
                found.append((runtime, node.lineno))
    return found


def _agnostic_paths() -> list[Path]:
    """`base.py` plus every `.py` under each `harness/telemetry/` that exists."""
    paths = [path for path in AGNOSTIC_FILES if path.is_file()]
    for directory in AGNOSTIC_DIRS:
        if directory.is_dir():
            paths.extend(sorted(
                p for p in directory.rglob("*.py") if "__pycache__" not in p.parts))
    return paths


def scan_runtime_names(paths) -> list[str]:
    """One message per concrete-runtime reference found in `paths`."""
    violations: list[str] = []
    for path in paths:
        source = Path(path).read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for runtime, lineno in _runtime_names(tree):
            violations.append(f"{Path(path).name}:{lineno}: names {runtime!r}")
    return violations


class RegistryTests(unittest.TestCase):
    """Requirement 1: the registry is the two stubs, and only them, at import."""

    def test_registry_holds_the_two_stubs_at_import(self):
        """`claude` and `codex` register themselves on import; nothing else does."""
        self.assertEqual(sorted(REGISTRY), ["claude", "codex"])

    def test_registry_entries_are_adapter_instances(self):
        """Each value is a live instance satisfying the four-member protocol."""
        for name, instance in REGISTRY.items():
            self.assertIsInstance(instance, Adapter, name)
            self.assertEqual(instance.name, name)
            self.assertIsInstance(instance.capability, dict)


class StubTests(unittest.TestCase):
    """Requirement 2: both stubs are unavailable, with a reason, and safe."""

    def test_both_stubs_probe_unavailable_with_a_reason(self):
        """A stub says no and says why - never a silent `available: False`."""
        for name in ("claude", "codex"):
            probe = REGISTRY[name].probe()
            self.assertIsInstance(probe, Probe)
            self.assertFalse(probe.available, name)
            self.assertTrue(probe.reason, name)

    def test_both_stubs_return_empty_lists_without_raising(self):
        """A collector probing every adapter never sees a stub throw."""
        session = RawSession(id="s", runtime="claude", origin="probe",
                             started_at="2026-11-22T00:00:00Z")
        for name in ("claude", "codex"):
            instance = REGISTRY[name]
            self.assertEqual(instance.sessions(None), [], name)
            self.assertEqual(instance.sessions("2026-11-01T00:00:00Z"), [], name)
            self.assertEqual(instance.spans(session), [], name)


class EnvelopeTests(unittest.TestCase):
    """Requirement 3: the floor record, for any session, without an exception."""

    def test_minimal_session_becomes_an_envelope_record(self):
        """Five required fields in, one envelope record with no spans out."""
        session = RawSession(id="ses_1", runtime="hermes", origin="interactive",
                             started_at="2026-11-22T10:00:00Z")
        record = envelope(session)
        self.assertEqual(record["capability"], "envelope")
        self.assertEqual(record["capability"], CAPABILITY_ENVELOPE)
        self.assertEqual(record["spans"], [])
        self.assertEqual(record["id"], "ses_1")
        self.assertEqual(record["runtime"], "hermes")

    def test_a_session_with_only_an_id_never_raises(self):
        """The worst caller - an object carrying just an id - still gets a record."""
        class Bare:
            id = "ses_bare"

        record = envelope(Bare())
        self.assertEqual(record["id"], "ses_bare")
        self.assertEqual(record["capability"], "envelope")
        self.assertEqual(record["spans"], [])
        self.assertIsNone(record["runtime"])

    def test_envelope_forces_its_capability_and_keeps_known_fields(self):
        """A transcript-capability session is downgraded by the floor, fields kept."""
        session = RawSession(
            id="ses_2", runtime="opencode", origin="dispatch",
            started_at="2026-11-22T10:00:00Z", capability="transcript",
            agent="build", cost_rub=1.5, task_key="tp-4")
        record = envelope(session)
        self.assertEqual(record["capability"], "envelope")
        self.assertEqual(record["agent"], "build")
        self.assertEqual(record["cost_rub"], 1.5)
        self.assertEqual(record["task_key"], "tp-4")
        self.assertIsNone(record["ended_at"])

    def test_envelope_of_a_mapping_never_raises(self):
        """`envelope()` reads a dict the same way it reads a `RawSession`."""
        record = envelope({"id": "ses_map", "runtime": "other"})
        self.assertEqual(record["id"], "ses_map")
        self.assertEqual(record["runtime"], "other")
        self.assertEqual(record["capability"], "envelope")


class RuntimeAgnosticTests(unittest.TestCase):
    """Requirement 4: the core names no concrete runtime; the AST proof can fail."""

    def test_core_is_runtime_agnostic(self):
        """No module under `telemetry/` or `base.py` names opencode/kiro/claude/codex."""
        self.assertEqual(scan_runtime_names(_agnostic_paths()), [])

    def test_planted_runtime_name_is_reported(self):
        """The self-test: a real reference to a runtime fails the same AST scan."""
        with tempfile.TemporaryDirectory() as tmp:
            planted = Path(tmp) / "core.py"
            planted.write_text(
                'def load():\n    return read("claude")\n', encoding="utf-8")
            found = scan_runtime_names([planted])
        self.assertEqual(len(found), 1, found)
        self.assertIn("names 'claude'", found[0])
        self.assertIn("core.py:2", found[0])

    def test_comment_and_docstring_mentioning_a_runtime_are_ignored(self):
        """Prose about a runtime is not a reference: neither a comment nor a docstring."""
        with tempfile.TemporaryDirectory() as tmp:
            clean = Path(tmp) / "clean.py"
            clean.write_text(
                '"""Adapters for claude and codex live elsewhere."""\n'
                "# kiro is handled by its own module\n"
                "def load():\n    return read('anything')\n", encoding="utf-8")
            self.assertEqual(scan_runtime_names([clean]), [])


class DuplicateNameTests(unittest.TestCase):
    """Requirement 5: a duplicate `name` replaces the first - as a decision."""

    def test_a_duplicate_name_replaces_the_first_adapter(self):
        """Decision: a second adapter with one `name` wins; the test states it."""
        original = dict(REGISTRY)
        try:
            @adapter
            class First:
                name = "dupe"
                capability = {}
                def probe(self): return Probe(available=False)
                def sessions(self, since): return []
                def spans(self, session): return []

            @adapter
            class Second:
                name = "dupe"
                capability = {}
                def probe(self): return Probe(available=False)
                def sessions(self, since): return []
                def spans(self, session): return []

            self.assertIsInstance(REGISTRY["dupe"], Second)
            self.assertNotIsInstance(REGISTRY["dupe"], First)
        finally:
            REGISTRY.clear()
            REGISTRY.update(original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
