#!/usr/bin/env python3
"""Owner test for the `/api/otel/*` proxy (item 4 of the frontend spec).

    py -3 tests/test_otel_handler.py

Five behaviours, one owner each: the path chooses the upstream and the rest
arrives intact; a dead port is `502` / `upstream_unreachable` and not a hang; an
unknown upstream is `404`; a `..` segment is `400`; only a `GET` is proxied. A
sixth case asks the real Prometheus for `up` and skips (never passes silently)
when `127.0.0.1:9090` is down. A dead upstream is a dead port, never a stopped
container.
"""
from __future__ import annotations

import json
import socket
import sys
import threading
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.app.handlers import otel as otel_handler  # noqa: E402

PROM = "http://127.0.0.1:9090"


def free_port():
    """A port the OS just handed out and, once closed, nobody listens on."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
    finally:
        probe.close()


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

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.port

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)


class ProxyTests(unittest.TestCase):
    def serve(self, bases):
        """A server over a context whose `/api/otel/*` upstreams are `bases`."""
        context = web.context_for({}, allow_run=False, otel_bases=bases)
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
