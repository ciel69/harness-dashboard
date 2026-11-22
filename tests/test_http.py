#!/usr/bin/env python3
"""Owner test for the HTTP layer (W4b).

    py -3 tests/test_http.py

The real server, in a thread, on a port the OS picked (`("127.0.0.1", 0)`), over
the committed fixture. Nothing is mocked: every request below goes over a
socket, because a route that is never talked to over a socket is not a HTTP
contract.

Six behaviours, one owner test each:

1. `GET /` is the page: 200 and HTML;
2. `GET /api/state` is 200, JSON, and its `ETag` is the payload's own `revision`;
3. `If-None-Match` with that tag is **304** with an empty body and the same tag;
   a different tag is 200 with the payload again;
4. `GET /health` is 200 and JSON;
5. `POST /api/eval-run` with runs closed is 403 and starts nothing - the runner
   on the context is a recorder, so "nothing" is observable;
6. none of the above writes to the fixture: the tree is hashed before and after.

One more test pins that the `ETag` is content and not noise: two payloads built
from the same fixture have the same `revision`, so the header cannot flap. That
is what the mask in `views/volatile.py` and `app/payload.py` exists for, and
this test is the guard on it.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
import socket
import sys
import threading
import unittest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE_DIR = os.path.join(HERE, "fixtures", "state-dir")
EVALS = os.path.join(STATE_DIR, "harness-evals.jsonl")

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.app import cli, server as web  # noqa: E402
from harness.app.payload import build_payload  # noqa: E402
from harness.config import resolve_paths  # noqa: E402

# The fixture is stamped for a request, exactly as the parity test stamps it: a
# committed `orca-orch.json` carries no absolute repository path, and the payload
# reads one. `stamped_fixture` restores the file bytes even when a test raises.
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import test_state_parity as parity  # noqa: E402


def request(port, method, path, headers=None, body=b""):
    """(status, headers, body) for one request over a fresh loopback socket.

    A raw socket rather than `urllib`, because the thing under test includes the
    headers `http.server` actually emits - a library that normalises or caches
    would hide the bytes the contract is about. Header names are lower-cased.
    """
    if isinstance(body, str):
        body = body.encode("utf-8")
    head = ["%s %s HTTP/1.1" % (method, path), "Host: 127.0.0.1:%d" % port,
            "Connection: close"]
    for name, value in (headers or {}).items():
        head.append("%s: %s" % (name, value))
    if body:
        head.append("Content-Length: %d" % len(body))
    raw = ("\r\n".join(head) + "\r\n\r\n").encode("latin-1") + body
    with socket.create_connection(("127.0.0.1", port), timeout=30) as sock:
        sock.sendall(raw)
        chunks = []
        while True:
            piece = sock.recv(65536)
            if not piece:
                break
            chunks.append(piece)
    head_bytes, _, payload = b"".join(chunks).partition(b"\r\n\r\n")
    lines = head_bytes.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1])
    found = {}
    for line in lines[1:]:
        if ":" in line:
            name, _, value = line.partition(":")
            found[name.strip().lower()] = value.strip()
    return status, found, payload


class Recorder:
    """A stand-in for `EvalJobs` that records instead of spawning.

    `POST /api/eval-run` must never reach a real process in a test - spawning a
    worker is expensive and writes to the harness - so the context gets this and
    the absence of a call is the assertion.
    """

    def __init__(self):
        self.started = []

    def start(self, argv, timeout, meta):
        self.started.append((argv, timeout, meta))
        return {"id": "recording", "argv": argv}

    def get(self, job_id):
        return None

    def cancel(self, job_id):
        return None


def hash_tree(root):
    """{relative path: sha256} for every file under `root`."""
    digests = {}
    for directory, _, names in os.walk(root):
        for name in sorted(names):
            path = os.path.join(directory, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            digest = hashlib.sha256()
            with open(path, "rb") as handle:
                for block in iter(lambda: handle.read(65536), b""):
                    digest.update(block)
            digests[rel] = digest.hexdigest()
    return digests


class HttpTests(unittest.TestCase):
    """One server for the class; every test opens its own socket."""

    @classmethod
    def setUpClass(cls):
        cls.recorder = Recorder()
        paths = resolve_paths(STATE_DIR, EVALS)
        cls.context = cli.server_context(paths, "127.0.0.1", False)
        cls.context.evals = cls.recorder
        cls.server = web.make_server("127.0.0.1", 0, cls.context)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=10)

    def get(self, path, headers=None):
        return request(self.port, "GET", path, headers)

    # -- 1. the page -------------------------------------------------------- #

    def test_index_is_html(self):
        """`GET /` answers 200 and an HTML content type."""
        with parity.stamped_fixture():
            status, headers, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("text/html"), headers)
        self.assertIn(b"<", body)

    # -- 2. the payload and its tag ----------------------------------------- #

    def test_state_carries_its_own_revision_as_etag(self):
        """`GET /api/state` is 200 JSON and names its `revision` in `ETag`."""
        with parity.stamped_fixture():
            status, headers, body = self.get("/api/state")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("application/json"), headers)
        payload = json.loads(body)
        self.assertIn("revision", payload)
        self.assertEqual(headers["etag"], 'W/"%s"' % payload["revision"],
                         "the ETag must be the payload's own revision, weakly tagged")

    # -- 3. the conditional request ----------------------------------------- #

    def test_if_none_match_answers_304_and_a_new_tag_answers_200(self):
        """A matching tag is a 304 with no body; another tag is a 200."""
        with parity.stamped_fixture():
            _status, headers, _body = self.get("/api/state")
            etag = headers["etag"]
            status, cached, body = self.get("/api/state", {"If-None-Match": etag})
            self.assertEqual(status, 304, "a matching If-None-Match must be 304")
            self.assertEqual(body, b"", "a 304 must not carry a body")
            self.assertEqual(cached.get("etag"), etag, "a 304 keeps the same ETag")
            # And the same tag printed without its quotes, as a client that read
            # the header value rather than copied it would send it.
            status, cached, body = self.get("/api/state",
                                            {"If-None-Match": etag.strip('"')})
            self.assertEqual(status, 304, "an unquoted tag names the same entity")
            status, _headers, body = self.get("/api/state", {"If-None-Match": '"0"'})
            self.assertEqual(status, 200, "a different tag must ask for the payload")
            self.assertTrue(body, "the 200 carries the payload again")

    def test_a_narrowed_masked_answer_offers_no_validator(self):
        """An answer carrying a hash-masked value cannot be validated at all.

        `views.volatile.HASH_MASKS` names values that move without the data
        moving. A panel that asks for such a block by name is asking to watch it,
        so a 304 would freeze exactly what it came for. A block with nothing
        masked in it keeps its weak tag and its 304.
        """
        from harness.views import volatile

        for path in ("?sections=summary.logs", "?sections=logs",
                     "?sections=summary", "?sections=summary.sync",
                     "?sections=ledger", "?sections=tasks"):
            with parity.stamped_fixture():
                status, headers, _body = self.get("/api/state" + path)
            self.assertEqual(status, 200, path)
            self.assertIsNone(headers.get("etag"),
                              "%s must not offer a validator" % path)
        with parity.stamped_fixture():
            status, still, _body = self.get("/api/state?sections=rules")
            self.assertEqual(status, 200)
            tag = still.get("etag")
            self.assertTrue(tag, "a section with nothing masked keeps its validator")
            status, _headers, body = self.get("/api/state?sections=rules",
                                              {"If-None-Match": tag})
            self.assertEqual(status, 304, "and still answers 304")

    def test_present_agrees_with_replace_path(self):
        """`present` asks `_replace`'s question without writing: same answers.

        The one declared difference is an empty block under a `*` spec: `_replace`
        replaces values, so it replaces nothing there, while `present` says the
        block exists - which is what the handler needs (an empty tail today is a
        tail that grows tomorrow).
        """
        from harness.views import volatile

        state = {
            "summary": {"logs": {"errors": 3, "classes": [{"count": 1}]},
                        "sync": {"lagSeconds": 1.5, "tasks": 9},
                        "sessions": {"detail": {"items": [{"liveness_age_minutes": 2}]}},
                        "empty": {"logs": {}}},
            "ledger": [{"key": "a", "claim": {"minutesSinceStart": 3}},
                       {"key": "b"}],
        }
        specs = list(volatile.VOLATILE) + list(volatile.HASH_MASKS)
        for spec in specs:
            steps = volatile.parse_path(spec)
            replaced = volatile.replace_path(copy.deepcopy(state), steps)
            self.assertEqual(volatile.present(state, spec), replaced > 0,
                             "present and replace_path disagree about %s" % spec)
        # the declared difference, and the grammar branches behind it
        self.assertTrue(volatile.present({"summary": {"empty": {"logs": {}}}},
                                         "summary.empty.logs.*"))
        self.assertFalse(volatile.present({"summary": {"empty": {}}},
                                          "summary.empty.logs.*"))
        self.assertFalse(volatile.present({"summary": {}}, "summary.empty.logs.x"))
        self.assertTrue(volatile.present(
            {"summary": {"sessions": {"detail": {"items": [{"a": 1}, {"b": 2}]}}}},
            "summary.sessions.detail.items[].b"))

    # -- 4. health ---------------------------------------------------------- #

    def test_health_is_json(self):
        """`GET /health` is 200, JSON, and counts the fixture's rows."""
        status, headers, body = self.get("/health")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("application/json"), headers)
        health = json.loads(body)
        self.assertIs(health["ok"], True)
        self.assertEqual(health["rows"], 6, "the fixture has six ledger rows")

    # -- 5. runs are closed ------------------------------------------------- #

    def test_run_is_refused_and_starts_nothing(self):
        """`POST /api/eval-run` with runs closed is 403 and reaches no runner."""
        before = list(self.recorder.started)
        status, headers, body = request(self.port, "POST", "/api/eval-run",
                                       {"Content-Type": "application/json"},
                                       json.dumps({"mode": "control"}))
        self.assertEqual(status, 403)
        self.assertTrue(headers["content-type"].startswith("application/json"), headers)
        self.assertIn("disabled", json.loads(body)["error"])
        self.assertEqual(self.recorder.started, before,
                         "a refused run must not reach the runner")

    # -- 6. nothing writes -------------------------------------------------- #

    def test_no_request_touches_the_fixture(self):
        """Every route above leaves the fixture tree byte-identical."""
        with parity.stamped_fixture():
            before = hash_tree(STATE_DIR)
            self.get("/")
            self.get("/health")
            _status, headers, _body = self.get("/api/state")
            self.get("/api/state", {"If-None-Match": headers["etag"]})
            request(self.port, "POST", "/api/eval-run", {"Content-Type": "application/json"},
                    json.dumps({"mode": "control"}))
            after = hash_tree(STATE_DIR)
        self.assertEqual(sorted(before), sorted(after), "a request created or removed a file")
        changed = sorted(name for name in before if before[name] != after[name])
        self.assertEqual(changed, [], "requests modified: %s" % changed)


class EtagIsContentTests(unittest.TestCase):
    """The tag is a content hash, so two builds of the same fixture agree."""

    def test_two_builds_of_the_same_fixture_share_a_revision(self):
        """Two payloads from one fixture print one `revision`.

        This is the property that keeps `ETag` from flapping: the payload carries
        a request clock (`generatedAt`, `summary.generatedAt`), the journal's
        `lagSeconds` and a per-row `claim.minutesSinceStart`, and a revision that
        took any of them in would differ on every request - no client could ever
        be answered 304.
        """
        paths = resolve_paths(STATE_DIR, EVALS)
        first_ctx = web.context_for(paths, allow_run=False)
        second_ctx = web.context_for(paths, allow_run=False,
                                     now=first_ctx.clock() + dt.timedelta(seconds=1))
        with parity.stamped_fixture():
            first = build_payload(first_ctx).get("revision")
            second = build_payload(second_ctx).get("revision")
        self.assertIsInstance(first, int)
        self.assertNotEqual(first, 0, "no revision was computed at all")
        self.assertEqual(first, second,
                         "the revision moved although the fixture did not")

    def test_clock_derived_fields_never_move_the_revision(self):
        """realtime-4: the sync block and the drill-down age are in the payload,
        not in the revision.

        On a live server the journal lag, the stall state, the running-dispatch
        count and each session's liveness age are recomputed from the request
        clock, so three requests a minute apart printed three revisions and
        `If-None-Match` could never match. The fixture cannot show it (it has no
        `time_updated` to age and no dispatch past its budget), so the fields are
        built here: the same document with those clock values changed must hash
        to one number, while a real content change beside them must move it.
        """
        from harness.app.payload import _hashed
        from harness.app.service import revision_of
        from harness.views.volatile import HASH_MASKS

        def payload(stall, age, tasks):
            return {
                "revision": 0,
                "generatedAt": "2026-11-22T21:00:00Z",
                "summary": {
                    "generatedAt": "2026-11-22T21:00:00Z",
                    "sync": {"lagSeconds": 12.5, "stallMinutes": stall,
                             "runningDispatches": 2, "runningKeys": ["rt-4"],
                             "stalledKeys": ["rt-4"], "state": "stale",
                             "lastEventAt": "2026-11-22T20:59:00Z", "tasks": tasks},
                    "sessions": {"detail": {"items": [
                        {"id": "opencode:a", "liveness_age_minutes": age}]}},
                },
                "ledger": [{"key": "rt-4", "claim": {"minutesSinceStart": 41.2}}],
            }

        early = payload(48, 0.31, 379)
        late = payload(61, 3.6, 379)          # a minute later: the clocks moved,
        moved = payload(61, 3.6, 380)         # a row arrived: the content moved
        self.assertNotEqual(revision_of(_hashed(early), None),
                            revision_of(_hashed(moved), None),
                            "a changed row must move the revision")
        self.assertEqual(revision_of(_hashed(early), None),
                         revision_of(_hashed(late), None),
                         "a clock-only change must not move the revision")
        # The mask is not vacuous: the fields it names are really in the
        # document, so a payload that dropped one would be a payload it misses.
        masked = _hashed(payload(48, 0.31, 379))
        sync = masked["summary"]["sync"]
        for name in ("lagSeconds", "stallMinutes", "runningDispatches",
                     "runningKeys", "stalledKeys", "state"):
            self.assertEqual(sync[name], "<volatile>", "%s was not masked" % name)
        self.assertEqual(masked["summary"]["sessions"]["detail"]["items"][0]
                         ["liveness_age_minutes"], "<volatile>")
        self.assertEqual(masked["ledger"][0]["claim"]["minutesSinceStart"], "<volatile>")
        # ...and the block's content beside those clocks is still in the hash.
        self.assertEqual(sync["lastEventAt"], "2026-11-22T20:59:00Z")
        self.assertEqual(sync["tasks"], 379)
        self.assertTrue(HASH_MASKS, "the hash mask table is empty")

    def test_a_growing_log_tail_never_moves_the_revision(self):
        """realtime-4: `summary.logs` is a tail, not state.

        On the live board two requests a second apart differed in 513 paths, all
        of them under `summary.logs`: the block counts lines in runtime log files
        that unrelated processes append to while an agent works. A revision that
        read them never matched an `If-None-Match`, so the `304` path was dead for
        as long as the machine was busy - which is exactly when the dashboard is
        open. The block is masked; content beside it still moves the number.
        """
        from harness.app.payload import _hashed
        from harness.app.service import revision_of

        def payload(errors, classed, scoped):
            return {
                "revision": 0,
                "generatedAt": "2026-11-22T21:00:00Z",
                "summary": {
                    "generatedAt": "2026-11-22T21:00:00Z",
                    "logs": {
                        "errors": errors,
                        "classes": [{"name": "mcp", "count": classed}],
                        "scopes": {"*": {"30d": {"count": scoped}}},
                    },
                },
                "ledger": [{"key": "rt-4"}],
            }

        first = payload(55618, 55314, 5637)
        tail = payload(55622, 55318, 5639)      # a second later: the tail grew
        self.assertEqual(revision_of(_hashed(first), None),
                         revision_of(_hashed(tail), None),
                         "a growing log tail must not move the revision")
        masked = _hashed(first)["summary"]["logs"]
        self.assertEqual(masked["errors"], "<volatile>", "errors was not masked")
        self.assertEqual(masked["classes"], "<volatile>", "classes was not masked")
        # ...and the mask is not vacuous: real content beside it still moves it.
        moved = payload(55622, 55318, 5639)
        moved["ledger"] = [{"key": "rt-4"}, {"key": "rt-5"}]
        self.assertNotEqual(revision_of(_hashed(first), None),
                            revision_of(_hashed(moved), None),
                            "a new row must still move the revision")

    def test_the_revision_holds_across_two_real_requests(self):
        """Two `GET /api/state` answers carry one `ETag`, so a 304 is reachable.

        The payload has two clocks in it on purpose (the request stamp and the
        journal's lag), so this asserts the contract a browser relies on: ask
        twice, get one number - and the second answer is the 304.
        """
        paths = resolve_paths(STATE_DIR, EVALS)
        server = web.make_server("127.0.0.1", 0, web.context_for(paths, allow_run=False))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with parity.stamped_fixture():
                _status, first, _body = request(port, "GET", "/api/state")
                status, second, body = request(port, "GET", "/api/state",
                                               {"If-None-Match": first["etag"]})
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)
        self.assertEqual(first["etag"], second["etag"],
                         "the ETag changed between two requests to one fixture")
        self.assertEqual(status, 304, "the second answer must be the 304")
        self.assertEqual(body, b"", "a 304 carries no body")


if __name__ == "__main__":
    unittest.main(verbosity=2)
