#!/usr/bin/env python3
"""Owner test for `/api/otel/*` (item 4 of the frontend spec, plus its contract).

    py -3 tests/test_otel_handler.py

Two route families, one owner each. The proxy: the path chooses the upstream
and the rest arrives intact; a dead port is `502` / `upstream_unreachable` and
not a hang; an unknown upstream is `404`; a `..` segment is `400`; only a `GET`
is proxied. A sixth case asks the real Prometheus for `up` and skips (never
passes silently) when `127.0.0.1:9090` is down. A dead upstream is a dead port,
never a stopped container.

The frontend contract (`design.md` lines 141-149): `query` and `query_range`
answer 200 against a fake Prometheus on `http.server` and forward only their
named params; a missing `query`, a `step` below 1 and a point count above 11000
are each `400`; a dead port is `502 prometheus-unreachable`; an upstream that
dribbles its body is cut at `otel_timeout` with `504 prometheus-timeout`;
`config` answers the `grafanaBase` the context carries.
"""
from __future__ import annotations

import json
import socket
import sys
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.app.handlers import otel as otel_handler  # noqa: E402

PROM = "http://127.0.0.1:9090"

# The JSON a fake Prometheus answers with, when the test does not bring one.
PROM_BODY = {"status": "success", "data": {"resultType": "vector", "result": []}}


def free_port():
    """A port the OS just handed out and, once closed, nobody listens on."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
    finally:
        probe.close()


def _serve(handler):
    """A `ThreadingHTTPServer` on a free port over `handler`, already serving."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop():
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)

    return server, thread, stop


class StubUpstream:
    """A tiny upstream that echoes the path it was asked for, as JSON."""

    def __init__(self):
        seen = self.seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path)
                body = json.dumps({"asked": self.path}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server, self.thread, stop = _serve(Handler)
        self.port = self.server.server_address[1]
        self.stop = stop

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.port


class PrometheusStub(StubUpstream):
    """A fake Prometheus: records the request line, answers a fixed JSON body."""

    def __init__(self, body=None):
        seen = self.seen = []
        answer = body if body is not None else PROM_BODY

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path)
                payload = json.dumps(answer).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server, self.thread, stop = _serve(Handler)
        self.port = self.server.server_address[1]
        self.stop = stop


class DribbleUpstream(StubUpstream):
    """An upstream that answers 200 and then sends its body one byte at a time.

    The whole exchange takes `total * pause` seconds - far past any test's
    `otel_timeout` - so a `504` can only come from a deadline across the body
    read, never from `urlopen(timeout=...)` alone.
    """

    def __init__(self, total=60, pause=0.05):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(total))
                self.end_headers()
                try:
                    for _ in range(total):
                        self.wfile.write(b" ")
                        self.wfile.flush()
                        time.sleep(pause)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.server, self.thread, stop = _serve(Handler)
        self.port = self.server.server_address[1]
        self.duration = total * pause
        self.stop = stop


class ServerCase(unittest.TestCase):
    """The two helpers every case needs: a live server and one request to it."""

    def serve(self, bases, **context_kwargs):
        """A server over a context whose `/api/otel/*` upstreams are `bases`."""
        context = web.context_for({}, allow_run=False, otel_bases=bases,
                                  **context_kwargs)
        server = web.make_server("127.0.0.1", 0, context)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)

        self.addCleanup(stop)
        return server.server_address[1]

    def request(self, port, path, method="GET"):
        """(status, headers, body text) for one request over loopback."""
        connection = HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            connection.request(method, path)
            response = connection.getresponse()
            return (response.status,
                    {name.lower(): value for name, value in response.getheaders()},
                    response.read().decode("utf-8"))
        finally:
            connection.close()


class ProxyTests(ServerCase):
    def test_the_path_chooses_the_upstream_and_the_rest_arrives_intact(self):
        stub = StubUpstream()
        self.addCleanup(stub.stop)
        port = self.serve({"prometheus": stub.base})
        status, headers, body = self.request(
            port, "/api/otel/prometheus/api/v1/query?query=up%20or%20down")
        self.assertEqual((status, headers["content-type"]),
                         (200, "application/json; charset=utf-8"))
        # The prefix is stripped and the rest, query included, is the upstream's.
        self.assertEqual(stub.seen, ["/api/v1/query?query=up%20or%20down"])
        self.assertEqual(json.loads(body)["asked"], stub.seen[0])

    def test_a_dead_port_is_a_documented_code_and_not_a_hang(self):
        port = self.serve({"tempo": "http://127.0.0.1:%d" % free_port()})
        status, headers, body = self.request(port, "/api/otel/tempo/api/search")
        self.assertEqual(status, 502)
        # A dead upstream is a documented code with a message - never a 200
        # with an empty body, and never a request that sits until it times out.
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        payload = json.loads(body)
        self.assertEqual((payload["code"], payload["upstream"]),
                         (otel_handler.CODE_UNREACHABLE, "tempo"))
        self.assertIn("unreachable", payload["error"])

    def test_an_unknown_upstream_is_a_404_naming_the_known_ones(self):
        port = self.serve({})
        status, _, body = self.request(port, "/api/otel/clickhouse/api/v1/query")
        self.assertEqual(status, 404)
        payload = json.loads(body)
        self.assertEqual(payload["code"], otel_handler.CODE_UNKNOWN)
        self.assertEqual(payload["routes"], ["grafana", "prometheus", "tempo"])

    def test_a_parent_segment_is_refused_before_a_request_is_built(self):
        stub = StubUpstream()
        self.addCleanup(stub.stop)
        port = self.serve({"prometheus": stub.base})
        status, _, body = self.request(port, "/api/otel/prometheus/../admin")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["code"], otel_handler.CODE_BAD_PATH)
        self.assertEqual(stub.seen, [])  # nothing was forwarded

    def test_only_a_get_is_forwarded(self):
        port = self.serve({})
        status, _, body = self.request(port, "/api/otel/prometheus/-/reload", method="POST")
        self.assertEqual(status, 405)
        self.assertEqual(json.loads(body)["code"], otel_handler.CODE_METHOD)

    def test_a_post_to_a_query_route_is_still_the_proxy_405(self):
        port = self.serve({})
        status, _, body = self.request(port, "/api/otel/query_range", method="POST")
        self.assertEqual(status, 405)
        self.assertEqual(json.loads(body)["code"], otel_handler.CODE_METHOD)

    def test_the_real_prometheus_answers_through_the_proxy(self):
        try:
            socket.create_connection(("127.0.0.1", 9090), timeout=2).close()
        except OSError:
            self.skipTest("Prometheus at 127.0.0.1:9090 is not answering: the stack is down")
        port = self.serve({"prometheus": PROM})
        status, headers, body = self.request(port, "/api/otel/prometheus/api/v1/query?query=up")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["content-type"])
        payload = json.loads(body)
        self.assertEqual(payload["status"], "success")
        self.assertGreaterEqual(len(payload["data"]["result"]), 1)


class QueryRouteTests(ServerCase):
    def test_query_forwards_only_its_two_params(self):
        stub = PrometheusStub()
        self.addCleanup(stub.stop)
        port = self.serve({"prometheus": stub.base})
        status, headers, body = self.request(
            port, "/api/otel/query?query=up%20or%20down&time=1700000000&extra=1")
        self.assertEqual((status, headers["content-type"]),
                         (200, "application/json; charset=utf-8"))
        self.assertEqual(headers["cache-control"], "no-store")
        seen = urlparse(stub.seen[0])
        self.assertEqual(seen.path, "/api/v1/query")
        self.assertEqual(parse_qs(seen.query),
                         {"query": ["up or down"], "time": ["1700000000"]})
        self.assertEqual(json.loads(body), PROM_BODY)

    def test_query_range_forwards_only_its_four_params(self):
        stub = PrometheusStub()
        self.addCleanup(stub.stop)
        port = self.serve({"prometheus": stub.base})
        status, headers, body = self.request(
            port, "/api/otel/query_range?query=rate(up%5B5m%5D)"
                  "&start=100&end=200&step=5&extra=1")
        self.assertEqual((status, headers["content-type"]),
                         (200, "application/json; charset=utf-8"))
        seen = urlparse(stub.seen[0])
        self.assertEqual(seen.path, "/api/v1/query_range")
        self.assertEqual(parse_qs(seen.query), {"query": ["rate(up[5m])"],
                                                "start": ["100"], "end": ["200"],
                                                "step": ["5"]})
        self.assertEqual(json.loads(body), PROM_BODY)

    def test_the_point_ceiling_11000_is_inclusive(self):
        stub = PrometheusStub()
        self.addCleanup(stub.stop)
        port = self.serve({"prometheus": stub.base})
        status, _, _ = self.request(
            port, "/api/otel/query_range?query=up&start=0&end=11000&step=1")
        self.assertEqual(status, 200)

    def test_a_missing_query_is_a_400_and_nothing_is_forwarded(self):
        stub = PrometheusStub()
        self.addCleanup(stub.stop)
        port = self.serve({"prometheus": stub.base})
        status, headers, body = self.request(port, "/api/otel/query")
        self.assertEqual(status, 400)
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(json.loads(body), {"error": "query is required", "kind": "otel"})
        self.assertEqual(stub.seen, [])

    def test_step_zero_is_a_400(self):
        stub = PrometheusStub()
        self.addCleanup(stub.stop)
        port = self.serve({"prometheus": stub.base})
        status, _, body = self.request(
            port, "/api/otel/query_range?query=up&start=0&end=10&step=0")
        self.assertEqual(status, 400)
        payload = json.loads(body)
        self.assertEqual(payload["kind"], "otel")
        self.assertIn("step", payload["error"])
        self.assertEqual(stub.seen, [])

    def test_a_point_count_above_11000_is_a_400(self):
        stub = PrometheusStub()
        self.addCleanup(stub.stop)
        port = self.serve({"prometheus": stub.base})
        status, _, body = self.request(
            port, "/api/otel/query_range?query=up&start=0&end=11001&step=1")
        self.assertEqual(status, 400)
        payload = json.loads(body)
        self.assertEqual(payload["kind"], "otel")
        self.assertIn("11000", payload["error"])
        self.assertEqual(stub.seen, [])

    def test_a_dead_port_is_502_prometheus_unreachable(self):
        port = self.serve({"prometheus": "http://127.0.0.1:%d" % free_port()})
        status, headers, body = self.request(port, "/api/otel/query?query=up")
        self.assertEqual(status, 502)
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(json.loads(body),
                         {"error": "prometheus-unreachable", "kind": "otel"})

    def test_a_slow_drip_is_cut_at_the_whole_exchange_budget(self):
        dribble = DribbleUpstream()
        self.addCleanup(dribble.stop)
        port = self.serve({"prometheus": dribble.base}, otel_timeout=0.4)
        started = time.monotonic()
        status, _, body = self.request(port, "/api/otel/query?query=up")
        elapsed = time.monotonic() - started
        self.assertEqual(status, 504)
        self.assertEqual(json.loads(body),
                         {"error": "prometheus-timeout", "kind": "otel"})
        # Cut by the deadline, not by the body finishing on its own.
        self.assertLess(elapsed, dribble.duration)

    def test_config_answers_the_grafana_base_it_was_given(self):
        port = self.serve({"grafana": "http://grafana.example:3300"})
        status, headers, body = self.request(port, "/api/otel/config")
        self.assertEqual((status, headers["content-type"]),
                         (200, "application/json; charset=utf-8"))
        self.assertEqual(json.loads(body), {"grafanaBase": "http://grafana.example:3300"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
