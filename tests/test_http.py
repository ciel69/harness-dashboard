#!/usr/bin/env python3
"""Owner test for the HTTP layer (W4b).

    py -3 tests/test_http.py

The real server, in a thread, on a port the OS picked (`("127.0.0.1", 0)`), over
the committed fixture. Nothing is mocked: every request below goes over a
socket, because a route that is never talked to over a socket is not a HTTP
contract.

Five behaviours, one owner test each:

1. `GET /` is the page: 200 and HTML;
2. `GET /api/state` is **404** - the REST snapshot is deleted, every page reads
   blocks over `/api/live`, and the 404's route list no longer names it;
3. `GET /health` is 200 and JSON;
4. `POST /api/eval-run` with runs closed is 403 and starts nothing - the runner
   on the context is a recorder, so "nothing" is observable;
5. none of the above writes to the fixture: the tree is hashed before and after.

`views/volatile.py`'s path grammar is still exercised here (`present` against
`replace_path`): the block revision masks through the same table.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""
from __future__ import annotations

import copy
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

    def test_a_second_server_is_refused_the_port(self):
        """One port, one server: a second bind raises instead of sharing.

        Measured 01.12.2026: seven stale `serve.py` processes had each bound
        8787 successfully, because Python's `allow_reuse_address` is
        `SO_REUSEADDR` and Windows reads that flag as "another process may bind
        this port too". The kernel then split incoming connections between them,
        and a request that landed on a stale process got an empty reply while
        the dashboard itself was healthy - the owner saw a page that never
        loaded. `SO_EXCLUSIVEADDRUSE` (Windows) and the POSIX default both make
        the second bind fail, which is the behaviour this test pins.
        """
        with self.assertRaises(OSError) as caught:
            second = web.make_server("127.0.0.1", self.port, self.context)
            second.server_close()
        self.assertIn(caught.exception.errno, (98, 48, 10048), caught.exception)

    # -- 2. the deleted snapshot -------------------------------------------- #

    def test_state_route_is_gone(self):
        """`GET /api/state` is 404, and the route list does not name it.

        Live-dashboard 18 deleted the REST snapshot: every page subscribes to
        blocks over `/api/live`, so the route, its handler and its revision are
        gone. The 404 lists the routes that do exist, which is what a client
        still pointed at the old path reads instead of a stale document.
        """
        status, headers, body = self.get("/api/state")
        self.assertEqual(status, 404)
        self.assertTrue(headers["content-type"].startswith("application/json"), headers)
        error = json.loads(body)
        self.assertIn("not found", error["error"])
        self.assertNotIn("/api/state", error["routes"])
        self.assertIn("/api/live", error["routes"])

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
                        "presence": {"thresholdMinutes": 10,
                                     "rows": [{"ageMinutes": 3, "active": True,
                                               "liveness": "live"}],
                                     "matrix": [{"sessions": 1, "live": 1}]},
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

    def test_the_presence_clock_paths_are_masked_and_liveness_is_kept(self):
        """`agents-live` 7.4: `ageMinutes`, `active` and `matrix[].live` are masked.

        All three move on the clock alone - the age is "now minus `last_event_at`",
        `active` is that age at the threshold, `live` counts the active rows - so
        the hash must not read them (`views.volatile.HASH_MASKS`). `liveness` is
        the journal's own fact and stays in the revision.
        """
        from harness.views import volatile

        state = {"summary": {"presence": {
            "thresholdMinutes": 10,
            "rows": [{"agent": "backend", "ageMinutes": 3, "active": True,
                      "liveness": "live"}],
            "matrix": [{"agent": "backend", "repo": "harness-dashboard",
                        "sessions": 1, "live": 1}]}}}
        masked = volatile.mask_for_hash(state)["summary"]["presence"]
        self.assertEqual(masked["rows"][0]["ageMinutes"], volatile.PLACEHOLDER)
        self.assertEqual(masked["rows"][0]["active"], volatile.PLACEHOLDER)
        self.assertEqual(masked["matrix"][0]["live"], volatile.PLACEHOLDER)
        self.assertEqual(masked["rows"][0]["liveness"], "live")
        self.assertEqual(masked["thresholdMinutes"], 10)

    def test_the_specs_in_flight_clock_paths_are_masked_by_their_own_group(self):
        """`sif-block` 8: three paths in `VOLATILE`, four in `HASH_MASKS`.

        The idle group is derived from `mtime` and cannot be reproduced by a
        fixture, so the golden masks it; the worker/stuck group is computed from
        `dispatches.started_at`, which the journal keeps, so the golden pins it
        and only the revision masks it. Every path is asserted on its own group,
        so a path that migrated would fail here instead of quietly moving the
        golden - and `worker.others` is one of them because it is the same
        count over live rows as `stuck.count`, flipping at its own clock cut.
        """
        from harness.views import volatile

        state = {"summary": {"specsInFlight": {"cards": [{
            "repo": "harness-dashboard",
            "spec": "sif-block",
            "lastEventAt": "2026-11-30T09:12:00Z",
            "idle": {"minutes": 41, "idle": True},
            "worker": {"agent": "backend", "minutes": 7, "others": 1},
            "stuck": {"count": 1, "oldestMinutes": 421},
            "verdicts": {"gate": None, "converge": None},
        }]}}}
        # The idle age and the flag that reads the same age: `VOLATILE`.
        from_mtime = {
            "summary.specsInFlight.cards[].lastEventAt": "lastEventAt",
            "summary.specsInFlight.cards[].idle.minutes": "idle.minutes",
            "summary.specsInFlight.cards[].idle.idle": "idle.idle",
        }
        # Counted from the journal's own stamps: the golden keeps them.
        from_journal = {
            "summary.specsInFlight.cards[].worker.minutes": "worker.minutes",
            "summary.specsInFlight.cards[].worker.others": "worker.others",
            "summary.specsInFlight.cards[].stuck.count": "stuck.count",
            "summary.specsInFlight.cards[].stuck.oldestMinutes": "stuck.oldestMinutes",
        }

        def card_of(document):
            return document["summary"]["specsInFlight"]["cards"][0]

        def value_of(document, accessor):
            current = card_of(document)
            for key in accessor.split("."):
                current = current[key]
            return current

        normalised = volatile.normalize(state)
        hashed = volatile.mask_for_hash(state)

        for path, accessor in from_mtime.items():
            with self.subTest(path=path, group="VOLATILE"):
                self.assertIn(path, volatile.VOLATILE)
                self.assertEqual(value_of(normalised, accessor),
                                 volatile.PLACEHOLDER)
                self.assertEqual(value_of(hashed, accessor), volatile.PLACEHOLDER)
        for path, accessor in from_journal.items():
            with self.subTest(path=path, group="HASH_MASKS"):
                self.assertIn(path, volatile.HASH_MASKS)
                # The golden keeps the value: `normalize` leaves it alone ...
                self.assertEqual(value_of(normalised, accessor),
                                 value_of(state, accessor))
                # ... and the revision never reads it.
                self.assertEqual(value_of(hashed, accessor), volatile.PLACEHOLDER)
        # A card that lost its verdicts would make every mask above a no-op.
        self.assertEqual(card_of(normalised)["verdicts"], {"gate": None, "converge": None})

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
            self.get("/api/state")
            request(self.port, "POST", "/api/eval-run", {"Content-Type": "application/json"},
                    json.dumps({"mode": "control"}))
            after = hash_tree(STATE_DIR)
        self.assertEqual(sorted(before), sorted(after), "a request created or removed a file")
        changed = sorted(name for name in before if before[name] != after[name])
        self.assertEqual(changed, [], "requests modified: %s" % changed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
