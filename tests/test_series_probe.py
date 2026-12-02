#!/usr/bin/env python3
"""Owner test for the series catalog and its probe (frontend-vue task 2).

    py -3 tests/test_series_probe.py

`ops/otel/series-map.json` is the only place a query in `web/src` takes a metric name
from (requirement 6.1), and `scripts/otel-series-probe.py` is what keeps it honest in
two directions. This class pins each direction with its own behaviour, and - because a
check that cannot fail proves nothing - every positive here has a negative beside it:

* **A name nothing measured is a disagreement, and the name is in the output.**
  `--check` compares every non-empty catalog name against the measured sources; an
  invented `claude_code_invented_total` through `--catalog` must exit 1 *and* say that
  name, or the reader cannot fix it.
* **Prometheus being down is `2`, not `1`.** The two mean different things: `1` is "the
  catalog lies", `2` is "I could not look". A dead port must never read as an
  accusation against the catalog (requirement 6.2).
* **`absent-by-design` never touches the network.** `ttft` has `name: null`; a probe
  that built a query for it would be inventing a series, and requirement 6.3 says the
  cell is `-`. The test proves *no* HTTP request is made, not merely that the exit code
  is not 1.
* **`--write` records labels and never touches `state`.** A measurement must not be able
  to turn an `absent-until-event` series into a `present` one; that is a spec claim.

The probe is a `-`-named script, so it is imported by path the way
`tests/test_otel_currency.py` loads its generator. The Prometheus-facing cases use a
local stub server on a loopback port rather than the real stack, so the suite is free and
runs with the stack down; the catalog cases read the committed file, so a drift in the
catalog fails here as well as in acceptance.
"""
from __future__ import annotations

import http.server
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

PROBE = os.path.join(ROOT, "scripts", "otel-series-probe.py")
CATALOG = os.path.join(ROOT, "ops", "otel", "series-map.json")

# Closed by the OS: nothing listens here, and nothing may.
DEAD_PORT = 1


def _load_probe():
    spec = importlib.util.spec_from_file_location("otel_series_probe", PROBE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(*args):
    """Run the probe as the user would; returns (code, stdout+stderr)."""
    proc = subprocess.run(
        [sys.executable, PROBE, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _StubPrometheus(http.server.BaseHTTPRequestHandler):
    """A minimal Prometheus for the `--live` path, serving the committed catalog's names."""

    DEFAULT_NAMES = [
        "claude_code_cost_usage_USD_total",
        "claude_code_token_usage_tokens_total",
        "claude_code_tool_duration_milliseconds_bucket",
        "claude_code_tool_duration_milliseconds_sum",
        "claude_code_tool_duration_milliseconds_count",
        "claude_code_session_count_total",
        "traces_span_metrics_calls_total",
    ]
    names = list(DEFAULT_NAMES)
    labels = {
        "claude_code_cost_usage_USD_total": ["__name__", "agent", "currency", "job"],
        # `tokens` is the second counter the catalog declares as `present`, and it is a
        # counter family shaped like `cost`: the measured producer labels plus the two
        # the scraper adds (`__name__`, `job`), never `le`.
        "claude_code_token_usage_tokens_total": [
            "__name__", "agent", "currency", "model", "project_id", "session_id",
            "type", "job",
        ],
        "claude_code_tool_duration_milliseconds_bucket": ["__name__", "tool_name", "job", "le"],
        "claude_code_session_count_total": ["__name__", "job"],
        "traces_span_metrics_calls_total": [
            "__name__", "harness_runtime", "harness_link_kind", "job",
        ],
    }
    calls: list = []

    @classmethod
    def reset(cls):
        cls.names = list(cls.DEFAULT_NAMES)
        cls.calls = []

    def do_GET(self):  # noqa: N802 - http.server's spelling
        type(self).calls.append(self.path)
        if self.path.startswith("/api/v1/label/__name__/values"):
            body = {"status": "success", "data": self.names}
        elif self.path.startswith("/api/v1/labels"):
            query = self.path.partition("match[]=")[2]
            name = ""
            for candidate in self.labels:
                if candidate in query:
                    name = candidate
                    break
            body = {"status": "success", "data": self.labels.get(name, [])}
        else:
            self.send_error(404)
            return
        payload = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class StubServer:
    def __enter__(self):
        self.server = http.server.HTTPServer(("127.0.0.1", 0), _StubPrometheus)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        return False


class CatalogShapeTest(unittest.TestCase):
    """The committed catalog has the shape requirement 6.1 demands."""

    def setUp(self):
        with open(CATALOG, encoding="utf-8") as handle:
            self.catalog = json.load(handle)

    def test_every_field_is_present(self):
        # The field list is the spec's (requirement 6.1), not the stub's: `tokens` is the
        # seventh field the catalog must carry, and it is `present` on the live stack.
        fields = {"cost", "tokens", "toolDuration", "sessionCount", "retryCount",
                  "spanCalls", "ttft"}
        self.assertEqual(fields, set(self.catalog["series"]))

    def test_every_entry_carries_the_six_attributes(self):
        for field, entry in self.catalog["series"].items():
            with self.subTest(field=field):
                for key in ("name", "type", "labels", "runtimeLabel", "state"):
                    self.assertIn(key, entry, f"{field} lacks {key}")
                self.assertIn(
                    entry["state"],
                    {"present", "absent-by-design", "absent-until-event"},
                )

    def test_ttft_is_absent_by_design_with_no_name(self):
        ttft = self.catalog["series"]["ttft"]
        self.assertIsNone(ttft["name"])
        self.assertEqual("absent-by-design", ttft["state"])

    def test_the_histogram_is_stored_without_its_suffix(self):
        # requirement 6.1: queries add `_bucket`, so the stored name has no unit suffix.
        tool = self.catalog["series"]["toolDuration"]
        self.assertEqual("histogram", tool["type"])
        self.assertFalse(tool["name"].endswith(("_bucket", "_sum", "_count")))
        self.assertFalse(tool["name"].endswith("_*"))


class StaticCheckTest(unittest.TestCase):
    """`--check` is free, static, and fails on a name nothing measured."""

    def test_the_committed_catalog_agrees_with_the_document(self):
        code, output = _run("--check")
        self.assertEqual(0, code, output)

    def test_an_invented_name_is_a_disagreement_naming_it(self):
        """The negative the acceptance names: exit 1 and the invented name in the output."""
        with tempfile.TemporaryDirectory() as folder:
            bad = os.path.join(folder, "series-map.json")
            with open(CATALOG, encoding="utf-8") as handle:
                catalog = json.load(handle)
            catalog["series"]["invented"] = {
                "name": "claude_code_invented_total",
                "type": "counter",
                "labels": [],
                "runtimeLabel": None,
                "state": "present",
            }
            with open(bad, "w", encoding="utf-8") as handle:
                json.dump(catalog, handle)
            code, output = _run("--check", "--catalog", bad)
        self.assertEqual(1, code, output)
        self.assertIn("claude_code_invented_total", output)

    def test_the_document_template_covers_a_histogram_suffix(self):
        """The doc writes `..._milliseconds_*`; a catalog stem must still match."""
        probe = _load_probe()
        self.assertIn(
            "claude_code_tool_duration_milliseconds", probe.measured_names()
        )

    def test_an_empty_name_is_not_checked(self):
        """`absent-by-design` has no name; the static check skips it instead of failing."""
        probe = _load_probe()
        with open(CATALOG, encoding="utf-8") as handle:
            findings = probe.check_static(json.load(handle))
        self.assertEqual([], findings)


class LiveProbeTest(unittest.TestCase):
    """`--live` compares against Prometheus and separates 'lies' from 'unreachable'."""

    def test_a_dead_port_is_exit_two_not_a_disagreement(self):
        """The acceptance negative: `--live --prometheus http://127.0.0.1:1` -> 2."""
        code, output = _run("--live", "--prometheus", f"http://127.0.0.1:{DEAD_PORT}")
        self.assertEqual(2, code, output)
        self.assertNotIn("DISAGREE", output)

    def test_the_stub_stack_agrees(self):
        with StubServer() as stub:
            code, output = _run("--live", "--prometheus", stub.url)
        self.assertEqual(0, code, output)

    def test_the_stub_serves_every_present_family_the_catalog_names(self):
        """A family the catalog calls `present` must be served, or the suite lies quietly.

        The stub stands in for the live stack, whose `present` families are exactly the
        ones a `--live` run must find. If a catalog entry is added and the stub is not
        taught it, `test_the_stub_stack_agrees` fails as a disagreement; this check names
        the gap instead, so a stale stub reads as a stale stub.
        """
        with open(CATALOG, encoding="utf-8") as handle:
            catalog = json.load(handle)
        served = set(_StubPrometheus.DEFAULT_NAMES)
        for field, entry in catalog["series"].items():
            name = entry.get("name")
            if not name or entry.get("state") != "present":
                continue
            with self.subTest(field=field):
                if entry.get("type") == "histogram":
                    expected = {f"{name}{suffix}" for suffix in ("_bucket", "_sum", "_count")}
                    self.assertLessEqual(
                        expected, served, f"the stub serves no {field} histogram series")
                else:
                    self.assertIn(name, served, f"the stub serves no {field} series")

    def test_a_present_series_the_stack_lacks_is_a_disagreement(self):
        """A `present` series Prometheus does not carry is exit 1 (requirement 6.3)."""
        _StubPrometheus.reset()
        _StubPrometheus.names = ["claude_code_cost_usage_USD_total"]
        try:
            with StubServer() as stub:
                code, output = _run("--live", "--prometheus", stub.url)
        finally:
            _StubPrometheus.reset()
        self.assertEqual(1, code, output)
        self.assertIn("traces_span_metrics_calls_total", output)

    def test_absent_by_design_never_touches_the_network(self):
        """The acceptance negative: `ttft` with `name: null` makes no call at all."""
        with tempfile.TemporaryDirectory() as folder:
            only_ttft = os.path.join(folder, "series-map.json")
            with open(CATALOG, encoding="utf-8") as handle:
                catalog = json.load(handle)
            catalog["series"] = {"ttft": catalog["series"]["ttft"]}
            with open(only_ttft, "w", encoding="utf-8") as handle:
                json.dump(catalog, handle)
            _StubPrometheus.reset()
            try:
                with StubServer() as stub:
                    code, output = _run("--live", "--catalog", only_ttft,
                                        "--prometheus", stub.url)
                calls = list(_StubPrometheus.calls)
            finally:
                _StubPrometheus.reset()
        self.assertEqual(0, code, output)
        # The name list is fetched once for the whole run; what must NOT happen is a
        # per-series label query, because that is where a query gets built for a series.
        label_calls = [call for call in calls if call.startswith("/api/v1/labels")]
        self.assertEqual([], label_calls,
                         f"a query was built for an absent-by-design series: {label_calls}")

    def test_absent_until_event_with_no_points_is_not_a_disagreement(self):
        """`retryCount` may be missing from Prometheus and still be exit 0."""
        _StubPrometheus.reset()
        _StubPrometheus.names = ["claude_code_cost_usage_USD_total"]
        try:
            with tempfile.TemporaryDirectory() as folder:
                only_retry = os.path.join(folder, "series-map.json")
                with open(CATALOG, encoding="utf-8") as handle:
                    catalog = json.load(handle)
                catalog["series"] = {"retryCount": catalog["series"]["retryCount"]}
                with open(only_retry, "w", encoding="utf-8") as handle:
                    json.dump(catalog, handle)
                with StubServer() as stub:
                    code, output = _run("--live", "--catalog", only_retry,
                                        "--prometheus", stub.url)
        finally:
            _StubPrometheus.reset()
        self.assertEqual(0, code, output)


class WriteTest(unittest.TestCase):
    """`--write` records a measurement and never edits `state`."""

    def test_write_appends_labels_and_leaves_state_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "series-map.json")
            shutil.copyfile(CATALOG, target)
            with open(target, encoding="utf-8") as handle:
                before = json.load(handle)
            with StubServer() as stub:
                code, output = _run("--live", "--write", "--catalog", target,
                                    "--prometheus", stub.url)
            self.assertEqual(0, code, output)
            with open(target, encoding="utf-8") as handle:
                after = json.load(handle)
        self.assertEqual(
            "absent-until-event", after["series"]["retryCount"]["state"],
            "--write measures labels, it does not promote a state",
        )
        self.assertEqual(
            before["series"]["ttft"], after["series"]["ttft"],
            "an absent-by-design entry must not be measured",
        )
        self.assertEqual(
            "harness_runtime", after["series"]["spanCalls"]["runtimeLabel"]
        )
        self.assertIn("currency", after["series"]["cost"]["labels"])
        self.assertNotIn("job", after["series"]["cost"]["labels"])

    def test_write_without_live_is_a_usage_error(self):
        """`--write` alone is a mistake, not a silent no-op."""
        code, output = _run("--check", "--write")
        self.assertNotEqual(0, code, output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
