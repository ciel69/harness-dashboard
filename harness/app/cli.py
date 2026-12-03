"""The command line: the container, then the server (W4b).

This module is the one place a running dashboard is assembled, and the only
place that decides what a process may do:

* `--dump-state` prints one JSON object for a state directory and never binds a
  port; it is the union of every block's `data` (`app/blocks/dump.py`), `--blocks`
  narrows it to the named block ids and `--now` makes it repeatable;
* every other mode builds **one** `ServerContext` (`harness/app/server.py`) out
  of the flags and hands it to `DashboardServer`. Nothing is set on a class: the
  handler reads its server's context, so two servers in one process never share
  configuration, and a test can build the same container without touching a
  module-level name;
* `--selftest` and `--selftest-<group>` are `harness/selftest/`'s (W5b moved
  them out of the carrier and deleted it). A group is looked up in that package's
  `GROUPS`, so a name this parser accepts and a name the dispatcher runs cannot
  drift apart.

`allow_run` is decided here and nowhere else: `--no-run` closes it, and a bind
outside loopback closes it too, because the page's run button must not be
reachable from another machine.

W5a: paths, the base directory, the version and the eval runner all come from
`harness/` now - `resolve_paths` from `harness.config` - so a dump and a server
read the same resolver the package owns instead of the carrier's copy of it.
"""
import argparse
import datetime as dt
import json
import os
import sys

from harness.app import server as web
from harness.app.blocks.dump import dump_blocks
from harness.app.blocks.runtime import BlockRuntime
from harness.app.jobs import EvalJobs
from harness.config import (BASE_DIR, DEFAULT_EVALS, DEFAULT_STATE_DIR, GRAFANA_BASE,
                            PRICING_FILE, PROMETHEUS_BASE, TEMPO_BASE, resolve_paths)
from harness import selftest as selftest_package

# The read-only banner's version, spelled once for the package.
VERSION = "1.0.0"
# The runner one serving process owns: the CLI's own `EvalJobs`, handed to the
# context while runs are allowed, so `POST /api/eval-run` runs something the
# process actually made rather than a module-level singleton the carrier
# happened to create. `server_context` re-attaches it to that context's hub.
EVAL_JOBS = EvalJobs()

# The bind addresses that mean "this machine only".
LOOPBACK = ("127.0.0.1", "localhost", "::1")

# The selftest groups that read the live state directory (and, for `kiro`, the
# live Kiro store), so a `--selftest-<group>` run hands them the resolved path map
# like `--selftest` does. `agents` reads the live journal's dispatches and gates,
# `stall` its dispatches and tasks, and `kiro-section` the journal's sessions -
# which is what those sections print outside a fixture.
PATH_GROUPS = ("pricing", "reconcile", "kiro", "agents", "stall", "kiro-section")

# The static table: route -> (file relative to the repository root, content type).
# Built here, once per process, and handed to the server in its context.
#
# The three icon routes are the page's brand assets: the shell's `<link
# rel="icon">` names them, and the table is the only way a file reaches the
# browser here. They are served from `web/public/`, where they are committed -
# not from `dist/`. The client is a library build, and Vite's default
# `copyPublicDir` would copy that directory into `dist/` as well, giving every
# icon a second home: a copy `dist/build.json` does not list and `build_status`
# never compares, so it could go stale without anything noticing.
# `web/vite.config.ts` turns that copy off (`copyPublicDir: false`), which
# leaves one home per icon - the source file, served before the first build and
# after every one. A missing icon is an honest 404: unlike `/app.js` it is not a
# build step, and the page still works without it.
STATIC_FILES = {
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/favicon.svg": (os.path.join("web", "public", "favicon.svg"), "image/svg+xml"),
    "/favicon-32.png": (os.path.join("web", "public", "favicon-32.png"), "image/png"),
    "/favicon-16.png": (os.path.join("web", "public", "favicon-16.png"), "image/png"),
    "/app.js": (os.path.join("dist", "app.js"), "text/javascript; charset=utf-8"),
    "/app.css": (os.path.join("dist", "app.css"), "text/css; charset=utf-8"),
    "/app.js.map": (os.path.join("dist", "app.js.map"), "application/json; charset=utf-8"),
    "/README.md": ("README.md", "text/plain; charset=utf-8"),
}


def parse_now(value):
    """`2026-11-20T12:00:00Z`, a naive ISO stamp or `None` -> aware UTC datetime.

    The builders already accept a `datetime` or a `date`; this returns an aware
    UTC `datetime` (or `None` for "use the real clock"), so a naive input is read
    as UTC rather than as local time.
    """
    if not value:
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    moment = dt.datetime.fromisoformat(text)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc)


def dump_state(state_dir, evals, pricing, now, blocks=None):
    """One JSON object for `state_dir`, on stdout, and never a port.

    The document is `app/blocks/dump.py`'s: every block collected once and
    merged, with the dump clock as its two stamps. Nothing here is a server, so
    `allowRun` is false by construction - not because some handler attribute was
    reset before the call.
    """
    paths = resolve_paths(os.path.abspath(state_dir), os.path.abspath(evals),
                          pricing)
    state = dump_blocks(paths, now=parse_now(now), blocks=blocks)
    payload = json.dumps(state, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    # UTF-8 whatever the console codepage is: the board carries `→` and Cyrillic,
    # and the contract says UTF-8, not "whatever this terminal happens to be".
    stream = getattr(sys.stdout, "buffer", None)
    if stream is None:
        sys.stdout.write(payload)
    else:
        stream.write(payload.encode("utf-8"))
        stream.flush()
    return 0


def otel_bases(prometheus=None, tempo=None):
    """The `/api/otel/*` overrides the CLI's flags name: `{name: url}`, or `{}`.

    Only a flag that was actually given lands in the map, so the handler falls
    back to `harness/config.py` for the other upstreams instead of this function
    repeating the defaults.
    """
    overrides = {}
    if prometheus:
        overrides["prometheus"] = prometheus
    if tempo:
        overrides["tempo"] = tempo
    return overrides


def ingest_config(paths=None, environ=None):
    """The ingest channel's configuration, read once for this process.

    `HARNESS_INGEST_TOKEN` is the switch (R4.4/4.5): without it all three
    routes answer 404. The limit and the presence TTL are the container's two
    numbers (R4.7), and the database is this process's journal: the
    `harness-store` volume when it is mounted (`/var/lib/harness`, R6.1), else
    the path map's own `db` - a bare host process and every test take the
    second branch. The class lives in `handlers/ingest.py`; the environment is
    read here so no handler ever reads `os.environ` for it.
    """
    environ = os.environ if environ is None else environ
    paths = dict(paths or {})
    fallback = paths.get("db") or os.path.join(paths.get("state_dir") or "",
                                                web.DB_FILE)
    db_path = (os.path.join(web.STORE_DIR, web.DB_FILE)
               if os.path.isdir(web.STORE_DIR) else fallback)

    def _int(name, default):
        try:
            return int(str(environ.get(name, "")).strip() or default)
        except (TypeError, ValueError):
            return default

    return web.IngestConfig(
        token=environ.get("HARNESS_INGEST_TOKEN") or "",
        max_body_bytes=_int("HARNESS_INGEST_MAX_BODY_BYTES",
                            web.IngestConfig.max_body_bytes),
        presence_ttl_seconds=_int("HARNESS_PRESENCE_TTL_SECONDS",
                                  web.IngestConfig.presence_ttl_seconds),
        db_path=db_path,
    )


def server_context(paths, host, allow_run, now=None, evals=None, otel=None):
    """The `ServerContext` one serving process runs on.

    `paths` is the resolved path map, `host` the bind address (`allow_run` was
    already narrowed by it in `main`), `evals` the process's job runner. The
    static table is the repository's own, computed once so two requests cannot
    disagree about it.

    The block engine (`blocks/runtime.py`) is built here, and **once**: the
    socket, the boot block and the scheduler all read the same registry, store
    and hub, so a second one would be a second revision of every block. Its hub
    is the runner's one publisher - `evals.attach(blocks.hub.publish_job)` fans
    each `job` envelope out to every live session, and nothing else publishes.
    The scheduler is **not** started here: `main` starts it before
    `serve_forever` and stops it in the `finally`, so a context built by a test
    owns no thread.

    The hub is per context, so the runner must be too: when no runner is handed
    in a **fresh** `EvalJobs` is built for this context, never a shared one, and
    a runner that *is* handed in (the CLI's singleton) is re-attached to this
    context's hub with `EvalJobs.attach` - always, so a second context in one
    process cannot leave it publishing into the first server's sessions.
    """
    blocks = BlockRuntime(paths, allow_run=allow_run, clock=now)
    if evals is None:
        evals = EvalJobs()
    evals.attach(blocks.hub.publish_job)
    return web.context_for(
        paths,
        allow_run=allow_run,
        host=host,
        static=STATIC_FILES,
        build_root=BASE_DIR,
        evals=evals,
        started_at=dt.datetime.now(dt.timezone.utc),
        now=now,
        blocks=blocks,
        otel_bases=otel,
        ingest=ingest_config(paths),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="serve.py",
        description="Read-only dashboard for the harness feedback loop (stdlib only).")
    parser.add_argument("--port", type=int, default=8787, help="port (default 8787)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument("--state-dir",
                        default=os.environ.get("HARNESS_STATE_DIR") or DEFAULT_STATE_DIR,
                        help="directory holding harness-ledger.jsonl, harness-rules.jsonl "
                             "and harness-reviews/ (default %s)" % DEFAULT_STATE_DIR)
    parser.add_argument("--evals", default=os.environ.get("HARNESS_EVALS") or DEFAULT_EVALS,
                        help="eval runs JSONL (default %s)" % DEFAULT_EVALS)
    parser.add_argument("--credits-pricing", metavar="PATH",
                        help="Kiro price file to value credits with "
                             "(default <state-dir>/%s)" % PRICING_FILE)
    parser.add_argument("--no-run", action="store_true",
                        help="disable eval runs from the page (POST /api/eval-run)")
    # The `/api/otel/*` proxy's two movable upstreams. Grafana's address is the
    # build's `GRAFANA_BASE` and does not move at serve time; Prometheus and
    # Tempo can, so they get a flag each. Absent, the defaults in
    # `harness/config.py` are used - the same addresses `scripts/otel-accept.py`
    # talks to.
    parser.add_argument("--prometheus-url", metavar="URL",
                        help="Prometheus the /api/otel/prometheus/* proxy forwards to "
                             "(default %s)" % PROMETHEUS_BASE)
    parser.add_argument("--tempo-url", metavar="URL",
                        help="Tempo the /api/otel/tempo/* proxy forwards to "
                             "(default %s)" % TEMPO_BASE)
    parser.add_argument("--selftest", action="store_true",
                        help="parse every source, print counts, exit non-zero on a problem")
    parser.add_argument("--selftest-overhead", metavar="FIXTURE",
                        help="check the overhead contract against a JSONL fixture "
                             "(one line per property, exit non-zero on a failure)")
    # `--selftest-<group>` for every group the package publishes, minus the one
    # that already has a flag of its own: `--selftest-overhead <FIXTURE>` takes
    # the directory it checks, so `--selftest-overhead` is a store, not a switch.
    # The names come from the package, not from a list copied here, so a group
    # that is renamed or added is reachable the day it exists.
    for group in selftest_package.GROUPS:
        if group == "overhead":
            continue
        parser.add_argument("--selftest-%s" % group,
                            dest="selftest_%s" % group.replace("-", "_"),
                            action="store_true",
                            help="run the %s selftest group alone" % group)
    parser.add_argument("--dump-state", metavar="DIR",
                        help="print the block document for DIR as one JSON object and exit")
    parser.add_argument("--blocks", metavar="A,B",
                        help="with --dump-state, collect only these block ids "
                             "(e.g. tasks.rows,overview.kpi); default is every block")
    parser.add_argument("--now", metavar="ISO8601",
                        help="reference clock for --dump-state (default: the real UTC clock)")
    args = parser.parse_args(argv)

    if args.dump_state:
        try:
            return dump_state(args.dump_state, args.evals, args.credits_pricing, args.now,
                              args.blocks)
        except ValueError as exc:
            sys.stderr.write("serve.py: %s\n" % exc)
            return 2

    if args.selftest_overhead:
        return selftest_package.GROUPS["overhead"](os.path.abspath(args.selftest_overhead))

    paths = resolve_paths(os.path.abspath(args.state_dir),
                          os.path.abspath(args.evals), args.credits_pricing)
    if args.selftest:
        return selftest_package.run_all(paths)

    # One group alone: `--selftest-overhead <dir>` keeps its own flag above (it
    # takes the fixture), and the rest are looked up in the package's `GROUPS`.
    # `PATH_GROUPS` read the live state directory, so they take the resolved
    # path map; the others read their own fixtures. A group whose name has a
    # dash parses to the same attribute name with underscores (`kiro-section`
    # is `--selftest-kiro-section` and `args.selftest_kiro_section`).
    for group, runner in selftest_package.GROUPS.items():
        if group == "overhead":
            continue
        dest = "selftest_%s" % group.replace("-", "_")
        if not getattr(args, dest, False):
            continue
        return runner(paths) if group in PATH_GROUPS else runner()

    # The run button is offered only where it can be honoured: not with
    # `--no-run`, and never to a caller that is not this machine.
    allow_run = (not args.no_run) and args.host in LOOPBACK
    # `--no-run` closes runs for this binding, so the singleton is handed in
    # only while they can happen: a closed server that swapped it for a fresh
    # runner would leave `cancel_all` in the `finally` with nothing to stop.
    ctx = server_context(paths, args.host, allow_run,
                         evals=EVAL_JOBS if allow_run else None,
                         otel=otel_bases(args.prometheus_url, args.tempo_url))
    try:
        server = web.make_server(args.host, args.port, ctx)
    except OSError as exc:
        print("cannot bind %s:%d - %s" % (args.host, args.port, exc), file=sys.stderr)
        return 2

    print("harness-dashboard %s  read-only" % VERSION)
    print("  url     http://%s:%d" % (args.host, args.port))
    print("  ledger  %s" % paths["ledger"])
    print("  rules   %s" % paths["rules"])
    print("  reviews %s" % paths["reviews_dir"])
    print("  evals   %s%s" % (paths["evals"],
                              "" if os.path.exists(paths["evals"])
                              else "  (missing, empty state)"))
    print("  otel    /api/otel/* -> prometheus %s, tempo %s, grafana %s"
          % (ctx.otel_bases.get("prometheus", PROMETHEUS_BASE),
             ctx.otel_bases.get("tempo", TEMPO_BASE), GRAFANA_BASE))
    # The warm set (`meta.shell` and `overview.*`) is built in the background
    # from here, before the first request: `GET /` then serves the boot block
    # out of memory instead of waiting for a collector.
    ctx.blocks.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        # A killed dashboard must not leave an eval process tree behind; the
        # scheduler's thread and pools go with the process.
        EVAL_JOBS.cancel_all()
        ctx.blocks.stop()
        server.server_close()
    return 0
