"""`GET /api/state` - the board, with an `ETag` taken from its own `revision`.

The payload is the one `harness.app.payload.build_payload` assembles and this
module does not change a byte of it: a request adds a response header and one
short-circuit.

* `ETag: W/"<revision>"` - the payload's own `revision` field, quoted as a weak
  entity tag. There is no second number to keep in step, so the tag and the
  content hash cannot disagree; weak, because the revision is a hash of the
  payload with clock-derived and live-tail fields masked (see `etag_for`).
* `If-None-Match` equal to that tag -> **304**, no body, the same `ETag`. The
  client already holds this document.
* Anything else (no header, another tag) -> 200 with the payload.

One answer carries **no** validator: a narrowed request whose answer contains any
value `views.volatile.HASH_MASKS` names - a clock-derived field or a live tail.
The revision cannot say whether such a value moved, and a panel asking for that
block by name is asking to watch it, so a 304 would freeze the very panel it was
requested for. The full answer keeps its weak tag: there the client refetches the
whole board on an invalidate. `Cache-Control: no-store` is the server's default on
every answer, so the absence of the tag is the whole signal.

`?sections=a,b` cuts the payload exactly as `--sections` does. The names are
resolved before the build so an unknown one costs a 400 that names it, not a
whole build.

`?include=a,b` is the way a page asks for a `lazy` section on a request that
already names its sections: `?sections=summary.spend&include=overhead` is "the
spend block, and the overhead block too". It is a second word for the same
selection, not a second selection: the two lists are joined in the order given
(`sections` first, then its `include`), a word in both is a duplicate the
selection refuses - the same rule `?sections=ledger,ledger` gets - and a lazy
section named either way is present. A request with only `include=` is a
selection of exactly those sections; a request with neither carries everything
the full build has, minus the lazy sections (requirement 3.2: a lazy section is
absent unless it is asked for).

Read-only by construction: the payload is assembled from reads and nothing here
writes.
"""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from harness.app import payload as payload_builder
from harness.views import volatile
from harness.views.sections import SECTION_REGISTRY, _requested

SUMMARY_PREFIX = "summary."

# The header a conditional request carries.
IF_NONE_MATCH = "If-None-Match"

# The two query words a selection is spelled with.
SECTIONS = "sections"
INCLUDE = "include"

# The query word that bypasses the snapshot memo for one request.
REFRESH = "refresh"


def etag_for(payload):
    """The `ETag` of one payload: its own `revision`, quoted as a **weak** tag.

    Weak (`W/"123"`) and not strong, because the revision is not a hash of the
    exact bytes: it is a hash of the payload with the clock-derived and live-tail
    fields masked (`views.volatile.HASH_MASKS`), so two equal tags say the two
    answers agree on everything a client renders as state, not that the bodies
    are identical. A strong tag would promise byte equality the mask deliberately
    does not give, and a cache that trusted it could hand back a body the server
    would no longer produce. The comparison is unaffected: `_offered_tags` strips
    the marker before matching, so a client that sends back either form matches.
    """
    return 'W/"%s"' % payload.get("revision")


def carries_masked_field(payload):
    """True when this answer carries anything the revision cannot describe.

    `views.volatile.HASH_MASKS` names every value that moves without the data
    moving. Such a value is not "state plus a label": `summary.sync` exists to
    show that the journal went quiet and `summary.logs` to show the tail growing,
    so a `304` on an answer carrying one would freeze the panel at exactly the
    moment it is worth watching. The full answer keeps its weak tag - there the
    client refetches the whole board on an invalidate - but a **narrowed** answer
    that carries one is served with no validator at all.

    Asked path by path of the payload that is about to be served, out of that one
    table, so a mask added later is covered here without a second edit and no
    block is named twice.
    """
    return any(volatile.present(payload, spec) for spec in volatile.HASH_MASKS)


def requested_sections(path):
    """The `?sections=` value of one request path, or `None` when absent."""
    query = parse_qs(urlparse(path).query)
    return (query.get("sections") or [None])[0]


def requested_include(path):
    """The `?include=` value of one request path, or `None` when absent."""
    query = parse_qs(urlparse(path).query)
    return (query.get("include") or [None])[0]


def requested_refresh(path):
    """True when `?refresh=1` asks the build to bypass its memo (`0`/absent: no)."""
    value = (parse_qs(urlparse(path).query).get(REFRESH) or [""])[0]
    return value not in ("", "0")


def selection(path):
    """The one selection string a request makes, or `None` (nothing named).

    `sections` and `include` are two words for one list: they are joined in the
    order given, so a caller can name the blocks it renders with `sections` and
    the expensive one it wants on top with `include`. A word in both is a
    duplicate, which the selection refuses with the word it names - refusing is
    right, because sending one section twice says the caller's request is
    ambiguous, not that the answer is bigger.
    """
    parts = [value for value in (requested_sections(path), requested_include(path))
             if value is not None]
    if not parts:
        return None
    return ",".join(parts)


def lazy_keys():
    """The registry keys marked `lazy`: absent from a full request unless asked.

    Read from `SECTION_REGISTRY`, never a copy of it, so a section the registry
    starts marking lazy is withheld by the next request without a second list.
    """
    return frozenset(key for key, spec in SECTION_REGISTRY.items() if spec.lazy)


def without_lazy(payload):
    """The whole payload minus its `lazy` sections: the start-up answer.

    Requirement 3.2: a lazy section is absent from `/api/state` unless it was
    asked for. The block is dropped, not emptied, and a `summary.<block>` that is
    lazy is dropped from the `summary` dict it sits in. `revision` is untouched:
    it was taken over the whole build, so the tag of the start-up answer is the
    tag of the state it was cut from and a later `?include=overhead` compares
    against the same number.
    """
    if not isinstance(payload, dict):
        return payload
    out = dict(payload)
    summary = out.get("summary")
    for key in lazy_keys():
        if key.startswith(SUMMARY_PREFIX):
            block = key.split(".", 1)[1]
            if isinstance(summary, dict) and block in summary:
                # The summary on the answer is a shallow copy of the build's, so
                # dropping a block here cannot edit the memoised document.
                if summary is out.get("summary"):
                    summary = out["summary"] = dict(summary)
                summary.pop(block, None)
            continue
        out.pop(key, None)
    return out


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
    sections = selection(path)
    try:
        # Resolve the names before building: a wrong `?sections=` or `?include=`
        # is a 400 that quotes the word and the sections that exist, not a
        # wasted build.
        _requested(sections)
    except ValueError as exc:
        request.send_json(400, {"error": str(exc), "kind": "sections"})
        return

    if sections is None:
        # No name at all: the start-up answer, which a lazy section does not ride
        # in (requirement 3.2). The build is the full one either way, so the
        # revision of this answer is the revision of the state it was cut from.
        payload = without_lazy(payload_builder.build_payload(
            ctx, refresh=requested_refresh(path)))
    else:
        payload = payload_builder.build_payload(
            ctx, sections, refresh=requested_refresh(path))
    etag = etag_for(payload)
    if sections is not None and carries_masked_field(payload):
        # No `ETag` at all: the answer carries a value nothing can validate, so
        # the client asks again and gets the block as it is now.
        request.send_json(200, payload)
        return
    if str(payload.get("revision")) in _offered_tags(request):
        request.send_not_modified(etag)
        return
    request.send_json(200, payload, {"ETag": etag})
