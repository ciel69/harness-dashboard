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


if __name__ == "__main__":
    unittest.main(verbosity=2)
