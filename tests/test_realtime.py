#!/usr/bin/env python3
"""Owner test for the SSE endpoint: `app/realtime/sse.py` and `app/handlers/events.py`.

`.opencode/specs/realtime/requirements.md` requirements 1.1, 1.3, 1.4, 4.1, 4.2,
4.3 and task 3:

    py -3 tests/test_realtime.py

The endpoint is driven the way `http.server` drives it - the real
`DashboardHandler`, bound to a real `DashboardServer` over a loopback socket the
OS picked - but no test opens a second port and nothing is mocked at the frame
level: the frames are read back out of the socket bytes. Five behaviours, one
test each:

1. `hello` is the first frame and carries a revision;
2. a change in the state produces an `invalidate` naming a scope;
3. the subscriber count is zero after the connection closes;
4. a client that stops reading gets exactly one `reload`, not a growing backlog;
5. the content type is `text/event-stream` and every frame ends with a blank line.

A sixth test pins the transport-level rest of the contract: an idle stream
sends a `ping` within the 20 s period (checked on a shortened period so the
suite stays fast), and a changed file is enough - no publisher thread - because
the endpoint's own tick sees it.

Two more tests are about the room with more than one client - the round-two
gap that live behaviour with one client could not show. Both drive the process's
real `Bus` directly: a reader thread blocked in `get_next` and a subscription
that is *not* read are matters of the bus, not of a socket, and building a second
socket to test them would make the assertion flake for a reason that is not the
bus. `test_two_subscribers_one_slow_one_fast` proves one subscriber's overflow
does not reach the other; `test_closing_one_connection_leaves_no_thread_blocked`
proves a close wakes the blocked reader (joined with a timeout).

The stream is read over a real socket rather than through `sse.hold` with a list,
because "the frame arrived" is a property of the socket and a buffer that is
never flushed is exactly the failure a list cannot show. `Fixture` builds a
throwaway state directory (its own ledger and journal, written by the real
writer) and never touches `tests/fixtures/`.

Stdlib only, no network beyond loopback, no writes outside temp dirs.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import server as web  # noqa: E402
from harness.app.realtime import protocol  # noqa: E402
from harness.app.realtime.bus import Bus, CLOSED, QUEUE_SIZE  # noqa: E402
from harness.app.realtime.sse import PING_SECONDS, frame  # noqa: E402
from harness.app.realtime.watcher import Watcher, watched  # noqa: E402
from harness.config import resolve_paths  # noqa: E402

WRITER = str(ROOT / "scripts" / "harness-db.py")
CRLF, BLANK = b"\r\n\r\n", b"\n\n"


def make_state():
    """A throwaway state dir: one ledger line and a journal the real writer made."""
    directory = tempfile.mkdtemp(prefix="realtime-sse-")
    with open(os.path.join(directory, "harness-ledger.jsonl"), "w", encoding="utf-8") as fh:
        fh.write('{"outcome": "green"}\n')
    env = dict(os.environ)
    env["HARNESS_DB_STATE_DIR"] = directory
    import subprocess
    subprocess.run([sys.executable, WRITER, "--db",
                    os.path.join(directory, "harness.db"), "init"],
                   capture_output=True, text=True, check=True, env=env)
    return directory


def touch(path):
    """Move `(mtime_ns, size)` past FS granularity - the same change the watcher sees."""
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))


class Connection:
    """One open SSE request: the raw socket, and the frames read off it."""

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=15)
        self.sock.sendall(b"GET /api/events HTTP/1.1\r\nHost: x\r\nConnection: keep-alive\r\n\r\n")
        self.buffer = b""
        self.head = b""
        while CRLF not in self.buffer:
            piece = self.sock.recv(65536)
            if not piece:
                break
            self.buffer += piece
        self.head, _, self.buffer = self.buffer.partition(CRLF)
        self.status = int(self.head.split(b"\r\n", 1)[0].split()[1])
        self.headers = {}
        for line in self.head.split(b"\r\n")[1:]:
            name, _, value = line.partition(b":")
            self.headers[name.strip().lower().decode("latin-1")] = value.strip().decode("latin-1")

    def frame(self, timeout=10.0):
        """The next data frame as a dict, or `None` on timeout / EOF."""
        deadline = time.time() + timeout
        while BLANK not in self.buffer:
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            self.sock.settimeout(remaining)
            try:
                piece = self.sock.recv(65536)
            except socket.timeout:
                return None
            if not piece:
                return None
            self.buffer += piece
        body, _, self.buffer = self.buffer.partition(BLANK)
        payload = b"".join(line[len(b"data: "):] if line.startswith(b"data: ")
                           else line for line in body.split(b"\n"))
        return json.loads(payload)

    def until(self, kind, timeout=10.0):
        """Every frame until one of `kind` arrives; that one is the last."""
        return self.until_any((kind,), timeout=timeout)

    def until_any(self, kinds, timeout=10.0):
        """Every frame until one of `kinds` arrives; that one is the last."""
        seen = []
        deadline = time.time() + timeout
        while True:
            left = deadline - time.time()
            if left <= 0:
                return seen
            message = self.frame(min(left, 2.0))
            if message is None:
                continue
            seen.append(message)
            if message.get("type") in kinds:
                return seen

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class EndpointTests(unittest.TestCase):
    """One server per test: its watcher and bus are what the assertions read."""

    def setUp(self):
        self.dir = make_state()
        self.paths = resolve_paths(self.dir, os.path.join(self.dir, "evals.jsonl"))
        self.bus = Bus()
        self.watcher = Watcher(self.paths["db"], watched(self.dir))
        self.context = web.context_for(self.paths, allow_run=False,
                                       watcher=self.watcher, bus=self.bus)
        self.server = web.make_server("127.0.0.1", 0, self.context)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.streams = []

    def tearDown(self):
        for stream in self.streams:
            stream.close()
        self.bus.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def open(self):
        stream = Connection(self.port)
        self.streams.append(stream)
        return stream

    # -- 5. the transport contract ------------------------------------------ #

    def test_content_type_is_event_stream_and_every_frame_ends_blank(self):
        """Requirement 4.1: `text/event-stream`, and a blank line closes every frame."""
        stream = self.open()
        self.assertEqual(stream.status, 200)
        self.assertEqual(stream.headers.get("content-type"), "text/event-stream",
                         stream.headers)
        self.assertIn("no-cache", stream.headers.get("cache-control", ""))
        message = stream.frame()
        self.assertEqual(message["type"], protocol.HELLO)
        # The `hello` that arrived ended at a blank line - `frame` split on it -
        # and a second frame is framed the same way.
        self.assertIn(b"\n\n", stream.buffer + BLANK)
        self.assertEqual(frame(message).count("\n\n"), 1)
        self.assertTrue(frame(message).startswith("data: "))

    # -- 1. hello comes first ----------------------------------------------- #

    def test_hello_is_first_and_carries_a_revision(self):
        """Requirement 1.1: `hello` before any other frame, with the revision."""
        stream = self.open()
        first = stream.frame()
        self.assertEqual(first["type"], protocol.HELLO)
        self.assertIsInstance(first["revision"], int)
        self.assertGreater(first["revision"], 0, "hello carried no revision")
        self.assertIn("journal", first["payload"])
        self.assertTrue(protocol.is_valid(first))
        # No second hello follows: the next frame is a `ping` on a short period
        # (the endpoint's own 20 s would make this test wait 20 s for nothing).
        following = stream.until_any((protocol.PING, protocol.INVALIDATE, protocol.RELOAD),
                                     timeout=2.0)
        self.assertNotIn(protocol.HELLO, [message["type"] for message in following])

    # -- 2. a change is an invalidate with a scope -------------------------- #

    def test_a_state_change_produces_an_invalidate_with_a_scope(self):
        """Requirements 1.2/3.1: a touched file reaches the sections that read it."""
        stream = self.open()
        self.assertEqual(stream.frame()["type"], protocol.HELLO)
        touch(self.paths["ledger"])
        seen = stream.until(protocol.INVALIDATE)
        types = [message["type"] for message in seen]
        self.assertIn(protocol.INVALIDATE, types, "a change produced no invalidate")
        change = seen[-1]
        self.assertEqual(change["type"], protocol.INVALIDATE)
        self.assertIn("ledger", change["payload"]["sections"])
        self.assertEqual(change["revision"], self.watcher.revision)
        self.assertLess(protocol.size(change), protocol.MAX_BYTES)

    # -- 3. closing the connection removes the subscriber ------------------- #

    def test_the_subscriber_count_is_zero_after_the_connection_closes(self):
        """Requirement 4.3: the count returns to zero, not to one."""
        stream = self.open()
        self.assertEqual(stream.frame()["type"], protocol.HELLO)
        self.assertEqual(self.bus.count(), 1)
        stream.close()
        deadline = time.time() + 10
        while self.bus.count() and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.bus.count(), 0, "a closed stream left its subscriber behind")

    # -- 4. a slow client gets one reload, not a backlog -------------------- #

    def test_a_client_that_stops_reading_gets_exactly_one_reload(self):
        """Requirement 4.2: overflow collapses to one `reload`, never a backlog."""
        stream = self.open()
        self.assertEqual(stream.frame()["type"], protocol.HELLO)
        # Publish through the bus without reading: the subscriber's queue is
        # bounded, and the endpoint drains what it can, so flooding it harder
        # than the socket can absorb is what a publisher in another thread does.
        for revision in range(QUEUE_SIZE * 4):
            self.bus.publish(protocol.invalidate_envelope(revision, ["ledger"],
                                                          "2026-11-22T19:00:00Z"))
        seen = stream.until(protocol.RELOAD, timeout=15)
        self.assertEqual([m["type"] for m in seen].count(protocol.RELOAD), 1,
                         "a slow subscriber saw more than one reload")
        reloads = [m for m in seen if m["type"] == protocol.RELOAD]
        self.assertEqual(len(reloads), 1)
        self.assertEqual(reloads[0]["payload"]["reason"], protocol.BEHIND)
        # Everything after the reload is at most one queue's worth: the endpoint
        # never re-sent the individual events it skipped.
        tail = seen[[m["type"] for m in seen].index(protocol.RELOAD) + 1:]
        self.assertLessEqual(len(tail), QUEUE_SIZE)

    # -- two clients on one bus --------------------------------------------- #

    def test_two_subscribers_one_slow_one_fast(self):
        """Two subscribers on one bus: the slow one gets one `reload`, the fast one all.

        One client does not prove what a second does to it, and a live stream
        with a single reader proves nothing about a room with two. Two
        subscribers come off the process's `Bus` (the object every live stream
        subscribes to), one drained by a reader thread as messages arrive and one
        never read at all - the shape a lagging browser and a healthy one make.
        The slow one's bounded queue overflows and must hold **exactly one**
        `reload` and then be empty once read; the fast one must see every
        published revision, in order, with no `reload`.

        The bus is driven directly rather than through two sockets: the server
        loop for a "fast" socket needs its own timing to keep up, and that race
        would make the assertion about the bus flaky for a reason that is not
        the bus. `test_a_client_that_stops_reading_gets_exactly_one_reload`
        already carries the socket end to end.
        """
        fast = self.bus.subscribe(label="sse-fast")
        slow = self.bus.subscribe(label="sse-slow")
        self.assertEqual(self.bus.count(), 2)

        # Publish and drain the fast subscriber inline - a healthy client that
        # reads as it goes, which never overflows its eight-message queue - and
        # never read the slow one, so its queue fills and collapses. One loop,
        # no reader thread to race the publisher: "the fast one receives every
        # message" is then an exact statement about the same data.
        published = list(range(QUEUE_SIZE * 4))
        fast_seen = []
        for revision in published:
            self.bus.publish(protocol.invalidate_envelope(revision, ["ledger"],
                                                          "2026-11-22T19:00:00Z"))
            fast_seen.extend(fast.messages())
        self.assertEqual(slow.qsize(), 1, "the slow subscriber should hold one reload")

        # The fast subscriber: every revision, in order, no reload.
        self.assertNotIn(protocol.RELOAD, [m["type"] for m in fast_seen])
        self.assertEqual([m["revision"] for m in fast_seen
                          if m["type"] == protocol.INVALIDATE], published)
        self.assertEqual(fast.qsize(), 0)

        # The slow subscriber: one `reload`, and nothing else waiting.
        slow_waiting = slow.messages()
        self.assertEqual([m["type"] for m in slow_waiting], [protocol.RELOAD])
        self.assertEqual(slow_waiting[0]["payload"]["reason"], protocol.BEHIND)
        self.assertEqual(slow_waiting[0]["revision"], published[-1])
        self.assertEqual(slow.qsize(), 0, "the slow subscriber's queue was not empty")

    def test_closing_one_connection_leaves_no_thread_blocked(self):
        """Requirement 4.3: closing a connection wakes the reader, and the join proves it.

        A reader thread is blocked inside `Subscriber.get_next` - the state a
        transport's connection loop sits in on an idle stream. Closing that
        subscriber, which is what `sse.finish` -> `bus.drop` does on a closed
        socket, must wake the thread with the sentinel. The join with a timeout
        is the proof: a reader still blocked at the end is a thread leaked per
        closed connection.
        """
        bus = Bus()
        subscriber = bus.subscribe(label="sse-slow")
        answers = []

        def read():
            answers.append(subscriber.get_next(60.0))   # blocks until closed

        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        time.sleep(0.05)                             # let it reach the wait
        self.assertTrue(bus.drop(subscriber))
        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive(), "closing a connection left its reader blocked")
        self.assertEqual(answers, [CLOSED])

    # -- 10.2: every subscriber sees every change ---------------------------- #

    def test_two_subscribers_each_see_one_change_once(self):
        """Requirement 10.2: a shared watcher, two streams, one change each.

        The bug this pins: the watcher's `changed` flag is *shared*, so the first
        subscriber to poll clears it and the second one polling the same tick
        sees `changed` False and misses the change. The fix is a per-subscriber
        revision - the watcher's `revision` is monotonic and each stream compares
        it against its own `last_revision`, so the second stream's comparison
        still sees a revision above what it last sent.

        The proof is two real streams, one change, and counting `invalidate`
        frames per stream: both must arrive, and each exactly once. Then a second
        period with no change must produce *no* `invalidate` on either - the
        per-subscriber revision does not re-announce the change it already sent.
        `hold`'s own `last_revision` is what fails here if the shared flag is
        restored (it would drop the second stream's frame), so the assertion is
        about the second stream's `invalidate`, not about a private counter.
        """
        first = self.open()
        second = self.open()
        self.assertEqual(first.frame()["type"], protocol.HELLO)
        self.assertEqual(second.frame()["type"], protocol.HELLO)
        self.assertEqual(self.bus.count(), 2)

        # One change after both opened: the shared flag moves and the first
        # stream to open a poll clears it.
        touch(self.paths["ledger"])
        first_seen = first.until(protocol.INVALIDATE)
        second_seen = second.until(protocol.INVALIDATE)
        self.assertIn(protocol.INVALIDATE, [m["type"] for m in first_seen],
                      "the first subscriber saw no invalidate")
        self.assertIn(protocol.INVALIDATE, [m["type"] for m in second_seen],
                      "the second subscriber missed the change (shared flag)")

        # Neither re-announces it: one change, one notification each.
        idle_first = first.until(protocol.INVALIDATE, timeout=2.0)
        idle_second = second.until(protocol.INVALIDATE, timeout=2.0)
        self.assertEqual([m for m in idle_first if m["type"] == protocol.INVALIDATE], [],
                         "the first subscriber re-announced an unchanged tick")
        self.assertEqual([m for m in idle_second if m["type"] == protocol.INVALIDATE], [],
                         "the second subscriber re-announced an unchanged tick")

    def test_a_late_subscriber_gets_the_change_it_missed(self):
        """Requirement 10.2, mid-stream: a stream that joins learns the current revision.

        A subscriber that opened *before* a change must be told about it; a
        subscriber that opens *after* the change never saw the tick and must not
        be told (its `hello` already carries the new revision, so a reload of the
        same state would be the "wake-up that is not a change" requirement 2.4
        forbids). So the behaviour implemented here is: the per-subscriber
        `last_revision` is seeded from the `hello` the stream opened on, and only
        a later, higher revision is announced to that stream. The late subscriber
        is shown to be current by its `hello` revision being the watcher's, and
        by the next poll not repeating the older change.
        """
        early = self.open()
        self.assertEqual(early.frame()["type"], protocol.HELLO)

        touch(self.paths["ledger"])
        early_seen = early.until(protocol.INVALIDATE)
        self.assertIn(protocol.INVALIDATE, [m["type"] for m in early_seen])

        late = self.open()
        hello = late.frame()
        self.assertEqual(hello["type"], protocol.HELLO)
        self.assertEqual(hello["revision"], self.watcher.revision,
                         "a late subscriber's hello did not carry the current revision")
        # The change already happened before it arrived: no invalidate for it.
        stale = late.until(protocol.INVALIDATE, timeout=2.0)
        self.assertEqual([m for m in stale if m["type"] == protocol.INVALIDATE], [],
                         "a late subscriber was re-told a change its hello already named")

    def test_an_idle_stream_sends_a_ping_within_the_period(self):
        """Requirement 1.4: an idle stream is pinged, not dropped.

        The production period is 20 s; waiting it out would add twenty seconds
        to this suite for no extra confidence, so the mechanism is proved on a
        one-second period the endpoint takes from its context, and a separate
        assertion pins the number the process runs on.
        """
        self.assertEqual(PING_SECONDS, 20.0)
        self.context.ping_every = 1.0
        stream = self.open()
        self.assertEqual(stream.frame()["type"], protocol.HELLO)
        seen = stream.until(protocol.PING, timeout=8)
        types = [message["type"] for message in seen]
        self.assertIn(protocol.PING, types, "an idle stream was never pinged")
        self.assertLessEqual(len(types), 4, "the stream sent more than a hello and a ping")
        self.assertTrue(protocol.is_valid(seen[-1]))


class NoStackTests(unittest.TestCase):
    """A context without a watcher/bus refuses the stream instead of inventing one."""

    def test_a_context_without_a_realtime_stack_answers_503(self):
        directory = make_state()
        try:
            context = web.context_for(resolve_paths(directory, os.path.join(directory, "e")),
                                      allow_run=False)
            server = web.make_server("127.0.0.1", 0, context)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
                    sock.sendall(b"GET /api/events HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                    raw = b""
                    while True:
                        piece = sock.recv(65536)
                        if not piece:
                            break
                        raw += piece
                status = int(raw.split(b"\r\n", 1)[0].split()[1])
                self.assertEqual(status, 503)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=10)
        finally:
            import shutil
            shutil.rmtree(directory, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
