#!/usr/bin/env python3
"""harness-compose-verify.py - acceptance for the one `harness` compose project.

`docs/harness-compose.md` moves the harness and the LiteLLM proxy into one compose project
(`ops/harness/compose.yaml`): four observability services under the `observability` profile
and `litellm` + `litellm-db` under `budget`. This script is the acceptance the runbook calls
after its steps 3 and 6-10. It reads the live state, prints one line per step and never
changes that state.

Exit codes are `scripts/otel-accept.py`'s three, because the runbook's reader already knows
them: **0** every step held, **1** a step was judged and its assertion failed, **2** the stack
cannot be judged - the project is not up, docker is not answering, or a host refuses the
connection. A refused connection is a code, never a traceback: every HTTP call carries
`--timeout` (3 s by default), and unreachability is classified where it happens.

The nine steps, in this order:

1. topology - `docker compose -f ops/harness/compose.yaml ps --format json`: the six services
   of project `harness` are running and each publishes its own loopback port (4317 and 4318
   otelcol, 9090 prometheus, 3200 tempo, 3300 grafana, 4000 litellm, 15440 litellm-db).
   The port table is repeated here on purpose: a live check cannot read the file it is
   checking, and the file's own half (project name, profiles, pinned tags, volumes) is owned
   by `tests/test_compose_manifest.py`.
2. observability - `GET :9090/-/healthy`, `:3200/ready` and `:3300/api/health` answer 200.
3. proxy - `GET :4000/health/liveliness` answers 200.
4. store - `GET :4000/key/list?key_alias=lane-<lane>` with the master key answers 200 for each
   of the three lane aliases (`lane-pv-deep`, `lane-pv-flash`, `lane-bots`). This is the
   database read that proves `general_settings.database_url` reached the restored store;
   liveliness alone is not evidence, a proxy can be alive with no database behind it.
5. lanes - `GET :4000/v1/models` with each lane's own key (`secrets/litellm-<lane>.key`)
   answers 200 and carries that lane's models.
6. refusal - `GET :4000/v1/models` without `Authorization` answers 401.
7. board - `GET :8787/api/otel/config` says `grafanaBase` is the stack's Grafana, `GET
   :8787/api/otel/query?query=up` answers 200 and `GET :8787/` answers 200. A 5xx from the
   query route while Prometheus itself is healthy is a failure, not a warning: it is exactly
   the breakage the migration can cause (a board whose upstream path still points at the old
   place, while the stack's own Prometheus answers). Step 7 is unavailable only when
   Prometheus does not answer at all - there the board has no upstream to reach.
8. selftest - `py -3 serve.py --selftest` exits 0.
9. spend - the three lanes' `spend` read from `/key/list`. `--capture <file>` writes those
   spends as the baseline; `--snapshot <file>` compares against an existing baseline and fails
   when a lane's spend went **backwards** - a restore that lost rows reads as a smaller spend,
   which is what requirement R4.4's "spend не обнулился" rules out. A comparison run never
   creates its own reference: a missing `--snapshot` file is unavailable, with the message to
   capture the baseline first.

Read-only in the strict sense the spec gives it: `docker compose ps`, HTTP GET and the
selftest. No lifecycle command of any kind, and nothing here writes to the stack; the one
file this script writes is the baseline `--capture` names.

    py -3 scripts/harness-compose-verify.py
    py -3 scripts/harness-compose-verify.py --capture %TEMP%\\harness-spend.json
    py -3 scripts/harness-compose-verify.py --snapshot %TEMP%\\harness-spend.json
    py -3 scripts/harness-compose-verify.py --lane-key bots=broken.key   # step 5 -> FAIL
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "ops" / "harness" / "compose.yaml"
HARNESS_ENV = ROOT / "ops" / "harness" / ".env"
PROJECT = "harness"

# Service -> the host ports it publishes, from `design.md` "Контракт файла
# `ops/harness/compose.yaml`". A live check compares these with the container's own
# publisher list, so a stack that came up with a different mapping is a failed step.
SERVICE_PORTS = {
    "otelcol": (4317, 4318),
    "prometheus": (9090,),
    "tempo": (3200,),
    "grafana": (3300,),
    "litellm": (4000,),
    "litellm-db": (15440,),
}

# Lane id -> its key file and the model names the proxy must offer under that key. The ids
# and the file names are `scripts/litellm-budget-sync.py`'s `KEY_FILES`, read the same way:
# an unknown lane is an error, not a guess.
LANES = {
    "pv-deep": {"key": "litellm-deep.key", "models": ("claude-sonnet-5.5", "claude-opus-5.5")},
    "pv-flash": {"key": "litellm-flash.key", "models": ("deepseek-v4.1-flash-1017",)},
    "bots": {"key": "litellm-bots.key", "models": ("deepseek-flash",)},
}
LANE_ALIAS = "lane-%s"
MASTER_KEY = "litellm-master.key"

# One HTTP call's budget, and the two commands' own. Nothing waits on a dead host.
DEFAULT_TIMEOUT = 3.0
DOCKER_TIMEOUT = 30.0
SELFTEST_TIMEOUT = 180.0

# The stack's own loopback addresses, the same three `harness/config.py` spells.
PROXY_URL = "http://127.0.0.1:4000"
BOARD_URL = "http://127.0.0.1:8787"
PROMETHEUS_URL = "http://127.0.0.1:9090"
TEMPO_URL = "http://127.0.0.1:3200"
GRAFANA_URL = "http://127.0.0.1:3300"


class Unavailable(Exception):
    """The step cannot be judged: docker is not answering, or the stack is not up."""


class Failed(Exception):
    """The step was judged, and the assertion it makes does not hold."""


def http_get(url, headers=None, timeout=DEFAULT_TIMEOUT):
    """(status, body) for one GET; a host that will not answer is `Unavailable`.

    An HTTP error status is a real answer and comes back as its own code, so a step can
    assert `401` or read the board's `502` as "the upstream is down". Only "no answer at
    all" - refused, reset, timed out - is unavailable, and it never escapes as a traceback.
    """
    request = urllib.request.Request(url, method="GET", headers=dict(headers or {}))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.read()
        finally:
            error.close()
    except ValueError as error:
        raise Failed("%s is not a usable URL: %s" % (url, error)) from error
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            raise Unavailable("%s did not answer within %gs" % (url, timeout)) from error
        raise Unavailable("%s is not answering: %s" % (url, reason)) from error


def _json_body(body, what):
    """The parsed JSON of one answer; a body that is not JSON is a failed assertion."""
    try:
        return json.loads(body.decode("utf-8") if isinstance(body, bytes) else body)
    except (UnicodeDecodeError, ValueError) as error:
        shown = (body or b"")[:120]
        raise Failed("%s: the answer is not JSON (%r)" % (what, shown)) from error


def _first_line(text):
    """The first non-blank line of a command's output, for a one-line reason."""
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def _last_line(text):
    """The last non-blank line of a command's output."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _rows(stdout):
    """The rows of `docker compose ps --format json`: NDJSON today, an array in older CLIs."""
    text = (stdout or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except ValueError:
        rows = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError as error:
                raise Failed("docker compose ps printed a line that is not JSON: %r"
                             % line[:120]) from error
        return [row for row in rows if isinstance(row, dict)]
    if isinstance(parsed, dict):
        return [parsed]
    if isinstance(parsed, list):
        return [row for row in parsed if isinstance(row, dict)]
    raise Failed("docker compose ps printed %s, not objects" % type(parsed).__name__)


def _compose_ps_rows():
    """The running containers of project `harness`, from `docker compose ps`."""
    docker = shutil.which("docker")
    if not docker:
        raise Unavailable("docker CLI is not on PATH: docker недоступен")
    if not COMPOSE.exists():
        raise Failed("%s is missing" % COMPOSE)
    command = [docker, "compose", "-f", str(COMPOSE), "ps", "--format", "json"]
    try:
        result = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True,
                                timeout=DOCKER_TIMEOUT)
    except FileNotFoundError as error:
        raise Unavailable("docker CLI is not runnable: docker недоступен (%s)" % error) from error
    except subprocess.TimeoutExpired as error:
        raise Unavailable("docker compose ps did not answer within %gs" % DOCKER_TIMEOUT) from error
    if result.returncode != 0:
        # A missing `ops/harness/.env` is the common case, and compose names the variable it
        # could not interpolate: the reason is passed through instead of being re-worded.
        detail = _first_line(result.stderr) or _first_line(result.stdout) or "no output"
        if not HARNESS_ENV.exists():
            detail += "; %s is missing (%s generates it)" % (HARNESS_ENV,
                                                             "scripts/harness-env.ps1")
        raise Unavailable("docker compose ps exited %d, стек не поднят: %s"
                          % (result.returncode, detail))
    return _rows(result.stdout)


def _published(row):
    """(host ports, non-loopback hosts) of one `ps` row, from its Publishers."""
    ports, hosts = set(), set()
    for publisher in row.get("Publishers") or []:
        if not isinstance(publisher, dict):
            continue
        port = publisher.get("PublishedPort")
        if isinstance(port, int) and port > 0:
            ports.add(port)
        host = publisher.get("URL")
        if host and host != "127.0.0.1":
            hosts.add(host)
    return ports, hosts


def step_topology(args):
    """Step 1: six services of project `harness`, running, each on its own loopback port."""
    rows = _compose_ps_rows()
    services = {}
    for row in rows:
        name = row.get("Service")
        if isinstance(name, str) and name:
            services.setdefault(name, []).append(row)

    extra = sorted(set(services) - set(SERVICE_PORTS))
    if extra:
        raise Failed("project %s also runs %s, which the design does not name"
                     % (PROJECT, ", ".join(extra)))
    if not services:
        raise Unavailable("стек не поднят: 0 из %d сервисов проекта %s запущено"
                          % (len(SERVICE_PORTS), PROJECT))
    missing = sorted(set(SERVICE_PORTS) - set(services))
    if missing:
        raise Unavailable("стек не поднят: проект %s не запускает %s"
                          % (PROJECT, ", ".join(missing)))

    projects = {row.get("Project") for row in rows}
    if projects != {PROJECT}:
        raise Failed("the containers belong to project(s) %s, not %s"
                     % (", ".join(sorted(str(name) for name in projects)), PROJECT))

    problems, down = [], []
    for name in sorted(SERVICE_PORTS):
        states = [row.get("State") for row in services[name]]
        if states != ["running"]:
            down.append("%s is %s" % (name, "/".join(str(state) for state in states)))
            continue
        ports, hosts = _published(services[name][0])
        expected = set(SERVICE_PORTS[name])
        if ports != expected:
            problems.append("%s publishes %s, expected %s"
                            % (name, sorted(ports) or "nothing", sorted(expected)))
        if hosts:
            problems.append("%s publishes on %s, not 127.0.0.1"
                            % (name, ", ".join(sorted(hosts))))
    if down:
        raise Unavailable("стек не поднят: %s" % "; ".join(down))
    if problems:
        raise Failed("; ".join(problems))

    ports = sorted(port for expected in SERVICE_PORTS.values() for port in expected)
    return "project %s, %d/%d services running on %s" % (
        PROJECT, len(SERVICE_PORTS), len(SERVICE_PORTS), ", ".join(str(port) for port in ports))


# `/ready` is Tempo's rolling signal, not a boot flag: it answers 503 while the ingester
# flushes, and the same endpoint was measured 503 and then 200 a minute later on a healthy
# container. A single sample would report FAIL on a stack that is fine, so the three health
# endpoints get a second sample a second later, and the last answer is the one judged.
HEALTH_ATTEMPTS = 2
HEALTH_PAUSE = 1.0
HEALTH_PATHS = (
    ("prometheus", "/-/healthy"),
    ("tempo", "/ready"),
    ("grafana", "/api/health"),
)


def _health_status(url, timeout):
    """The status `url` answers last, after at most `HEALTH_ATTEMPTS` samples."""
    status = None
    for attempt in range(HEALTH_ATTEMPTS):
        if attempt:
            time.sleep(HEALTH_PAUSE)
        status, _body = http_get(url, timeout=timeout)
        if status == 200:
            return status
    return status


def step_health(args):
    """Step 2: the three observability health endpoints answer 200."""
    bases = {
        "prometheus": args.prometheus_url,
        "tempo": args.tempo_url,
        "grafana": args.grafana_url,
    }
    problems = []
    for name, path in HEALTH_PATHS:
        base = bases[name]
        status = _health_status(base + path, args.timeout)
        if status != 200:
            problems.append("%s answered %d for %s%s" % (name, status, base, path))
    if problems:
        raise Failed("; ".join(problems))
    return "prometheus /-/healthy, tempo /ready, grafana /api/health - 200"


def step_liveliness(args):
    """Step 3: the proxy's own liveliness endpoint answers 200."""
    url = args.proxy_url + "/health/liveliness"
    status, _body = http_get(url, timeout=args.timeout)
    if status != 200:
        raise Failed("%s answered %d, expected 200" % (url, status))
    return "/health/liveliness - 200"


def _read_key(path, what):
    """One key file's stripped contents; unreadable or empty is `Unavailable`."""
    try:
        key = Path(path).read_text(encoding="utf-8").strip()
    except OSError as error:
        raise Unavailable("no %s: %s is unreadable (%s)" % (what, path, error)) from error
    if not key:
        raise Unavailable("no %s: %s is empty" % (what, path))
    return key


def _lane_rows(args, lane):
    """The `/key/list` rows of one lane alias, read with the master key.

    `key_alias` is the filter `scripts/litellm-budget-sync.py` deletes stale keys by, so it is
    the one a live store has already been proven to honour. A build that ignores it and returns
    every key is caught by the alias cross-check below instead of passing on someone else's row.
    """
    alias = LANE_ALIAS % lane
    master = _read_key(Path(args.secrets) / MASTER_KEY, "master key")
    query = urllib.parse.urlencode(
        {"key_alias": alias, "return_full_object": "true", "size": "100"})
    url = args.proxy_url + "/key/list?" + query
    status, body = http_get(url, headers={"Authorization": "Bearer " + master},
                            timeout=args.timeout)
    if status != 200:
        raise Failed("/key/list?key_alias=%s answered %d with the master key, expected 200"
                     % (alias, status))
    payload = _json_body(body, "/key/list")
    if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
        raise Failed("/key/list answered no `keys` list")
    rows = []
    for row in payload["keys"]:
        if isinstance(row, dict):
            rows.append(row)
        elif isinstance(row, str):
            # Some builds return the objects JSON-encoded; a bare token is not a row.
            try:
                decoded = json.loads(row)
            except ValueError:
                continue
            if isinstance(decoded, dict):
                rows.append(decoded)
    if not rows:
        raise Failed("/key/list carries no %s: the database is not the restored one" % alias)
    labelled = [row for row in rows if row.get("key_alias")]
    if labelled:
        matching = [row for row in labelled if row.get("key_alias") == alias]
        if not matching:
            raise Failed("/key/list answered keys for %s, not %s"
                         % (", ".join(sorted({row["key_alias"] for row in labelled})), alias))
        return matching
    return rows


def _spend(row, lane):
    """One lane's `spend` as a float; a value that is not a number is a failed step."""
    if "spend" not in row:
        raise Failed("%s: the /key/list row carries no `spend`" % (LANE_ALIAS % lane))
    value = row.get("spend")
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Failed("%s: spend is %r, not a number" % (LANE_ALIAS % lane, value))
    return float(value)


def _lane_spends(args):
    """{lane: spend} for the three lanes, one store read per lane."""
    return {lane: _spend(_lane_rows(args, lane)[0], lane) for lane in sorted(LANES)}


def _fmt_spends(spends):
    return ", ".join("%s=%.6g" % (lane, value) for lane, value in sorted(spends.items()))


def step_store(args):
    """Step 4: `/key/list` with the master key lists the three lane keys."""
    for lane in sorted(LANES):
        _lane_rows(args, lane)
    return "/key/list 200 with %s" % ", ".join(LANE_ALIAS % lane for lane in sorted(LANES))


def step_lanes(args):
    """Step 5: each lane's own key answers `/v1/models` with that lane's models."""
    problems = []
    for lane in sorted(LANES):
        spec = LANES[lane]
        path = Path(args.lane_keys.get(lane) or Path(args.secrets) / spec["key"])
        key = _read_key(path, "%s lane key" % lane)
        url = args.proxy_url + "/v1/models"
        status, body = http_get(url, headers={"Authorization": "Bearer " + key},
                                timeout=args.timeout)
        if status != 200:
            problems.append("%s: /v1/models answered %d with %s" % (lane, status, path.name))
            continue
        payload = _json_body(body, "/v1/models")
        entries = payload.get("data") if isinstance(payload, dict) else None
        ids = {entry.get("id") for entry in entries or [] if isinstance(entry, dict)}
        missing = [model for model in spec["models"] if model not in ids]
        if missing:
            problems.append("%s: %s does not carry %s"
                            % (lane, path.name, ", ".join(missing)))
    if problems:
        raise Failed("; ".join(problems))
    models = ", ".join("%s=%s" % (lane, "+".join(LANES[lane]["models"])) for lane in sorted(LANES))
    return "/v1/models 200 per lane key (%s)" % models


def step_refusal(args):
    """Step 6: `/v1/models` without `Authorization` is refused with 401."""
    url = args.proxy_url + "/v1/models"
    status, _body = http_get(url, timeout=args.timeout)
    if status != 401:
        raise Failed("%s without Authorization answered %d, expected 401" % (url, status))
    return "/v1/models without Authorization - 401"


def _prometheus_health(args):
    """The status Prometheus answers `/-/healthy` with, or `None` when it does not answer."""
    try:
        return _health_status(args.prometheus_url + "/-/healthy", args.timeout)
    except Unavailable:
        return None


def step_board(args):
    """Step 7: the board's own otel routes and its root page."""
    config_url = args.board_url + "/api/otel/config"
    status, body = http_get(config_url, timeout=args.timeout)
    if status != 200:
        raise Failed("%s answered %d, expected 200" % (config_url, status))
    payload = _json_body(body, "/api/otel/config")
    grafana = payload.get("grafanaBase") if isinstance(payload, dict) else None
    if not isinstance(grafana, str) or grafana.rstrip("/") != args.grafana_url.rstrip("/"):
        raise Failed("/api/otel/config says grafanaBase %r, expected %r"
                     % (grafana, args.grafana_url))

    query_url = args.board_url + "/api/otel/query?" + urllib.parse.urlencode({"query": "up"})
    status, _body = http_get(query_url, timeout=args.timeout)
    if 500 <= status < 600:
        # R9.2: a 5xx from the board while Prometheus is alive is the failure the migration
        # can cause - the board's upstream path still points at the old place, so the stack's
        # Prometheus answers but the board cannot reach it. Only a Prometheus that does not
        # answer at all leaves step 7 unjudgeable. Step 2's outcome is a three-service
        # aggregate, so the one service the board depends on is asked directly here.
        prometheus = _prometheus_health(args)
        if prometheus == 200:
            raise Failed("the board's /api/otel/query answered %d while Prometheus %s/-/healthy "
                         "is 200: the board's upstream path is wrong"
                         % (status, args.prometheus_url))
        raise Unavailable("the board's Prometheus upstream is down: /api/otel/query answered %d, "
                          "Prometheus %s/-/healthy answered %s"
                          % (status, args.prometheus_url,
                             "nothing" if prometheus is None else prometheus))
    if status != 200:
        raise Failed("%s answered %d, expected 200" % (query_url, status))

    root_url = args.board_url + "/"
    status, _body = http_get(root_url, timeout=args.timeout)
    if status != 200:
        raise Failed("%s answered %d, expected 200" % (root_url, status))
    return "/api/otel/config grafanaBase=%s, /api/otel/query 200, / 200" % grafana


def step_selftest(args):
    """Step 8: `py -3 serve.py --selftest` exits 0."""
    script = ROOT / "serve.py"
    if not script.exists():
        raise Failed("%s is missing" % script)
    # `sys.executable` is the interpreter already running this check, so a reader of the
    # runbook's `py -3 ...` gets the same process, and a machine without `py` still works.
    command = [sys.executable, str(script), "--selftest"]
    try:
        result = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True,
                                timeout=SELFTEST_TIMEOUT)
    except FileNotFoundError as error:
        raise Unavailable("no python interpreter to run serve.py: %s" % error) from error
    except subprocess.TimeoutExpired as error:
        raise Failed("serve.py --selftest did not finish within %gs" % SELFTEST_TIMEOUT) from error
    if result.returncode != 0:
        reason = _first_line(result.stderr) or _last_line(result.stdout) or "no output"
        raise Failed("serve.py --selftest exited %d: %s" % (result.returncode, reason))
    return "serve.py --selftest exited 0 (%s)" % (_last_line(result.stdout) or "no output")


def _write_snapshot(path, payload):
    """Write the snapshot through a temporary name, so a half-written file is never read."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(temporary, path)


def _snapshot_drops(path, spends):
    """The lanes whose spend went backwards against the stored snapshot."""
    try:
        # `utf-8-sig` so a snapshot edited in Notepad (which writes a BOM) still reads: the
        # BOM is an editor's habit, not a defect of the snapshot.
        stored = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise Failed("cannot read the snapshot %s: %s" % (path, error)) from error
    except ValueError as error:
        raise Failed("the snapshot %s is not JSON: %s" % (path, error)) from error
    lanes = stored.get("lanes") if isinstance(stored, dict) else None
    if not isinstance(lanes, dict):
        raise Failed("the snapshot %s carries no `lanes` map" % path)
    drops = []
    for lane in sorted(LANES):
        before = lanes.get(lane)
        if isinstance(before, bool) or not isinstance(before, (int, float)):
            raise Failed("the snapshot %s has no numeric spend for %s" % (path, lane))
        after = spends[lane]
        if after + 1e-12 < float(before):
            drops.append("%s %.6g -> %.6g" % (lane, float(before), after))
    return drops


def step_snapshot(args):
    """Step 9: the three lanes' spend: `--capture` writes the baseline, `--snapshot` compares."""
    spends = _lane_spends(args)
    if args.capture:
        path = Path(args.capture)
        _write_snapshot(path, {
            "baseUrl": args.proxy_url,
            "createdAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "lanes": spends,
        })
        return "captured %s: %s" % (path, _fmt_spends(spends))

    if not args.snapshot:
        return "spend read, no --capture or --snapshot given: %s" % _fmt_spends(spends)

    path = Path(args.snapshot)
    if not path.exists():
        # R4.4's only guard is this comparison, so a comparison run must never invent the
        # baseline it then "confirms": a missing file sends the operator to `--capture`.
        raise Unavailable("the snapshot %s does not exist: capture the baseline first with "
                          "--capture %s" % (path, path))

    drops = _snapshot_drops(path, spends)
    if drops:
        raise Failed("spend went backwards against %s: %s" % (path, "; ".join(drops)))
    return "matches %s: %s" % (path, _fmt_spends(spends))


STEPS = (
    ("topology: six services of project %s on their ports" % PROJECT, step_topology),
    ("observability: prometheus, tempo, grafana health", step_health),
    ("proxy: /health/liveliness", step_liveliness),
    ("store: /key/list with the three lane keys", step_store),
    ("lanes: /v1/models with each lane's own key", step_lanes),
    ("refusal: /v1/models without Authorization", step_refusal),
    ("board: /api/otel/config, /api/otel/query, /", step_board),
    ("selftest: py -3 serve.py --selftest", step_selftest),
    ("spend: three lanes, captured with --capture or compared against --snapshot", step_snapshot),
)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="harness-compose-verify.py",
        description="Acceptance for the one `harness` compose project "
                    "(0 pass, 1 a failed assertion, 2 the stack is unavailable).",
        epilog="Steps are run in the order the task block lists them; one line each, "
               "starting with OK, FAIL or UNAVAILABLE. Nothing here changes the stack.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--proxy-url", default=PROXY_URL, help="proxy root (default %(default)s)")
    parser.add_argument("--board-url", default=BOARD_URL, help="board root (default %(default)s)")
    parser.add_argument("--prometheus-url", default=PROMETHEUS_URL,
                        help="Prometheus root (default %(default)s)")
    parser.add_argument("--tempo-url", default=TEMPO_URL, help="Tempo root (default %(default)s)")
    parser.add_argument("--grafana-url", default=GRAFANA_URL,
                        help="Grafana root, the expected `grafanaBase` (default %(default)s)")
    parser.add_argument("--secrets", default=os.path.join(os.path.expanduser("~"), ".config",
                                                          "opencode", "secrets"),
                        help="directory with the master and lane key files (default %(default)s)")
    parser.add_argument("--lane-key", action="append", default=[], metavar="LANE=PATH",
                        help="key file for one lane instead of its `secrets/` file "
                             "(lanes: %s)" % ", ".join(sorted(LANES)))
    baseline = parser.add_mutually_exclusive_group()
    baseline.add_argument("--capture", default=None, metavar="FILE",
                          help="write the three lanes' spend to FILE as the baseline")
    baseline.add_argument("--snapshot", default=None, metavar="FILE",
                          help="compare the three lanes' spend against the baseline in FILE; "
                               "a missing FILE is unavailable, so capture it with --capture")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, metavar="SECONDS",
                        help="per HTTP call (default %(default)s)")
    args = parser.parse_args(argv)

    if not args.timeout > 0:
        parser.error("--timeout must be positive, not %r" % args.timeout)
    args.secrets = os.path.expanduser(args.secrets)
    args.lane_keys = {}
    for item in args.lane_key:
        lane, _, path = item.partition("=")
        if lane not in LANES:
            parser.error("--lane-key %s: unknown lane %r (lanes: %s)"
                         % (item, lane, ", ".join(sorted(LANES))))
        if not path:
            parser.error("--lane-key %s: no path after `=`" % item)
        args.lane_keys[lane] = os.path.expanduser(path)
    return args


def main(argv=None):
    args = parse_args(argv)
    # A reason printed to a console with a narrow code page must never cost the whole run:
    # the Russian phrases below are cp866-representable, and `replace` is the last guard.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    outcomes = []
    for number, (title, function) in enumerate(STEPS, 1):
        try:
            detail = function(args)
            outcome = "OK"
        except Failed as error:
            outcome, detail = "FAIL", str(error)
        except Unavailable as error:
            outcome, detail = "UNAVAILABLE", str(error)
        outcomes.append(outcome)
        print("%-11s %d. %s: %s" % (outcome, number, title, detail))

    failed = outcomes.count("FAIL")
    unavailable = outcomes.count("UNAVAILABLE")
    if failed:
        print("FAILED: %d of %d step(s) failed, %d unavailable"
              % (failed, len(STEPS), unavailable))
        return 1
    if unavailable:
        print("UNAVAILABLE: %d of %d step(s): стек не поднят или docker недоступен"
              % (unavailable, len(STEPS)))
        return 2
    print("PASS: %d of %d step(s)" % (len(STEPS), len(STEPS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
