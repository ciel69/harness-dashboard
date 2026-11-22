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
`get_nowait`, `get_next` and `leave` are what a transport calls; its queue is
the one the bus writes, so a subscriber is a view of the queue and never a copy
of it.

**The locks, and why there is one per subscriber.** The bus lock guards the
table of subscribers - who is in it and who is not - and is held for the walk of
`publish` and for the removal of `drop`, never for a queue operation on a
subscriber that has left. Each subscriber's own lock guards *its* queue against
its own transport draining it, so the collapse is a single indivisible step:
empty the queue, put the one `reload`. Without it a publisher could interleave
between the two halves and leave a drained queue with no instruction in it - the
one state this module exists to prevent, "I missed everything and nobody told
me".

**The contract the code enforces, not the comment it hopes for.** A collapse
must not be missed by a reader, and a close must not hang it:

* **A collapse is not a message a reader can slip past.** `put` holds the
  subscriber lock for the whole append-or-collapse decision, and the collapse
  empties and refills the queue atomically. `get_next` waits on the `queue`
  (whose own lock pairs every `get` with every `put`), then takes the
  subscriber lock only for bookkeeping, so a collapse either precedes a read
  (the reader finds the `reload` queued) or follows it (it is the next read).
  One `reload` per collapse; never an emptied queue and then silence.
* **"Closed" is a sentinel no message can be.** The wake-up is the module-level
  `CLOSED` object, and `publish` refuses anything that is not a dict, so a
  message can never be mistaken for the sentinel or the reverse. A read that
  returns `CLOSED` is the end of the stream; a `None` is only "nothing yet".
* **One `reload` per collapse, and no second one until it is read.**
  `_reload_owed` holds the `reload` a collapse assembled; an overflow before it
  is read updates that same dict's `revision` (same instruction, newer revision)
  instead of queueing a second one, so a dead subscriber is bounded at one
  message.

**The lock, in one line.** One `threading.Lock` per subscriber. It covers the
whole mutable state: `dropped`, `overflowed`, `_reload_owed` and every `queue`
operation. `maxsize` and `label` are set once in `__init__` and need no lock -
`dropped` only ever goes False to True, so `get_next` may read it unlocked. The
bus's own lock covers only `Bus._subscribers` and is never held while a
subscriber's lock is taken (the walk in `publish` copies the list and releases
first), so the two lock kinds cannot deadlock.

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


class _Closed:
    """The sentinel a draining transport stops on; no envelope can be this.

    A private type with a single instance (`CLOSED`) rather than `None`: `None`
    is an ordinary value a queue can hold and a caller can pass, so "the queue
    answered `None`" would be two facts with one spelling. This object is one
    fact only - the subscriber is closed - and `publish` refuses a non-dict, so
    a message can never be this.
    """

    __slots__ = ()

    def __repr__(self):
        return "CLOSED"


CLOSED = _Closed()


class Subscriber:
    """One connection's queue: bounded, closed once, drained in order.

    Constructed by `Bus.subscribe()` and not by a caller directly - the bus is
    the thing that knows it exists, and a subscriber it never saw would be one
    its `drop()` could not reach.

    **Lock discipline.** One lock guards the whole mutable state: `dropped`,
    `overflowed`, `_reload_owed`, and every `queue` operation (`put`, `get`,
    `qsize`, `empty`). `maxsize` and `label` are set once and never change.
    Every method is safe from any thread; `get_next` is the one exception to
    "acquire for the whole body" and says why in its own docstring.
    """

    def __init__(self, maxsize=QUEUE_SIZE, label=None):
        self.maxsize = int(maxsize)
        self.label = label
        self.dropped = False
        self.overflowed = 0
        self.queue = queue.Queue(maxsize=self.maxsize)
        # The `reload` a collapse assembled and nobody has read yet; cleared by
        # the read that returns it. A second collapse replaces it instead of
        # queueing a second one.
        self._reload_owed = None
        self._lock = threading.Lock()

    def put(self, message, revision, at):
        """Append one message, or collapse the queue to one `reload`.

        Returns `True` when the message was appended and `False` when the queue
        overflowed (a `reload` was put in its place) or the subscriber has left.
        The empty/full question is asked under the lock, and the lock is held
        for the whole collapse, so neither a concurrent publish nor a concurrent
        read can be split across the two halves of it.
        """
        with self._lock:
            if self.dropped:
                return False
            if self._reload_owed is not None:
                # A collapse is already pending and unread: one instruction to
                # re-read is all a subscriber needs, so this message is folded
                # into it - the owed `reload` takes this revision (the newest one
                # missed) and the message itself is not queued. A dead
                # subscriber is bounded at one message, never at a reload per
                # collapse.
                self._reload_owed["revision"] = revision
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
        self._reload_owed = protocol.reload_envelope(
            revision, protocol.BEHIND, at)
        self.queue.put_nowait(self._reload_owed)

    def _take(self, message):
        """Clear the owed `reload` when `message` is the one that was queued.

        A reader that got the `reload` out of the queue has read it, so the
        collapse is delivered and the next overflow assembles a fresh one. A
        `reload` that arrived as an ordinary dict (a producer can publish one)
        was never `_reload_owed`, so it does not clear anything.
        """
        if message is self._reload_owed:
            self._reload_owed = None
        return message

    def get_nowait(self):
        """The next message, `CLOSED` once closed and drained, or `None` on idle.

        `CLOSED` and `None` are different answers on purpose: `CLOSED` is the
        end of the stream, `None` is "nothing right now". The lock is the one
        `put` holds, so a drain never interleaves with the collapse and can
        never take the `reload` out of a queue the collapse is half-way through
        rewriting.
        """
        with self._lock:
            if self.dropped:
                return CLOSED
            try:
                return self._take(self.queue.get_nowait())
            except queue.Empty:
                return None

    def messages(self):
        """Every message queued now, in order, emptying the queue.

        A closed subscriber answers the messages it still holds and ends: the
        sentinel is not a message and is not returned, so a caller that loops on
        this drains and stops instead of spinning.
        """
        out = []
        while True:
            message = self.get_nowait()
            if message is None or message is CLOSED:
                return out
            out.append(message)

    def get_next(self, timeout):
        """The next message, waiting up to `timeout` seconds; `CLOSED` on the end.

        The one blocking read a transport makes, kept here rather than in the
        connection loop so the end-of-stream rule has a single owner. Three
        answers:

        * a dict - the next message;
        * `None` - nothing arrived within `timeout`: the idle case the caller
          answers with a `ping`;
        * `CLOSED` - the subscriber is closed: the sentinel `close()` wrote, or
          a close whose queue filled and which the collapse emptied. A
          transport stops here.

        The wait runs outside this lock: `queue.Queue` already pairs every `get`
        with every `put`, so a collapse cannot land inside an armed wait - it
        precedes it (the `reload` is already queued) or follows it (it is the
        next read). The lock is taken only for the bookkeeping. The `dropped`
        pre-check is read unlocked on purpose: `dropped` only ever goes False to
        True, so a stale False falls through to the queue, which `close()` then
        fills with `CLOSED`.
        """
        if self.dropped and self.queue.empty():
            return CLOSED
        try:
            message = self.queue.get(timeout=max(0.0, float(timeout)))
        except queue.Empty:
            return None
        if message is CLOSED:
            return CLOSED
        with self._lock:
            return self._take(message)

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
        period) before its thread noticed. One `CLOSED` is queued as that
        wake-up: it is not a dict, so `Bus.publish` could never have queued it,
        and it goes after whatever is already queued, so the transport drains
        what it has and then meets the end. A full queue means the subscriber is
        not reading anyway: dropping the backlog lets the sentinel in.
        """
        with self._lock:
            self.dropped = True
            self._reload_owed = None
            try:
                self.queue.put_nowait(CLOSED)
            except queue.Full:
                try:
                    while True:
                        self.queue.get_nowait()
                except queue.Empty:
                    pass
                self.queue.put_nowait(CLOSED)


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

        Returns the number of subscribers the message was **appended** to. A
        subscriber whose queue was full is not counted: it was reached with a
        `reload` instead of the message, and that collapse is counted on the
        subscriber itself (`overflowed`), because "delivered this message" and
        "told to refetch everything" are different facts and a caller that
        sums them would read the fan-out as wider than it was. A subscriber
        that has left counts as not reached, and is left for `drop()` to remove
        (removal under the publish lock would mean a queue operation under two
        locks, and the subscriber is already unreachable).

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
        The socket's connection loop is already gone by the time a transport
        calls this, but a `drop()` from anywhere else (a watchdog, a shutdown
        thread) must still wake a reader blocked in `get_next`, so it goes
        through `close()` - `leave()` plus the sentinel - not a bare `leave()`.
        """
        with self._lock:
            present = subscriber in self._subscribers
            if present:
                self._subscribers.remove(subscriber)
        subscriber.close()
        return present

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
