#!/usr/bin/env python3
"""Owner test for the numbers of requirement 9, over the real engine and socket.

`.opencode/specs/live-dashboard/tasks.md` task 4, the measurement half:

    py -3 tests/test_live_numbers.py

This is the test the spec calls "the numbers": it builds **one real process**
(`BlockRuntime` with the real registry, the real collectors, the real
scheduler) on a copy of `tests/fixtures/state-dir`, serves `/api/live` and `/`
through the real `DashboardServer`, and measures what requirement 9 promises:

* **9.2** - a ledger write reaches a subscriber as a block frame within
  100 ms **in each of ten runs**, for every block without `slow` whose frame a
  ledger row actually moves (the set is discovered on the first write, so a
  block a later task adds is covered the day it registers).
* **9.3 / the brief's negative check** - subscribing to `overview.*` calls no
  `read_sessions`, `read_session_facts` or `ccusage`.
* **9.4** - idle is bounded for every registered block: one connection
  subscribed to all of them for 5 s, at most 25 scheduler fingerprint
  computations per second per label, zero block frames, zero builds with the
  clock frozen; with the clock moved past a minute and a day, rebuilds are
  allowed and frames stay at zero; the process's own CPU time stays under 0.25 s.
* **9.1 (server half) / the brief's 4.7** - `GET /` answers from the store in
  under 100 ms and performs no `Reads.read`.
* **9.5 / the brief's job check** - a `job` frame from `EvalJobs` reaches a
  connection with **no** block subscriptions and the legacy bus, through the one
  publisher `hub.publish_job`.
* **9.5** - one socket and one subscription per block for the `overview` set.

Stdlib only, loopback only, and no writes outside a temp copy of the fixture.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import queue
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.app.blocks import registry  # noqa: E402
from harness.app.blocks.guarded import closure  # noqa: E402
from harness.app.blocks.runtime import BlockRuntime  # noqa: E402
from harness.app.jobs import EvalJobs  # noqa: E402
from harness.app.realtime import live_protocol, ws  # noqa: E402
from harness.app.realtime.bus import Bus  # noqa: E402
from harness.config import resolve_paths  # noqa: E402
from harness.sources import external as external_sources  # noqa: E402
from harness.sources import sessions as sessions_source  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "state-dir"
NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
RFC_KEY = "dGhlIHNhbXBsZSBub25jZQ=="

# Requirement 9's budgets, named once so a failure quotes the number it broke.
FRAME_BUDGET_SECONDS = 0.100
ROOT_BUDGET_SECONDS = 0.100
PROBES_PER_LABEL_SECOND = 25
IDLE_SECONDS = 5.0
CPU_BUDGET_SECONDS = 0.25
RUNS = 10

# The `overview` page's six blocks (design, "Реестр блоков").
OVERVIEW = list(registry.EXPECTED["overview"])


def client_frame(payload):
    """One masked client text frame, the way a browser writes it."""
    length = len(payload)
    mask = b"\x01\x02\x03\x04"
    if length <= 125:
        head = bytes((0x80 | ws.TEXT, 0x80 | length))
    elif length <= 0xFFFF:
        head = bytes((0x80 | ws.TEXT, 0x80 | 126)) + struct.pack("!H", length)
    else:
        head = bytes((0x80 | ws.TEXT, 0x80 | 127)) + struct.pack("!Q", length)
    key = mask * (length // 4 + 1)
    return head + mask + bytes(a ^ b for a, b in zip(payload, key))


class Wire:
    """One live socket: a reader thread parses frames into a queue with stamps.

    Stamps are taken by the reader thread the moment the frame's bytes are
    complete, which is what requirement 9.2 measures ("from the file write to
    the frame's bytes in the socket").
    """

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        request = ("GET /api/live HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                   "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
                   % (port, RFC_KEY))
        self.sock.sendall(request.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            piece = self.sock.recv(65536)
            if not piece:
                raise AssertionError("the upgrade never answered")
            head += piece
        line, _, rest = head.partition(b"\r\n\r\n")
        if b" 101 " not in line.split(b"\r\n", 1)[0]:
            raise AssertionError("no 101: %r" % line)
        self.frames = queue.Queue()
        self.blocks_seen = {}
        self._buffer = rest
        self._halt = threading.Event()
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()
        self.hello = self.wait("hello")

    # -- the reader --------------------------------------------------------- #

    def _read(self):
        """Parse server frames until the socket ends; each is queued with a stamp."""
        try:
            while not self._halt.is_set():
                opcode, payload = self._frame()
                self.frames.put((opcode, payload, time.monotonic()))
        except (OSError, AssertionError):
            return

    def _take(self, count):
        while len(self._buffer) < count:
            piece = self.sock.recv(65536)
            if not piece:
                raise AssertionError("socket ended")
            self._buffer += piece
        out, self._buffer = self._buffer[:count], self._buffer[count:]
        return out

    def _frame(self):
        head = self._take(2)
        opcode = head[0] & 0x0F
        length = head[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._take(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._take(8))[0]
        return opcode, self._take(length)

    # -- the client --------------------------------------------------------- #

    def send(self, payload):
        self.sock.sendall(client_frame(json.dumps(payload).encode("utf-8")))

    def subscribe(self, ids):
        self.send({"op": "subscribe", "blocks": [{"id": one} for one in ids]})

    def next(self, timeout=5.0):
        """`(message, stamp)` for the next text frame; raises `queue.Empty`.

        Every block frame is also remembered by id, so a caller that subscribes
        to seven blocks can wait for each of them without consuming a sibling's
        frame on the way to another.
        """
        while True:
            opcode, payload, stamp = self.frames.get(timeout=timeout)
            if opcode == ws.PING:
                continue
            message = json.loads(payload.decode("utf-8"))
            if message.get("type") == "block":
                self.blocks_seen.setdefault(message["block"], (message, stamp))
            return message, stamp

    def reset(self):
        """Forget every queued frame and remembered block (one measured run)."""
        self.frames = queue.Queue()
        self.blocks_seen = {}

    def wait(self, kind, block=None, timeout=5.0):
        """Read frames until one of `kind` (and `block`) arrives."""
        if kind == "block" and block in self.blocks_seen:
            return self.blocks_seen[block]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message, stamp = self.next(timeout=max(0.01, deadline - time.monotonic()))
            if message.get("type") == kind and (block is None
                                                or message.get("block") == block):
                return message, stamp
        raise AssertionError("no %s frame arrived" % kind)

    def close(self):
        self._halt.set()
        try:
            self.sock.close()
        except OSError:
            pass


class EngineCase(unittest.TestCase):
    """One fixture copy, one real runtime, one real server per test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_dir = os.path.join(self.tmp.name, "state-dir")
        shutil.copytree(str(FIXTURE), self.state_dir)
        self.paths = resolve_paths(self.state_dir,
                                   os.path.join(self.state_dir, "harness-evals.jsonl"),
                                   None)
        self.now = NOW
        self.bus = Bus()
        self.runtime = BlockRuntime(self.paths, clock=lambda: self.now,
                                    legacy_job_sink=self.bus.publish)
        self.runtime.start()
        self.addCleanup(self.runtime.stop)
        self.context = web.context_for(self.paths, blocks=self.runtime,
                                       build_root=str(ROOT))
        self.server = web.make_server("127.0.0.1", 0, self.context)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)
        self.wires = []

    def _stop_server(self):
        for wire in self.wires:
            wire.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)

    # -- plumbing ----------------------------------------------------------- #

    def wire(self):
        wire = Wire(self.port)
        self.wires.append(wire)
        return wire

    def settle(self, ids, quiet=0.6, timeout=60.0):
        """Wait until every block in `ids` is stored and no build ran for `quiet` s."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if all(self.runtime.store.get(one) is not None for one in ids):
                built = len(self.runtime.scheduler.built)
                time.sleep(quiet)
                if len(self.runtime.scheduler.built) == built:
                    return
        raise AssertionError("the engine never settled on %r" % (ids,))

    def append_ledger(self, run):
        """One distinct ledger row, appended the way the producer appends."""
        row = {"key": "live-numbers/%d" % run, "repo": "live-numbers",
               "task": "%d" % run, "taskNum": "%d" % run,
               "spec": ".opencode/specs/live-dashboard/tasks.md", "outcome": "merged",
               "attempts": 1, "minutesTotal": 10.0 + run, "credits": None,
               "createdAt": "2026-11-20T11:00:00.0000000Z"}
        with open(self.paths["ledger"], "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")


class FrameBudgetTests(EngineCase):
    """9.2: a source write becomes a frame in under 100 ms, every single run.

    One real warm-up append (unasserted, fully awaited) comes first - it decides
    which blocks a ledger row moves and absorbs the cold first rebuild; the ten
    measured runs after it are the requirement's own, each reported and each
    asserted against `FRAME_BUDGET_SECONDS`.
    """

    def test_every_run_frames_within_the_budget(self):
        candidates = [block_id for block_id in registry.ids()
                      if not registry.get(block_id).slow
                      and "journal" in closure(registry.get(block_id).needs)]
        self.assertTrue(candidates, "no block is fed by the ledger at all")
        wire = self.wire()
        wire.subscribe(candidates)
        for block_id in candidates:
            wire.wait("block", block_id, timeout=30.0)

        # The warm-up run: one real ledger append decides which of the candidates
        # a row actually moves, and pays for everything the *first* row after a
        # fresh start invalidates - the derived frame, rows and spend all rebuild
        # from scratch, and the process may still be warming a cold file cache.
        # Requirement 9.2 measures the steady-state frame latency ("from the file
        # write to the frame's bytes in the socket"), so this run is performed in
        # full - the append is real, every frame it produces is awaited and the
        # engine is left settled - and is simply not the one measured. Nothing is
        # skipped silently and nothing raises the budget: the ten runs below are
        # each asserted against the same 100 ms.
        started = time.monotonic()
        self.append_ledger(0)
        targets = set()
        while time.monotonic() - started < 2.0:
            try:
                message, _stamp = wire.next(timeout=0.2)
            except queue.Empty:
                continue
            if message.get("type") == "block":
                targets.add(message["block"])
        self.assertTrue(targets, "a ledger append moved no block at all")
        self.settle(candidates)         # the warm-up's own rebuilds are done

        for run in range(1, RUNS + 1):
            wire.reset()
            started = time.monotonic()
            self.append_ledger(run)
            seen = {}
            deadline = started + 1.0
            while set(seen) != targets and time.monotonic() < deadline:
                try:
                    message, stamp = wire.next(timeout=0.05)
                except queue.Empty:
                    continue
                if message.get("type") == "block":
                    seen[message["block"]] = stamp - started
            with self.subTest(run=run):
                print("run %2d/%d: %s" % (
                    run, RUNS, ", ".join("%s %.1f ms" % (block_id, seconds * 1000)
                                         for block_id, seconds in sorted(seen.items()))))
                self.assertEqual(set(seen), targets, "run %d framed %r, not %r"
                                 % (run, sorted(seen), sorted(targets)))
                for block_id, seconds in sorted(seen.items()):
                    self.assertLessEqual(
                        seconds, FRAME_BUDGET_SECONDS,
                        "run %d: %s took %.3fs" % (run, block_id, seconds))


class NoSessionReadTests(EngineCase):
    """9.3 / the brief's negative: `overview.*` never touches the session store."""

    def test_overview_subscription_reads_no_session_store(self):
        calls = []
        originals = (sessions_source.read_sessions, sessions_source.read_session_facts,
                     external_sources.ccusage.read)

        def marked(name, original):
            def wrapper(*args, **kwargs):
                calls.append(name)
                return original(*args, **kwargs)
            return wrapper

        sessions_source.read_sessions = marked("read_sessions",
                                               originals[0])
        sessions_source.read_session_facts = marked("read_session_facts",
                                                    originals[1])
        external_sources.ccusage.read = marked("ccusage", originals[2])
        try:
            wire = self.wire()
            wire.subscribe(OVERVIEW)
            for block_id in OVERVIEW:
                wire.wait("block", block_id, timeout=30.0)
            time.sleep(0.2)                 # a poll pass or two behind the frames
        finally:
            sessions_source.read_sessions, sessions_source.read_session_facts = originals[:2]
            external_sources.ccusage.read = originals[2]
        self.assertEqual(calls, [], "the overview path read the session store: %r" % calls)


class IdleBudgetTests(EngineCase):
    """9.4: five idle seconds at one connection, every registered block subscribed."""

    def test_idle_is_bounded_for_every_block(self):
        everything = registry.ids()
        wire = self.wire()
        wire.subscribe(everything)
        for block_id in everything:
            wire.wait("block", block_id, timeout=60.0)
        self.settle(everything)
        wire.reset()

        labels = set()
        for block_id in everything:
            labels.update(registry.get(block_id).needs)
        probes_before = self.runtime.scheduler.probes
        built_before = len(self.runtime.scheduler.built)
        frames, started = [], time.monotonic()
        cpu_started = time.process_time()
        while time.monotonic() - started < IDLE_SECONDS:
            try:
                frames.append(wire.next(timeout=0.05))
            except queue.Empty:
                continue
        cpu = time.process_time() - cpu_started
        elapsed = time.monotonic() - started
        probes = self.runtime.scheduler.probes - probes_before
        builds = len(self.runtime.scheduler.built) - built_before

        blocks = [message for message, _stamp in frames if message.get("type") == "block"]
        self.assertEqual(blocks, [], "an idle board framed %d blocks" % len(blocks))
        self.assertEqual(builds, 0, "a frozen clock rebuilt %d blocks" % builds)
        per_label = probes / elapsed / max(1, len(labels))
        self.assertLessEqual(per_label, PROBES_PER_LABEL_SECOND,
                             "%.1f fingerprint computations per second per label"
                             % per_label)
        self.assertLess(cpu, CPU_BUDGET_SECONDS,
                        "%.3fs of CPU over %.1fs of idle" % (cpu, elapsed))

        # Requirement 9.4: a clock shift past a bucket boundary **may** rebuild -
        # the bucket decides when a block is polled again - and must frame
        # nothing, because the revision is masked. The assertion is therefore
        # `frames == 0` while `built > 0`; asserting "no rebuild" instead would
        # let the test pass by never exercising the mechanism it is about.
        built_before = len(self.runtime.scheduler.built)
        self.now = NOW + dt.timedelta(seconds=61)
        time.sleep(0.5)
        self.now = NOW + dt.timedelta(days=2)
        time.sleep(0.8)
        frames = [message for message, _stamp in self._drain(wire)
                  if message.get("type") == "block"]
        rebuilt = len(self.runtime.scheduler.built) - built_before
        self.assertGreater(rebuilt, 0,
                           "a clock shift past a day boundary rebuilt nothing, "
                           "so the frame assertion is vacuous")
        self.assertEqual(frames, [], "a clock bucket change framed %d blocks"
                         % len(frames))

    @staticmethod
    def _drain(wire, seconds=0.3):
        out, deadline = [], time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                out.append(wire.next(timeout=0.05))
            except queue.Empty:
                continue
        return out


class BootAndJobTests(EngineCase):
    """9.1 (server half) and the brief's job/boot checks."""

    def test_get_root_is_under_the_budget_and_reads_nothing(self):
        self.settle([registry.ids()[0]])
        calls = []
        original = self.runtime.reads.read
        self.runtime.reads.read = lambda label: calls.append(label) or original(label)
        try:
            connection = urllib.request.urlopen("http://127.0.0.1:%d/" % self.port,
                                                timeout=10)
            started = time.monotonic()
            body = connection.read()
            elapsed = time.monotonic() - started
            connection.close()
        finally:
            self.runtime.reads.read = original
        self.assertIn(b'id="harness-boot"', body)
        self.assertEqual(calls, [], "GET / performed %r" % (calls,))
        self.assertLess(elapsed, ROOT_BUDGET_SECONDS,
                        "GET / took %.3fs" % elapsed)

    def test_a_job_reaches_a_connection_with_no_subscriptions_and_the_bus(self):
        reader = self.bus.subscribe()
        self.addCleanup(reader.close)
        runner = EvalJobs()
        runner.attach(self.runtime.hub.publish_job)
        self.addCleanup(runner.cancel_all)
        wire = self.wire()
        record = runner.start([sys.executable, "-c", "import sys; sys.exit(0)"], 30,
                              {"mode": "control", "task": ""})
        self.addCleanup(runner.cancel, record["id"])
        states = []
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            message, _stamp = wire.wait("job", timeout=20.0)
            states.append((message.get("payload") or {}).get("state"))
            if states[-1] == "finished":
                break
        self.assertIn("finished", states, "the socket never saw the job finish")
        self.assertEqual(wire.hello[0]["blocks"], registry.ids())
        envelope = reader.get_next(timeout=5)
        self.assertIsInstance(envelope, dict)
        self.assertEqual(envelope.get("type"), "job",
                         "the legacy bus never saw the envelope: %r" % (envelope,))


class OverviewShapeTests(EngineCase):
    """9.5: one socket, one subscription per block for the overview set."""

    def test_one_socket_and_one_subscription_per_overview_block(self):
        wire = self.wire()
        wire.subscribe(OVERVIEW)
        revisions = {}
        for block_id in OVERVIEW:
            message, _stamp = wire.wait("block", block_id, timeout=30.0)
            revisions[block_id] = message["revision"]
        self.assertEqual(len(self.wires), 1, "the page opened %d sockets" % len(self.wires))
        self.assertEqual(self.runtime.hub.count(), 1)
        self.assertEqual(self.runtime.hub.wanted(), set(OVERVIEW))
        # A repeat of the same subscription carrying `have` is silent (P7): the
        # page holds one subscription per block, not one per refresh.
        wire.send({"op": "subscribe",
                   "blocks": [{"id": one, "have": revisions[one]} for one in OVERVIEW]})
        time.sleep(0.3)
        repeats = []
        while True:
            try:
                message, _stamp = wire.next(timeout=0.05)
            except queue.Empty:
                break
            if message.get("type") == "block":
                repeats.append(message["block"])
        self.assertEqual(repeats, [], "a matching have sent %r" % (repeats,))
        self.assertEqual(self.runtime.hub.wanted(), set(OVERVIEW))


if __name__ == "__main__":
    unittest.main(verbosity=2)
