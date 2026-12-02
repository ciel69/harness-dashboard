#!/usr/bin/env python3
"""Owner test for the dispatch-span data files in `ops/otel/`.

`otel-metrics` requirement 4 (4.1-4.3, 4.5, 4.7) and design D5/D11: Orca emits one
dispatch span per finished dispatch, and the body of that POST is a substitution into
`ops/otel/dispatch-span.template.json` - never a second literal shape. `otel-accept.py
--root-span` reads the same file, so this test pins the properties both callers rely on:

    py -3 tests/test_dispatch_span.py

Four properties, one test class each:

* `TemplateTests` - the template is valid JSON, carries exactly the attributes R4.3 names,
  uses `invoke_agent` as the operation, and carries **no** `gen_ai.usage.*` and no `session.id`
  (either key would double-count children or merge every dispatch of a task into one series);
* `SubstitutionTests` - a full substitution with sample values produces valid JSON whose span
  keeps the ids, the exit code as `intValue`, the duration, and an optional provider attribute
  that is simply absent when the model id names no provider (R3.6);
* `DataFilesTests` - `link-kinds.json` is the table of **proved** links, not a file that must stay
  empty: `{}` is only its content before the first proof, a link is proved by a
  `PASS task<N> <runtime> (<kind>)` line in `docs/otel-proof.md`, and an entry without such a line
  is a lie; `runtime-env.json` gives opencode `OPENCODE_TRACEPARENT`, codex/claude/hermes the
  standard `TRACEPARENT`, and kiro-cli no variables at all (its probe is task 8), with
  `OTEL_RESOURCE_ATTRIBUTES` never naming `session.id`;
* `ParentTraceTests` - an empty `parentSpanId` is dropped from the body (OTLP treats it as
  absent) and a supplied one is kept, so one trace can hold two runtimes of one task.

The host script is PowerShell and lives outside this repository, so what is testable here is
the data contract it consumes - the part a reviewer can actually read in a diff.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OTEL_DIR = ROOT / "ops" / "otel"
TEMPLATE = OTEL_DIR / "dispatch-span.template.json"
LINK_KINDS = OTEL_DIR / "link-kinds.json"
RUNTIME_ENV = OTEL_DIR / "runtime-env.json"
PROOF = ROOT / "docs" / "otel-proof.md"

# The kinds a proved link can be, and the line that proves one (otel-metrics R4.7/R4.4).
# A runtime the table does not name is `alone`, which needs no proof.
LINK_KIND_VALUES = {"nested", "attribute", "alone"}
PROVED_LINK = re.compile(r"^PASS task\d+ (\S+) \((nested|attribute)\)")

# The attributes R4.3 names for the dispatch span, plus the resource ones D5 writes.
REQUIRED_SPAN_ATTRIBUTES = {
    "gen_ai.operation.name",
    "harness.repo",
    "harness.exit_code",
    "harness.duration_ms",
    "harness.link_kind",
}
REQUIRED_RESOURCE_ATTRIBUTES = {
    "service.name",
    "harness.runtime",
    "harness.task_key",
    "harness.dispatch_id",
    "harness.agent",
}

# Sample substitution: the same values `Send-DispatchSpan` hands to the template.
SAMPLE = {
    "trace_id": "0af7651916cd43dd8448eb211c80319c",
    "span_id": "b7ad6b7169203331",
    "runtime": "opencode",
    "task_key": "harness-dashboard/otel-4",
    "dispatch_id": "d-20261123083115138-3e219d",
    "agent": "backend",
    "span_name": "opencode:backend:harness-dashboard/otel-4",
    "repo": "harness-dashboard",
    "start_ns": "1795423192439000000",
    "end_ns": "1795423193030000000",
    "exit_code": "0",
    "duration_ms": "591",
    "link_kind": "alone",
    "provider_name": "plusvibe",
    "model": "plusvibe/deepseek-v4.1-flash-1017",
}

PROVIDER_ENTRY = '{ "key": "gen_ai.provider.name", "value": { "stringValue": "{{provider_name}}" } },'
MODEL_ENTRY = '{ "key": "gen_ai.request.model", "value": { "stringValue": "{{model}}" } },'


def substitute(
    template: str,
    values: dict[str, str],
    parent_span_id: str = "",
    drop: tuple[str, ...] = (),
) -> str:
    """Substitute placeholders the way the orchestrator does: values in, optional lines out.

    Sample strings are JSON-escaped first, exactly as `Send-DispatchSpan` escapes them, so the
    hostile-value test proves the escaping rule rather than a lucky sample.
    """
    body = template
    for entry in drop:
        body = body.replace(entry + "\r\n", "").replace(entry + "\n", "")
    for key, value in values.items():
        escaped = json.dumps(value, ensure_ascii=False)[1:-1]
        body = body.replace("{{" + key + "}}", escaped)
    if parent_span_id:
        return body.replace("{{parent_span_id}}", parent_span_id)
    return body.replace('"parentSpanId": "{{parent_span_id}}",', "")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


class TemplateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = TEMPLATE.read_text(encoding="utf-8")
        self.template = json.loads(self.text)

    def test_template_is_one_resource_span_with_one_scope(self) -> None:
        self.assertEqual(list(self.template), ["resourceSpans"])
        resource_spans = self.template["resourceSpans"]
        self.assertEqual(len(resource_spans), 1)
        self.assertEqual(len(resource_spans[0]["scopeSpans"]), 1)
        self.assertEqual(resource_spans[0]["scopeSpans"][0]["scope"]["name"], "orca-orch")

    def test_resource_attributes_are_the_identity_set(self) -> None:
        keys = {a["key"] for a in self.template["resourceSpans"][0]["resource"]["attributes"]}
        self.assertTrue(REQUIRED_RESOURCE_ATTRIBUTES <= keys, keys)

    def test_resource_never_carries_session_id(self) -> None:
        keys = {a["key"] for a in self.template["resourceSpans"][0]["resource"]["attributes"]}
        self.assertNotIn("session.id", keys)

    def test_span_attributes_are_the_requirement_set(self) -> None:
        span = self.template["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        keys = {a["key"] for a in span["attributes"]}
        self.assertTrue(REQUIRED_SPAN_ATTRIBUTES <= keys, keys)

    def test_operation_is_invoke_agent(self) -> None:
        span = self.template["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        op = next(a for a in span["attributes"] if a["key"] == "gen_ai.operation.name")
        self.assertEqual(op["value"]["stringValue"], "invoke_agent")

    def test_no_usage_or_session_attributes(self) -> None:
        span = self.template["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        keys = {a["key"] for a in span["attributes"]}
        self.assertFalse([k for k in keys if k.startswith("gen_ai.usage.")], keys)
        self.assertNotIn("session.id", keys)

    def test_body_declares_the_w3c_context_placeholders(self) -> None:
        for placeholder in ("{{trace_id}}", "{{span_id}}", "{{parent_span_id}}"):
            self.assertIn(placeholder, self.text)


class SubstitutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.template = TEMPLATE.read_text(encoding="utf-8")

    def test_substitution_produces_valid_json_without_placeholders(self) -> None:
        body = substitute(self.template, SAMPLE)
        self.assertNotIn("{{", body)
        parsed = json.loads(body)
        span = parsed["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        self.assertEqual(span["traceId"], SAMPLE["trace_id"])
        self.assertEqual(span["spanId"], SAMPLE["span_id"])
        self.assertEqual(span["startTimeUnixNano"], SAMPLE["start_ns"])
        self.assertEqual(span["endTimeUnixNano"], SAMPLE["end_ns"])

    def test_exit_code_and_duration_are_int_values(self) -> None:
        span = json.loads(substitute(self.template, SAMPLE))["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        attrs = {a["key"]: a["value"] for a in span["attributes"]}
        self.assertEqual(attrs["harness.exit_code"], {"intValue": "0"})
        self.assertEqual(attrs["harness.duration_ms"], {"intValue": "591"})

    def test_provider_attribute_is_absent_without_a_provider(self) -> None:
        span = json.loads(substitute(self.template, SAMPLE, drop=(PROVIDER_ENTRY,)))["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        keys = {a["key"] for a in span["attributes"]}
        self.assertNotIn("gen_ai.provider.name", keys)

    def test_model_attribute_is_absent_without_a_model(self) -> None:
        span = json.loads(substitute(self.template, SAMPLE, drop=(MODEL_ENTRY,)))["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        keys = {a["key"] for a in span["attributes"]}
        self.assertNotIn("gen_ai.request.model", keys)

    def test_provider_attribute_appears_when_the_model_names_one(self) -> None:
        span = json.loads(substitute(self.template, SAMPLE))["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        provider = next(a for a in span["attributes"] if a["key"] == "gen_ai.provider.name")
        self.assertEqual(provider["value"]["stringValue"], "plusvibe")

    def test_dropping_both_optional_entries_keeps_valid_json(self) -> None:
        parsed = json.loads(substitute(self.template, SAMPLE, drop=(PROVIDER_ENTRY, MODEL_ENTRY)))
        keys = {a["key"] for a in parsed["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["attributes"]}
        self.assertEqual(keys, REQUIRED_SPAN_ATTRIBUTES)

    def test_a_hostile_task_key_stays_inside_its_string(self) -> None:
        values = dict(SAMPLE)
        values["task_key"] = 'a"b\\c'
        span = json.loads(substitute(self.template, values))["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        attrs = {a["key"]: a["value"]["stringValue"] for a in span["attributes"] if "stringValue" in a["value"]}
        self.assertEqual(attrs["harness.repo"], "harness-dashboard")
        resource = json.loads(substitute(self.template, values))["resourceSpans"][0]["resource"]["attributes"]
        keys = {a["key"]: a["value"].get("stringValue") for a in resource}
        self.assertEqual(keys["harness.task_key"], 'a"b\\c')


class DataFilesTests(unittest.TestCase):
    def test_link_kinds_carries_only_proved_links(self) -> None:
        """`link-kinds.json` is the proved-links table, so every entry is backed by a proof.

        The file is not one that must stay empty: `{}` is only its content before
        the first link is proved, and an entry is proved by a
        `PASS task<N> <runtime> (<kind>)` line in `docs/otel-proof.md`
        (otel-metrics R4.7/R4.4, `docs/otel-stack.md:683`). Each row has to name
        one of `nested`, `attribute` or `alone`, and a row that claims a link the
        proof file does not carry is a lie and goes red.
        """
        declared = read_json(LINK_KINDS)
        self.assertIsInstance(declared, dict)
        proved = {
            (match.group(1), match.group(2))
            for match in map(PROVED_LINK.match, PROOF.read_text(encoding="utf-8").splitlines())
            if match
        }
        for runtime, kind in declared.items():
            self.assertIn(kind, LINK_KIND_VALUES, "%s names an unknown link kind" % runtime)
            if kind != "alone":
                self.assertIn((runtime, kind), proved,
                              "%s -> %s has no `PASS task<N> %s (%s)` line in docs/otel-proof.md"
                              % (runtime, kind, runtime, kind))

    def test_runtime_env_lists_a_variable_set_per_runtime(self) -> None:
        env = read_json(RUNTIME_ENV)
        self.assertIn("opencode", env)
        self.assertIn("codex", env)
        self.assertIn("kiro", env)

    def test_opencode_uses_its_own_traceparent_variable(self) -> None:
        env = read_json(RUNTIME_ENV)
        self.assertIn("OPENCODE_TRACEPARENT", env["opencode"]["vars"])
        self.assertNotIn("TRACEPARENT", env["opencode"]["vars"])

    def test_codex_uses_the_standard_traceparent_variable(self) -> None:
        env = read_json(RUNTIME_ENV)
        self.assertIn("TRACEPARENT", env["codex"]["vars"])
        self.assertNotIn("OPENCODE_TRACEPARENT", env["codex"]["vars"])

    def test_kiro_records_ids_only_until_task_8(self) -> None:
        env = read_json(RUNTIME_ENV)
        self.assertEqual(env["kiro"]["vars"], [])

    def test_no_runtime_asks_for_session_id(self) -> None:
        env = read_json(RUNTIME_ENV)
        for runtime, entry in env.items():
            with self.subTest(runtime=runtime):
                self.assertFalse([v for v in entry["vars"] if "session" in v.lower()], entry["vars"])


class ParentTraceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.template = TEMPLATE.read_text(encoding="utf-8")

    def test_empty_parent_is_dropped_from_the_body(self) -> None:
        parsed = json.loads(substitute(self.template, SAMPLE))
        span = parsed["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        self.assertNotIn("parentSpanId", span)

    def test_supplied_parent_is_kept(self) -> None:
        parsed = json.loads(substitute(self.template, SAMPLE, parent_span_id="b7ad6b7169203331"))
        span = parsed["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        self.assertEqual(span["parentSpanId"], "b7ad6b7169203331")


if __name__ == "__main__":
    unittest.main(verbosity=2)
