"""`GET /` and the static files - `index.html`, `/favicon.svg`, `/favicon-32.png`,
`/favicon-16.png`, `/app.js`, `/app.css`, `/app.js.map`, `/README.md`.

The table of what is servable is built once by `app/cli.py` from the repository
root and handed to the server in its `ServerContext`, so this module never
guesses a directory: a path is served only when the table names it, and only
from inside the root the table was built for.

Two details are the page's own contract and stay as they were:

* the client is a bundle, so `/app.js` **and** `/app.css` answer **503** with the
  build command while the artefact is missing - the page tells the owner what
  to run instead of a 404 that looks like a broken link. `/app.js.map` is not
  part of that: a missing source map is a 404 like any other absent file;
* everything that is not in the table is a 404, answered by the router, so a
  path traversal attempt has nothing to match rather than a rule to defeat.

Read-only by construction: files are opened `rb` and never written.
"""
from __future__ import annotations

import os

from harness.app import inline
from harness.views.status import build_status as status_block

# The route that serves the shell: both spellings read `index.html`.
INDEX_ROUTES = ("/", "/index.html")

# A missing bundle is a build step, not a broken link: the body says so.
BUILD_MISSING_STATUS = 503
BUILD_MISSING_BODY = "app.js is not built: run npm run build\n"

# The two routes that *are* the build: absent, they answer with the command
# above instead of a 404. The source map is deliberately not one of them.
BUNDLE_ROUTES = ("/app.js", "/app.css")
BUILD_MANIFEST = "build.json"


def build_status(root):
    """`{"status": ...}` for `dist/` under `root`: built, missing or stale.

    Moved here with the handler that answers for it; `unknown` is the answer for
    a root that has no bundle at all, which is the only thing this route needs.
    The check itself is `harness/views/status.py` - the very function the summary
    block calls, so the route and the board cannot disagree about a build.
    """
    if not root:
        return {"status": "unknown"}
    return status_block(root)


def read_file(root, name):
    """The bytes of `root/name`, or `None` when it is not a file."""
    if not root or not name:
        return None
    path = os.path.join(root, name)
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        return handle.read()


def handle(request, ctx, route):
    """Serve `route` from the context's table; False when it is not ours.

    A route the table does not name is not an error here: the router answers
    404 so every unknown path, static or not, gets the same body.
    """
    if route in INDEX_ROUTES:
        body = read_file(ctx.build_root, "index.html")
        if body is None:
            request.send_json(500, {"error": "index.html is missing next to serve.py"})
            return True
        # The boot block comes out of the process's store, already serialized:
        # a page view never waits for a collector (design decision 7).
        body = inline.inject(body, inline.boot_for(ctx))
        request.send_body(200, body, "text/html; charset=utf-8")
        return True

    entry = ctx.static.get(route)
    if entry is None:
        return False
    name, content_type = entry
    # A route can name a prefix mode (`/dist/*`): the tail is resolved under the
    # root and never above it, because `read_file` joins and the caller's route
    # has already been stripped of its leading slash.
    if route in BUNDLE_ROUTES and not os.path.isfile(os.path.join(ctx.build_root, name)):
        request.send_body(BUILD_MISSING_STATUS, BUILD_MISSING_BODY,
                          "text/plain; charset=utf-8")
        return True
    body = read_file(ctx.build_root, name)
    if body is None:
        request.send_json(404, {"error": "not found: %s" % route})
        return True
    request.send_body(200, body, content_type)
    return True
