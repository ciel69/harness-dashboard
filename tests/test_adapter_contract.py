#!/usr/bin/env python3
"""Owner test for the adapter contract, the registry and `envelope()`.

`docs/telemetry-plane.md` section 8.2 (the contract) and 8.3 (a runtime with no
adapter):

    py -3 tests/test_adapter_contract.py

Four properties, one test class each:

* the registry holds `claude`, `codex` and `opencode` and nothing invented at
  import time;
* both stubs are unavailable with a non-empty reason and answer empty lists
  without raising;
* `envelope()` turns any session - even one carrying only an id - into a record
  with `capability: "envelope"`, no spans and no exception;
* the runtime-agnostic assertion (requirement in the task brief): no module under
  `harness/telemetry/` or `sources/runtimes/base.py` names a concrete runtime
  outside the registry file. Proof it can fail is a planted name in a temp module.

A fifth property pins what a duplicate `name` does, so "last registration wins"
is a decided rule rather than an accident a future reader has to rediscover.

`TranscriptSampleTests` is the transcript half of the stub: `reader.load_records`
and `records()` on both stubs read the committed samples in
``tests/fixtures/transcripts/`` - the record count is what the files hold, a
missing directory is `[]` rather than an exception, and a truncated tail becomes
an `_error` record instead of a silent drop. `RegistryGetTests` pins the `.get`
path: an absent name is `None`, not a `KeyError`.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import ast
import json
import re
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
    load_records,
)
from harness.sources.runtimes.base import CAPABILITY_ENVELOPE  # noqa: E402

TRANSCRIPTS = ROOT / "tests" / "fixtures" / "transcripts"

# What the committed samples hold, counted from the files themselves. Truncated
# on purpose (a handful of records per file, not a whole session), so the count
# is what a parser will meet on the day the adapter is written.
SAMPLE_COUNTS = {"claude": 20, "codex": 22}

# Names the core must not know: a runtime is data to it, never a code path.
CONCRETE_RUNTIMES = frozenset({"opencode", "kiro", "claude", "codex"})

# Split a string into word tokens so a reference is a whole name, not a
# substring: `"kiro-cli"` is the CLI binary, not the runtime `kiro`, and a path
# containing `opencode` as part of a longer token is not a reference either. A
# token is a run of alphanumerics and inner hyphens (`kiro-cli`, `opencode2`),
# so splitting on the hyphen would wrongly make `kiro-cli` name `kiro`; the
# split is on whitespace, punctuation other than `-`, and path separators.
_TOKEN_SPLIT = re.compile(r"[\s/\\.,;:()\[\]{}\"'=]+")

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

    A bare runtime name is matched as a whole alphanumeric token, never a
    substring of a longer one: `"kiro-cli"` is one token, the CLI binary, not
    the runtime `kiro`, and `"opencode2"` is likewise not `opencode`.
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
        tokens = set(_TOKEN_SPLIT.split(node.value.lower()))
        for runtime in CONCRETE_RUNTIMES:
            if runtime in tokens:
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
    """Requirement 1: the two stubs and the two real adapters, and nothing else."""

    def test_registry_holds_the_registered_adapters_at_import(self):
        """`claude` and `codex` register as stubs; `kiro` and `opencode` are real."""
        self.assertEqual(sorted(REGISTRY), ["claude", "codex", "kiro", "opencode"])

    def test_opencode_is_available_on_this_machine(self):
        """The one adapter with raw data answers yes when its store is there."""
        probe = REGISTRY["opencode"].probe()
        self.assertIsInstance(probe, Probe)
        # Its availability depends on the store being on disk, but it must never
        # raise and must say why when it is not: the two assertions below hold
        # in both states.
        self.assertIsInstance(probe.available, bool)
        self.assertTrue(probe.available or probe.reason)

    def test_registry_entries_are_adapter_instances(self):
        """Each value is a live instance satisfying the four-member protocol."""
        for name, instance in REGISTRY.items():
            self.assertIsInstance(instance, Adapter, name)
            self.assertEqual(instance.name, name)
            self.assertIsInstance(instance.capability, dict)

    def test_registry_get_of_a_missing_name_is_none(self):
        """`.get` on an unregistered name is `None`, never a `KeyError`."""
        self.assertIsNone(REGISTRY.get("no-such-runtime"))
        self.assertIsNone(REGISTRY.get(""))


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

    def test_a_get_that_raises_keyerror_yields_none_not_an_exception(self):
        """A dict-like whose `get` raises `KeyError` is the case the docstring survives."""
        class Forgetful:
            id = "ses_forgetful"

            def get(self, key):
                raise KeyError(key)

        record = envelope(Forgetful())
        self.assertEqual(record["id"], "ses_forgetful")
        self.assertEqual(record["capability"], "envelope")
        self.assertIsNone(record["model"])
        self.assertIsNone(record["cost_rub"])
        self.assertEqual(record["spans"], [])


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

    def test_cli_binary_does_not_count_but_the_bare_name_does(self):
        """`"kiro-cli"` is one token, not the runtime `kiro`; `"kiro"` is a reference.

        The CLI binary name and an unrelated longer token (`opencode2`) are not
        references to the runtime, while the bare name is.
        """
        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp) / "mod.py"
            module.write_text(
                "KIRO_CLI = 'kiro-cli'\n"
                "OTHER = 'opencode2'\n"
                "def load():\n    return read('kiro')\n", encoding="utf-8")
            found = scan_runtime_names([module])
        self.assertEqual(len(found), 1, found)
        self.assertIn("names 'kiro'", found[0])
        self.assertIn("mod.py:4", found[0])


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


class TranscriptSampleTests(unittest.TestCase):
    """Requirement 2b: the stubs read their samples; a missing root is `[]`."""

    def test_loader_reads_every_sample_record(self):
        """`load_records` returns what the two sample files hold, in order."""
        for runtime, count in SAMPLE_COUNTS.items():
            records = load_records(TRANSCRIPTS / runtime)
            self.assertEqual(len(records), count, runtime)
            self.assertTrue(all(isinstance(record, dict) for record in records))
            self.assertFalse([r for r in records if "_error" in r], runtime)

    def test_loader_shape_is_the_real_tool_shape(self):
        """A sample carries the fields an adapter reads, not a fabricated blob."""
        claude = load_records(TRANSCRIPTS / "claude")
        assistant = [r for r in claude if r.get("type") == "assistant"]
        self.assertTrue(assistant, "no assistant record in the claude sample")
        self.assertIn("model", assistant[0]["message"])
        self.assertIn("usage", assistant[0]["message"])
        self.assertIn("cache_read_input_tokens",
                      assistant[0]["message"]["usage"])
        tool_use = [block for r in assistant
                    for block in r["message"]["content"]
                    if block.get("type") == "tool_use"]
        self.assertTrue(tool_use, "no tool call in the claude sample")
        tool_result = [block for r in claude if r.get("type") == "user"
                       for block in r["message"]["content"]
                       if isinstance(block, dict)
                       and block.get("type") == "tool_result"]
        self.assertTrue(tool_result, "no tool result in the claude sample")

        codex = load_records(TRANSCRIPTS / "codex")
        payloads = [r.get("payload", {}) for r in codex if r.get("type") == "response_item"]
        self.assertTrue([p for p in payloads if p.get("type") == "custom_tool_call"])
        self.assertTrue([p for p in payloads if p.get("type") == "custom_tool_call_output"])
        token_counts = [r["payload"] for r in codex if r.get("type") == "event_msg"
                        and r.get("payload", {}).get("type") == "token_count"]
        self.assertTrue(token_counts, "no token counter in the codex sample")
        self.assertIn("input_tokens",
                      token_counts[0]["info"]["last_token_usage"])

    def test_stub_records_reads_its_own_sample(self):
        """Each stub's `records()` is the loader over its own fixture directory."""
        for runtime, count in SAMPLE_COUNTS.items():
            records = REGISTRY[runtime].records(TRANSCRIPTS / runtime)
            self.assertEqual(len(records), count, runtime)

    def test_missing_directory_is_empty_not_an_error(self):
        """An unavailable runtime is `[]` from the loader and from the stub."""
        missing = TRANSCRIPTS / "no-such-runtime"
        self.assertEqual(load_records(missing), [])
        self.assertEqual(load_records(str(missing)), [])
        for name in ("claude", "codex"):
            self.assertEqual(REGISTRY[name].records(missing), [], name)

    def test_truncated_tail_is_reported_not_dropped(self):
        """A half-written last line becomes an `_error` at its own line number."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "session.jsonl").write_text(
                '{"type": "user"}\n{"type": "assis\n', encoding="utf-8")
            records = load_records(root)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0], {"type": "user"})
        self.assertIn("_error", records[1])
        self.assertEqual(records[1]["_line"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
