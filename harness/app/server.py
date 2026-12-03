"""`app/server.py` - the transport: what a running process is serving (W4b).

Two things live here, and both are built by `app/cli.py` rather than set on a
class:

* `ServerContext` - the one container object a request needs. It carries the
  resolved `paths` map, the `SourceCache`, the `allow_run` decision, the
  static-file table and the carrier's `EvalJobs`. Today those were
  `DashboardHandler.paths`, `.cache`, `.allow_run` and `.started_at` - four
  globals by another name. A request now
  reads one object the process constructed, and a second server in the same
  process never shares it.
* `DashboardServer` - the `ThreadingHTTPServer` that answers from that context,
  and `DEFAULT_CONTEXT`, the empty container a bare instantiation falls back to.

`DashboardHandler` only routes: `/api/eval-job*` and `/api/eval-run` to
`handlers/eval_runs.py`, `/api/live` to `handlers/live.py`, `/health` to
`handlers/health.py`, `/api/otel/*` to `handlers/otel.py`, everything else to
`handlers/static.py` or a 404. The response helpers and the exception boundary
live here so every route answers in one shape.

The REST snapshot (`GET /api/state`) is gone (live-dashboard 18): every page
subscribes to blocks over `/api/live`, so the route, its handler and the
revision roots it hashed against are deleted rather than left answering an
empty document. The SSE notice channel (`GET /api/events`, its handler, the
watcher and the bus) is gone the same way (live-dashboard 19): `job` frames
reach a client over `/api/live`, so the route answers 404 from the router here.

Read-only by construction: this module opens no file and writes nothing.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import socket
import sys
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from harness import config
from harness.app.handlers import eval_runs as eval_runs_handler
from harness.app.handlers import health as health_handler
from harness.app.handlers import ingest as ingest_handler
from harness.app.handlers import live as live_handler
from harness.app.handlers import otel as otel_handler
from harness.app.handlers import static as static_handler
from harness.sources.cache import DataError, SourceCache

# The name the server reports in its `Server:` header. The version travels with
# the context instead of being concatenated onto the class: a class attribute
# that a process changes is a global again.
SERVER_NAME = "HarnessDashboard"

# The journal's file name, and the volume the container owns (`harness-store` ->
# `/var/lib/harness`, R6.1). When that directory exists this process is inside
# the harness image, and the journal it writes is the volume's, never the one in
# the read-only state mount; anywhere else (a bare host process, a test) the
# path map's own `db` is the fallback.
DB_FILE = "harness.db"
STORE_DIR = "/var/lib/harness"

# The defaults the container's environment overrides (R4.7). The limit is judged
# on `Content-Length` before a byte is read; the TTL is the reader's, carried
# here because it belongs to the same configuration.
DEFAULT_MAX_BODY_BYTES = 262144
DEFAULT_PRESENCE_TTL_SECONDS = 900

# The routes a 404 lists: the ones this server has always answered. `/api/live`
# is the block socket (live-dashboard 1) and is named, because a plain GET to it
# is a 426 and a typo in its spelling deserves a list to check against. The SSE
# stream (`/api/events`) is absent (live-dashboard 19): it was deleted with its
# handler and answers the router's 404 now. The three ingest routes are named
# for the same reason: a 404 has to be able to say what exists.
ROUTES = ["/", "/api/live", "/health", "/app.js", "/app.js.map",
          "/README.md", "/api/otel/query", "/api/otel/query_range",
          "/api/otel/config", "/api/otel/prometheus/*", "/api/otel/tempo/*",
          "/api/otel/grafana/*", "/api/ingest/presence", "/api/ingest/events",
          "/api/ingest/queries/sessions"]


@dataclass(frozen=True)
class IngestConfig:
    """What the ingest routes need, resolved once by whoever built the context.

    An empty `token` is "ingest is off": all three routes answer 404 (R4.4).
    `db_path` is the journal this process owns; the handler never learns where
    the state directory is, so a second server in the same process cannot be
    pointed at the first's file or secret by accident.
    """

    token: str = ""
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    presence_ttl_seconds: int = DEFAULT_PRESENCE_TTL_SECONDS
    db_path: str = ""


def _env_int(environ, name, default):
    """An integer override, or the default for an absent or unparsable value."""
    try:
        return int(str(environ.get(name, "")).strip() or default)
    except (TypeError, ValueError):
        return default


def ingest_config(paths=None, environ=None):
    """`IngestConfig` from the environment and the resolved path map.

    `HARNESS_INGEST_TOKEN` is the switch (R4.4/4.5); the limit and the TTL are
    the container's two numbers (R4.7), and the path is the journal of this
    process - the `harness-store` volume when it is mounted, else the path map's
    own `db` (mode A and every test).
    """
    environ = os.environ if environ is None else environ
    paths = dict(paths or {})
    state_dir = paths.get("state_dir") or ""
    fallback = paths.get("db") or os.path.join(state_dir, DB_FILE)
    db_path = os.path.join(STORE_DIR, DB_FILE) if os.path.isdir(STORE_DIR) else fallback
    return IngestConfig(
        token=environ.get("HARNESS_INGEST_TOKEN") or "",
        max_body_bytes=_env_int(environ, "HARNESS_INGEST_MAX_BODY_BYTES",
                                DEFAULT_MAX_BODY_BYTES),
        presence_ttl_seconds=_env_int(environ, "HARNESS_PRESENCE_TTL_SECONDS",
                                      DEFAULT_PRESENCE_TTL_SECONDS),
        db_path=db_path,
    )


@dataclass
class ServerContext:
    """Everything one running server knows; nothing a class remembers.

    `paths` is the resolved path map `resolve_paths` produces. `allow_run` is
    the decision the CLI already made: `--no-run`, a non-loopback bind, or a test
    asking for the route to be closed.

    `evals` is the carrier's `EvalJobs`, handed over by the CLI. It starts
    `None` so a context built without it can never start a process even when
    `allow_run` is true: `POST /api/eval-run` answers 403 when runs are closed
    and 503 when nothing could run them.

    `now` is a clock seam for a test that wants an exact uptime; `None` means
    the wall clock.
    """

    paths: dict = field(default_factory=dict)
    cache: SourceCache = field(default_factory=SourceCache)
    allow_run: bool = False
    host: str = "127.0.0.1"
    started_at: dt.datetime | None = None
    static: dict = field(default_factory=dict)
    build_root: str = ""
    evals: object = None
    now: object = None
    # The block engine (`app/blocks/`): the process's registry, store, scheduler
    # and hub, built by `app/cli.py` once and read by `/api/live`, the boot block
    # and the scheduler. `None` (a context built by hand without one) must answer
    # 503 rather than inventing a second store - two stores would be two revisions.
    blocks: object = None
    # The block socket's keep-alive (`handlers/live.py`): `live_protocol.PING_SECONDS`
    # unless a test lowers it, so the ping is proved in a second rather than in
    # the time the real period would take to run.
    live_ping_every: float = live_handler.live_protocol.PING_SECONDS
    # Address overrides for the `/api/otel/*` proxy (`handlers/otel.py`), keyed
    # by upstream name. Empty is the normal case - the handler then reads
    # `harness.config`. The CLI's `--prometheus-url` / `--tempo-url` fill this,
    # so an override belongs to one server and never to a module global.
    otel_bases: dict = field(default_factory=dict)
    # The frontend contract's two upstream addresses (`handlers/otel.py`:
    # `/api/otel/query*` and `/api/otel/config`), built from `harness.config`
    # like the proxy's. On the context rather than read per request so a test
    # or a second server can point them somewhere else without touching config.
    prometheus_base: str = config.PROMETHEUS_BASE
    grafana_base: str = config.GRAFANA_BASE
    # The whole-exchange budget of one `/api/otel/query*` call, in seconds:
    # connect plus body read, measured by a `time.monotonic()` deadline.
    otel_timeout: float = otel_handler.DEFAULT_OTEL_TIMEOUT
    # The ingest channel's own configuration (`handlers/ingest.py`): the token,
    # the body limit, the presence TTL and the journal this process owns. Empty
    # by default - a context built by hand answers 404 on all three routes
    # rather than trusting an ambient secret; `context_for` fills it from the
    # environment, and a test replaces it whole.
    ingest: IngestConfig = field(default_factory=IngestConfig)

    def started(self):
        """The moment the process started, or now when nobody recorded one."""
        return self.started_at or self.clock()

    def clock(self):
        """The current instant: the injected clock when one was given."""
        if callable(self.now):
            return self.now()
        if isinstance(self.now, dt.datetime):
            return self.now
        return dt.datetime.now(dt.timezone.utc)


# The container a directly instantiated server starts from. It carries no data:
# `paths` is empty and runs are closed, so nothing can be served from it that
# the process did not explicitly build.
DEFAULT_CONTEXT = ServerContext()


class DashboardServer(ThreadingHTTPServer):
    """The one HTTP server: a context in, requests answered from it.

    `allow_reuse_address` is POSIX-only on purpose. Windows spells
    `SO_REUSEADDR` as "let another process bind the same port" rather than
    "reuse a socket still in TIME_WAIT", so with it on, two servers each bind
    port 8787 successfully and the kernel splits inbound connections between
    them: a request that lands on the second one - which may be a stale process
    holding no data - is answered by nothing at all, and the page looks hung
    while `curl` reports an empty reply. `SO_EXCLUSIVEADDRUSE` is the Windows
    answer: the second bind fails with `address in use`, so the mistake is loud
    at start-up instead of invisible in the browser.
    """

    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        """Bind the port, refusing a second owner of it on Windows."""
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, handler_class=None, context=None):
        super().__init__(address, handler_class or DashboardHandler)
        self.context = context or ServerContext()


class DashboardHandler(BaseHTTPRequestHandler):
    """Route one request to the module that owns it; answer in the one shape."""

    server_version = SERVER_NAME
    # The fallback for a handler instantiated outside a `DashboardServer`. It
    # carries no data; a bound handler always reads its server's context.
    context: ServerContext = DEFAULT_CONTEXT

    # -- the context -------------------------------------------------------- #

    def server_context(self):
        """This request's `ServerContext`: the server's, never the class's.

        `self.server` is the instance this handler was created for, so a second
        server in the same process answers from its own context. The class
        attribute is only reached by a handler that has no server at all.
        """
        server = getattr(self, "server", None)
        return getattr(server, "context", None) or self.context

    # -- logging ------------------------------------------------------------ #

    def log_message(self, fmt, *args):  # keep the console readable
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    # -- responses ---------------------------------------------------------- #

    def send_body(self, status, body, content_type, headers=None):
        """Send `body` with the board's headers, swallowing a disconnect.

        A browser that closed the tab or navigated away is a normal disconnect,
        not a server fault: the connection is closed and the next request is
        unaffected. A HEAD request builds the same response and drops only the
        bytes, so its headers are the GET's headers to the letter.
        """
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if getattr(self, "_head_only", False):
            return
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            self.close_connection = True

    def send_json(self, status, payload, headers=None):
        """`payload` as UTF-8 JSON: the shape every API route answers in."""
        self.send_body(status, json.dumps(payload, ensure_ascii=False, default=str),
                       "application/json; charset=utf-8", headers)

    def send_not_modified(self, etag):
        """304: the client's copy is current, so no body goes on the wire.

        A 304 may not carry a body, so only the headers describing the
        representation go out - the same `ETag` the client sent back, which is
        what makes the next request skip the comparison again.
        """
        self.send_response(304)
        self.send_header("ETag", etag)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def read_body(self):
        """(body text, error): no body is an empty string, not an error."""
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return "", None
        raw = self.rfile.read(length)
        try:
            return raw.decode("utf-8"), None
        except UnicodeDecodeError:
            return None, "body is not UTF-8"

    # -- routing ------------------------------------------------------------ #

    def do_GET(self):
        self._dispatch(self.server_context(), urlparse(self.path).path)

    def do_HEAD(self):
        """A HEAD is a GET whose body is dropped: the one difference is the body.

        Without this, `curl -I` and every cache probe got a 501 from
        `BaseHTTPRequestHandler`. The route decides, the response is
        built exactly as for a GET, and only `send_body` is told not to write.
        """
        self._head_only = True
        try:
            self._dispatch(self.server_context(), urlparse(self.path).path)
        finally:
            self._head_only = False

    def do_POST(self):
        self._dispatch(self.server_context(), urlparse(self.path).path, method="POST")

    def _dispatch(self, ctx, route, method="GET"):
        """Answer `route`, inside the one exception boundary.

        A `DataError` is the sources' own refusal and is tagged `kind: "data"`;
        anything else names its type. Neither reaches the server loop, so one
        broken request never takes the next one down with it.
        """
        try:
            self._route(ctx, route, method)
        except DataError as exc:
            self.send_json(500, {"error": str(exc), "kind": "data"})
        except Exception as exc:  # noqa: BLE001 - never kill the server on one request
            self.send_json(500, {"error": "%s: %s" % (type(exc).__name__, exc)})

    def _route(self, ctx, route, method):
        """Hand the route to its module, or answer 404 here.

        A HEAD is routed exactly as a GET - the route decides, the response is
        the GET's, and only the body is dropped - so a HEAD never takes a
        different path through this table than the request it mirrors.
        """
        # The OTEL prefix is checked first and for every method: a POST there
        # is the proxy's 405 ("only GET is proxied"), not the eval runner's 404,
        # and that is what keeps an upstream's write API shut.
        # The ingest routes come before it (design, «Команда ingest»): they own
        # their methods and their codes, and a POST to one must never fall
        # through to the eval runner's 404.
        if ingest_handler.handles(route):
            ingest_handler.handle(self, ctx, route, method=method)
        elif otel_handler.handles(route):
            otel_handler.handle(self, ctx, self.path, method=method)
        elif method == "POST":
            eval_runs_handler.handle_post(self, ctx, route)
        elif eval_runs_handler.handles(route):
            eval_runs_handler.handle_get(self, ctx, route)
        elif live_handler.handles(route):
            live_handler.handle(self, ctx)
        elif route == "/health":
            health_handler.handle(self, ctx)
        elif not static_handler.handle(self, ctx, route):
            self.send_json(404, {"error": "not found: %s" % route, "routes": ROUTES})


def context_for(paths, *, allow_run=False, host="127.0.0.1",
                static=None, build_root="", evals=None, started_at=None, now=None,
                cache=None, blocks=None, otel_bases=None,
                prometheus_base=None, grafana_base=None, otel_timeout=None,
                ingest=None):
    """The `ServerContext` for one process, out of what the CLI decided.

    `static` defaults to an empty table, so a caller that only exercises the API
    answers 404 on `/` instead of reading a file it never named; a serving
    process passes the table `app/cli.py` builds. `blocks` is the block engine
    (`BlockRuntime`) `GET /api/live` speaks to; `None` makes the route answer 503
    rather than build a second one.

    `prometheus_base` / `grafana_base` default to `harness.config`, and an
    `otel_bases` entry naming one of them wins over both - the per-request
    proxy override and the query routes then agree about one address.
    """
    bases = dict(otel_bases or {})
    return ServerContext(
        paths=dict(paths or {}),
        cache=cache or SourceCache(),
        allow_run=bool(allow_run),
        host=host,
        started_at=started_at or dt.datetime.now(dt.timezone.utc),
        static=dict(static or {}),
        build_root=build_root,
        evals=evals,
        now=now,
        blocks=blocks,
        otel_bases=bases,
        prometheus_base=(prometheus_base or bases.get("prometheus")
                         or config.PROMETHEUS_BASE),
        grafana_base=grafana_base or bases.get("grafana") or config.GRAFANA_BASE,
        otel_timeout=(otel_handler.DEFAULT_OTEL_TIMEOUT if otel_timeout is None
                      else float(otel_timeout)),
        ingest=ingest if ingest is not None else ingest_config(paths),
    )


def make_server(host, port, context=None, handler_class=None):
    """A bound `DashboardServer` over `context`, ready to be threaded.

    Binding `("127.0.0.1", 0)` lets the OS pick the port, which is what a test
    needs: `server.server_address[1]` is the port it actually got.
    """
    return DashboardServer((host, port), handler_class or DashboardHandler,
                           context or ServerContext())
