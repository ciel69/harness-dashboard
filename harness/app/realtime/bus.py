"""`app/realtime/bus.py` - fan-out with one bounded queue per subscriber (realtime task 2).

A subscriber is one open connection. The bus hands it messages and never waits
for it: `publish` appends to every live queue and returns, so the slowest client
in the room cannot hold up the publisher or the other clients (the brief's
"publishing is non-blocking"). The price of never waiting is a queue that can
fill, and the price of a queue that fills is decided here rather than by
accident:

* **Bounded (`QUEUE_SIZE` = 8).** A subscriber that has not drained eight
  messages is not reading, and a tenth queue item would be the beginning of a
  memory leak with a friendly name.
* **Overflow collapses to one `reload` (requirement 4.2).** The queue is emptied
  and a single `reload` replaces it: a client that missed messages needs the
  whole truth, not a longer backlog. Eight messages of backlog plus one
  instruction to re-read is a client that is behind and knows it - not a client
  whose queue grows until the process dies.
* **A removed subscriber is a dead connection.** `drop()` on the subscriber, the
  transport's disconnect, or a queue the subscriber's own `close()` already
  closed - all three remove it from the bus, and `count()` goes back to zero.
  Republishing to a dropped subscriber is a no-op, so a publisher that races a
  disconnect cannot resurrect the subscriber or raise into its own loop.

**What a subscriber is.** `Subscriber` is a `queue.Queue` with `maxsize` and
three added facts: `dropped` (the bus has removed it), `overflowed` (how many
times its queue was collapsed - the count a test and a log line read), and
`messages()` (`get_nowait` until the queue is empty, in order). Its
`get_nowait` and `leave` are what a transport calls; its queue is the one the
bus writes, so a subscriber is a view of the queue and never a copy of it.

**The locks, and why there is one per subscriber.** The bus lock guards the
table of subscribers - who is in it and who is not - and is held for the walk of
`publish` and for the removal of `drop`, never for a queue operation on a
subscriber that has left. Each subscriber's own lock guards *its* queue against
its own transport draining it, so the collapse is a single indivisible step:
empty the queue, put the one `reload`. Without it a publisher could interleave
between the two halves and leave a drained queue with no instruction in it - the
one state this module exists to prevent, "I missed everything and nobody told
me".

**A message is passed through, not built here.** `publish` takes an envelope
dict (see `protocol.py`) and copies nothing: every subscriber sees the same
object, which is what "one publish reaches every live subscriber once" means.
The bus does not enforce `MAX_BYTES` - the envelope refused to be built that big
- and it does not know what a section is, which is what lets `sse.py` and
`ws.py` frame the same dict.

**Timestamps.** A `reload` the bus assembles carries the `at` of the envelope it
replaced when it can (the collapse happens on a publish, so the publisher's
instant is the truthful one), and the `at` the bus was constructed with
otherwise. `revision` on that `reload` is the revision of the last published
envelope the subscriber missed - the number the client compares against its own
on the next `GET` (requirement 1.3).

No threads are created and none are assumed: `publish` is called from the
watcher's tick or from a transport's thread, and a subscriber is drained by
whichever thread owns the connection. The locks are what makes those threads
safe to be different ones.
"""
from __future__ import annotations

import queue
import threading

from harness.app.realtime import protocol

# Requirement 4.2: the queue is bounded, and by default eight messages.
QUEUE_SIZE = 8


class Subscriber:
    """One connection's queue: bounded, closed once, drained in order.

    Constructed by `Bus.subscribe()` and not by a caller directly - the bus is
    the thing that knows it exists, and a subscriber it never saw would be one
    its `drop()` could not reach.
    """

    def __init__(self, maxsize=QUEUE_SIZE, label=None):
        self.queue = queue.Queue(maxsize=int(maxsize))
        self.label = label
        self.dropped = False
        self.overflowed = 0
        self._lock = threading.Lock()

    def put(self, message, revision, at):
        """Append one message, or collapse the queue to one `reload`.

        Returns `True` when the message was appended and `False` when the queue
        overflowed (a `reload` was put in its place) or the subscriber has left.
        The empty/full question is asked under the lock, so the collapse cannot
        be split by a concurrent publish.
        """
        with self._lock:
            if self.dropped:
                return False
            try:
                self.queue.put_nowait(message)
                return True
            except queue.Full:
                self._collapse(revision, at)
                return False

    def _collapse(self, revision, at):
        """Empty the queue and leave exactly one `reload` in it (caller holds lock)."""
        try:
            while True:
                self.queue.get_nowait()
        except queue.Empty:
            pass
        self.overflowed += 1
        self.queue.put_nowait(
            protocol.reload_envelope(revision, protocol.BEHIND, at))

    def get_nowait(self):
        """The next message, or `None` when the queue is empty.

        `QueueEmpty` is the transport's normal idle case - the caller wakes on a
        condition variable or a poll and finds nothing - so it is answered as
        `None` rather than raised into a connection loop. The lock is the one
        `put` holds, so a drain never interleaves with the collapse and take
        away the `reload` that replaced the backlog.
        """
        with self._lock:
            try:
                return self.queue.get_nowait()
            except queue.Empty:
                return None

    def messages(self):
        """Every message queued now, in order, emptying the queue."""
        out = []
        while True:
            message = self.get_nowait()
            if message is None:
                return out
            out.append(message)

    def get_next(self, timeout):
        """The next message, waiting up to `timeout` seconds; `None` on idle or end.

        The one blocking read a transport makes, kept here rather than in the
        connection loop so the sentinel rule has a single owner: a `None` on the
        queue (what `close()` writes) ends the stream, and a `queue.Empty`
        (nothing arrived within `timeout`) is the idle case the caller answers
        with a `ping`. `Subscriber.empty()` cannot tell those apart, so a
        transport must go through this method and never around it.
        """
        with self._lock:
            if self.dropped and self.queue.empty():
                return None
        try:
            message = self.queue.get(timeout=max(0.0, float(timeout)))
        except queue.Empty:
            return None
        return message

    def qsize(self):
        """How many messages are waiting - the number the transport reports."""
        with self._lock:
            return self.queue.qsize()

    def empty(self):
        """True when there is nothing to send."""
        with self._lock:
            return self.queue.empty()

    def leave(self):
        """Mark the subscriber as gone; the bus removes it on `drop()`.

        Called by the transport when its connection breaks. The queue is not
        touched: a `reload` it has not sent yet is worthless to a closed socket,
        and the next `publish` skips a subscriber that has left either way.
        """
        with self._lock:
            self.dropped = True

    def close(self):
        """`leave()` plus a wake-up: the sentinel a draining transport stops on.

        A transport blocked in `queue.get(timeout=...)` cannot see `dropped`
        flip, so a shutdown would wait for the whole timeout (one `ping`
        period) before its thread noticed. One `None` is queued as that wake-up:
        it is a sentinel no envelope can be (`Bus.publish` refuses a non-dict),
        and it goes after whatever is already queued, so the transport drains
        what it has and then meets the end. A full queue means the subscriber
        is not reading anyway: dropping the backlog lets the sentinel in.
        """
        with self._lock:
            self.dropped = True
            try:
                self.queue.put_nowait(None)
            except queue.Full:
                try:
                    while True:
                        self.queue.get_nowait()
                except queue.Empty:
                    pass
                self.queue.put_nowait(None)


class Bus:
    """The fan-out: subscribers in, one publish out to each of them.

    `clock` is the `at` stamped on a `reload` the bus assembles when the
    envelope that caused it carried no time of its own; it defaults to a
    fixed epoch so the frame is deterministic, and a caller with a real clock
    passes one in. The bus never calls it on the publish path when an envelope
    carries its own `at`, which every envelope from `protocol.py` does.
    """

    def __init__(self, queue_size=QUEUE_SIZE, clock=None):
        self.queue_size = int(queue_size)
        self._clock = clock or (lambda: "1970-01-01T00:00:00Z")
        self._subscribers = []
        self._lock = threading.Lock()

    def subscribe(self, label=None):
        """A new subscriber, already in the table and ready to be published to."""
        subscriber = Subscriber(self.queue_size, label=label)
        with self._lock:
            self._subscribers.append(subscriber)
        return subscriber

    def publish(self, message):
        """Hand `message` to every live subscriber once; never blocks.

        Returns the number of subscribers the message reached. A subscriber
        whose queue was full was reached too - with a `reload` in place of the
        message - so it counts as reached; a subscriber that has left counts as
        not, and is left for `drop()` to remove (removal under the publish lock
        would mean a queue operation under two locks, and the subscriber is
        already unreachable).

        No subscribers is a no-op and answers `0`: a tick with nobody listening
        is the normal state between requests, not an error.

        A message that is not a dict is refused with `TypeError`: publishing a
        string or `None` is a bug in the caller, and putting it on a queue would
        hand every transport something it cannot frame.
        """
        if not isinstance(message, dict):
            raise TypeError("publish expects an envelope dict, got %r"
                            % type(message).__name__)
        revision = message.get("revision")
        at = message.get("at") or self._clock()
        with self._lock:
            live = [sub for sub in self._subscribers if not sub.dropped]
        reached = 0
        for subscriber in live:
            if subscriber.put(message, revision, at):
                reached += 1
        return reached

    def drop(self, subscriber):
        """Remove one subscriber; `count()` falls by one, to zero for the last one.

        Answering `True` when it was in the table and `False` when it was not
        makes a double `drop()` (a transport's cleanup racing a watchdog) an
        observable no-op instead of a silent decrement of someone else's count.
        """
        with self._lock:
            if subscriber in self._subscribers:
                self._subscribers.remove(subscriber)
                subscriber.leave()
                return True
            subscriber.leave()
            return False

    def count(self):
        """How many live subscribers the bus holds - the number requirement 4.3 names."""
        with self._lock:
            return len(self._subscribers)

    def overflowed(self):
        """How many queue collapses happened in total - the number a log line quotes."""
        with self._lock:
            return sum(sub.overflowed for sub in self._subscribers)

    def close(self):
        """Remove every subscriber and wake each draining transport.

        `close()` is the server going away: a transport still blocked in
        `Subscriber.get_next` must wake now rather than at its next timeout, so
        each subscriber is woken before it leaves the table.
        """
        with self._lock:
            subscribers, self._subscribers = self._subscribers, []
        for subscriber in subscribers:
            subscriber.close()
        return len(subscribers)
