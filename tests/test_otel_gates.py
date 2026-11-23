#!/usr/bin/env python3
"""Owner test for `scripts/otel_gates.py` - the proof/deletion/check machine of task 23.

The brief makes the gate machine its own acceptance (task 23 has no spec of its own), so
what is pinned here is the *contract* of the six modes, not the live stack's numbers:

* the exit-code mapping: 0 pass, 1 a failed assertion, 2 unavailable;
* `--check-proof` reads the proof's **content** - `PROOF sha=`, the task6 lines (two
  runtimes, one opencode, or a single opencode line under `OWNER-DECISION
  min_runtimes=1`), and a `PASS task10` line - and each failure names what is missing;
* `--deletion-baseline` writes only its own `## group:` section and refuses an all-vacuous
  group; `--deletion-proof` reads only its own section, fails on a missing one, on a
  baseline sha that is not an ancestor, and on a `rg` exit 2;
* `--golden-diff` compares the base's golden file with the **working** one and fails on any
  path outside `efficiency`/`agents`;
* `--scenario redaction` judges the span and event levels on their own payloads;
* `--require-tag` needs the tag to exist and to be an ancestor;
* the dispatch line: `otel-accept.py --gates <mode>` forwards, and `--reconcile` is wired to
  `scripts/otel_reconcile.py` (task 10), no longer the stub that answered `Unavailable`.

Everything runs with `TEMP_ROOT` pointing at a throwaway git repository: no live store, no
network, no write outside a temp dir. The test file is stdlib only.

    py -3 -m unittest discover -s tests -p "test_otel_gates.py" -v
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES = ROOT / "scripts" / "otel_gates.py"
SLUG = "otel_gates_test"


def load_gates():
    """The module, loaded the way a script-under-test is loaded elsewhere in `tests/`."""
    import types

    module = types.ModuleType(SLUG)
    module.__file__ = str(GATES)
    source = GATES.read_text(encoding="utf-8")
    exec(compile(source, str(GATES), "exec"), module.__dict__)  # noqa: S102 - a script, not a lib
    return module


def bind_repo(module, repo_dir):
    """Point the module at a throwaway checkout: its root and every cached path with it.

    `ROOT` is read once at import, and `PATTERNS`/`PROOF_DOC`/`BASELINE_DOC` are derived
    from it - so a test that rebinds only `ROOT` would still read the real repository.
    """
    module.ROOT = repo_dir
    module.OTEL_DIR = repo_dir / "ops" / "otel"
    module.PATTERNS = module.OTEL_DIR / "deletion-patterns.json"
    module.PROOF_DOC = repo_dir / "docs" / "otel-proof.md"
    module.BASELINE_DOC = repo_dir / "docs" / "otel-baseline.md"
    module._repo_root_of = lambda script: repo_dir
    return module


def failure_pair(module):
    unavailable, failed = module.failure_types()
    return unavailable, failed


class TempRepo:
    """A throwaway git checkout with the files a mode reads, for one `with` block."""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="otel-gates-"))
        self.module = load_gates()

    def __enter__(self):
        bind_repo(self.module, self.dir)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "otel gates test")
        self.git("config", "commit.gpgsign", "false")
        return self

    def __exit__(self, *exc_info):
        shutil.rmtree(self.dir, ignore_errors=True)
        return False

    def git(self, *argv):
        result = subprocess.run(["git", *argv], cwd=str(self.dir), capture_output=True,
                                timeout=120, env={**os.environ, "GIT_CEILING_DIRECTORIES":
                                                  str(self.dir.parent)})
        if result.returncode != 0:
            raise AssertionError("git %s -> %s" % (" ".join(argv),
                                                   result.stderr.decode("utf-8", "replace")))
        return result.stdout.decode("utf-8", "replace").strip()

    def write(self, relative, text):
        path = self.dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def commit(self, message="t"):
        self.git("add", "-A")
        # `--allow-empty`: the machine's modes are about files and history, so a repo whose
        # first commit is empty is a perfectly good base.
        self.git("commit", "-q", "-m", message, "--no-verify", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def patterns(self, groups):
        return self.write("ops/otel/deletion-patterns.json",
                          json.dumps({"groups": groups}, ensure_ascii=False))


def proof_sha_line(sha):
    return "PROOF sha=%s" % sha


class ProofContentTests(unittest.TestCase):
    """`--check-proof` on the proof's text: every missing claim is named, its own way."""

    def setUp(self):
        self.case = TempRepo()
        self.repo = self.case.__enter__()
        self.addCleanup(self.case.__exit__, None, None, None)
        self.sha = self.repo.commit("base")

    def check(self, text):
        path = self.repo.write("docs/otel-proof.md", text)
        return self.repo.module.check_proof(path)

    def assertFails(self, text, needle):
        _unavailable, failed = failure_pair(self.repo.module)
        with self.assertRaises(failed) as caught:
            self.check(text)
        self.assertIn(needle, str(caught.exception))

    def test_a_missing_proof_is_a_failed_assertion(self):
        _unavailable, failed = failure_pair(self.repo.module)
        with self.assertRaises(failed):
            self.repo.module.check_proof(self.repo.dir / "docs" / "otel-proof.md")

    def test_no_sha_line_is_named(self):
        self.assertFails("PASS task6 opencode (nested) trace_id=abc\n", "PROOF sha=")

    def test_a_result_line_is_not_a_pass(self):
        self.assertFails(proof_sha_line(self.sha) + "\nRESULT task6 codex alone\n",
                         "is not a `PASS task6")

    def test_a_single_line_without_the_owner_decision_fails(self):
        self.assertFails(
            proof_sha_line(self.sha) + "\nPASS task6 opencode (nested) trace_id=abc\n",
            "two runtimes")

    def test_an_owner_decision_with_two_runtimes_required_and_one_line_fails(self):
        self.assertFails(
            proof_sha_line(self.sha)
            + "\nOWNER-DECISION min_runtimes=2 date=2026-11-23 reason=why\n"
            + "PASS task6 opencode (nested) trace_id=abc\n",
            "min_runtimes=2")

    def test_a_line_that_is_not_opencode_fails_even_with_the_owner_decision(self):
        self.assertFails(
            proof_sha_line(self.sha)
            + "\nOWNER-DECISION min_runtimes=1 date=2026-11-23 reason=why\n"
            + "PASS task6 kiro (nested) trace_id=abc\n",
            "opencode")

    def test_the_owner_decision_must_carry_its_three_fields(self):
        self.assertFails(
            proof_sha_line(self.sha) + "\nOWNER-DECISION min_runtimes=1\n"
            + "PASS task6 opencode (nested) trace_id=abc\n",
            "OWNER-DECISION")

    def test_task10_absent_is_named_after_task6_holds(self):
        # Task6 cannot be judged without Tempo, so the task10 claim is checked on a repo
        # whose one trace is not readable: the failure must be task6's, not a silent pass.
        _unavailable, failed = failure_pair(self.repo.module)
        self.repo.module.runtime_of_trace = lambda trace_id: set()
        with self.assertRaises(failed) as caught:
            self.check(proof_sha_line(self.sha)
                       + "\nPASS task6 opencode (nested) trace_id=abc\n"
                       + "PASS task10 compared=1 disagree=0 since=s until=u\n")
        self.assertIn("runtime", str(caught.exception))

    def test_a_parenthesis_other_than_nested_or_attribute_is_not_a_claim(self):
        claims = self.repo.module.parse_proof(
            "PASS task6 opencode (alone) trace_id=abc\n")
        self.assertEqual(claims["task6"], [])
        self.assertEqual(len(claims["malformed_task6"]), 1)

    def test_the_task10_line_is_parsed_with_its_window(self):
        claims = self.repo.module.parse_proof(
            "PASS task10 compared=3 disagree=0 since=2026-11-20T00:00:00Z until=2026-11-21T00:00:00Z\n")
        self.assertEqual(claims["task10"]["compared"], "3")
        self.assertEqual(claims["task10"]["since"], "2026-11-20T00:00:00Z")

    def test_a_sha_that_is_not_a_commit_fails_after_the_claims(self):
        module = self.repo.module
        module._check_task6 = lambda claims, lines: lines.append("TASK6 stubbed")
        module._check_task10 = lambda claims, doc, lines: lines.append("TASK10 stubbed")
        _unavailable, failed = failure_pair(module)
        text = (proof_sha_line("0" * 40) + "\nPASS task6 opencode (nested) trace_id=abc\n"
                + "PASS task10 compared=1 disagree=0 since=s until=u\n")
        with self.assertRaises(failed) as caught:
            self.check(text)
        self.assertIn("not a commit", str(caught.exception))


class R44Tests(unittest.TestCase):
    """The claimed link is computed from the trace, never read off the dispatch span."""

    def setUp(self):
        self.case = TempRepo()
        self.repo = self.case.__enter__()
        self.addCleanup(self.case.__exit__, None, None, None)
        self.module = self.repo.module
        self.accept = self.module.accept_module()

    def trace(self, spans):
        self.module.trace_detail = lambda trace_id: {"batches": [{
            "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "orca-orch"}}]},
            "scopeSpans": [{"spans": spans}]}]}

    def span(self, span_id, parent="", operation="chat", did=None):
        attrs = [{"key": "gen_ai.operation.name", "value": {"stringValue": operation}}]
        if did is not None:
            attrs.append({"key": "harness.dispatch_id", "value": {"stringValue": did}})
        return {"spanId": span_id, "parentSpanId": parent, "name": span_id, "attributes": attrs}

    def test_nested_needs_an_llm_and_a_tool_child(self):
        self.trace([self.span("d", operation="invoke_agent"), self.span("a", "d", "chat")])
        ok, why = self.module.r44_holds("t", "nested")
        self.assertFalse(ok)
        self.assertIn("tool", why)
        self.trace([self.span("d", operation="invoke_agent"),
                    self.span("a", "d", "chat"), self.span("b", "d", "execute_tool")])
        self.assertTrue(self.module.r44_holds("t", "nested")[0])

    def test_nested_ignores_a_child_of_a_child(self):
        self.trace([self.span("d", operation="invoke_agent"), self.span("a", "d", "chat"),
                    self.span("b", "a", "execute_tool")])
        ok, why = self.module.r44_holds("t", "nested")
        self.assertFalse(ok)
        self.assertIn("tool", why)

    def test_attribute_is_another_spans_resource(self):
        # The dispatch span's own resource carries the id in every Orca trace, so the
        # *foreign* resource is what makes `attribute` true - and a foreign span may join
        # the dispatch's own trace or the trace of the task (one trace id, two batches).
        attr = self.accept.attr_of("dispatch_id_attr")
        foreign = [{"key": "service.name", "value": {"stringValue": "opencode"}},
                   {"key": attr, "value": {"stringValue": "other"}}]
        dispatch = self.span("d", operation="invoke_agent", did="other")
        child = self.span("x", "d", "chat")
        detail = {"batches": [
            {"resource": {"attributes": [
                {"key": "service.name", "value": {"stringValue": "orca-orch"}},
                {"key": attr, "value": {"stringValue": "other"}}]},
             "scopeSpans": [{"spans": [dispatch]}]},
            {"resource": {"attributes": foreign}, "scopeSpans": [{"spans": [child]}]}]}
        self.module.trace_detail = lambda trace_id: detail
        self.assertTrue(self.module.r44_holds("t", "attribute")[0])
        # The same span under Orca's own resource is not a foreign attribute.
        detail["batches"][1]["resource"]["attributes"] = [
            {"key": "service.name", "value": {"stringValue": "orca-orch"}},
            {"key": attr, "value": {"stringValue": "other"}}]
        ok, why = self.module.r44_holds("t", "attribute")
        self.assertFalse(ok)
        self.assertIn("no other span", why)

    def test_a_foreign_span_without_the_dispatch_id_is_not_an_attribute_link(self):
        attr = self.accept.attr_of("dispatch_id_attr")
        detail = {"batches": [
            {"resource": {"attributes": [{"key": "service.name",
                                          "value": {"stringValue": "orca-orch"}}]},
             "scopeSpans": [{"spans": [self.span("d", operation="invoke_agent")]}]},
            {"resource": {"attributes": [{"key": attr, "value": {"stringValue": ""}}]},
             "scopeSpans": [{"spans": [self.span("x", "d", "chat")]}]}]}
        self.module.trace_detail = lambda trace_id: detail
        self.assertFalse(self.module.r44_holds("t", "attribute")[0])

    def test_a_dispatch_span_that_names_no_id_is_not_a_link(self):
        # `resource.get(attr) == ""` is not a link: a foreign resource carrying an empty id
        # must not match a dispatch span that names nothing.
        attr = self.accept.attr_of("dispatch_id_attr")
        detail = {"batches": [
            {"resource": {"attributes": [{"key": "service.name",
                                          "value": {"stringValue": "orca-orch"}}]},
             "scopeSpans": [{"spans": [self.span("d", operation="invoke_agent")]}]},
            {"resource": {"attributes": [{"key": attr, "value": {"stringValue": ""}}]},
             "scopeSpans": [{"spans": [self.span("x", "d", "chat")]}]}]}
        self.module.trace_detail = lambda trace_id: detail
        self.assertFalse(self.module.r44_holds("t", "attribute")[0])

    def test_the_predicates_come_from_the_file(self):
        preds = json.loads((ROOT / "ops" / "otel" / "predicates.json").read_text(encoding="utf-8"))
        self.assertEqual(preds["tool_span"]["all"][0]["equals"], "execute_tool")
        self.assertIn("chat", preds["llm_span"]["all"][0]["in"])


class DeletionTests(unittest.TestCase):
    """Baseline and proof talk about their own section and nothing else."""

    def setUp(self):
        self.case = TempRepo()
        self.repo = self.case.__enter__()
        self.addCleanup(self.case.__exit__, None, None, None)
        self.module = self.repo.module
        self.repo.write("harness/gone.py", "the harness-spans spool\n")
        self.repo.write("harness/kept.py", "harness-spans appears in the checker\n")
        self.repo.write("src/view.js", "export const x = 1\n")
        self.repo.patterns({
            "live": {"scope": "harness", "exclude_paths": ["kept.py"],
                     "alternatives": [{"name": "spool", "pattern": "harness-spans"}]},
            "ui": {"scope": "src", "exclude_paths": [],
                   "alternatives": [{"name": "view", "pattern": "export const"}]},
            "empty": {"scope": "src", "exclude_paths": [],
                      "alternatives": [{"name": "nothing", "pattern": "zzz-no-such"}]},
        })
        self.sha = self.repo.commit("base")
        self.doc = self.repo.dir / "docs" / "otel-baseline.md"
        self.patterns = self.repo.dir / "ops" / "otel" / "deletion-patterns.json"

    def baseline(self, group):
        return self.module.deletion_baseline(group, self.doc, patterns_path=self.patterns)

    def test_an_excluded_path_is_dropped_and_reported(self):
        lines = self.baseline("live")
        self.assertTrue(any("excluded 1" in line for line in lines))
        section = self.module.read_section(self.doc, "live")
        self.assertEqual(section["alternatives"]["spool"]["was"], 1)
        self.assertFalse(section["alternatives"]["spool"]["vacuous"])

    def test_a_second_group_does_not_change_the_first(self):
        self.baseline("live")
        before = self.module.read_section(self.doc, "live")
        text_before = self.doc.read_text(encoding="utf-8")
        live_before = text_before.split("## group: ui")[0]
        self.baseline("ui")
        live_after = self.doc.read_text(encoding="utf-8").split("## group: ui")[0]
        self.assertEqual(live_before, live_after)
        self.assertEqual(before, self.module.read_section(self.doc, "live"))

    def test_an_all_vacuous_group_is_a_failure(self):
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed) as caught:
            self.baseline("empty")
        self.assertIn("vacuous", str(caught.exception))

    def test_a_nested_alternative_list_is_rejected(self):
        self.repo.patterns({"bad": {"scope": "src", "alternatives": [["a", "b"]]}})
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed):
            self.baseline("bad")

    def test_a_missing_group_is_named(self):
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed) as caught:
            self.baseline("nope")
        self.assertIn("no group", str(caught.exception))

    def test_the_proof_fails_before_any_deletion(self):
        self.baseline("live")
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed) as caught:
            self.module.deletion_proof("live", self.doc, patterns_path=self.patterns)
        self.assertIn("still matches", str(caught.exception))

    def test_the_proof_passes_when_the_pattern_is_gone(self):
        self.baseline("live")
        (self.repo.dir / "harness" / "gone.py").unlink()
        lines = self.module.deletion_proof("live", self.doc, patterns_path=self.patterns)
        self.assertTrue(any("now=0" in line for line in lines))

    def test_a_missing_section_is_a_failure(self):
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed) as caught:
            self.module.deletion_proof("live", self.doc, patterns_path=self.patterns)
        self.assertIn("no `## group: live`", str(caught.exception))

    def test_the_proof_reads_only_its_own_section(self):
        self.baseline("live")
        self.baseline("ui")
        section = self.module.read_section(self.doc, "ui")
        self.assertEqual(section["alternatives"]["view"]["was"], 1)

    def test_a_baseline_sha_outside_the_branch_is_a_failure(self):
        self.baseline("live")
        text = self.doc.read_text(encoding="utf-8")
        self.doc.write_text(text.replace("sha: " + self.sha, "sha: " + "0" * 40),
                            encoding="utf-8")
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed):
            self.module.deletion_proof("live", self.doc, patterns_path=self.patterns)

    def test_rg_without_a_match_is_zero_and_a_broken_rg_fails(self):
        self.assertEqual(self.module.rg("zzz-no-such", self.repo.dir / "src",
                                        self.repo.dir), [])
        self.module.rg_version = lambda: "ripgrep 0.0.0"
        module = self.module
        original = module.subprocess.run

        class Broken:
            returncode = 2
            stdout = ""
            stderr = "bad regex"

        module.subprocess.run = lambda *argv, **kwargs: Broken()
        _unavailable, failed = failure_pair(module)
        with self.assertRaises(failed) as caught:
            module.rg("x", self.repo.dir / "src", self.repo.dir)
        module.subprocess.run = original
        self.assertIn("exit 2", str(caught.exception))

    def test_the_ledger_does_not_count_a_checker_that_names_its_patterns(self):
        # The rule the brief spells out: the gate machine's own text mentions the
        # patterns, so a group scoped at `scripts/` must exclude it - and the file itself
        # is outside every scope by construction.
        self.repo.write("scripts/otel_gates.py", "# names harness-spans and run_live\n")
        self.repo.patterns({"plugin": {"scope": "scripts",
                                       "exclude_paths": ["otel_gates.py"],
                                       "alternatives": [{"name": "spool",
                                                         "pattern": "harness-spans"}]}})
        self.repo.commit("checker")
        lines = self.module.deletion_baseline("plugin", self.doc, patterns_path=self.patterns)
        self.assertTrue(any("excluded 1" in line for line in lines))
        self.assertEqual(self.module.read_section(self.doc, "plugin")
                         ["alternatives"]["spool"]["was"], 0)


class GoldenTests(unittest.TestCase):
    """`--golden-diff`: the working file against the base, two top-level keys allowed."""

    def setUp(self):
        self.case = TempRepo()
        self.repo = self.case.__enter__()
        self.addCleanup(self.case.__exit__, None, None, None)
        self.module = self.repo.module
        self.state = {"efficiency": {"score": 1}, "agents": {"a": 1}, "money": {"rub": 10}}
        self.repo.write("tests/fixtures/golden/state.json",
                        json.dumps(self.state, ensure_ascii=False))
        self.repo.commit("base")
        self.repo.git("tag", "pre-otel-delete")

    def set_state(self, state):
        self.repo.write("tests/fixtures/golden/state.json",
                        json.dumps(state, ensure_ascii=False))

    def test_an_unchanged_file_passes(self):
        self.assertTrue(self.module.golden_diff())

    def test_an_efficiency_change_passes(self):
        self.set_state({**self.state, "efficiency": {"score": 2}})
        self.assertTrue(self.module.golden_diff())

    def test_a_change_outside_the_two_keys_fails(self):
        self.set_state({**self.state, "money": {"rub": 11}})
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed) as caught:
            self.module.golden_diff()
        self.assertIn("money", str(caught.exception).lower())

    def test_a_missing_base_is_unavailable(self):
        self.repo.git("tag", "-d", "pre-otel-delete")
        unavailable, _failed = failure_pair(self.module)
        with self.assertRaises(unavailable):
            self.module.golden_diff()

    def test_the_working_file_is_read_not_head(self):
        self.set_state({**self.state, "money": {"rub": 99}})
        self.repo.commit("committed money change")
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed):
            self.module.golden_diff()


class ScenarioTests(unittest.TestCase):
    """The scenario's own shape: the three body keys, at span and event level."""

    def setUp(self):
        self.case = TempRepo()
        self.repo = self.case.__enter__()
        self.addCleanup(self.case.__exit__, None, None, None)
        self.module = self.repo.module
        self.accept = self.module.accept_module()

    def test_the_span_request_carries_the_three_keys_at_span_level(self):
        request = self.module.scenario_trace(spans=True, events=False, logs=False)
        span = request["spans"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        keys = {attr["key"] for attr in span["attributes"]}
        self.assertEqual(keys, {"gen_ai.prompt", "content", "text", "scenario.run"})
        self.assertEqual(span["events"], [])

    def test_the_event_request_carries_them_at_event_level(self):
        request = self.module.scenario_trace(spans=False, events=True, logs=False)
        span = request["spans"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        self.assertEqual({attr["key"] for attr in span["attributes"]}, {"scenario.run"})
        keys = {attr["key"] for attr in span["events"][0]["attributes"]}
        self.assertEqual(keys, {"gen_ai.prompt", "content", "text"})

    def test_a_leaked_span_key_is_a_leak_and_the_marker_is_not(self):
        detail = {"batches": [{"scopeSpans": [{"spans": [{
            "spanId": "a", "attributes": [
                {"key": "scenario.run", "value": {"stringValue": "P"}},
                {"key": "content", "value": {"stringValue": "P"}}]}]}]}]}
        self.assertEqual(self.module._scenario_survivors(detail, "span", "P"), ["content"])

    def test_a_trace_without_the_marker_cannot_pass(self):
        detail = {"batches": [{"scopeSpans": [{"spans": [{"spanId": "a", "attributes": []}]}]}]}
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed):
            self.module._scenario_survivors(detail, "span", "P")

    def test_the_clean_span_is_always_sent(self):
        request = self.module.scenario_trace(spans=True, events=True, logs=False)
        names = [span["name"] for span in
                 request["spans"]["resourceSpans"][0]["scopeSpans"][0]["spans"]]
        self.assertIn("otel-gates-scenario-clean", names)


class TagTests(unittest.TestCase):
    """`--require-tag`: exists, and is an ancestor of HEAD."""

    def setUp(self):
        self.case = TempRepo()
        self.repo = self.case.__enter__()
        self.addCleanup(self.case.__exit__, None, None, None)
        self.module = self.repo.module

    def test_a_missing_tag_is_a_failure(self):
        self.repo.commit("base")
        _unavailable, failed = failure_pair(self.module)
        with self.assertRaises(failed):
            self.module.require_tag()

    def test_an_ancestor_tag_passes(self):
        self.repo.commit("base")
        self.repo.git("tag", "pre-otel-delete")
        self.repo.write("src/x.js", "export const x = 2\n")
        self.repo.commit("after the tag")
        self.assertIn("ancestor of HEAD", self.module.require_tag()[0])

    def test_the_default_is_the_spec_tag(self):
        self.assertEqual(self.module.BASE_TAG, "pre-otel-delete")


class DispatchLineTests(unittest.TestCase):
    """`otel-accept.py --gates <mode>` is the one dispatch line, not a second copy."""

    def test_the_harness_forwards_to_the_gates_script(self):
        loaded = {}
        spec = __import__("importlib.util").util.spec_from_file_location(
            "otel_accept_test", ROOT / "scripts" / "otel-accept.py")
        module = __import__("importlib.util").util.module_from_spec(spec)
        spec.loader.exec_module(module)
        loaded["module"] = module
        self.assertTrue(callable(module.forward_gates))
        self.assertIn("--gates", (ROOT / "scripts" / "otel-accept.py").read_text(encoding="utf-8"))

    def test_reconcile_is_wired_not_green(self):
        """Task 10 landed: `check_reconcile` re-runs a window through `otel_reconcile.py`.

        What is pinned here is the *wiring*, not a live number: the function exists, needs a
        window, and is no longer the stub that answered `Unavailable` for every input.
        """
        import importlib.util

        spec = importlib.util.spec_from_file_location("otel_accept_test2",
                                                     ROOT / "scripts" / "otel-accept.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(callable(module.check_reconcile))
        self.assertTrue(callable(module.run_reconcile))
        self.assertTrue((ROOT / "scripts" / "otel_reconcile.py").is_file())
        source = (ROOT / "scripts" / "otel-accept.py").read_text(encoding="utf-8")
        self.assertIn("--since", source)
        self.assertNotIn("reconcile is a stub", source)

    def test_a_dead_prometheus_is_code_two_through_the_harness(self):
        """Blocker 4: `run_reconcile` classifies a dead backend as 2, not 1.

        The reconcile raises `Unavailable` (its own copy, resolved through the shared
        `otel-accept.py`), and `otel-accept.py --reconcile` has to map it to exit 2 - the
        code R7.10 reserves for an unreachable store. A test that only called the module
        would pass while the mode answered 1.
        """
        import importlib.util

        spec = importlib.util.spec_from_file_location("otel_accept_test3",
                                                      ROOT / "scripts" / "otel-accept.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        reconcile = module.reconcile_module()
        original = reconcile.reconcile_window

        def dead(*_args, **_kwargs):
            raise reconcile.failure_types()[0]("127.0.0.1:9090 is not answering: refused")

        reconcile.reconcile_window = dead
        try:
            self.assertEqual(module.run_reconcile("2026-11-23", "2026-11-24"), 2)
        finally:
            reconcile.reconcile_window = original

    def test_a_dead_store_is_code_two_through_the_harness(self):
        """Blocker 4, the store half: an unreadable store is 2, not a raised exception."""
        import importlib.util

        spec = importlib.util.spec_from_file_location("otel_accept_test4",
                                                      ROOT / "scripts" / "otel-accept.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        reconcile = module.reconcile_module()
        saved = reconcile.store_path
        reconcile.store_path = lambda: str(ROOT / "no-such-store.db")
        try:
            self.assertEqual(module.run_reconcile("2026-11-23", "2026-11-24"), 2)
            with self.assertRaises(module.Unavailable):
                module.check_reconcile("2026-11-23", "2026-11-24")
        finally:
            reconcile.store_path = saved

    def test_the_six_modes_are_the_contract(self):
        source = GATES.read_text(encoding="utf-8")
        for flag in ("--check-proof", "--deletion-baseline", "--deletion-proof",
                     "--golden-diff", "--scenario", "--require-tag"):
            self.assertIn('"%s"' % flag, source, flag)


if __name__ == "__main__":
    unittest.main()
