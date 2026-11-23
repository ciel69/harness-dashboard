#!/usr/bin/env python3
"""Owner test for `scripts/otel-accept.py` - the acceptance harness of the OTel stack.

`otel-metrics` task 5: the harness is the spec's owning test, so what is pinned here is
its *contract*, not the live stack's numbers (those are the acceptance run itself):

* the exit codes - 0 pass, 1 a failed assertion, 2 unavailable;
* predicates are read out of `ops/otel/predicates.json`, never spelled in the script;
* a missing token type, a foreign currency on the cost series, or the wrong tool outcome
  label fails the session check;
* a `-` cell of the capability matrix that *has* a series fails;
* `--claim nested` fails for a runtime whose `link-kinds.json` entry is `alone`, naming the
  cell - what task 6 needs while the file is still `{}`;
* the disjointness of `session_id` and `harness_task_key` values is asserted;
* `--panel` substitutes only the dashboard's own variables and leaves `$__range` alone;
* `--root-span` substitutes the Orca template without leaving a placeholder;
* `--print-matrix` and `--reconcile` keep their documented behaviour.

Stdlib only, no network (`tests/_otel_accept_helpers.py` stubs the store readers), no
writes outside temp dirs.

    py -3 -m unittest discover -s tests -p "test_otel_accept.py" -v
"""
from __future__ import annotations

import json
import unittest

from _otel_accept_helpers import FakeStores, load_harness

HARNESS = load_harness()
SESSION = "ses_test000000000000000000"
TOKEN_EXPR = '%s{session_id="%s"}' % (HARNESS.TOKEN_SERIES, SESSION)
FIVE_TYPES = ["input", "output", "cacheRead", "cacheCreation", "reasoning"]
NO_DISPATCH = ("tempo_search", lambda traceql, limit=20, lookback_s=3600: [])


def fake_dispatch_invariants(runtime, session_id, verbose):
    """The dispatch half is about Tempo; these tests judge the Prometheus half."""
    return ["DISPATCH_SPANS (stubbed for this test)"]


def stores(types=None, cost_currency="unknown", tool_labels=("success",), metric_names=None,
           session_values=("ses_a",), task_values=("repo/task",)):
    """A fake stack holding one complete session, with each argument as the one variation.

    The session check reads Tempo too (the link kind, the redaction of real spans), so every
    store built here carries one healthy dispatch trace unless a test replaces it.
    """
    names = types or FIVE_TYPES
    rows = [{"metric": {"type": name}, "value": [0, "7"]} for name in names]
    tool = [{"metric": {label: "true" for label in tool_labels}, "value": [0, "3"]}]
    return FakeStores.for_module(
        HARNESS,
        series={
            TOKEN_EXPR: rows,
            '%s{session_id="%s"}' % (HARNESS.COST_SERIES, SESSION):
                [{"metric": {"currency": cost_currency}, "value": [0, "0.5"]}],
            '%s{session_id="%s"}' % (HARNESS.SESSION_SERIES, SESSION):
                [{"metric": {}, "value": [0, "2"]}],
            '%s{session_id="%s"}' % (HARNESS.TOOL_SERIES, SESSION): tool,
        },
        labels={"session_id": list(session_values), "harness_task_key": list(task_values)},
        metric_names=list(metric_names or [HARNESS.TOKEN_SERIES]),
        traces=[{"traceID": "t1"}],
        traced={"t1": dispatch_trace()},
    )


def prometheus_half():
    """The Prometheus series a complete session has, keyed exactly as the harness asks."""
    rows = [{"metric": {"type": name}, "value": [0, "7"]} for name in FIVE_TYPES]
    return {
        TOKEN_EXPR: rows,
        '%s{session_id="%s"}' % (HARNESS.COST_SERIES, SESSION):
            [{"metric": {"currency": "unknown"}, "value": [0, "0.5"]}],
        '%s{session_id="%s"}' % (HARNESS.SESSION_SERIES, SESSION):
            [{"metric": {}, "value": [0, "2"]}],
        '%s{session_id="%s"}' % (HARNESS.TOOL_SERIES, SESSION):
            [{"metric": {"success": "true"}, "value": [0, "3"]}],
    }


def span(name, span_id, parent="", **attributes):
    """One OTLP/JSON span as Tempo returns it: a body with attributes and a parent id."""
    body = {"name": name, "spanId": span_id,
            "attributes": [{"key": key.replace("__", "."), "value": {"stringValue": value}}
                           for key, value in attributes.items()]}
    if parent:
        body["parentSpanId"] = parent
    return body


def dispatch_trace(spans=None, resource=None):
    """One dispatch trace: Orca's `invoke_agent` span, which `dispatch_spans` recognises."""
    spans = spans or [span("opencode:backend:repo/task", "d1",
                           gen_ai__operation__name="invoke_agent",
                           harness__exit_code="0")]
    resource = resource or {"harness.task_key": "repo/task"}
    return {"batches": [{
        "resource": {"attributes": [{"key": key, "value": {"stringValue": value}}
                                    for key, value in resource.items()]},
        "scopeSpans": [{"spans": spans}],
    }]}



class ExitCodeTests(unittest.TestCase):
    def test_no_mode_is_a_failed_assertion(self) -> None:
        self.assertEqual(HARNESS.main([]), 1)

    def test_reconcile_is_the_stub_it_says_it_is(self) -> None:
        self.assertEqual(HARNESS.main(["--reconcile"]), 2)

    def test_a_missing_store_is_unavailable(self) -> None:
        fake = stores()
        fake._prom_series = lambda expr: (_ for _ in ()).throw(
            HARNESS.Unavailable("Prometheus is not answering: refused"))
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 2)

    def test_print_matrix_needs_no_store(self) -> None:
        self.assertEqual(HARNESS.main(["--print-matrix"]), 0)

    def test_session_without_runtime_is_a_failure(self) -> None:
        self.assertEqual(HARNESS.main(["--session", SESSION]), 1)


class PredicateTests(unittest.TestCase):
    def test_the_harness_reads_the_predicate_file(self) -> None:
        carries = HARNESS.predicates()["tool_span"]["carries"]
        self.assertEqual(carries["success"], "tool.success")
        self.assertIsNone(HARNESS.predicates()["llm_span"]["carries"]["ttft_ms"])

    def test_link_kind_comes_only_from_the_data_file(self) -> None:
        self.assertEqual(HARNESS.link_kind_of("opencode"), "alone")
        self.assertEqual(HARNESS.link_kind_of("a-runtime-nobody-listed"), "alone")

    def test_an_unknown_claim_is_rejected(self) -> None:
        with self.assertRaises(HARNESS.Failed):
            HARNESS.check_claim("opencode", "sideways")


class SessionTests(unittest.TestCase):
    def test_a_complete_session_passes(self) -> None:
        with stores() as fake:
            lines = HARNESS.check_session("opencode", SESSION, lookups=fake_dispatch_invariants)
        self.assertTrue(any(line.startswith("TOKENS ") for line in lines), lines)
        self.assertTrue(any(line.startswith("TOOLS ") for line in lines), lines)
        self.assertIn(("series", TOKEN_EXPR), fake.calls)

    def test_a_missing_token_type_fails(self) -> None:
        with stores(types=["input", "output", "cacheRead", "cacheCreation"]):
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_session("opencode", SESSION)
        self.assertIn("reasoning", str(caught.exception))

    def test_a_ruble_cost_series_fails(self) -> None:
        with stores(cost_currency="RUB"):
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_session("opencode", SESSION)

    def test_the_tool_outcome_label_may_be_flattened_by_prometheus(self) -> None:
        with stores(tool_labels=("tool.success",)):
            lines = HARNESS.check_session("opencode", SESSION)
        self.assertTrue(any(line == "TOOLS true=1" for line in lines), lines)

    def test_an_unlabelled_tool_row_fails(self) -> None:
        with stores(tool_labels=("outcome",)):
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_session("opencode", SESSION)

    def test_a_minus_cell_with_a_series_fails(self) -> None:
        with stores(metric_names=["claude_code_ttft_milliseconds"]):
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.negative_cells("opencode", SESSION)
        self.assertIn("ttft", str(caught.exception))

    def test_a_shared_value_between_the_id_families_fails(self) -> None:
        with stores(session_values=["shared-value"], task_values=["shared-value"]):
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertIn("share values", str(caught.exception))

    def test_disjoint_families_pass(self) -> None:
        with stores():
            lines = HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertTrue(any(line.startswith("DISJOINT") for line in lines), lines)

    def test_a_probe_value_does_not_collide_with_a_label_family(self) -> None:
        """The harness's own synthetic series may not fail its own disjointness check."""
        fake = FakeStores.for_module(
            HARNESS,
            labels={"session_id": ["shared-value"], "harness_task_key": ["shared-value"]},
            traces=[{"traceID": "t1"}],
            traced={"t1": dispatch_trace()},
        )
        fake.probe("session_id", "shared-value")
        with fake:
            lines = HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertTrue(any("shared=0" in line for line in lines), lines)

    def test_an_empty_tempo_fails_the_dispatch_check(self) -> None:
        """The bug this pins: `none in Tempo` was a passed note, so --session exited 0."""
        fake = FakeStores.for_module(HARNESS, labels={}, traces=[])
        with fake:
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertIn("lost-dispatch-span", str(caught.exception))

    def test_an_empty_tempo_exits_one_from_main(self) -> None:
        fake = stores()
        fake.traces = []
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 1)

    def test_an_unreachable_tempo_exits_two_from_main(self) -> None:
        fake = stores()
        fake._tempo_search = lambda traceql, limit=20, lookback_s=3600: (_ for _ in ()).throw(
            HARNESS.Unavailable("Tempo is not answering: refused"))
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 2)

    def test_a_dispatch_span_without_exit_code_is_lost(self) -> None:
        with stores() as fake:
            fake.traces = [{"traceID": "t1"}]
            fake.traced = {"t1": {"batches": [{"resource": {"attributes": [
                {"key": "harness.task_key", "value": {"stringValue": "repo/task"}}]},
                "scopeSpans": [{"spans": [{"name": "s", "attributes": [
                    {"key": "gen_ai.operation.name", "value": {"stringValue": "invoke_agent"}}]}]}]}]}}
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertIn("lost-dispatch-span", str(caught.exception))


class RedactionDataTests(unittest.TestCase):
    """Blocker 3: REDACT is judged on data a store holds, not on the config alone."""

    def _span_with(self, **attributes):
        return HARNESS.spans_of({"batches": [{"resource": {"attributes": [
            {"key": "service.name", "value": {"stringValue": "orca-orch"}}]},
            "scopeSpans": [{"spans": [span("s", "1", **attributes)]}]}]})

    def test_a_span_carrying_a_prompt_key_fails_the_check(self) -> None:
        fake = stores()
        fabricated = dispatch_trace()
        fabricated["batches"][0]["scopeSpans"][0]["spans"].append(
            span("chat", "c1", parent="d1", **{"gen_ai__prompt": "hello"}))
        fake.traced = {"t1": fabricated}
        with fake:
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_session("opencode", SESSION)
        self.assertIn("gen_ai.prompt", str(caught.exception))

    def test_a_span_carrying_a_body_key_exits_one_from_main(self) -> None:
        fake = stores()
        fabricated = dispatch_trace()
        fabricated["batches"][0]["scopeSpans"][0]["spans"].append(
            span("chat", "c1", parent="d1", **{"gen_ai__prompt": "hello"}))
        fake.traced = {"t1": fabricated}
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 1)

    def test_a_span_carrying_a_message_sub_key_fails_too(self) -> None:
        """`llm.input_messages.0.content` is the prompt, whatever the bare list name matches."""
        fake = stores()
        fabricated = dispatch_trace()
        fabricated["batches"][0]["scopeSpans"][0]["spans"].append(
            span("chat", "c1", parent="d1",
                 **{"llm__input_messages__0__content": "the whole prompt"}))
        fake.traced = {"t1": fabricated}
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 1)

    def test_an_event_attribute_is_checked_as_well(self) -> None:
        span_with_event = span("chat", "c1", parent="d1")
        span_with_event["events"] = [{"name": "prompt", "attributes": [
            {"key": "llm.output_messages.0.content",
             "value": {"stringValue": "the answer"}}]}]
        found = HARNESS.redaction_violations(
            self._span_with() + HARNESS.spans_of({"batches": [{
                "resource": {}, "scopeSpans": [{"spans": [span_with_event]}]}]}),
            [])
        self.assertTrue([row for row in found if "llm.output_messages.0.content" in row], found)

    def test_a_clean_span_set_passes_and_a_shape_key_is_not_a_violation(self) -> None:
        clean = self._span_with(**{"gen_ai__operation__name": "chat",
                                   "text__type": "assistant",
                                   "llm__token_count__prompt": "12"})
        clean += HARNESS.spans_of(dispatch_trace())
        self.assertEqual(HARNESS.redaction_violations(clean, ["session_id", "type"]), [])

    def test_a_long_value_under_a_bare_text_key_is_a_violation(self) -> None:
        spans = self._span_with(**{"text": "x" * (HARNESS.REDACT_VALUE_MIN_CHARS + 1)})
        self.assertTrue(HARNESS.redaction_violations(spans, []))

    def test_a_label_named_after_a_body_key_is_a_violation(self) -> None:
        found = HARNESS.redaction_violations([], ["session_id", "gen_ai.prompt"])
        self.assertEqual(found, ["label gen_ai.prompt"])


class DispatchModeTests(unittest.TestCase):
    """`--dispatch` reads one trace and prints the kind computed from it."""

    def test_a_dispatch_mode_runs_end_to_end_and_computes_its_own_kind(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent",
                      harness__exit_code="0"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat",
                      session_id=SESSION),
                 span("execute_tool", "c2", parent="d1",
                      gen_ai__operation__name="execute_tool")]
        trace = dispatch_trace(spans, resource={"harness.task_key": "repo/task",
                                                "harness.dispatch_id": "d-1"})
        fake = FakeStores.for_module(HARNESS, labels={"session_id": [SESSION]},
                                     traces=[{"traceID": "t1"}], traced={"t1": trace},
                                     series=stores().series)
        with fake:
            lines = HARNESS.check_dispatch("d-1", "opencode", False)
        self.assertTrue(any(line.startswith("TOKENS ") for line in lines), lines)
        self.assertTrue(any(line.startswith("LINK_KIND ") for line in lines), lines)
        self.assertTrue(any(line.startswith("DISPATCH_LINK d-1 trace=attribute")
                            for line in lines), lines)

    def test_an_unknown_dispatch_id_is_a_failed_assertion(self) -> None:
        with stores():
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_dispatch("d-missing", "opencode", False)


class ClaimTests(unittest.TestCase):
    def test_alone_holds_for_a_dispatch_trace_with_no_children(self) -> None:
        with stores():
            lines = HARNESS.check_claim("opencode", "alone")
        self.assertTrue(any("ALONE holds" in line for line in lines), lines)

    def test_nested_needs_a_span_the_predicates_would_not_accept(self) -> None:
        with stores():
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_claim("opencode", "nested")
        message = str(caught.exception)
        self.assertIn("cell runtime=opencode", message)
        self.assertIn("link_kind", message)
        self.assertIn("alone", message)

    def test_attribute_without_a_resource_dispatch_id_fails_too(self) -> None:
        with stores():
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_claim("kiro", "attribute")

    def test_a_claim_without_a_trace_is_unavailable(self) -> None:
        fake = stores()
        fake.traces = []
        with fake:
            with self.assertRaises(HARNESS.Unavailable):
                HARNESS.check_claim("opencode", "alone")


class ComputedLinkTests(unittest.TestCase):
    """R4.4 as the trace computes it: `nested`, `attribute`, `alone`."""

    def kind_of(self, spans, resource=None):
        return HARNESS.compute_link_kind(spans, "d1")

    def test_an_llm_child_and_a_tool_child_are_nested(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat"),
                 span("execute_tool", "c2", parent="d1",
                      gen_ai__operation__name="execute_tool")]
        self.assertEqual(self.kind_of(spans), "nested")

    def test_an_llm_child_alone_is_not_nested(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat")]
        self.assertEqual(self.kind_of(spans), "alone")

    def test_a_sibling_carrying_the_dispatch_id_is_an_attribute_link(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent"),
                 span("other", "s1", gen_ai__operation__name="chat")]
        self.assertEqual(HARNESS.compute_link_kind(spans, "d1"), "alone")
        self.assertEqual(self.kind_of(spans), "alone")
        wrapper = dispatch_trace(resource={"harness.task_key": "repo/task",
                                           "harness.dispatch_id": "d-1"})
        listed = HARNESS.spans_of(wrapper)
        self.assertEqual(HARNESS.compute_link_kind(listed, "d1"), "attribute")

    def test_the_predicate_comes_from_the_file_not_from_a_literal(self) -> None:
        """`chat` is an LLM span only because predicates.json says so."""
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat"),
                 span("execute_tool", "c2", parent="d1",
                      gen_ai__operation__name="execute_tool")]
        narrowed = HARNESS.predicates()
        narrowed["llm_span"] = {"all": [{"attr": "gen_ai.operation.name", "in": ["never"]}]}
        self.assertEqual(HARNESS.compute_link_kind(spans, "d1", preds=narrowed), "alone")

    def test_an_unknown_clause_fails_instead_of_reading_as_alone(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent")]
        broken = HARNESS.predicates()
        broken["llm_span"] = {"all": [{"attr": "x", "matches": "y"}]}
        with self.assertRaises(HARNESS.Failed):
            HARNESS.compute_link_kind(spans, "d1", preds=broken)

    def test_check_claim_compares_the_file_with_the_trace(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent",
                      harness__exit_code="0"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat"),
                 span("execute_tool", "c2", parent="d1",
                      gen_ai__operation__name="execute_tool")]
        fake = FakeStores.for_module(HARNESS, labels={}, traces=[{"traceID": "t1"}],
                                     traced={"t1": dispatch_trace(spans)})
        with fake:
            lines = HARNESS.check_claim("opencode", "nested")
        self.assertTrue(any("trace=nested" in line and "file=alone" in line for line in lines),
                        lines)
        self.assertTrue(any(line.startswith("FILE_DISAGREES") for line in lines), lines)


class TemplateTests(unittest.TestCase):
    VALUES = {
        "trace_id": "0" * 32, "span_id": "1" * 16, "parent_span_id": "",
        "span_name": "opencode:backend:repo/task", "runtime": "opencode",
        "task_key": "repo/task", "dispatch_id": "d-1", "agent": "backend",
        "repo": "repo", "start_ns": "1", "end_ns": "2", "exit_code": "0",
        "duration_ms": "1", "link_kind": "alone", "provider_name": "", "model": "",
    }

    def test_substitution_leaves_no_placeholder(self) -> None:
        template = HARNESS.TEMPLATE.read_text(encoding="utf-8")
        body = HARNESS.substitute(template, dict(self.VALUES))
        self.assertNotIn("{{", body)
        parsed = json.loads(body)
        span = parsed["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        self.assertNotIn("parentSpanId", span)
        keys = {a["key"] for a in span["attributes"]}
        self.assertIn("harness.exit_code", keys)

    def test_a_parent_context_is_kept(self) -> None:
        template = HARNESS.TEMPLATE.read_text(encoding="utf-8")
        values = dict(self.VALUES, parent_span_id="2" * 16)
        span = json.loads(HARNESS.substitute(template, values))["resourceSpans"][0][
            "scopeSpans"][0]["spans"][0]
        self.assertEqual(span["parentSpanId"], "2" * 16)

    def test_an_absent_provider_and_model_are_dropped_not_blank(self) -> None:
        template = HARNESS.TEMPLATE.read_text(encoding="utf-8")
        body = HARNESS.substitute(template, {"trace_id": "0" * 32, "span_id": "1" * 16})
        keys = {a["key"] for a in json.loads(body)["resourceSpans"][0]
                ["scopeSpans"][0]["spans"][0]["attributes"]}
        self.assertNotIn("gen_ai.provider.name", keys)
        self.assertNotIn("gen_ai.request.model", keys)


class PanelTests(unittest.TestCase):
    def test_only_dashboard_variables_are_substituted(self) -> None:
        expr, missing = HARNESS.substitute_variables(
            'rate(x_total{session_id="$session_id"}[$__rate_interval])', {"session_id": "ses_1"})
        self.assertIn('session_id="ses_1"', expr)
        self.assertIn("$__rate_interval", expr)
        self.assertEqual(missing, [])

    def test_an_unset_variable_is_reported(self) -> None:
        _, missing = HARNESS.substitute_variables('x{session_id="$session_id"}', {})
        self.assertEqual(missing, ["session_id"])

    def test_a_panel_with_data_passes(self) -> None:
        fake = FakeStores.for_module(HARNESS, grafana={"A": {"frames": [{"schema": {}}]}})
        with fake:
            HARNESS.grafana_auth = _always_authorised
            lines = HARNESS.check_panel("otel-tokens", {"session_id": SESSION})
        self.assertIn("PANEL OK", lines)

    def test_a_panel_without_data_fails(self) -> None:
        fake = FakeStores.for_module(HARNESS, grafana={"A": {"frames": []}})
        with fake:
            HARNESS.grafana_auth = _always_authorised
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_panel("otel-tokens", {"session_id": SESSION})


def _always_authorised() -> str:
    return "Basic test"


class MatrixTests(unittest.TestCase):
    def test_every_runtime_prints_every_field(self) -> None:
        rows = [line for line in HARNESS.print_matrix()
                if line.startswith(("opencode ", "kiro ", "claude ", "codex ", "hermes "))]
        self.assertEqual(len(rows), len(HARNESS.MATRIX) * len(HARNESS.MATRIX_FIELDS))

    def test_a_minus_cell_prints_missing(self) -> None:
        ttft = [line for line in HARNESS.print_matrix()
                if line.startswith("opencode") and " ttft " in line]
        self.assertEqual(len(ttft), 1)
        self.assertIn("missing", ttft[0])

    def test_a_proven_cell_names_its_source(self) -> None:
        tokens = [line for line in HARNESS.print_matrix()
                  if line.startswith("opencode") and " tokens_in_out " in line]
        self.assertIn("source:", tokens[0])

    def test_the_documented_matrix_is_read_back(self) -> None:
        documented = HARNESS.documented_matrix()
        self.assertIn("opencode", documented)
        self.assertGreaterEqual(len(documented["opencode"]), 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
