#!/usr/bin/env python3
"""Owner test for the `job` envelope: `app/realtime/protocol.py`.

`.opencode/specs/live-dashboard/tasks.md` task 19, the surviving half of the
realtime protocol:

    py -3 tests/test_bus.py

Before task 19 this file owned two behaviours: the subscriber bus
(`realtime/bus.py`) and the envelope (`realtime/protocol.py`). The SSE notice
channel had one reader and it was deleted, so the bus went with it; the envelope
stayed, because `job` frames still travel over `/api/live`. What is left is the
one behaviour the module still owns, with its edge cases:

1. the shape - `v`, `type`, `revision`, `at`, `payload`, and the payload's keys
   for a terminal frame (`output_tail` present) and for `started` (absent);
2. the states - only `started`/`finished`/`cancelled`; anything else is a
   `ValueError`, not a frame with a state no client handles;
3. the size limit - measured on the serialized frame, `job_envelope` refuses a
   candidate over `MAX_BYTES` with `EnvelopeTooLarge`, and `job_frame` hands the
   same frame out unmeasured so the caller (`app/jobs.py`) can shrink its tail;
4. `wire()`/`size()` are the bytes a transport would carry: compact, UTF-8, no
   ASCII escaping;
5. the module imports no transport - it is a data shape, not a socket.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app.realtime import protocol  # noqa: E402

AT = "2026-11-23T10:00:00Z"


class ShapeTests(unittest.TestCase):
    """1. The frame's keys, terminal and started."""

    def test_a_terminal_frame_carries_the_contract_keys(self):
        message = protocol.job_envelope(42, "abc123", protocol.JOB_FINISHED, AT,
                                        exit_code=1, ok=False)
        self.assertEqual(list(message), ["v", "type", "revision", "at", "payload"])
        self.assertEqual(message["v"], protocol.PROTOCOL_VERSION)
        self.assertEqual(message["type"], "job")
        self.assertEqual(message["revision"], 42)
        self.assertEqual(message["at"], AT)
        self.assertEqual(set(message["payload"]),
                         {"id", "state", "exitCode", "ok", "output_tail"})
        self.assertEqual(message["payload"], {"id": "abc123", "state": "finished",
                                              "exitCode": 1, "ok": False,
                                              "output_tail": ""})

    def test_a_started_frame_has_no_outcome_and_no_tail(self):
        message = protocol.job_envelope(0, "abc123", protocol.JOB_STARTED, AT)
        self.assertEqual(set(message["payload"]), {"id", "state", "exitCode", "ok"})
        self.assertIsNone(message["payload"]["exitCode"])
        self.assertIsNone(message["payload"]["ok"])
        self.assertEqual(message["revision"], 0, "no client revision is 0, not an error")

    def test_the_tail_and_the_code_are_carried_as_given(self):
        message = protocol.job_envelope(7, 99, protocol.JOB_CANCELLED, AT,
                                        exit_code="3", ok=0, output_tail="bye\n")
        self.assertEqual(message["payload"]["id"], "99", "the id is a string")
        self.assertEqual(message["payload"]["exitCode"], 3, "the code is an int")
        self.assertIs(message["payload"]["ok"], False)
        self.assertEqual(message["payload"]["output_tail"], "bye\n")


class StateTests(unittest.TestCase):
    """2. Only the three job states are frames."""

    def test_an_unknown_state_is_a_value_error(self):
        for state in ("running", "", None):
            with self.subTest(state=state):
                with self.assertRaises(ValueError):
                    protocol.job_frame(0, "abc", state, AT)
        self.assertEqual(protocol.JOB_STATES, ("started", "finished", "cancelled"))


class SizeTests(unittest.TestCase):
    """3. The budget is the serialized frame, and `job_frame` is the unmeasured twin."""

    def test_a_frame_over_the_limit_is_refused_and_the_raw_frame_is_not(self):
        tail = "x" * protocol.MAX_BYTES
        with self.assertRaises(protocol.EnvelopeTooLarge):
            protocol.job_envelope(0, "abc", protocol.JOB_FINISHED, AT,
                                  exit_code=0, ok=True, output_tail=tail)
        candidate = protocol.job_frame(0, "abc", protocol.JOB_FINISHED, AT,
                                       exit_code=0, ok=True, output_tail=tail)
        self.assertGreater(protocol.size(candidate), protocol.MAX_BYTES)
        self.assertEqual(candidate["payload"]["output_tail"], tail,
                         "job_frame hands the candidate out unmeasured")

    def test_the_two_frames_are_one_payload(self):
        """`job_envelope` is `job_frame` under the limit: same dict, refused above it."""
        candidate = protocol.job_frame(5, "abc", protocol.JOB_FINISHED, AT,
                                       exit_code=0, ok=True, output_tail="done")
        self.assertEqual(protocol.job_envelope(5, "abc", protocol.JOB_FINISHED, AT,
                                               exit_code=0, ok=True,
                                               output_tail="done"),
                         candidate)

    def test_escaping_counts_against_the_limit(self):
        """The limit is on the wire: a tail of `\\n` and ANSI escapes inflates there."""
        raw = "\n\x1b" * 300                # 600 raw bytes, roughly 2 KB serialized
        with self.assertRaises(protocol.EnvelopeTooLarge):
            protocol.job_envelope(0, "abc", protocol.JOB_FINISHED, AT,
                                  exit_code=0, ok=True, output_tail=raw * 2)


class WireTests(unittest.TestCase):
    """4. `wire`/`size` are the bytes a transport carries."""

    def test_wire_is_compact_utf8_without_ascii_escaping(self):
        message = protocol.job_frame(0, "abc", protocol.JOB_FINISHED, AT,
                                     exit_code=0, ok=True, output_tail="ready \u2192")
        encoded = protocol.wire(message)
        self.assertIsInstance(encoded, bytes)
        self.assertEqual(protocol.size(message), len(encoded))
        self.assertNotIn(b" ", encoded.split(b'"type"')[0], "separators are compact")
        self.assertIn("\u2192".encode("utf-8"), encoded, "non-ASCII is not escaped")
        self.assertEqual(json.loads(encoded.decode("utf-8")), message)


class TransportFreeTests(unittest.TestCase):
    """5. The module is a data shape: no socket, no HTTP."""

    def test_the_module_imports_no_transport(self):
        path = os.path.join(ROOT, "harness", "app", "realtime", "protocol.py")
        with open(path, "r", encoding="utf-8") as handle:
            source = handle.read()
        for forbidden in ("import http", "import socket", "from http", "from socket"):
            self.assertNotIn(forbidden, source, "protocol.py imports a transport")

    def test_only_the_job_envelope_survives_the_notice_channel(self):
        """`hello`/`invalidate`/`ping`/`reload` had one reader: they are gone."""
        for name in ("hello_envelope", "invalidate_envelope", "ping_envelope",
                     "reload_envelope", "sections_for", "is_valid"):
            self.assertFalse(hasattr(protocol, name), "%s outlived its reader" % name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
