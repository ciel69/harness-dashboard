"""`app/inline.py` - the first paint: the boot block inside `index.html`.

The shell stays a static file. `GET /` serves its bytes with one script element
filled in: `index.html` carries

    <script id="harness-boot" type="application/json">null</script>

and the handler replaces the `null` with the boot block the process's
`BlockStore` already holds - no collector runs for a page view, and the response
is a copy of serialized bytes rather than a build (design decision 7;
requirements 4.2/4.3/4.7).

`boot_for(ctx)` reads the store only: the blocks the registry marks `inline`, in
registry order, up to 512 KiB, each marked `stale` when it is older than 300 s.
Before the first build the boot block is `{"v": 1, "stale": true, "blocks": {}}`
and the page lives on the socket. A process without a block runtime answers the
same empty boot instead of failing the route.

`inject(html, boot)` is the one byte-level rule: the JSON goes inside a
`<script>` element, so `</` becomes `<\\/` and the two Unicode line separators
become their escapes - a spec's `tasks.md` text must never be able to close the
element. A document without `MARKER` is returned unchanged, which is what the
static-route tests' own `index.html` needs.

Read-only by construction: no file is opened or written here.
"""
from __future__ import annotations

import datetime as dt
import json
import time

from harness.app.blocks import registry

# The one marker the shell carries; the boot JSON replaces `null` in it.
MARKER = '<script id="harness-boot" type="application/json">null</script>'

# The empty boot block: no value yet, so the page waits for the socket.
EMPTY_BOOT = {"v": 1, "blocks": {}}


def boot_for(ctx):
    """The boot block out of the process's `BlockStore`; never a build."""
    blocks = getattr(ctx, "blocks", None)
    store = getattr(blocks, "store", None)
    if store is None:
        return dict(EMPTY_BOOT, builtAt=_stamp(), stale=True)
    return store.inline(registry.inline_ids(), time.monotonic(),
                        built_at=_stamp())


def inject(html, boot):
    """`html` with the boot JSON in place of `MARKER`; unchanged when it is absent."""
    marker = MARKER.encode("utf-8")
    if marker not in html:
        return html
    payload = json.dumps(boot, separators=(",", ":"), ensure_ascii=False)
    payload = payload.replace("</", "<\\/").replace("\u2028", "\\u2028") \
        .replace("\u2029", "\\u2029")
    opening = '<script id="harness-boot" type="application/json">'
    return html.replace(marker, (opening + payload + "</script>").encode("utf-8"))


def _stamp():
    """The boot block's `builtAt`: UTC ISO with a `Z`, seconds precision."""
    return dt.datetime.now(dt.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")
