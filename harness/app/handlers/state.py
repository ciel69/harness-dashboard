"""`GET /api/state` - the board, with an `ETag` taken from its own `revision`.

The payload is the one `harness.app.payload.build_payload` assembles and this
module does not change a byte of it: a request adds a response header and one
short-circuit.

* `ETag: "<revision>"` - the payload's own `revision` field, quoted as an entity
  tag. There is no second number to keep in step, so the tag and the content
  hash cannot disagree.
* `If-None-Match` equal to that tag -> **304**, no body, the same `ETag`. The
  client already holds exactly this document.
* Anything else (no header, another tag) -> 200 with the payload.

`?sections=a,b` cuts the payload exactly as `--sections` does. The names are
resolved before the build so an unknown one costs a 400 that names it, not a
whole build.

Read-only by construction: the payload is assembled from reads and nothing here
writes.
"""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from harness.app import payload as payload_builder
from harness.views.sections import _requested

# The header a conditional request carries.
IF_NONE_MATCH = "If-None-Match"


def etag_for(payload):
    """The `ETag` of one payload: its own `revision`, quoted as an entity tag.

    A strong tag (`"123"`) is right here: the revision hashes the exact document
    the client was served, so two equal tags mean two identical payloads.
    """
    return '"%s"' % payload.get("revision")


def requested_sections(path):
    """The `?sections=` value of one request path, or `None` when absent."""
    query = parse_qs(urlparse(path).query)
    return (query.get("sections") or [None])[0]


def _offered_tags(request):
    """The normalised members of `If-None-Match`; `[]` when absent.

    A client may quote the tag, send it bare, prefix it with the weak marker
    (`W/"123"`) or list several (`"a", "b"`), and different HTTP libraries do
    different things with the header on the way out. The comparison is therefore
    on the revision value itself: a weak tag carries the same entity and a bare
    value is the same number. `*` never matches - this route serves exactly one
    representation, and claiming "any" would say the client holds a document it
    may not.
    """
    raw = request.headers.get(IF_NONE_MATCH) or ""
    tags = []
    for part in raw.split(","):
        text = part.strip()
        if text[:2] in ("W/", "w/"):
            text = text[2:].strip()
        tags.append(text.strip('"').strip())
    return [tag for tag in tags if tag and tag != "*"]


def handle(request, ctx, path):
    """Answer `GET /api/state` for one request."""
    sections = requested_sections(path)
    try:
        # Resolve the names before building: a wrong `?sections=` is a 400 that
        # quotes the word and the sections that exist, not a wasted build.
        _requested(sections)
    except ValueError as exc:
        request.send_json(400, {"error": str(exc), "kind": "sections"})
        return

    payload = payload_builder.build_payload(ctx, sections)
    etag = etag_for(payload)
    if str(payload.get("revision")) in _offered_tags(request):
        request.send_not_modified(etag)
        return
    request.send_json(200, payload, {"ETag": etag})
