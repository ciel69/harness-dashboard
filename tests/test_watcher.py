#!/usr/bin/env python3
"""Owner test for "a source change reaches the page" (live-dashboard 19).

    py -3 tests/test_watcher.py

This file used to own `realtime/watcher.py`, the fingerprint that told the SSE
stream a file had changed. The watcher was deleted by task 19 and the block
engine (`blocks/reads.py` fingerprints, `blocks/scheduler.py` polls) does that job
now, so the behaviour it protected is asserted where it actually happens: over a
real `/api/live` socket, against a real `BlockRuntime` with the real registry over
a copy of `tests/fixtures/state-dir`.

1. appending a row to a watched source produces a new `block` frame for the block
   that reads it, with a higher revision and the file's new content;
2. an engine whose sources did not move frames nothing: an idle socket receives no
   block frame at all (the "wake-up that is not a change" the watcher's revision
   used to suppress).

`rules.list` is the block under test: `needs=("rules",)` and `clock="none"`, so a
rules row is the one source write that moves it and no clock bucket can. The
fixture is copied to a temp dir; `tests/fixtures/` is never written.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import _live_support as live  # noqa: E402
from harness.app import server as web  # noqa: E402
from harness.app.blocks.runtime import BlockRuntime  # noqa: E402
from harness.config import resolve_paths  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "state-dir"
BLOCK = "rules.list"
ROW = {"id": "sse-is-gone", "title": "The SSE channel is deleted",
       "status": "active", "metric": "violations:none",
       "text": "A job frame travels over /api/live; /api/events answers 404.",
       "thresholds": {"max": 0}, "adoptedAt": "2026-11-27", "evidence": "task 19"}


class SourceChangeTests(unittest.TestCase):
    """One fixture copy, one real runtime, one real server per test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="live-watcher-")
        self.addCleanup(self.tmp.cleanup)
        self.state_dir = os.path.join(self.tmp.name, "state-dir")
        shutil.copytree(str(FIXTURE), self.state_dir)
        self.paths = resolve_paths(self.state_dir,
                                   os.path.join(self.state_dir, "harness-evals.jsonl"),
                                   None)
        self.runtime = BlockRuntime(self.paths)
        self.runtime.start()
        self.addCleanup(self.runtime.stop)
        context = web.context_for(self.paths, blocks=self.runtime, build_root=str(ROOT))
        self.server, self.port, self.stop = live.serve(context)
        self.addCleanup(self.stop)
        self.sock = live.Socket(self.port)
        self.addCleanup(self.sock.close)
        self.sock.message()                                   # hello
        self.sock.send({"op": "subscribe", "blocks": [{"id": BLOCK}]})

    def append_rule(self):
        """One distinct row in the rules source, appended the way the producer does."""
        with open(self.paths["rules"], "a", encoding="utf-8") as handle:
            handle.write(json.dumps(ROW) + "\n")

    # -- 1. a source write becomes a frame ---------------------------------- #

    def test_appending_a_rule_produces_a_new_block_frame(self):
        """The socket sees the block again, with a higher revision and the new row."""
        first = self.sock.wait_for("block", BLOCK, timeout=30.0)
        self.assertGreaterEqual(first["revision"], 0)
        self.append_rule()
        second = self.sock.wait_for("block", BLOCK, timeout=30.0)
        self.assertNotEqual(second["revision"], first["revision"],
                            "the revision did not move for a changed source")
        self.assertEqual(second["block"], BLOCK)
        ids = [row.get("id") for row in second["data"]["rules"]]
        self.assertIn(ROW["id"], ids, "the frame does not carry the row that moved it")

    # -- 2. no change, no frame --------------------------------------------- #

    def test_an_idle_socket_receives_no_block_frame(self):
        """Nothing was written: the engine wakes nobody (requirement 2.4's successor)."""
        self.sock.wait_for("block", BLOCK, timeout=30.0)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            try:
                message = self.sock.message(timeout=max(0.05, deadline - time.monotonic()))
            except socket.timeout:
                continue
            self.assertNotEqual(message.get("type"), "block",
                                "an unchanged engine framed a block")
        self.assertEqual(self.runtime.hub.count(), 1, "the idle socket lost its session")


if __name__ == "__main__":
    unittest.main(verbosity=2)
