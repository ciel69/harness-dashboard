"""`GET /api/otel/<upstream>/<rest>` - one prefix onto the three OTEL ports.

The page shows Grafana, Prometheus and Tempo numbers, and the stack answers on
three separate ports (`harness/config.py`: `PROMETHEUS_BASE`, `TEMPO_BASE`,
`GRAFANA_BASE`).  A browser that was served by this server must not talk to
those ports itself: it would be three origins to allow, three addresses to
inline, and no place to draw the line when one of them is down.  This module is
that one prefix - the upstream is chosen by the first path segment, everything
after it is the upstream's own path and query, forwarded unchanged.

Routing, and the error contract that keeps a down upstream from looking like an
empty page:

* `/api/otel/prometheus/<rest>` -> Prometheus, `/api/otel/tempo/<rest>` ->
  Tempo, `/api/otel/grafana/<rest>` -> Grafana.  `/api/otel/prometheus` with no
  rest is the upstream's own root (`/`).
* an upstream that cannot be reached (connection refused, DNS, reset) answers
  **502** with `kind: "upstream"` and `code: "upstream_unreachable"`, plus the
  upstream name and message - never a hang and never a `200` with an empty body;
* an upstream that does not answer within `TIMEOUT_SECONDS` answers **504** with
  `code: "upstream_timeout"`, so a dead-but-listening upstream still returns;
* a path that does not name an upstream is **404** with `code: "unknown_upstream"`
  and the list of names - the same body shape the router's 404 uses;
* a `..` segment is refused with **400** `code: "bad_path"` before any request is
  built, so the prefix cannot be walked out of its own path space.

Only `GET` and `HEAD` reach an upstream: the upstreams' write APIs are not
proxied by accident. Every other method over the prefix answers **405**.

The forwarding is `urllib.request` - stdlib, no third party, and `subprocess`
stays where `tests/test_layering.py` allows it (`app/jobs.py` only). The
response body is copied verbatim with its own `Content-Type`, so a Grafana
dashboard, a Prometheus query and a Tempo trace all arrive as the upstream sent
them; the JSON error bodies above are this module's own and only appear when
the upstream could not be reached.

Read-only by construction: this module opens no file, and a proxied request is a
`GET`/`HEAD` the upstream sets the bytes of.
"""
from __future__ import annotations

import socket
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from harness import config

# The prefix this module answers, and the one route family it owns.
PREFIX = "/api/otel/"

# Upstream name -> the config attribute holding its base address. The name is
# what the path segment is, so it is also what a 404 can list. The addresses are
# read from `harness.config` on each request, never copied here, so a test can
# point one at a dead port without editing this module.
UPSTREAMS = {
    "prometheus": "PROMETHEUS_BASE",
    "tempo": "TEMPO_BASE",
    "grafana": "GRAFANA_BASE",
}

# How long an upstream may take before the request gives up. A read-only board
# is not worth a hung tab: 10 s is longer than any of these three take to answer
# a query and shorter than a browser's own patience.
TIMEOUT_SECONDS = 10.0

# The documented error codes. A caller switches on `code`, not on the prose.
CODE_UNREACHABLE = "upstream_unreachable"
CODE_TIMEOUT = "upstream_timeout"
CODE_UNKNOWN = "unknown_upstream"
CODE_BAD_PATH = "bad_path"
CODE_METHOD = "method_not_allowed"

# The methods a read-only proxy forwards. Everything else is refused before a
# request is built, so an upstream's write API is never reachable by accident.
FORWARDED_METHODS = ("GET", "HEAD")


def handles(route):
    """True when `route` belongs to this module's one prefix."""
    return route.startswith(PREFIX)


def base_for(name, ctx=None):
    """The base address of `name`: the context's override, else the config's.

    A serving process passes the addresses through `ServerContext.otel_bases`
    (the CLI's `--prometheus-url` / `--tempo-url` land there), so two servers in
    one process never share a redirect and a test can point one upstream at a
    dead port without touching the config module. No override is the common
    case and reads `harness/config.py`, the one spelling of each address.
    """
    overrides = getattr(ctx, "otel_bases", None) or {}
    if name in overrides and overrides[name]:
        return overrides[name]
    attribute = UPSTREAMS.get(name)
    return getattr(config, attribute, None) if attribute else None


def _tail(route, query):
    """(`/rest?query`, problem) for a `/api/otel/<upstream>[/<rest>]` route.

    The upstream is the first segment; everything after it is the upstream's
    own path, kept verbatim except for a `..` segment, which would let the
    prefix address something it never named. A missing tail is the upstream's
    root, `/`.
    """
    rest = route[len(PREFIX):]
    _, _, remainder = rest.partition("/")
    path = "/" + remainder if remainder else "/"
    if ".." in path.split("/"):
        return None, "a `..` segment is not proxied"
    return path + ("?" + query if query else ""), None


def _target(name, tail, ctx=None):
    """The absolute URL one request goes to, with `tail` quoted safely."""
    base = base_for(name, ctx)
    if not base:
        return None
    # `safe` keeps the path separators and the query the upstream expects; only
    # what the URL grammar forbids (spaces, a stray `"`) is escaped.
    return base.rstrip("/") + quote(tail, safe="/?&=%:#;+,~@!*'()[]{}")


def _content_type(headers):
    """The upstream's `Content-Type` line verbatim, or a plain fallback."""
    if headers is None:
        return "text/plain"
    return headers.get("Content-Type") or "application/octet-stream"


def _read(upstream, url, method):
    """(status, `Content-Type` header, body) from `upstream`, or `_Unreachable`."""
    outbound = Request(url, method=method, headers={"Accept": "*/*"})
    try:
        with urlopen(outbound, timeout=TIMEOUT_SECONDS) as response:
            return response.status, _content_type(response.headers), response.read()
    except HTTPError as exc:
        # A 4xx/5xx from the upstream is that upstream's answer, not a proxy
        # fault: it goes back with its own status so the page can show it.
        body = exc.read()
        return exc.code, _content_type(exc.headers), body
    except socket.timeout as exc:
        raise _Unreachable(CODE_TIMEOUT, "no answer within %gs" % TIMEOUT_SECONDS,
                           upstream) from exc
    except URLError as exc:
        reason = exc.reason
        if isinstance(reason, socket.timeout):
            raise _Unreachable(CODE_TIMEOUT, "no answer within %gs" % TIMEOUT_SECONDS,
                               upstream) from exc
        raise _Unreachable(CODE_UNREACHABLE, str(reason), upstream) from exc
    except (ConnectionError, OSError) as exc:
        raise _Unreachable(CODE_UNREACHABLE, str(exc), upstream) from exc


class _Unreachable(Exception):
    """An upstream that could not answer; carries the code the route reports."""

    def __init__(self, code, detail, upstream):
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.upstream = upstream


def handle(request, ctx, path, method="GET"):
    """Answer `GET|HEAD /api/otel/<upstream>/<rest>` for one request.

    `path` is the request's full target (`self.path`), query included, the way
    `handlers/state.py` takes it: the upstream's query string is part of what it
    asks for, so it travels with the path rather than being re-sent as headers.
    """
    if method not in FORWARDED_METHODS:
        request.send_json(405, {"error": "only GET is proxied", "kind": "upstream",
                                "code": CODE_METHOD, "allow": list(FORWARDED_METHODS)})
        return

    parsed = urlparse(path)
    route, query = parsed.path, parsed.query
    tail, problem = _tail(route, query)
    name = route[len(PREFIX):].partition("/")[0]
    if name not in UPSTREAMS:
        request.send_json(404, {"error": "not found: %s" % route, "routes": sorted(UPSTREAMS),
                                "kind": "upstream", "code": CODE_UNKNOWN})
        return
    if problem:
        request.send_json(400, {"error": problem, "kind": "upstream",
                                "code": CODE_BAD_PATH})
        return

    url = _target(name, tail, ctx)
    if url is None:
        # The name is known but its base resolved to nothing: a configuration
        # fault, reported as the unreachable case rather than a TypeError.
        request.send_json(502, {
            "error": "%s has no base address configured" % name,
            "kind": "upstream", "upstream": name, "code": CODE_UNREACHABLE})
        return
    try:
        status, content_type, body = _read(name, url, method)
    except _Unreachable as exc:
        # 502 for "could not connect", 504 for "listening but silent": both are
        # a documented code with a message, so the page can tell a dead stack
        # from an empty one without a timeout of its own.
        status = 504 if exc.code == CODE_TIMEOUT else 502
        request.send_json(status, {
            "error": "%s is unreachable: %s" % (exc.upstream, exc.detail),
            "kind": "upstream",
            "upstream": exc.upstream,
            "code": exc.code,
        })
        return

    # The upstream's own `Content-Type` header, charset included: a Grafana page
    # says `text/html; charset=utf-8`, Prometheus says `application/json`, and
    # this route forwards bytes, so it must not re-type them.
    request.send_body(status, body, content_type)
