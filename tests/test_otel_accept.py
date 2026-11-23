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
    """A fake stack holding one complete session, with each argument as the one variation."""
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
    )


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
        with stores(session_values=["shared-value"], task_values=["shared-value"]) as fake:
            fake.traces = [{"traceID": "t1"}]
            fake.traced = {"t1": {"batches": [{"resource": {"attributes": [
                {"key": "harness.task_key", "value": {"stringValue": "repo/task"}}]},
                "scopeSpans": [{"spans": [{"name": "s", "attributes": [
                    {"key": "gen_ai.operation.name", "value": {"stringValue": "invoke_agent"}},
                    {"key": "harness.exit_code", "value": {"intValue": "0"}}]}]}]}]}}
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertIn("share values", str(caught.exception))

    def test_disjoint_families_pass(self) -> None:
        with stores() as fake:
            fake.traces = [{"traceID": "t1"}]
            fake.traced = {"t1": {"batches": [{"resource": {"attributes": [
                {"key": "harness.task_key", "value": {"stringValue": "repo/task"}}]},
                "scopeSpans": [{"spans": [{"name": "s", "attributes": [
                    {"key": "gen_ai.operation.name", "value": {"stringValue": "invoke_agent"}},
                    {"key": "harness.exit_code", "value": {"intValue": "0"}}]}]}]}]}}
            lines = HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertTrue(any(line.startswith("DISJOINT") for line in lines), lines)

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


class ClaimTests(unittest.TestCase):
    def test_alone_holds_for_a_runtime_the_file_does_not_list(self) -> None:
        with stores():
            lines = HARNESS.check_claim("opencode", "alone")
        self.assertTrue(any("ALONE holds" in line for line in lines), lines)

    def test_nested_without_a_recorded_link_names_the_cell(self) -> None:
        with stores():
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_claim("opencode", "nested")
        message = str(caught.exception)
        self.assertIn("cell runtime=opencode", message)
        self.assertIn("link_kind", message)
        self.assertIn("alone", message)

    def test_attribute_without_a_recorded_link_fails_too(self) -> None:
        with stores():
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_claim("kiro", "attribute")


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
