#!/usr/bin/env python3
"""Owner test for the built client's static routes.

    py -3 tests/test_static_routes.py

`.opencode/specs/frontend-vue` task 1: the server has to serve the Vite build
(`app.js`, `app.css`, `app.js.map`) out of `dist/`, and it has to say so rather
than 404 when the bundle is not there.

The brief's one behaviour is the bundle route set. `app.js` and `app.css` are
the build's product, so their absence is a **503 carrying the command**; the
source map is an extra, so its absence is an honest **404**. Everything else is
a 404 with a body naming the path, so a broken link never looks like a missing
build.

One more route owner lives here since live-dashboard 19: `GET /api/events` is a
plain 404 (the SSE channel was deleted) while `/api/otel/*` still answers - the
deletion of a public route and the family that stayed, in one assertion.

The server runs over a temporary `build_root`: the repository's own `dist/` is
not a fixture and a test must not depend on whether someone ran a build.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.app.cli import STATIC_FILES  # noqa: E402

APP_JS = b"var app = 1;\n"
APP_CSS = b"#app { color: red }\n"
APP_MAP = b'{"version":3}\n'


def request(port, path):
    """(status, headers, body) for one GET over loopback."""
    connection = HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        headers = {name.lower(): value for name, value in response.getheaders()}
        return response.status, headers, response.read()
    finally:
        connection.close()


class StaticRouteTests(unittest.TestCase):
    """One server per directory layout; every case owns its `dist/`."""

    def serve(self, dist_files=None):
        """A server over a temp root whose `dist/` holds `dist_files`."""
        holder = tempfile.TemporaryDirectory(prefix="static-routes-")
        self.addCleanup(holder.cleanup)
        root = holder.name
        (Path(root) / "index.html").write_text(
            '<!doctype html><script src="/app.js"></script>\n', encoding="utf-8")
        (Path(root) / "dist").mkdir()
        for name, body in (dist_files or {}).items():
            (Path(root) / "dist" / name).write_bytes(body)
        # Only the serve root and the request are built here: a full context
        # would open the harness's own sources for a test about static files.
        context = web.context_for({}, allow_run=False, static=STATIC_FILES,
                                  build_root=root)
        server = web.make_server("127.0.0.1", 0, context)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)

        self.addCleanup(stop)
        return server.server_address[1]

    def serve_shipped(self):
        """A server over the repository itself: the `index.html` that ships.

        No temporary root here on purpose - the point of the two checks below is
        the file and the route table that are actually committed.
        """
        context = web.context_for({}, allow_run=False, static=STATIC_FILES,
                                  build_root=str(ROOT))
        server = web.make_server("127.0.0.1", 0, context)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)

        self.addCleanup(stop)
        return server.server_address[1]

    def test_css_is_served_as_css(self):
        """The build's stylesheet is in the table with the CSS content type."""
        port = self.serve({"app.css": APP_CSS})
        status, headers, body = request(port, "/app.css")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "text/css; charset=utf-8")
        # The page must not be served from a cache that outlives a rebuild.
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(body, APP_CSS)

    def test_js_and_map_are_served(self):
        """The bundle and its map are served from `dist/`, unaltered."""
        port = self.serve({"app.js": APP_JS, "app.js.map": APP_MAP})
        js_status, js_headers, js_body = request(port, "/app.js")
        map_status, map_headers, map_body = request(port, "/app.js.map")
        self.assertEqual(js_status, 200)
        self.assertEqual(js_headers["content-type"], "text/javascript; charset=utf-8")
        self.assertEqual(js_body, APP_JS)
        self.assertEqual(map_status, 200)
        self.assertEqual(map_headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(map_body, APP_MAP)

    def test_missing_css_is_a_build_step_not_a_broken_link(self):
        """Without `dist/app.css` the answer is 503 with the command in the body.

        This is the one that was wrong before task 1: a missing stylesheet used
        to fall through to `{"error": "not found"}` and read as a typo in the
        page rather than a missing build.
        """
        port = self.serve({"app.js": APP_JS})
        status, _headers, body = request(port, "/app.css")
        self.assertEqual(status, 503)
        self.assertIn(b"npm run build", body)

    def test_missing_js_is_a_build_step_not_a_broken_link(self):
        """`/app.js` without `dist/app.js` keeps its 503 and its command."""
        port = self.serve({"app.css": APP_CSS})
        status, _headers, body = request(port, "/app.js")
        self.assertEqual(status, 503)
        self.assertIn(b"npm run build", body)

    def test_missing_map_is_an_honest_404(self):
        """A source map is not the build, so its absence is a plain 404."""
        port = self.serve({"app.js": APP_JS, "app.css": APP_CSS})
        status, _headers, body = request(port, "/app.js.map")
        self.assertEqual(status, 404)
        self.assertNotIn(b"npm run build", body)
        self.assertEqual(json.loads(body), {"error": "not found: /app.js.map"})

    def test_the_shell_points_at_the_build(self):
        """`/` serves `index.html`, whose script tag is the served `/app.js`."""
        port = self.serve({"app.js": APP_JS})
        status, headers, body = request(port, "/")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "text/html; charset=utf-8")
        self.assertIn(b'<script src="/app.js">', body)
        # The script the page names is the one the server answers with.
        self.assertEqual(request(port, "/app.js")[2], APP_JS)

    def test_the_shipped_shell_is_the_vue_mount(self):
        """`/` serves the committed `index.html`, and it is the Vue mount.

        The legacy page carried its markup and its `data-i18n` keys in this
        file; the client owns them now, so the shell is the stylesheet, the
        mount point and the script and nothing else.
        """
        port = self.serve_shipped()
        status, headers, body = request(port, "/")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "text/html; charset=utf-8")
        text = body.decode("utf-8")
        self.assertIn('<link rel="stylesheet" href="/app.css">', text)
        self.assertIn('<div id="app"></div>', text)
        self.assertIn('<script src="/app.js"></script>', text)
        self.assertNotIn("data-i18n", text)
        self.assertNotIn("styles.css", text)

    def test_the_legacy_stylesheet_route_is_gone(self):
        """`/styles.css` is an unknown route, not a file the table names.

        `/app.css` at 503 is the build speaking; `/styles.css` must instead be
        the router's 404 **with its route list**, which is what proves the table
        no longer names it rather than the file happening to be absent.
        """
        port = self.serve_shipped()
        status, _headers, body = request(port, "/styles.css")
        self.assertEqual(status, 404)
        payload = json.loads(body)
        self.assertEqual(payload["error"], "not found: /styles.css")
        self.assertIn("routes", payload)
        self.assertNotIn("/styles.css", payload["routes"])

    def test_the_sse_route_is_gone_and_otel_still_answers(self):
        """`GET /api/events` is a 404 now; `/api/otel/*` is not (live-dashboard 19).

        The SSE channel was deleted, so the route must be an ordinary 404 whose
        route list no longer names it - not a 503 ("no realtime stack") and not a
        stream. `/api/otel/config` answers from `harness.config` with no upstream
        call, so it is the one otel route that proves the family is still routed
        without depending on a Prometheus being up.
        """
        port = self.serve_shipped()
        status, _headers, body = request(port, "/api/events")
        self.assertEqual(status, 404)
        payload = json.loads(body)
        self.assertEqual(payload["error"], "not found: /api/events")
        self.assertIn("routes", payload)
        self.assertNotIn("/api/events", payload["routes"])
        self.assertIn("/api/otel/query", payload["routes"])

        otel_status, otel_headers, otel_body = request(port, "/api/otel/config")
        self.assertEqual(otel_status, 200)
        self.assertEqual(otel_headers["content-type"], "application/json; charset=utf-8")
        self.assertIn("grafanaBase", json.loads(otel_body),
                      "the otel family stopped answering with the SSE deletion")


if __name__ == "__main__":
    unittest.main(verbosity=2)
