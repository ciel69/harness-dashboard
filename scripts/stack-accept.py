#!/usr/bin/env python3
"""`stack-accept.py` - the end-to-end acceptance run of the harness stack (`harness-in-vm` task 15).

One command answers R14.1: does the chain agent -> collector -> Prometheus -> harness -> browser
work, and does presence arrive by push? The exit codes are `otel-accept.py`'s contract - **0** every
step passed, **1** an assertion did not hold, **2** a store or the stack is unavailable - and each
step prints exactly one line, `OK <name>`, `FAIL <name>` or `SKIP <name>: <reason>`.

The seven steps of the default run (R14.1):

1. **metrics** - one synthetic gauge (`stack.accept.<runId>`) posted to `COLLECTOR_BASE` `/v1/metrics`
   is read back from Prometheus and from the same expression through the harness's own
   `GET /api/otel/query`; a series that never lands is a failure, not a skip.
2. **cors** - `GET /api/otel/query` on `Origin: http://example.invalid` carries no
   `Access-Control-Allow-Origin` (R1.3): the page talks to one origin, so an allowed foreign origin
   is the defect.
3. **config** - `GET /api/otel/config` carries `grafanaBase`, and it is `null` when the Grafana
   profile is off (R2.5): a string there is a dead link the page would draw.
4. **presence** - a `POST /api/ingest/presence` with the valid token answers `202` and the
   `agents.presence` block on `/api/live` publishes a row with `confirmed: true` within 5 s (R4.1,
   R4.3). `confirmed` is checked against `ageSeconds <= TTL`, never trusted as a flag; the report
   names the surface it judged (`block payload`). A block that answers without a terminal row is a
   `FAIL` naming the wiring gap and the read half's row count, never a pass and never a skip:
   `collectors/presence.py` builds `summary.presence` from the journal's `sessions` table and does
   not publish `confirmed`/`ageSeconds` yet, so the step must say so instead of agreeing with a
   payload the collector never emits.
5. **revision** - a bare `serve.py` this script starts on a free port, over a directory it creates
   in `tempfile`, frames a new `overview.kpi` revision within 5 s after a ledger write is delivered
   by `os.replace` (R8.1, R8.4). The revision is a hash of the data, so it is the new row that moves
   it; the `utime` bump is the same atomic replacement's own mtime and proves the poller re-reads.
6. **dist** - the built `dist/` carries none of `127.0.0.1:9090|3200|3300|3000|4318` (R1.4): the
   page must reach the stack through `/api/otel/*`, not by a baked-in absolute address.
7. **parity** - `--parity <STATE> <ABSOLUTE-NOW>` compares the host dump with the in-container one
   on one journal base (R13.2). It is a mode of its own: the default run prints
   `SKIP parity: the stack is not up here`, because a parity claim is never made by a run that did
   not compare anything.

The three probes are modes too (R14.2-R14.4), each starting **its own** bare `serve.py` on a free
port with its own `tempfile` state directory and token - no live stack is needed:

    --probe-ingest            four negative cases: no token -> 401, a stale `pushedAt` -> 409,
                              a body over the limit -> 413, a foreign `dispatchId` -> 202 and the
                              journal row records `dispatch_known = 0`
    --probe-dead-prometheus   `/api/otel/query` -> 502 while `/health` stays 200
    --probe-stale-presence    a snapshot older than the TTL reads `confirmed: false` and
                              `ageSeconds > TTL` (a row that still says `confirmed: true` fails:
                              the age decides, the flag does not; the row is taken from the block
                              or, when the block publishes none, from `terminals.rows()` over the
                              probe's own journal, whose path is passed explicitly)

**Containers belong to the owner.** This script performs no lifecycle action on any container: it
reads `docker compose ps` to decide whether parity can run at all, and `docker compose run --rm` as
that mode's own command (R13.2). It never stops, removes, restarts or kills one, and the compose
bring-up path is never invoked here. Only the bare `serve.py` processes this script starts are its
own to end.

**Unavailable is not failed.** A refused connection, an absent token, an ingest route that answers
`404`/`503`, a container that is not up: all exit 2, because "could not check" and "the check
failed" are different facts and the owner reads the second one as a defect.

Stdlib only. Every wait is bounded; every assertion names itself.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.config import (COLLECTOR_BASE, PROMETHEUS_BASE,  # noqa: E402
                            stack_base)

# The three addresses of the default run. `otel-accept.py` reads the same table, so no caller
# spells 9090/4318/8787: a moved port is one variable (`HARNESS_*_PORT`/`STACK_HOST`).
COLLECTOR = COLLECTOR_BASE
PROMETHEUS = PROMETHEUS_BASE
HARNESS = stack_base("harness")

# The five-second contract of R4.9/R8.4 (a push and a file change must frame within 5 s) and the
# longer budget a metric needs to reach Prometheus through the collector's batch processor.
WAIT_SECONDS = 5.0
PROPAGATION_SECONDS = 30.0
SERVER_START_SECONDS = 30.0
DOCKER_TIMEOUT_SECONDS = 20.0
DOCKER_RUN_TIMEOUT_SECONDS = 120.0

# The one header the ingest token travels in, the variable it is read from, and the TTL's own
# name - the same ones `handlers/ingest.py` and `journal_writer/terminals.py` read.
TOKEN_HEADER = "X-Harness-Token"
TOKEN_ENV = "HARNESS_INGEST_TOKEN"
TTL_ENV = "HARNESS_PRESENCE_TTL_SECONDS"
DEFAULT_TTL_SECONDS = 900

# The literal addresses R1.4 forbids in the built client. Spelled once, as a byte pattern, because
# `dist/` is scanned as bytes: a text-mode read would trip over a binary asset.
DIST_FORBIDDEN = re.compile(rb"127\.0\.0\.1:(?:9090|3200|3300|3000|4318)")

# The blocks R13.2 excludes from parity, each with the reason it is excluded: every one of them
# prints a path that only exists on the machine that produced it. A block is a "section" of the
# dump (`app/blocks/dump.py`), so the list is per block and the reason is printed with it.
PARITY_EXCLUDED = {
    "meta.shell": "sources carries absolute state paths",
    "overview.specs": "summary.specsOnDisk carries repo and spec paths",
    "tasks.rows": "ledger rows carry claim paths",
    "kiro.summary": "summary.kiro carries session paths",
    "evals.setup": "orcaSpaces carries repo paths",
    "evals.runs": "reads HARNESS_EVALS, the host lab path the container does not mount",
}
# The dump's union of warnings names the absolute path of every missing source; it is compared
# nowhere, for the same reason.
PARITY_DROPPED_KEYS = ("warnings",)

# The compose file and service parity drives. It is read, never brought up: `ps` says whether the
# owner's stack is running, `run --rm` is the one command R13.2 names.
COMPOSE_FILE = ROOT / "ops" / "harness" / "compose.yaml"
COMPOSE_SERVICE = "harness"

# The container probe's own limit: small enough that a body over it is cheap to build, large
# enough that the one accepted snapshot fits under it.
PROBE_MAX_BODY = 512
PROBE_TTL_SECONDS = 60

# The WebSocket handshake's magic value (RFC 6455) - the server's `ws.py` uses the same one.
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class Unavailable(Exception):
    """A store, a token or the stack is not there: exit 2."""


class Failed(Exception):
    """An assertion did not hold: exit 1."""


# ---------------------------------------------------------------------------------- transport


class Reply:
    """One HTTP answer: its status, its lower-cased header map and its body bytes."""

    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def json(self):
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise Failed("the answer is not JSON: %s" % exc) from exc


def request(url, method="GET", body=None, headers=None, timeout=10.0):
    """One request. A refused connection is `Unavailable`; an HTTP error is just a status."""
    outbound = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(outbound, timeout=timeout) as response:
            return Reply(response.status,
                         {name.lower(): value for name, value in response.headers.items()},
                         response.read())
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
            headers = {name.lower(): value for name, value in (exc.headers or {}).items()}
            return Reply(exc.code, headers, body)
        finally:
            exc.close()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        host = urlsplit(url).netloc
        raise Unavailable("%s is not answering: %s" % (host, exc)) from exc


def get_json(url, timeout=10.0):
    """A JSON answer that must be a 200; anything else names the URL and the status."""
    reply = request(url, timeout=timeout)
    if reply.status != 200:
        raise Failed("GET %s answered %d" % (url, reply.status))
    return reply.json()


# ------------------------------------------------------------------------------ block socket


class Blocks:
    """A minimal `/api/live` client: connect, subscribe, read block frames.

    The protocol is `app/realtime/live_protocol.py`'s v2: the first frame is `hello`, a `block`
    frame carries `block`/`revision`/`data`, and a subscription is one `{"op": "subscribe"}` text
    frame. Only what this script needs is implemented - no reconnect, no `have`, no ping answer
    beyond a pong - because a script that needs a browser's socket is not an acceptance harness.
    """

    # A text frame, a close frame and the two control opcodes.
    TEXT = 0x1
    CLOSE = 0x8
    PING = 0x9
    PONG = 0xA

    def __init__(self, base, timeout=10.0):
        parts = urlsplit(base.rstrip("/"))
        self.host = parts.hostname or "127.0.0.1"
        self.port = parts.port or 80
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=timeout)
        except OSError as exc:
            raise Unavailable("%s is not answering: %s" % (base, exc)) from exc
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            "GET /api/live HTTP/1.1\r\n"
            "Host: %s:%d\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n" % (self.host, self.port, key))
        self.sock.sendall(handshake.encode("ascii"))
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise Unavailable("the live socket closed during the handshake")
            head += chunk
        status = head.split(b"\r\n", 1)[0].decode("latin-1")
        if " 101 " not in status:
            raise Unavailable("GET /api/live did not upgrade (%s)" % status)
        self.sock.settimeout(timeout)

    def subscribe(self, *block_ids):
        """Ask for one frame per block; the server answers with the current value at once."""
        message = {"op": "subscribe", "blocks": [{"id": name} for name in block_ids]}
        self._send(json.dumps(message).encode("utf-8"))

    def block_frame(self, block_id, deadline):
        """The first `block` frame for `block_id` before `deadline`, or `None` on timeout."""
        while True:
            message = self.message(deadline)
            if message is None:
                return None
            if message.get("type") == "error" and message.get("block") == block_id:
                raise Failed("the live socket refused %s: %s"
                             % (block_id, message.get("message") or message.get("code")))
            if message.get("type") == "block" and message.get("block") == block_id:
                return message

    def message(self, deadline):
        """The next JSON text frame, or `None` when the deadline passes."""
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self.sock.settimeout(remaining)
            try:
                opcode, data = self._frame()
            except socket.timeout:
                return None
            except (ConnectionError, OSError) as exc:
                raise Unavailable("the live socket failed: %s" % exc) from exc
            if opcode == self.CLOSE:
                raise Unavailable("the live socket closed")
            if opcode == self.PING:
                self._send(data, self.PONG)
                continue
            if opcode == self.TEXT:
                try:
                    return json.loads(data.decode("utf-8"))
                except (UnicodeDecodeError, ValueError) as exc:
                    raise Unavailable("the live socket sent non-JSON: %s" % exc) from exc

    def close(self):
        """End the connection: one close frame, then the socket."""
        try:
            self._send(b"", self.CLOSE)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    # -- the wire ----------------------------------------------------------- #

    def _send(self, payload, opcode=TEXT):
        """One masked client frame - a browser's own form, which the server requires."""
        length = len(payload)
        mask = os.urandom(4)
        first = 0x80 | opcode
        if length <= 125:
            head = bytes((first, 0x80 | length))
        elif length <= 0xFFFF:
            head = bytes((first, 0x80 | 126)) + struct.pack("!H", length)
        else:
            head = bytes((first, 0x80 | 127)) + struct.pack("!Q", length)
        key = mask * (length // 4 + 1)
        body = bytes(value ^ key[index] for index, value in enumerate(payload))
        self.sock.sendall(head + mask + body)

    def _frame(self):
        """`(opcode, payload)` of one server frame; the server does not mask by default."""
        head = self._read(2)
        opcode = head[0] & 0x0F
        length = head[1] & 0x7F
        masked = bool(head[1] & 0x80)
        if length == 126:
            length = struct.unpack("!H", self._read(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._read(8))[0]
        mask = self._read(4) if masked else b""
        data = self._read(length) if length else b""
        if masked:
            data = bytes(value ^ mask[index % 4] for index, value in enumerate(data))
        return opcode, data

    def _read(self, count):
        data = b""
        while len(data) < count:
            chunk = self.sock.recv(count - len(data))
            if not chunk:
                raise ConnectionError("the live socket reached EOF")
            data += chunk
        return data


# ------------------------------------------------------------------------------- presence rows


def terminal_rows(data):
    """Every dict inside a block's `data` that carries a boolean `confirmed`.

    `views/presence.py` and the page's `presence.ts` allow two shapes - the snapshot's rows beside
    the journal's (`terminals`) or merged into `rows` - so the contract is "a row that carries the
    block's own verdict", not a fixed path. Nothing is invented here: a block that carries no such
    row answers "there is no terminal presence in the block", which is reported as a skip, never
    as "confirmed".
    """
    found = []

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("confirmed"), bool):
                found.append(node)
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return found


def confirmed_rows(rows, ttl):
    """The rows the block calls confirmed *and* whose age agrees: `ageSeconds <= ttl`."""
    return [row for row in rows
            if row.get("confirmed") is True
            and isinstance(row.get("ageSeconds"), int)
            and row["ageSeconds"] <= ttl]


def presence_ttl(environ=None):
    """`HARNESS_PRESENCE_TTL_SECONDS`, or the 900 the ingest's own default reads."""
    environ = os.environ if environ is None else environ
    raw = str(environ.get(TTL_ENV, "") or "").strip()
    try:
        return int(raw) if raw else DEFAULT_TTL_SECONDS
    except ValueError:
        return DEFAULT_TTL_SECONDS


def ingest_token(environ=None):
    """The token, in the sender's own order (R5.5): variable, `/etc/harness/ingest.env`, host key.

    The value is never printed: only the branch that found it could ever be named, and even that
    is not needed in a report line.
    """
    environ = os.environ if environ is None else environ
    token = str(environ.get(TOKEN_ENV, "") or "").strip()
    if token:
        return token
    env_file = Path("/etc/harness/ingest.env")
    if env_file.exists():
        try:
            for line in env_file.read_text(encoding="utf-8-sig").splitlines():
                name, separator, value = line.partition("=")
                if separator and name.strip() == TOKEN_ENV:
                    return value.strip()
        except OSError:
            pass
    key_file = Path(os.path.expanduser("~")) / ".config" / "opencode" / "secrets" \
        / "harness-ingest.token"
    if key_file.exists():
        try:
            return key_file.read_text(encoding="utf-8-sig").strip()
        except OSError:
            pass
    return ""


def grafana_profile_off(environ=None):
    """True/False when the call site proves the profile's state, `None` when it does not.

    `harness/config.py` makes `GRAFANA_BASE` `None` only for an explicitly empty
    `HARNESS_GRAFANA_BASE`, so an empty variable is the one fact a caller can rely on. Unset is
    "not proved": the default address exists even when the `observability` profile is off, and a
    script outside the container cannot see the container's `COMPOSE_PROFILES`.
    """
    environ = os.environ if environ is None else environ
    if "HARNESS_GRAFANA_BASE" not in environ:
        return None
    return not str(environ.get("HARNESS_GRAFANA_BASE", "")).strip()


# --------------------------------------------------------------------------------- the steps


def step_metrics(collector=None, prometheus=None, harness=None, timeout=None):
    """R14.1 step 1: one synthetic metric through the collector, Prometheus and the harness route."""
    collector = (collector or COLLECTOR).rstrip("/")
    prometheus = (prometheus or PROMETHEUS).rstrip("/")
    harness = (harness or HARNESS).rstrip("/")
    timeout = PROPAGATION_SECONDS if timeout is None else timeout
    run_id = uuid.uuid4().hex[:10]
    otlp_name = "stack.accept.%s" % run_id
    series = "stack_accept_%s" % run_id
    expression = '{__name__="%s"}' % series
    body = json.dumps(metric_body(otlp_name)).encode("utf-8")
    reply = request(collector + "/v1/metrics", method="POST", body=body,
                    headers={"Content-Type": "application/json"}, timeout=timeout)
    if reply.status != 200:
        raise Failed("the collector refused %s: HTTP %d" % (otlp_name, reply.status))

    def in_prometheus():
        answer = get_json(prometheus + "/api/v1/query?" + urllib.parse.urlencode(
            {"query": expression}))
        return bool((answer.get("data") or {}).get("result"))

    if not wait_for(in_prometheus, time.monotonic() + timeout):
        raise Failed("Prometheus never returned %s within %gs" % (series, timeout))
    proxied = get_json(harness + "/api/otel/query?" + urllib.parse.urlencode(
        {"query": expression}))
    if not (proxied.get("data") or {}).get("result"):
        raise Failed("/api/otel/query returned no series for %s while Prometheus has it" % series)
    return "%s reached Prometheus and /api/otel/query" % series


def metric_body(name):
    """One OTLP/JSON body: a gauge carrying `name`, which the collector forwards as a metric.

    Prometheus sanitises the name (`.` becomes `_`), which is why the caller queries the
    underscored spelling - the same translation the stack performs, not a second name invented
    here.
    """
    now_ns = str(int(time.time() * 1_000_000_000))
    return {
        "resourceMetrics": [{
            "resource": {"attributes": [
                {"key": "service.name", "value": {"stringValue": "stack-accept"}}]},
            "scopeMetrics": [{
                "scope": {"name": "stack-accept"},
                "metrics": [{
                    "name": name,
                    "gauge": {"dataPoints": [{
                        "asDouble": 1.0, "timeUnixNano": now_ns,
                        "attributes": [{"key": "run", "value": {"stringValue": name}}],
                    }]},
                }],
            }],
        }],
    }


def step_cors(harness=None):
    """R14.1 step 2: the query route allows no foreign origin (R1.3)."""
    harness = (harness or HARNESS).rstrip("/")
    reply = request(harness + "/api/otel/query?" + urllib.parse.urlencode({"query": "vector(1)"}),
                    headers={"Origin": "http://example.invalid"})
    allowed = reply.headers.get("access-control-allow-origin")
    if allowed is not None:
        raise Failed("GET /api/otel/query on Origin: http://example.invalid carries "
                     "Access-Control-Allow-Origin: %s" % allowed)
    return "no Access-Control-Allow-Origin (HTTP %d)" % reply.status


def step_config(harness=None, grafana_off=None):
    """R14.1 step 3: `grafanaBase` is present and is `null` when the profile is off (R2.5)."""
    harness = (harness or HARNESS).rstrip("/")
    answer = get_json(harness + "/api/otel/config")
    if "grafanaBase" not in answer:
        raise Failed("GET /api/otel/config lost the grafanaBase key")
    value = answer["grafanaBase"]
    if grafana_off is True:
        if value is not None:
            raise Failed("the Grafana profile is off, but /api/otel/config answers "
                         "grafanaBase=%r" % (value,))
        return "grafanaBase: null with the profile off"
    if value is None:
        return "grafanaBase: null (Grafana is not shipped)"
    if not isinstance(value, str) or not value.strip():
        raise Failed("/api/otel/config answers grafanaBase=%r, which is not an address"
                     % (value,))
    return "grafanaBase=%s" % value


def step_presence(harness=None, token=None, ttl=None, timeout=None, store_path=None):
    """R14.1 step 4: a push is accepted and `agents.presence` publishes a confirmed row.

    The page reads the block, not the journal (`design.md`, «TTL и "не подтверждено"»),
    so the block's own payload is what this step judges, and its report says so. A block
    that answers without a terminal row - `collectors/presence.py` builds `summary.presence`
    from the journal's `sessions` table and publishes neither `confirmed` nor `ageSeconds` -
    FAILs with the gap named and the read half's row count (`journal_writer/terminals.py:rows`,
    `store_path` when the caller owns the journal): the step never passes on rows the
    collector does not emit, and it never calls that a missing store.
    """
    harness = (harness or HARNESS).rstrip("/")
    token = ingest_token() if token is None else token
    ttl = presence_ttl() if ttl is None else int(ttl)
    timeout = WAIT_SECONDS if timeout is None else timeout
    if not token:
        raise Unavailable("no ingest token (HARNESS_INGEST_TOKEN, /etc/harness/ingest.env or "
                          "the host key file), so presence cannot be pushed here")
    run_id = uuid.uuid4().hex[:10]
    pushed = utc_stamp()
    payload = {"pushedAt": pushed, "source": "stack-accept",
               "terminals": [{"handle": "stack-accept-%s" % run_id,
                              "title": "backend · stack-accept/%s" % run_id,
                              "status": "running", "lastOutputAt": pushed,
                              "dispatchId": None}]}
    socket_client = Blocks(harness)
    try:
        socket_client.subscribe("agents.presence")
        reply = request(harness + "/api/ingest/presence", method="POST",
                        body=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json",
                                 TOKEN_HEADER: token}, timeout=timeout)
        if reply.status == 404:
            raise Unavailable("ingest is off (POST /api/ingest/presence answered 404)")
        if reply.status == 503:
            raise Unavailable("the ingest's store is unavailable (503)")
        if reply.status == 401:
            raise Failed("the valid token was refused (401)")
        if reply.status == 409:
            raise Failed("the snapshot was rejected as stale (409): the journal is ahead of "
                         "this host's clock")
        if reply.status != 202:
            raise Failed("POST /api/ingest/presence answered %d, expected 202" % reply.status)

        started = time.monotonic()
        deadline = started + timeout
        answered = saw_rows = False
        row_count = 0
        while True:
            frame = socket_client.block_frame("agents.presence", deadline)
            if frame is None:
                break
            answered = True
            rows = terminal_rows(frame.get("data") or {})
            if not rows:
                continue
            saw_rows = True
            row_count = len(rows)
            fresh = confirmed_rows(rows, ttl)
            if fresh:
                return "%d confirmed row(s) within %.1fs (ageSeconds=%s, TTL=%ds, block payload)" \
                    % (len(fresh), time.monotonic() - started, fresh[0]["ageSeconds"], ttl)
        elapsed = time.monotonic() - started
        if saw_rows:
            raise Failed("no confirmed terminal within %.1fs after the accepted push: the block "
                         "payload carries %d row(s), none with confirmed: true and "
                         "ageSeconds <= %ds" % (elapsed, row_count, ttl))
        if answered:
            raise Failed(presence_gap_detail(read_half_rows(store_path)))
        raise Unavailable("the agents.presence block did not answer within %.1fs, so presence "
                          "cannot be judged here" % elapsed)
    finally:
        socket_client.close()


def read_half_rows(store_path=None):
    """`journal_writer/terminals.py:rows()` over the journal this process can read.

    `None` when the journal cannot be read at all. `store_path` names the file
    explicitly, which is what a caller that owns the store must do: inside the
    container the read half prefers the mounted `/var/lib/harness` over the
    environment and would otherwise miss a probe's own snapshot.
    """
    try:
        from harness.journal_writer import terminals
        return terminals.rows(db_path=store_path)
    except Exception:  # noqa: BLE001 - an unreadable read half is a named outcome here
        return None


def presence_gap_detail(read_rows):
    """The sentence a block without `confirmed`/`ageSeconds` fails with: the wiring gap."""
    if read_rows is None:
        return ("the block does not publish confirmed/ageSeconds, and the read half cannot read "
                "the journal, so presence cannot be judged here")
    return ("the block does not publish confirmed/ageSeconds; the read half still reports %d "
            "row(s) (journal_writer/terminals.py:rows)" % len(read_rows))


def step_revision(timeout=None):
    """R14.1 step 5: a state-file change moves the block's revision within five seconds."""
    timeout = WAIT_SECONDS if timeout is None else timeout
    state = tempfile.mkdtemp(prefix="stack-accept-revision-")
    process, base, logs = start_serve(state)
    socket_client = None
    try:
        socket_client = Blocks(base)
        socket_client.subscribe("overview.kpi")
        first = socket_client.block_frame("overview.kpi", time.monotonic() + timeout)
        if first is None:
            raise Failed("overview.kpi did not answer on a bare serve.py within %gs" % timeout)
        baseline = first.get("revision")
        write_ledger_row(state)
        deadline = time.monotonic() + timeout
        while True:
            frame = socket_client.block_frame("overview.kpi", deadline)
            if frame is None:
                raise Failed("the revision did not move within %gs after the file replaced by "
                             "os.replace" % timeout)
            if frame.get("revision") != baseline:
                return "revision %s -> %s after os.replace" % (baseline, frame.get("revision"))
    finally:
        if socket_client is not None:
            socket_client.close()
        stop_process(process, logs)


def step_dist(dist=None):
    """R14.1 step 6: the built client carries no absolute stack address (R1.4)."""
    dist = Path(dist) if dist is not None else ROOT / "dist"
    if not dist.is_dir():
        raise Unavailable("no built dist/ here, so the bundle cannot be scanned")
    scanned = 0
    for path in sorted(dist.rglob("*")):
        if not path.is_file():
            continue
        scanned += 1
        data = path.read_bytes()
        match = DIST_FORBIDDEN.search(data)
        if match:
            raise Failed("%s carries %s" % (path.relative_to(dist),
                                            match.group(0).decode("ascii")))
    if not scanned:
        raise Unavailable("dist/ holds no file, so the bundle cannot be scanned")
    return "%d file(s) in dist/, none carries a stack address" % scanned


def step_parity(state, now):
    """R13.2: the host dump and the in-container dump agree on every path-free block."""
    state = Path(state).expanduser().resolve()
    if not state.is_dir():
        raise Unavailable("no state directory at %s" % state)
    if not docker_stack_up():
        raise Unavailable("the stack is not up here")
    blocks = parity_blocks()
    if not blocks:
        raise Unavailable("every block is excluded from parity, so there is nothing to compare")
    selected = ",".join(blocks)
    host = run_dump([sys.executable, str(ROOT / "serve.py"),
                     "--dump-state", str(state), "--now", now, "--blocks", selected])
    container = run_dump(["docker", "compose", "-f", str(COMPOSE_FILE), "run", "--rm",
                          COMPOSE_SERVICE, "--dump-state", str(state), "--now", now,
                          "--blocks", selected], timeout=DOCKER_RUN_TIMEOUT_SECONDS)
    host_doc = parity_document(host)
    container_doc = parity_document(container)
    if host_doc != container_doc:
        differences = differing_paths(host_doc, container_doc)
        raise Failed("%d difference(s) between the host and the container: %s"
                     % (len(differences), ", ".join(differences[:5])))
    return "%d path-free block(s) identical; excluded: %s" % (
        len(blocks), ", ".join("%s (%s)" % item for item in PARITY_EXCLUDED.items()))


def parity_blocks():
    """The registry's ids minus the excluded blocks, imported lazily.

    The registry is the dump's own source of section names, so a block added later is compared by
    default instead of being silently invisible to this check.
    """
    from harness.app.blocks import registry
    return [block_id for block_id in registry.ids() if block_id not in PARITY_EXCLUDED]


def parity_document(text):
    """The dump as a comparable object: the two stamps and the excluded top-level keys dropped."""
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise Failed("a dump is not JSON: %s" % exc) from exc
    for key in PARITY_DROPPED_KEYS:
        document.pop(key, None)
    return document


def differing_paths(left, right, prefix=""):
    """Every dotted path at which two dumps differ, depth first."""
    if isinstance(left, dict) and isinstance(right, dict):
        found = []
        for key in sorted(set(left) | set(right)):
            path = "%s.%s" % (prefix, key) if prefix else key
            if key not in left or key not in right:
                found.append(path)
            else:
                found.extend(differing_paths(left[key], right[key], path))
        return found
    if left != right:
        return [prefix or "<root>"]
    return []


def docker_stack_up():
    """True when the owner's `harness` service is running; any failure is "not up here"."""
    command = ["docker", "compose", "-f", str(COMPOSE_FILE), "ps", "--status", "running",
               "-q", COMPOSE_SERVICE]
    try:
        result = subprocess.run(command, capture_output=True, timeout=DOCKER_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and bool(result.stdout.strip())


def run_dump(command, timeout=300.0):
    """One dump command's stdout, or the reason it could not be produced (exit 2)."""
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout, cwd=str(ROOT))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unavailable("%s could not run: %s" % (command[0], exc)) from exc
    text = result.stdout.decode("utf-8", "replace")
    if result.returncode != 0 or not text.strip():
        tail = (result.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        raise Unavailable("%s exited %d: %s"
                          % (" ".join(command[:2]), result.returncode,
                             tail[-1] if tail else "no output"))
    return text


# ---------------------------------------------------------------------------------- probes


def probe_ingest():
    """R14.2: one bare serve.py, its own token and store, four negative cases."""
    state = tempfile.mkdtemp(prefix="stack-accept-ingest-")
    token = uuid.uuid4().hex
    process, base, logs = start_serve(
        state, extra_env={TOKEN_ENV: token,
                          "HARNESS_INGEST_MAX_BODY_BYTES": str(PROBE_MAX_BODY)})
    block_row = None
    try:
        def push(pushed_at, headers, terminals=None, source="stack-accept"):
            body = json.dumps({"pushedAt": pushed_at, "source": source,
                               "terminals": terminals or []}).encode("utf-8")
            return request(base + "/api/ingest/presence", method="POST", body=body,
                           headers=dict({"Content-Type": "application/json"}, **headers))

        unauthenticated = push(utc_stamp(delta=-60), {})
        if unauthenticated.status != 401:
            raise Failed("a request without a token answered %d, expected 401"
                         % unauthenticated.status)
        if token.encode() in unauthenticated.body:
            raise Failed("the 401 body carries the token")
        accepted_at = utc_stamp()
        accepted = push(accepted_at, {TOKEN_HEADER: token},
                        terminals=[{"handle": "stack-accept-accepted",
                                    "title": "backend · stack-accept/accepted",
                                    "status": "running"}])
        if accepted.status != 202:
            raise Failed("the first accepted snapshot answered %d, expected 202" % accepted.status)
        stale = push(utc_stamp(delta=-3600), {TOKEN_HEADER: token})
        if stale.status != 409:
            raise Failed("a snapshot with an older pushedAt answered %d, expected 409"
                         % stale.status)
        oversized = request(base + "/api/ingest/presence", method="POST",
                            body=json.dumps({"pushedAt": utc_stamp(),
                                             "source": "stack-accept",
                                             "terminals": "x" * (PROBE_MAX_BODY * 2)}).encode(),
                            headers={"Content-Type": "application/json",
                                     TOKEN_HEADER: token})
        if oversized.status != 413:
            raise Failed("a body over %d bytes answered %d, expected 413"
                         % (PROBE_MAX_BODY, oversized.status))
        foreign = "d-stack-accept-%s" % uuid.uuid4().hex[:8]
        foreign_push = push(utc_stamp(delta=1),
                            {TOKEN_HEADER: token},
                            terminals=[{"handle": "stack-accept-foreign",
                                        "title": "backend · stack-accept/foreign",
                                        "dispatchId": foreign}])
        if foreign_push.status != 202:
            raise Failed("a snapshot naming a foreign dispatch answered %d, expected 202"
                         % foreign_push.status)
        block_row = foreign_block_row(base)
    finally:
        stop_process(process, logs)
    if block_row is not None:
        if block_row.get("dispatchKnown") is not False:
            raise Failed("the block reports dispatchKnown=%r for a foreign dispatchId"
                         % (block_row.get("dispatchKnown"),))
        surface = "block"
    else:
        row = presence_row(os.path.join(state, "harness.db"), "stack-accept-foreign")
        if row is None:
            raise Failed("the accepted snapshot left no presence row for its handle")
        if row.get("dispatch_known"):
            raise Failed("a foreign dispatchId was recorded as known (dispatch_known=1)")
        surface = "journal row (the block carries no terminal row)"
    return "401, 409, 413 and 202+dispatchKnown:false all held (one bare process, own store, %s)" \
        % surface


def foreign_block_row(base):
    """The probe's own terminal row from `agents.presence`, or `None` when the block has none."""
    client = Blocks(base)
    try:
        client.subscribe("agents.presence")
        frame = client.block_frame("agents.presence", time.monotonic() + WAIT_SECONDS)
    finally:
        client.close()
    for row in terminal_rows((frame or {}).get("data") or {}):
        if row.get("handle") == "stack-accept-foreign":
            return row
    return None


def probe_dead_prometheus():
    """R14.3: a second bare serve.py whose Prometheus is a dead port answers 502 and /health 200."""
    state = tempfile.mkdtemp(prefix="stack-accept-deadprom-")
    dead = "http://127.0.0.1:%d" % free_port()
    process, base, logs = start_serve(
        state, extra_env={"HARNESS_PROMETHEUS_BASE": dead, "HARNESS_TEMPO_BASE": dead})
    try:
        reply = request(base + "/api/otel/query?" + urllib.parse.urlencode({"query": "vector(1)"}),
                        timeout=15.0)
        if reply.status != 502:
            raise Failed("/api/otel/query with a dead Prometheus answered %d, expected 502"
                         % reply.status)
        health = request(base + "/health", timeout=15.0)
        if health.status != 200:
            raise Failed("/health answered %d while Prometheus is dead, expected 200"
                         % health.status)
    finally:
        stop_process(process, logs)
    return "/api/otel/query: 502, /health: 200 (own process, dead %s)" % dead


def probe_stale_presence():
    """R14.4: a snapshot older than the TTL reads `confirmed: false` and `ageSeconds > TTL`."""
    state = tempfile.mkdtemp(prefix="stack-accept-stale-")
    token = uuid.uuid4().hex
    process, base, logs = start_serve(
        state, extra_env={TOKEN_ENV: token, TTL_ENV: str(PROBE_TTL_SECONDS),
                          "HARNESS_DB_STATE_DIR": state})
    try:
        pushed = utc_stamp(delta=-(PROBE_TTL_SECONDS + 300))
        reply = request(base + "/api/ingest/presence", method="POST",
                        body=json.dumps({"pushedAt": pushed, "source": "stack-accept",
                                         "terminals": [{"handle": "stack-accept-stale",
                                                        "title": "backend · stack-accept/stale",
                                                        "status": "idle"}]}).encode(),
                        headers={"Content-Type": "application/json", TOKEN_HEADER: token},
                        timeout=15.0)
        if reply.status != 202:
            raise Failed("the stale snapshot answered %d, expected 202 (a first snapshot is "
                         "accepted whatever its pushedAt)" % reply.status)
        socket_client = Blocks(base)
        try:
            socket_client.subscribe("agents.presence")
            frame = socket_client.block_frame("agents.presence", time.monotonic() + WAIT_SECONDS)
        finally:
            socket_client.close()
        rows = terminal_rows((frame or {}).get("data") or {})
        source = "block"
        if not rows:
            # The block's own read half (`journal_writer/terminals.py:rows`) computes the same
            # two fields the block would carry; using it here keeps the probe honest about what
            # it verified instead of inventing a confirmed flag. The probe's journal is named
            # explicitly: inside the container the module would prefer `/var/lib/harness`.
            rows = presence_rows_of(state, PROBE_TTL_SECONDS)
            source = "read half (the block carries no terminal row)"
        if not rows:
            raise Unavailable("the stale snapshot left no presence row to judge")
        assert_stale(rows, PROBE_TTL_SECONDS)
        return "confirmed:false and ageSeconds>%ds for every row (%s)" % (
            PROBE_TTL_SECONDS, source)
    finally:
        stop_process(process, logs)


def assert_stale(rows, ttl):
    """Every row must be unconfirmed *and* older than the TTL; a `confirmed: true` is a defect."""
    for row in rows:
        age = row.get("ageSeconds")
        if row.get("confirmed") is not False:
            raise Failed("a snapshot older than %ds is reported as confirmed=%r (ageSeconds=%r)"
                         % (ttl, row.get("confirmed"), age))
        if not isinstance(age, int) or age <= ttl:
            raise Failed("a stale snapshot reports ageSeconds=%r, which is not above the TTL %ds"
                         % (age, ttl))


def presence_row(db_path, handle):
    """The journal's own row for `handle` after the probe's process stopped, or `None`.

    The database is the probe's own throwaway file in `tempfile`, so it is opened for reading and
    writing: a WAL left by a killed process is recovered by the same connection instead of
    leaving a `-shm` a read-only opener cannot always use.
    """
    import sqlite3
    path = Path(db_path)
    if not path.exists():
        return None
    try:
        conn = sqlite3.connect(str(path), timeout=5.0)
    except sqlite3.Error as exc:
        raise Unavailable("the probe's journal cannot be opened: %s" % exc) from exc
    try:
        row = conn.execute(
            "SELECT dispatch_id, dispatch_known FROM presence WHERE handle = ?", (handle,)
        ).fetchone()
    except sqlite3.Error as exc:
        raise Unavailable("the probe's presence table cannot be read: %s" % exc) from exc
    finally:
        conn.close()
    if row is None:
        return None
    return {"dispatch_id": row[0], "dispatch_known": bool(row[1])}


def presence_rows_of(state, ttl):
    """`terminals.rows()` over the probe's own store, the path given explicitly.

    The path is named rather than put into `HARNESS_DB_STATE_DIR`: inside the container
    `terminals._journal_path()` prefers the mounted `/var/lib/harness` over the
    environment, so an override would read the container's journal while the probe's
    snapshot lives in `state`. The TTL still comes from the variable, as the writer and
    the reader share it.
    """
    saved = os.environ.get(TTL_ENV)
    os.environ[TTL_ENV] = str(ttl)
    try:
        from harness.journal_writer import terminals
        return terminals.rows(db_path=os.path.join(state, "harness.db")) or []
    finally:
        if saved is None:
            os.environ.pop(TTL_ENV, None)
        else:
            os.environ[TTL_ENV] = saved


# ------------------------------------------------------------------------------ the bare process


def free_port():
    """One port the OS just proved free on loopback (a bind of 0, then released)."""
    holder = socket.socket()
    try:
        holder.bind(("127.0.0.1", 0))
        return holder.getsockname()[1]
    finally:
        holder.close()


def start_serve(state, extra_env=None):
    """Start a bare `serve.py` over `state`; `(process, base, log_file)`.

    The process is this script's own: its own state directory, its own journal, its own
    `--evals` file (the host lab path is never read, so a probe cannot depend on it). A port that
    is taken between `free_port` and the bind is retried - the server exits 2 and says so.
    """
    env = dict(os.environ)
    env.update({"HARNESS_STATE_DIR": state, "HARNESS_DB_STATE_DIR": state,
                "HARNESS_PROMETHEUS_BASE": "http://127.0.0.1:%d" % free_port(),
                "HARNESS_TEMPO_BASE": "http://127.0.0.1:%d" % free_port()})
    env.update(extra_env or {})
    logs = tempfile.TemporaryFile()
    last = None
    for _attempt in range(3):
        port = free_port()
        command = [sys.executable, str(ROOT / "serve.py"), "--host", "127.0.0.1",
                   "--port", str(port), "--no-run", "--state-dir", state,
                   "--evals", os.path.join(state, "evals.jsonl")]
        process = subprocess.Popen(command, cwd=str(ROOT), env=env,
                                   stdout=subprocess.DEVNULL, stderr=logs)
        base = "http://127.0.0.1:%d" % port
        waiting = time.monotonic() + SERVER_START_SECONDS
        while time.monotonic() < waiting:
            if process.poll() is not None:
                break
            try:
                if request(base + "/health", timeout=1.0).status == 200:
                    return process, base, logs
            except Unavailable:
                time.sleep(0.1)
        last = (process, log_tail(logs))
        stop_process(process, None)
    process, tail = last if last else (None, "")
    if logs is not None:
        logs.close()
    raise Unavailable("a bare serve.py did not answer /health within %gs: %s"
                      % (SERVER_START_SECONDS, tail or "no output"))


def stop_process(process, logs):
    """End this script's own process (never a container), and close its log."""
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
    if logs is not None:
        logs.close()


def log_tail(logs, limit=600):
    """The last `limit` bytes the child wrote, decoded for a report line."""
    if logs is None:
        return ""
    try:
        logs.seek(0)
        return logs.read()[-limit:].decode("utf-8", "replace").strip()
    except (OSError, ValueError):
        return ""


def write_ledger_row(state):
    """One valid ledger row, delivered by `os.replace` and then given an explicit mtime bump.

    A block revision is a hash of its data (`app/blocks/revision.py:133`), so it is the row that
    moves it - a bare `utime` cannot. What the task asks for is the producer's real write path:
    a new file is written and atomically swapped in (`os.replace`, a new inode and mtime), and
    the mtime is bumped explicitly so a poller that only watches stamps is exercised too.
    """
    path = Path(state) / "harness-ledger.jsonl"
    temporary = Path(state) / "harness-ledger.jsonl.stack-accept"
    row = {"key": "stack-accept/task", "repo": "stack-accept", "task": "task",
           "outcome": "open", "createdAt": utc_stamp(), "minutesTotal": 1.0}
    temporary.write_text(json.dumps(row) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    os.utime(path, None)


def utc_stamp(delta=0):
    """Now as the journal's stamps are spelled (`...Z`, whole seconds), offset by `delta` s."""
    import datetime as dt
    moment = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=delta)
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def wait_for(predicate, deadline, interval=0.5):
    """Call `predicate` until it is true or `deadline` passes; the boolean result."""
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


# ----------------------------------------------------------------------------------- running


def host_steps():
    """The seven steps of the default run, each guarded into one report line."""
    ttl = presence_ttl()
    plan = [
        ("metrics", lambda: step_metrics()),
        ("cors", lambda: step_cors()),
        ("config", lambda: step_config(grafana_off=grafana_profile_off())),
        ("presence", lambda: step_presence(ttl=ttl)),
        ("revision", lambda: step_revision()),
        ("dist", lambda: step_dist()),
        # A parity claim is only made by the mode that compared: a default run says so.
        ("parity", lambda: _raise_unavailable("the stack is not up here")),
    ]
    return [guarded(name, action) for name, action in plan]


def _raise_unavailable(reason):
    raise Unavailable(reason)


def guarded(name, action):
    """Run one step: `("OK"|"FAIL"|"SKIP", name, detail)` - never an escaping exception.

    A programming error in one step is a failure of that step, not of the run: the other nine
    still report, because an acceptance tool that dies on its first bug tells the owner nothing.
    """
    try:
        return "OK", name, action() or ""
    except Unavailable as exc:
        return "SKIP", name, str(exc)
    except Failed as exc:
        return "FAIL", name, str(exc)
    except Exception as exc:  # noqa: BLE001 - one step must not take the run down
        return "FAIL", name, "%s: %s" % (type(exc).__name__, exc)


def report(results, stream=None):
    """Print one line per step and return the contract's exit code."""
    stream = sys.stdout if stream is None else stream
    failed = skipped = 0
    for status, name, detail in results:
        line = status + " " + name + ((": " + detail) if detail else "")
        print(line, file=stream)
        if status == "FAIL":
            failed += 1
        elif status == "SKIP":
            skipped += 1
    print("stack-accept: %d ok, %d failed, %d not checked (не проверено)" % (
        len(results) - failed - skipped, failed, skipped), file=stream)
    return 1 if failed else (2 if skipped else 0)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="stack-accept.py",
        description="End-to-end acceptance of the harness stack (harness-in-vm R14).")
    parser.add_argument("--probe-ingest", action="store_true",
                        help="R14.2: a second bare serve.py and the four ingest negatives")
    parser.add_argument("--probe-dead-prometheus", action="store_true",
                        help="R14.3: /api/otel/query is 502 and /health 200 with a dead "
                             "Prometheus")
    parser.add_argument("--probe-stale-presence", action="store_true",
                        help="R14.4: a snapshot older than the TTL reads confirmed: false")
    parser.add_argument("--parity", nargs=2, metavar=("STATE", "ABSOLUTE-NOW"),
                        help="R13.2: compare the host dump with the in-container one for STATE at "
                             "the given absolute instant")
    args = parser.parse_args(argv)

    if args.probe_ingest:
        return report([guarded("probe-ingest", probe_ingest)])
    if args.probe_dead_prometheus:
        return report([guarded("probe-dead-prometheus", probe_dead_prometheus)])
    if args.probe_stale_presence:
        return report([guarded("probe-stale-presence", probe_stale_presence)])
    if args.parity:
        state, now = args.parity
        return report([guarded("parity", lambda: step_parity(state, now))])
    return report(host_steps())


if __name__ == "__main__":
    sys.exit(main())
