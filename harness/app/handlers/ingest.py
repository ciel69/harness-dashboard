"""`/api/ingest/*` - the one channel a host process uses to write the journal.

The host (VM) may not open `harness.db` any more (`harness-in-vm` R6.1): the
file belongs to the `harness` process, and everything that writes it arrives
here. Three routes, one header, one token:

* `POST /api/ingest/presence` - a snapshot of the live terminals; `202` with the
  number accepted, `409 {"stale": true}` for a snapshot not newer than the last
  accepted one (a stale snapshot is not history, the next tick replaces it);
* `POST /api/ingest/events` - a batch of at most 500 journal events, idempotent
  on the sender's own `id` (`events.external_id`), answering
  `202 {"accepted", "duplicate", "cursor"}`; a batch is history, so it is never
  dropped as stale;
* `GET /api/ingest/queries/sessions?dispatchId=…` - the one journal read the
  watchdog keeps (`{"sessions": [{"dispatchId", "turns", "tokens"}]}`).

**The eight checks, in this order** (design, «Команда ingest» - the codes follow
from it): (1) ingest configured? no -> `404`; (2) method and `Content-Length` ->
`411` / `405` with `Allow`; (3) body limit -> `413` before a byte is read;
(4) token -> `401`; (5) JSON and shape -> `400`; (6) database -> `503`;
(7) semantics (`409` only for presence); (8) write. `500` is never an answer:
the sender must tell "retry later" from "my request is bad".

Configuration is `ctx.ingest` (`ServerContext.ingest`), never `os.environ` read
inside a request: a second server in the same process - `stack-accept.py
--probe-ingest` starts one with another token - must not share the first's
secret. The token is compared with `hmac.compare_digest`, `401` names no
reason, and the value never reaches a log, a frame or a response body.

Read-only by construction in the scanner's sense (`open()` is never called
here): the one write connection belongs to `journal_writer/schema.py`, the
module `tests/test_readonly.py` names; this module spells no column.
"""
from __future__ import annotations

import datetime as dt
import hmac
import json
import sqlite3
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from harness.journal_writer import ingest_rows as journal_rows
from harness.journal_writer import schema as journal_schema
from harness.journal_writer.paths import Unavailable
from harness.sources import journal as journal_source

# The three routes this module owns, in the order `ROUTES` lists them.
PRESENCE_ROUTE = "/api/ingest/presence"
EVENTS_ROUTE = "/api/ingest/events"
SESSIONS_ROUTE = "/api/ingest/queries/sessions"
ROUTES = (PRESENCE_ROUTE, EVENTS_ROUTE, SESSIONS_ROUTE)

# The one header the token travels in, and the batch ceiling (R4.2).
TOKEN_HEADER = "X-Harness-Token"
MAX_EVENTS = 500

# The sender's own name: short, and safe to print in a report line.
SOURCE_LIMIT = 64
SOURCE_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")

# The one shape of "the store cannot be read or written" (R4.8).
STORE_UNAVAILABLE = "store unavailable"

# The ingest's defaults; `app/cli.py:ingest_config` reads the container's
# overrides and builds one `IngestConfig`. The token's environment name is read
# there, not here: a handler that looked at `os.environ` would share the first
# server's secret with a second one in the same process.
DEFAULT_MAX_BODY_BYTES = 262144
DEFAULT_PRESENCE_TTL_SECONDS = 900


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


def handles(route):
    """True for the three ingest routes; the router asks before `otel_handler`."""
    return route in ROUTES


def _method_of(route):
    """The one method `route` accepts - what a `405` names in `Allow`."""
    return "GET" if route == SESSIONS_ROUTE else "POST"


def handle(request, ctx, route, method="GET"):
    """Answer one ingest route: the eight checks, then the write (design)."""
    config = getattr(ctx, "ingest", None)
    # (1) ingest configured? An empty token means the process was started
    # without a secret, and all three routes are 404 - including the read.
    if config is None or not getattr(config, "token", ""):
        request.send_json(404, {"error": "ingest is off"})
        return

    # (2) method, then `Content-Length`. A route whose method is wrong names
    # the method it does accept before anything else is judged.
    allowed = _method_of(route)
    if method != allowed:
        request.send_json(405, {"error": "method not allowed"},
                          headers={"Allow": allowed})
        return
    length = 0
    if allowed == "POST":
        length = _content_length(request)
        if length is None:
            request.send_json(411, {"error": "Content-Length required"})
            return
        # (3) the limit is judged on the header, before a byte is read, and the
        # connection is closed so the body is never drained (R4.7).
        if length > int(getattr(config, "max_body_bytes", 0) or 0):
            request.close_connection = True
            request.send_json(413, {"error": "body too large"})
            return

    # (4) the token: constant-time, and silent about which half failed.
    if not _token_ok(request, config):
        request.send_json(401, {"error": "unauthorized"})
        return

    # (5) the body and its shape.
    payload = {}
    if allowed == "POST":
        payload, problem = _body(request)
        if problem:
            request.send_json(400, {"error": problem})
            return
        shape, problem = (_presence_shape(payload) if route == PRESENCE_ROUTE
                          else _events_shape(payload))
        if problem:
            request.send_json(400, {"error": problem})
            return
        payload = shape

    if route == SESSIONS_ROUTE:
        _answer_sessions(request, config, route)
        return

    db_path = getattr(config, "db_path", "") or ""
    if not db_path:
        request.send_json(503, {"error": STORE_UNAVAILABLE})
        return
    # (6) the database: a store that cannot be opened is "retry later".
    try:
        conn = journal_schema.open_writer(db_path)
    except Unavailable:
        request.send_json(503, {"error": STORE_UNAVAILABLE})
        return
    try:
        if route == PRESENCE_ROUTE:
            _write_presence(request, conn, payload)
        else:
            _write_events(request, conn, payload)
    except (sqlite3.Error, OSError):
        request.send_json(503, {"error": STORE_UNAVAILABLE})
    finally:
        journal_schema.shutdown(conn)


# -- the checks ------------------------------------------------------------- #

def _content_length(request):
    """`Content-Length` as an int, or `None` when it is absent or not a number."""
    raw = request.headers.get("Content-Length")
    if raw is None:
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def _token_ok(request, config):
    """`hmac.compare_digest` over the header and the configured secret."""
    sent = request.headers.get(TOKEN_HEADER) or ""
    expected = getattr(config, "token", "") or ""
    return hmac.compare_digest(sent.encode("utf-8"), expected.encode("utf-8"))


def _body(request):
    """(dict, problem): the request's JSON object, or the sentence for a 400."""
    text, problem = request.read_body()
    if problem:
        return {}, problem
    if not text:
        return {}, "body is required"
    try:
        body = json.loads(text)
    except ValueError:
        return {}, "body is not JSON"
    if not isinstance(body, dict):
        return {}, "body is not a JSON object"
    return body, None


def _source_ok(value):
    """A sender name: a non-empty string of the documented alphabet, <= 64."""
    return (isinstance(value, str) and 0 < len(value) <= SOURCE_LIMIT
            and all(char in SOURCE_CHARS for char in value))


def _iso(value):
    """`value` as an aware UTC datetime, or `None` when it is not ISO-8601."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(dt.timezone.utc)


def _stamp(moment):
    """The journal's own stamp shape, so `MAX(received_at)` sorts as time."""
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _presence_shape(body):
    """(`{pushed_at, pushed_raw, source, terminals}`, None) or `({}, problem)`."""
    moment = _iso(body.get("pushedAt"))
    if moment is None:
        return {}, "pushedAt is not an ISO-8601 timestamp"
    source = body.get("source")
    if not _source_ok(source):
        return {}, "source is not a valid sender name"
    terminals = body.get("terminals")
    if not isinstance(terminals, list):
        return {}, "terminals is not a list"
    rows = []
    for terminal in terminals:
        if not isinstance(terminal, dict):
            return {}, "a terminal is not an object"
        handle = terminal.get("handle")
        title = terminal.get("title")
        if not isinstance(handle, str) or not handle:
            return {}, "handle is required"
        if not isinstance(title, str) or not title.strip():
            return {}, "title is required and must not be empty"
        status = terminal.get("status")
        if status is not None and not isinstance(status, str):
            return {}, "status is not a string"
        last_output = terminal.get("lastOutputAt")
        if last_output is not None and _iso(last_output) is None:
            return {}, "lastOutputAt is not an ISO-8601 timestamp"
        dispatch_id = terminal.get("dispatchId")
        if dispatch_id is not None and not isinstance(dispatch_id, str):
            return {}, "dispatchId is not a string"
        rows.append({"handle": handle, "title": title, "status": status,
                     "last_output_at": last_output,
                     "dispatch_id": dispatch_id or ""})
    return {"pushed_at": moment, "pushed_raw": body.get("pushedAt"),
            "source": source, "terminals": rows}, None


def _events_shape(body):
    """(`{events: [...]}`, None) or `({}, problem)`; the ceiling is 500."""
    source = body.get("source")
    if not _source_ok(source):
        return {}, "source is not a valid sender name"
    events = body.get("events")
    if not isinstance(events, list):
        return {}, "events is not a list"
    if len(events) > MAX_EVENTS:
        return {}, "more than %d events in one request" % MAX_EVENTS
    rows = []
    for event in events:
        if not isinstance(event, dict):
            return {}, "an event is not an object"
        event_id = event.get("id")
        kind = event.get("kind")
        if not isinstance(event_id, str) or not event_id:
            return {}, "event id is required"
        if not isinstance(kind, str) or not kind:
            return {}, "event kind is required"
        moment = _iso(event.get("at"))
        if moment is None:
            return {}, "event at is not an ISO-8601 timestamp"
        payload = event.get("payload")
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            return {}, "event payload is not an object"
        rows.append({"id": event_id, "kind": kind, "at": _stamp(moment),
                     "task_key": event.get("taskKey"),
                     "payload": json.dumps(payload, ensure_ascii=False, sort_keys=True)})
    return {"source": source, "events": rows}, None


# -- the two writes --------------------------------------------------------- #

def _write_presence(request, conn, payload):
    """(7) `pushedAt` strictly newer than the accepted one, else `409`; (8) write."""
    last = journal_rows.last_presence_at(conn)
    if last is not None and _stamp(payload["pushed_at"]) <= last:
        request.send_json(409, {"stale": True})
        return
    ids = journal_rows.dispatch_ids(conn)
    rows = []
    for terminal in payload["terminals"]:
        dispatch_id, known = journal_rows.resolve_dispatch(
            terminal["title"], terminal.get("dispatch_id"), ids)
        rows.append({"handle": terminal["handle"], "title": terminal["title"],
                     "status": terminal.get("status"),
                     "last_output_at": terminal.get("last_output_at"),
                     "dispatch_id": dispatch_id, "dispatch_known": known})
    accepted = journal_rows.write_presence(
        conn, payload["source"], _stamp(payload["pushed_at"]), rows)
    request.send_json(202, {"accepted": accepted, "pushedAt": payload["pushed_raw"]})


def _write_events(request, conn, payload):
    """(8) the idempotent insert; the cursor echoes the batch's last id (R4.2)."""
    accepted, duplicate = journal_rows.insert_events(conn, payload["events"])
    sent = payload["events"]
    request.send_json(202, {"accepted": accepted, "duplicate": duplicate,
                            "cursor": sent[-1]["id"] if sent else ""})


# -- the one read ----------------------------------------------------------- #

def _answer_sessions(request, config, route):
    """`GET /api/ingest/queries/sessions?dispatchId=…` -> the sessions rows.

    Read through `sources/journal.open_db` - the journal belongs to this
    process and is read `direct`, never snapshotted (R6.2). A missing or
    unreadable store is `503`: the caller then keeps its "judge by minutes only"
    behaviour instead of treating an empty answer as zero sessions (R6.8).
    """
    db_path = getattr(config, "db_path", "") or ""
    conn = journal_source.open_db(db_path) if db_path else None
    if conn is None:
        request.send_json(503, {"error": STORE_UNAVAILABLE})
        return
    wanted = (parse_qs(urlparse(request.path).query).get("dispatchId") or [""])[0]
    try:
        rows = journal_source.db_rows(
            conn,
            "SELECT dispatch_id, turns, tokens_in, tokens_out FROM sessions"
            + (" WHERE dispatch_id = ?" if wanted else ""),
            (wanted,) if wanted else ())
    except sqlite3.Error:
        request.send_json(503, {"error": STORE_UNAVAILABLE})
        return
    finally:
        conn.close()
    sessions = []
    for row in rows:
        tokens = (None if row["tokens_in"] is None and row["tokens_out"] is None
                  else int(row["tokens_in"] or 0) + int(row["tokens_out"] or 0))
        sessions.append({"dispatchId": row["dispatch_id"],
                         "turns": row["turns"], "tokens": tokens})
    request.send_json(200, {"sessions": sessions})
