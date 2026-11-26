"""`/api/otel/*` - the three upstream ports behind one prefix.

The page shows Grafana, Prometheus and Tempo numbers, and the stack answers on
three separate ports (`harness/config.py`: `PROMETHEUS_BASE`, `TEMPO_BASE`,
`GRAFANA_BASE`).  A browser that was served by this server must not talk to
those ports itself: it would be three origins to allow, three addresses to
inline, and no place to draw the line when one of them is down.  This module is
that one prefix, and it answers two families of routes.

The frontend contract (`design.md` lines 141-149), chosen by the first path
segment after `/api/otel/`:

* `GET /api/otel/config` -> `{"grafanaBase": <grafana base>}`, no upstream call;
* `GET /api/otel/query?query=…[&time=…]` and
  `GET /api/otel/query_range?query=…&start=…&end=…&step=…` -> Prometheus
  `/api/v1/query` and `/api/v1/query_range`.  Only the named params are
  forwarded, the body is the upstream's own JSON, and a bad parameter is a
  **400** `{"error": …, "kind": "otel"}` before any request is built;
* an unreachable Prometheus is **502** `prometheus-unreachable`; a whole
  exchange (connect + body read) that overruns `ctx.otel_timeout` is **504**
  `prometheus-timeout` - a `time.monotonic()` deadline, so a slow-dripping body
  is cut too, not just a silent socket.

Any other first segment is the per-upstream proxy below, unchanged:
`/api/otel/prometheus/<rest>` -> Prometheus, `/api/otel/tempo/<rest>` -> Tempo,
`/api/otel/grafana/<rest>` -> Grafana, with no rest being the upstream's own
root.  An unreachable upstream is **502** `upstream_unreachable`, a silent one
**504** `upstream_timeout`; an unknown name is **404** `unknown_upstream`
listing the names; a `..` segment is **400** `bad_path` before a request is
built.  Only `GET` and `HEAD` reach an upstream - every other method over the
prefix answers **405** - so the upstreams' write APIs are not proxied by
accident.

The forwarding is `urllib.request` - stdlib, no third party, and `subprocess`
stays where `tests/test_layering.py` allows it (`app/jobs.py` only).  The
response body is copied verbatim with its own `Content-Type`, so a Grafana
dashboard, a Prometheus query and a Tempo trace all arrive as the upstream sent
them.  Read-only by construction: this module opens no file.
"""
from __future__ import annotations

import socket
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlparse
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

# The frontend contract's three routes, by the first path segment after PREFIX;
# `MAX_QUERY` bounds the expression, `MAX_RANGE_POINTS` the `(end-start)/step`.
ROUTE_QUERY = "query"
ROUTE_QUERY_RANGE = "query_range"
ROUTE_CONFIG = "config"
ROUTES_OWNED = (ROUTE_QUERY, ROUTE_QUERY_RANGE, ROUTE_CONFIG)
MAX_QUERY = 4096
MAX_RANGE_POINTS = 11000

# The whole-exchange budget when the context carries none (`ctx.otel_timeout`),
# and how much one read returns before the deadline is checked again.
DEFAULT_OTEL_TIMEOUT = 10.0
READ_CHUNK = 65536

# The query routes' two documented codes (`{"error": <code>, "kind": "otel"}`).
CODE_PROM_UNREACHABLE = "prometheus-unreachable"
CODE_PROM_TIMEOUT = "prometheus-timeout"


def _base(ctx, name):
    """The base of `name`: a per-server override, the context field, else config."""
    overrides = getattr(ctx, "otel_bases", None) or {}
    if overrides.get(name):
        return overrides[name]
    return (getattr(ctx, "%s_base" % name, None)
            or getattr(config, "%s_BASE" % name.upper(), None))


def _otel_timeout(ctx):
    """The exchange budget in seconds (`ctx.otel_timeout`, default 10)."""
    try:
        return float(getattr(ctx, "otel_timeout", DEFAULT_OTEL_TIMEOUT))
    except (TypeError, ValueError):
        return DEFAULT_OTEL_TIMEOUT


class _OtelError(Exception):
    """A query-route failure: the HTTP status and the documented error code."""

    def __init__(self, status, error):
        super().__init__(error)
        self.status = status
        self.error = error


def _query_param(params, name, required=True):
    """(value, problem) for one request parameter, as the contract wants it."""
    values = params.get(name) or []
    value = values[0] if values else ""
    if not value:
        return None, None if not required else "%s is required" % name
    return value, None


def _expression(params):
    """(query, problem): required, non-blank, at most `MAX_QUERY` characters."""
    expression, problem = _query_param(params, "query")
    if problem:
        return None, "query is required"
    if len(expression) > MAX_QUERY:
        return None, "query is longer than %d characters" % MAX_QUERY
    return expression, None


def _number_param(params, name):
    """(float, problem): a required float parameter, parsed once."""
    raw, problem = _query_param(params, name)
    if problem:
        return None, "%s is required and must be a number" % name
    try:
        return float(raw), None
    except ValueError:
        return None, "%s must be a number, not %r" % (name, raw)


def _read_within(stream, deadline):
    """(body, problem): read `stream` whole, refusing to outrun `deadline`.

    `read1` returns whatever has arrived, so a dribbling body still reaches the
    monotonic check between chunks; one read blocks at most the socket timeout.
    """
    chunks = bytearray()
    while True:
        if time.monotonic() > deadline:
            raise _OtelError(504, CODE_PROM_TIMEOUT)
        chunk = stream.read1(READ_CHUNK)
        if not chunk:
            return bytes(chunks)
        chunks.extend(chunk)


def _fetch(ctx, path, params):
    """(status, body) from Prometheus, or `_OtelError` for 502/504."""
    base = _base(ctx, "prometheus")
    if not base:
        raise _OtelError(502, CODE_PROM_UNREACHABLE)
    timeout = _otel_timeout(ctx)
    deadline = time.monotonic() + timeout
    url = base.rstrip("/") + path + "?" + urlencode(params)
    outbound = Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urlopen(outbound, timeout=timeout) as response:
            return response.status, _read_within(response, deadline)
    except HTTPError as exc:
        # The upstream answered: its status and body are its own answer, passed
        # through; only a body that never finishes is this module's 504.
        try:
            return exc.code, _read_within(exc, deadline)
        except _OtelError:
            raise
        except (socket.timeout, TimeoutError) as inner:
            raise _OtelError(504, CODE_PROM_TIMEOUT) from inner
        except OSError as inner:
            raise _OtelError(502, CODE_PROM_UNREACHABLE) from inner
        finally:
            exc.close()
    except _OtelError:
        raise
    except (socket.timeout, TimeoutError) as exc:
        raise _OtelError(504, CODE_PROM_TIMEOUT) from exc
    except URLError as exc:
        if isinstance(getattr(exc, "reason", None), (socket.timeout, TimeoutError)):
            raise _OtelError(504, CODE_PROM_TIMEOUT) from exc
        raise _OtelError(502, CODE_PROM_UNREACHABLE) from exc
    except (ConnectionError, OSError) as exc:
        raise _OtelError(502, CODE_PROM_UNREACHABLE) from exc


def _answer_query(request, ctx, path, params):
    """One query route: validate, forward, answer the upstream's JSON verbatim."""
    try:
        status, body = _fetch(ctx, path, params)
    except _OtelError as exc:
        request.send_json(exc.status, {"error": exc.error, "kind": "otel"})
        return
    # The upstream's own JSON bytes, under the one JSON type this API speaks.
    request.send_body(status, body, "application/json; charset=utf-8")


def _answer(request, ctx, name, query):
    """Answer one of `ROUTES_OWNED`, or `False` when `name` is the proxy's."""
    params = parse_qs(query, keep_blank_values=True)
    if name == ROUTE_CONFIG:
        request.send_json(200, {"grafanaBase": _base(ctx, "grafana")})
        return True
    if name == ROUTE_QUERY:
        expression, problem = _expression(params)
        forwarded = {"query": expression}
        if not problem and (params.get("time") or [""])[0]:
            _moment, problem = _number_param(params, "time")
            if not problem:
                forwarded["time"] = params["time"][0]
        if problem:
            request.send_json(400, {"error": problem, "kind": "otel"})
            return True
        _answer_query(request, ctx, "/api/v1/query", forwarded)
        return True
    if name == ROUTE_QUERY_RANGE:
        expression, problem = _expression(params)
        start = end = step = None
        if not problem:
            start, problem = _number_param(params, "start")
        if not problem:
            end, problem = _number_param(params, "end")
        if not problem:
            step, problem = _number_param(params, "step")
        if not problem and step < 1:
            problem = "step must be at least 1"
        if not problem and end < start:
            problem = "end must not be before start"
        if not problem and (end - start) / step > MAX_RANGE_POINTS:
            problem = "(end - start) / step must be at most %d" % MAX_RANGE_POINTS
        if problem:
            request.send_json(400, {"error": problem, "kind": "otel"})
            return True
        forwarded = {"query": expression, "start": params["start"][0],
                     "end": params["end"][0], "step": params["step"][0]}
        _answer_query(request, ctx, "/api/v1/query_range", forwarded)
        return True
    return False


def handle(request, ctx, path, method="GET"):
    """Answer one `/api/otel/*` request: the first path segment selects the
    family - `query`/`query_range`/`config` are the contract above, anything
    else is the per-upstream proxy. `path` is `self.path`, query included.
    """
    if method not in FORWARDED_METHODS:
        request.send_json(405, {"error": "only GET is proxied", "kind": "upstream",
                                "code": CODE_METHOD, "allow": list(FORWARDED_METHODS)})
        return

    parsed = urlparse(path)
    route, query = parsed.path, parsed.query
    name = route[len(PREFIX):].partition("/")[0]
    if _answer(request, ctx, name, query):
        return

    tail, problem = _tail(route, query)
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
            "kind": "upstream", "upstream": exc.upstream, "code": exc.code})
        return

    # The upstream's own `Content-Type` header, charset included: a Grafana page
    # says `text/html; charset=utf-8`, Prometheus says `application/json`, and
    # this route forwards bytes, so it must not re-type them.
    request.send_body(status, body, content_type)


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

