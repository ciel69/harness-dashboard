#!/usr/bin/env python3
"""Owner test for the realtime bus and protocol: `realtime/bus.py`, `realtime/protocol.py`.

`.opencode/specs/realtime/requirements.md` requirements 1.2, 4.2 and 4.3, task 2:

    py -3 tests/test_bus.py

The bus is fan-out with one bounded queue per subscriber, and the protocol is
the shape of what it carries:

* one publish reaches every live subscriber once (and a second publish is a
  second message, not a duplicate of the first);
* a subscriber that never drains overflows to **exactly one** `reload`, and it
  keeps collapsing into that same unread `reload` instead of growing a backlog -
  one instruction to re-read, never one per collapse;
* a broken subscriber is removed, `count()` returns to zero, and republishing
  to the removed one is a no-op that does not raise;
* publishing with no subscribers is a no-op and does not raise;
* an envelope stays **under 4 KB**, even with a long scope list - and a list
  that cannot fit becomes one `reload`, not a bigger frame.

Two more tests pin the parts a transport will lean on: a slow subscriber does
not stall the publisher or its peers (requirement 4.2's "non-blocking"), and the
`hello`/`sections_for` pair speaks the registry's own section keys, so an
`invalidate` can be handed to `?sections=` unchanged.

"Non-blocking" is proved by `publish` returning in the publisher's own call with
a full queue waiting behind it, which is a stronger statement than a timing bound
and cannot flake on a loaded machine. Threads appear only where the property is
about a thread - `close()` waking a reader that is blocked - and there the test
joins with a timeout rather than sleeping a fixed time.

Stdlib only, no network, no writes.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.app.realtime import protocol  # noqa: E402
from harness.app.realtime.bus import Bus, CLOSED, Subscriber, QUEUE_SIZE  # noqa: E402
from harness.views.sections import SECTION_REGISTRY, resolve  # noqa: E402

AT = "2026-11-22T19:30:00Z"


def invalidate(revision=7, sections=("ledger",)):
    """A realistic change notice for the tests to carry."""
    return protocol.invalidate_envelope(revision, sections, AT)


class PublishTests(unittest.TestCase):
    """One publish, every live subscriber, once."""

    def test_one_publish_reaches_every_live_subscriber_once(self):
        """Three subscribers, one message each, in the publisher's order."""
        bus = Bus()
        subscribers = [bus.subscribe() for _ in range(3)]
        first = invalidate(1, ["ledger"])
        second = invalidate(2, ["summary.spend"])

        self.assertEqual(bus.publish(first), 3)
        self.assertEqual(bus.publish(second), 3)

        for subscriber in subscribers:
            self.assertEqual(subscriber.messages(), [first, second])

    def test_a_publish_with_no_subscribers_is_a_no_op(self):
        """Nothing listening is the normal state between requests, not an error."""
        bus = Bus()
        self.assertEqual(bus.count(), 0)
        self.assertEqual(bus.publish(invalidate()), 0)   # does not raise
        self.assertEqual(bus.count(), 0)

    def test_publishing_a_non_envelope_is_refused(self):
        """A string on the queue is a transport's unframeable crash, caught here."""
        bus = Bus()
        bus.subscribe()
        with self.assertRaises(TypeError):
            bus.publish("not an envelope")

    def test_a_dropped_subscriber_is_not_published_to(self):
        """Removing a subscriber takes it out of the fan-out, not just out of the count.

        `drop()` closes the subscriber - it holds only the `CLOSED` sentinel, no
        message - so the assertion is that no *message* reached it, not that its
        queue is literally empty.
        """
        bus = Bus()
        kept, gone = bus.subscribe(), bus.subscribe()
        bus.drop(gone)
        self.assertEqual(bus.publish(invalidate()), 1)
        self.assertEqual(gone.messages(), [], "a dropped subscriber received a message")
        self.assertEqual(kept.qsize(), 1)


class OverflowTests(unittest.TestCase):
    """The bounded queue and what happens when it fills."""

    def test_the_queue_is_eight_messages(self):
        """Requirement 4.2: the default bound is eight, and the bus honours it."""
        self.assertEqual(QUEUE_SIZE, 8)
        bus = Bus()
        subscriber = bus.subscribe()
        for revision in range(8):
            bus.publish(invalidate(revision))
        self.assertEqual(subscriber.qsize(), 8)
        self.assertFalse(subscriber.overflowed)

    def test_a_subscriber_that_never_drains_collapses_to_one_reload(self):
        """Requirement 4.2: overflow empties the queue and leaves exactly one `reload`.

        The collapse happens on the publish that finds the queue full: eight
        messages are gone and one `reload` is in their place. Twelve further
        publishes while the subscriber is still not reading fold into that one
        owed `reload` (they do not queue a second instruction), so when the
        drafter finally reads it sees the `reload` and nothing behind it -
        never the twenty messages it missed and never two reloads.
        """
        bus = Bus()
        subscriber = bus.subscribe()
        for revision in range(QUEUE_SIZE):
            bus.publish(invalidate(revision))
        self.assertEqual(subscriber.qsize(), QUEUE_SIZE)

        bus.publish(invalidate(QUEUE_SIZE))   # the queue was full: the collapse
        self.assertEqual(subscriber.overflowed, 1)
        self.assertEqual(subscriber.qsize(), 1)
        self.assertEqual(subscriber.messages()[0]["type"], protocol.RELOAD)

        bus.publish(invalidate(QUEUE_SIZE + 1))
        for revision in range(QUEUE_SIZE + 2, 20):   # twelve more, unread
            bus.publish(invalidate(revision))

        waiting = subscriber.messages()
        self.assertEqual([message["type"] for message in waiting], [protocol.RELOAD])
        self.assertEqual(waiting[0]["payload"]["reason"], protocol.BEHIND)
        self.assertEqual(waiting[0]["revision"], 19)   # the last one it missed
        self.assertEqual(subscriber.qsize(), 0)

    def test_the_reload_names_the_revision_that_was_missed(self):
        """The collapse's `revision` is the publish that found the queue full."""
        bus = Bus()
        subscriber = bus.subscribe()
        for revision in range(QUEUE_SIZE):
            bus.publish(invalidate(revision))
        bus.publish(invalidate(4711))         # overflow: the reload takes this revision
        self.assertEqual(subscriber.messages()[0]["revision"], 4711)

    def test_every_further_publish_overflows_again_into_one_reload(self):
        """The collapse is not a one-off: a dead subscriber never grows a backlog.

        After the first collapse the queue is one `reload` deep and the
        subscriber is still not reading, so every further publish folds into that
        same unread `reload` instead of queueing another. The check is on the
        total: twenty publishes never produce more than one message, and its
        revision names the last one the drafter missed.
        """
        bus = Bus()
        subscriber = bus.subscribe()
        for revision in range(QUEUE_SIZE):
            bus.publish(invalidate(revision))
        bus.publish(invalidate(100))         # first collapse
        self.assertEqual(subscriber.qsize(), 1)

        for revision in range(200, 200 + 2 * QUEUE_SIZE):
            bus.publish(invalidate(revision))
        self.assertEqual(subscriber.qsize(), 1)              # bounded, not 20

        waiting = subscriber.messages()
        self.assertEqual(len(waiting), 1)
        self.assertEqual(waiting[0]["type"], protocol.RELOAD)
        self.assertEqual(waiting[0]["revision"], 200 + 2 * QUEUE_SIZE - 1)
        self.assertEqual(subscriber.overflowed, 1)

    def test_a_slow_subscriber_does_not_stall_the_publisher_or_its_peers(self):
        """Requirement 4.2: publish returns with a full queue behind it.

        No clock is read: the publisher's call returning at all *is* the
        property - a blocking put would never return here. The fast peer still
        gets every single message, in order, while the slow one is collapsed to
        a single `reload` on the publish that finds it full.
        """
        bus = Bus()
        slow = bus.subscribe()
        fast = bus.subscribe()
        seen = []
        for revision in range(30):
            bus.publish(invalidate(revision))    # never blocks
            seen.extend(fast.messages())         # drains, as a transport would

        self.assertEqual([message["revision"] for message in seen], list(range(30)))
        slow_waiting = slow.messages()
        self.assertEqual(slow_waiting[0]["type"], protocol.RELOAD)
        self.assertLessEqual(len(slow_waiting), QUEUE_SIZE)

    def test_a_subscriber_that_drains_in_time_never_overflows(self):
        """A reader keeping up sees every message, and no reload."""
        bus = Bus()
        subscriber = bus.subscribe()
        seen = []
        for revision in range(50):
            bus.publish(invalidate(revision))
            seen.extend(subscriber.messages())
        self.assertEqual([message["revision"] for message in seen], list(range(50)))
        self.assertEqual(subscriber.overflowed, 0)


class SubscriberLifecycleTests(unittest.TestCase):
    """Requirement 4.3: a broken connection removes the subscriber; the count returns to zero."""

    def test_a_broken_subscriber_is_removed_and_the_count_returns_to_zero(self):
        bus = Bus()
        first, second = bus.subscribe(), bus.subscribe()
        self.assertEqual(bus.count(), 2)

        first.leave()                        # the transport saw the socket close
        self.assertTrue(bus.drop(first))
        self.assertEqual(bus.count(), 1)

        bus.drop(second)
        self.assertEqual(bus.count(), 0)

    def test_dropping_twice_does_not_go_below_zero(self):
        """A cleanup racing a watchdog must not decrement someone else's subscriber."""
        bus = Bus()
        kept, gone = bus.subscribe(), bus.subscribe()
        self.assertTrue(bus.drop(gone))
        self.assertFalse(bus.drop(gone))
        self.assertEqual(bus.count(), 1)
        self.assertEqual(bus.publish(invalidate()), 1)
        self.assertEqual(kept.qsize(), 1)

    def test_a_subscriber_that_has_left_receives_nothing(self):
        """Between the socket closing and `drop()`, a publish is still a no-op for it."""
        bus = Bus()
        subscriber = bus.subscribe()
        subscriber.leave()
        bus.publish(invalidate())
        self.assertEqual(subscriber.qsize(), 0)

    def test_close_removes_every_subscriber(self):
        """The server shutting down behind its connections."""
        bus = Bus()
        for _ in range(3):
            bus.subscribe()
        self.assertEqual(bus.close(), 3)
        self.assertEqual(bus.count(), 0)

    def test_a_transport_can_drain_a_subscriber_and_see_empty(self):
        """The transport's own loop: `get_nowait` on an empty queue is `None`."""
        bus = Bus()
        subscriber = bus.subscribe()
        self.assertIsNone(subscriber.get_nowait())
        bus.publish(invalidate())
        self.assertEqual(subscriber.get_nowait()["type"], protocol.INVALIDATE)
        self.assertIsNone(subscriber.get_nowait())
        self.assertTrue(subscriber.empty())

    def test_a_closed_subscriber_reads_the_sentinel_not_a_message(self):
        """A closed subscriber answers `CLOSED`, never `None` (which is idle)."""
        bus = Bus()
        subscriber = bus.subscribe()
        subscriber.close()
        self.assertIs(subscriber.get_nowait(), CLOSED)
        self.assertIs(subscriber.get_next(0.0), CLOSED)
        self.assertEqual(subscriber.messages(), [])

    def test_a_reader_blocked_on_a_closed_subscriber_is_woken(self):
        """Requirement 4.3: `close()` wakes a thread waiting in `get_next`."""
        bus = Bus()
        subscriber = bus.subscribe()
        answers = []

        def read():
            answers.append(subscriber.get_next(30.0))

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        time.sleep(0.05)                # let it reach the wait
        subscriber.close()
        reader.join(timeout=5.0)
        self.assertFalse(reader.is_alive(), "close() left the reader blocked")
        self.assertEqual(answers, [CLOSED])


class CollapseIsNotMissedTests(unittest.TestCase):
    """The contract step 1 of the round-two brief names: a collapse cannot be missed."""

    def test_a_reload_pending_when_a_reader_looks_is_what_it_reads(self):
        """A collapse between two reads is seen by the next read, not skipped.

        The reader drains, the publisher overflows the queue to one `reload`, and
        the reader's next read is that `reload` - not an emptied queue and then
        silence. The owed `reload` is cleared once read, so a *second* collapse
        then assembles a fresh one, which is exactly what "one reload per
        collapse" means.
        """
        bus = Bus()
        subscriber = bus.subscribe()
        for revision in range(QUEUE_SIZE):
            bus.publish(invalidate(revision))
        self.assertEqual(len(subscriber.messages()), QUEUE_SIZE)   # drained

        for revision in range(QUEUE_SIZE + 3):                    # refill + overflow
            bus.publish(invalidate(100 + revision))
        first = subscriber.get_next(0.0)
        self.assertEqual(first["type"], protocol.RELOAD)
        self.assertEqual(first["payload"]["reason"], protocol.BEHIND)

        for revision in range(QUEUE_SIZE):                       # refill again
            bus.publish(invalidate(200 + revision))
        bus.publish(invalidate(999))                             # second collapse
        second = subscriber.get_next(0.0)
        self.assertEqual(second["type"], protocol.RELOAD)
        self.assertEqual(second["revision"], 999)

    def test_a_second_overflow_before_the_reload_is_read_does_not_queue_another(self):
        """One unread `reload`, one instruction: a second overflow folds into it.

        Without this a subscriber that never reads accumulates one `reload` per
        collapse, and its queue grows without bound - the memory leak the bound
        exists to prevent.
        """
        bus = Bus()
        subscriber = bus.subscribe()
        for revision in range(QUEUE_SIZE):
            bus.publish(invalidate(revision))
        bus.publish(invalidate(500))            # first collapse: one reload owed
        for revision in range(50):              # fifty more overflows, never read
            bus.publish(invalidate(600 + revision))
        self.assertEqual(subscriber.qsize(), 1, "a dead subscriber grew a backlog")
        self.assertEqual(subscriber.overflowed, 1)
        reload = subscriber.messages()[0]
        self.assertEqual(reload["type"], protocol.RELOAD)
        self.assertEqual(reload["revision"], 649)   # the newest revision it missed


class EnvelopeTests(unittest.TestCase):
    """The shape and the 4 KB ceiling (requirement 1.2)."""

    def test_the_envelope_has_the_protocol_shape(self):
        """`{"v", "type", "revision", "at", "payload"}` on every type."""
        message = protocol.hello_envelope(4711, True, AT)
        self.assertEqual(set(message), {"v", "type", "revision", "at", "payload"})
        self.assertEqual(message["v"], protocol.PROTOCOL_VERSION)
        self.assertEqual(message["type"], protocol.HELLO)
        self.assertEqual(message["revision"], 4711)
        self.assertEqual(message["at"], AT)
        self.assertEqual(message["payload"], {"journal": True})
        self.assertTrue(protocol.is_valid(message))

    def test_hello_says_whether_the_journal_is_readable(self):
        """Requirement 2.3's answer reaches the client in `hello`."""
        self.assertEqual(protocol.hello_envelope(5, False, AT)["payload"],
                         {"journal": False})

    def test_each_type_assembles_and_validates(self):
        """Five types, five payloads, all of them valid frames."""
        messages = {
            protocol.HELLO: protocol.hello_envelope(1, True, AT),
            protocol.INVALIDATE: invalidate(2, ["ledger", "summary.spend"]),
            protocol.JOB: protocol.job_envelope(2, "abc123", protocol.JOB_FINISHED, AT,
                                                exit_code=0, ok=True),
            protocol.PING: protocol.ping_envelope(3, AT),
            protocol.RELOAD: protocol.reload_envelope(4, protocol.BEHIND, AT),
        }
        self.assertEqual(set(messages), set(protocol.ENVELOPE_TYPES))
        for kind, message in messages.items():
            self.assertEqual(message["type"], kind)
            self.assertTrue(protocol.is_valid(message), kind)
        self.assertEqual(messages[protocol.INVALIDATE]["payload"]["sections"],
                         ["ledger", "summary.spend"])

    def test_an_unknown_type_is_refused(self):
        """A type no client handles is a message that silently does nothing."""
        with self.assertRaises(ValueError):
            protocol.envelope("action", 1, AT)

    def test_an_envelope_stays_under_4_kb_with_a_long_scope_list(self):
        """Requirement 1.2: even a scope list long enough to look like a payload fits.

        Thirty section names - more than the registry names - is ~470 bytes, and
        a full change of every summary block still arrives as one ordinary
        `invalidate`. The ceiling is not reached by a real change, which is
        what makes it a ceiling and not a tax.
        """
        names = ["summary.%s" % key.split(".", 1)[1]
                 for key in sorted(SECTION_REGISTRY) if key.startswith("summary.")]
        self.assertGreaterEqual(len(names), 20)
        message = protocol.invalidate_envelope(4711, names, AT)
        self.assertEqual(message["type"], protocol.INVALIDATE)
        self.assertEqual(len(json.loads(protocol.wire(message))["payload"]["sections"]),
                         len(names))
        self.assertLess(protocol.size(message), protocol.MAX_BYTES)

        # A hundred scopes was never seen on the wire and still fits; the
        # measured frame is small next to the 2 MB payload it replaces.
        wide = protocol.invalidate_envelope(4711, ["scope.number.%04d" % i for i in range(100)], AT)
        self.assertEqual(wide["type"], protocol.INVALIDATE)
        self.assertLess(protocol.size(wide), protocol.MAX_BYTES)

    def test_a_scope_list_that_cannot_fit_becomes_one_reload(self):
        """The ceiling is a rule, not a hope: an oversize list collapses, never grows.

        ~300 names is 5 513 bytes - over the 4 KB a frame may be - so the
        subscriber is told to read everything again instead of being sent a
        frame a client cannot read.
        """
        huge = ["scope.number.%04d" % index for index in range(300)]
        with self.assertRaises(protocol.EnvelopeTooLarge):
            protocol.envelope(protocol.INVALIDATE, 99, AT, {"sections": huge})
        message = protocol.invalidate_envelope(99, huge, AT)
        self.assertEqual(message["type"], protocol.RELOAD)
        self.assertEqual(message["payload"]["reason"], protocol.OVERSIZE)
        self.assertEqual(message["revision"], 99)
        self.assertLess(protocol.size(message), protocol.MAX_BYTES)

    def test_envelope_refuses_a_frame_over_the_limit(self):
        """`envelope()` is the floor: nothing bigger than `MAX_BYTES` leaves it."""
        with self.assertRaises(protocol.EnvelopeTooLarge):
            protocol.envelope(protocol.INVALIDATE, 1, AT,
                              {"sections": ["x" * 5000]})

    def test_wire_is_utf8_json_and_size_measures_it(self):
        """The measured bytes are the bytes a transport writes."""
        message = invalidate(1, ["summary.spend"])
        self.assertEqual(protocol.size(message), len(protocol.wire(message)))
        self.assertEqual(json.loads(protocol.wire(message)), message)
        self.assertLess(protocol.size(message), 200)      # a notice, not a payload
    def test_is_valid_rejects_a_malformed_frame(self):
        """A read-side check judges, it does not raise."""
        for broken in (None, "x", {}, {"v": 1},
                       {"v": 1, "type": "nope", "revision": 1, "at": AT, "payload": {}},
                       {"v": 1, "type": protocol.PING, "revision": 1, "at": AT,
                        "payload": "not a dict"}):
            self.assertFalse(protocol.is_valid(broken), broken)


class SectionsTests(unittest.TestCase):
    """The bridge from a changed source to an `invalidate`, read from the registry."""

    def test_a_changed_source_names_the_sections_it_reaches(self):
        """`ledger` reaches the sections that read the ledger, and nothing else."""
        reached = protocol.sections_for(["ledger"])
        self.assertIn("ledger", reached)
        self.assertIn("summary.spend", reached)
        self.assertIn("summary.credits", reached)
        self.assertNotIn("overhead", reached)
        self.assertNotIn("summary.overhead", reached)
        # Nothing that reads only someone else's source is dragged in with it.
        # `summary.sessions` reads the store and the session facts, never the
        # ledger; `evals` reads its own JSONL. (`summary.agents`,
        # `summary.specsOnDisk` and `summary.sync` *do* read the ledger - they
        # are cut to the window its rows define - so they are expected rather
        # than excluded, and `tests/test_sections.py` proves that by touching
        # the file.)
        self.assertNotIn("summary.sessions", reached)
        self.assertNotIn("evals", reached)

    def test_a_nested_source_label_is_matched_by_its_parent(self):
        """A producer's nested label is reached by the registry's parent one."""
        self.assertIn("ledger", protocol.sections_for(["journal.events"]))
        self.assertIn("summary.sync", protocol.sections_for(["journal.spans"]))
        # A section that reads plain `sessionFacts` is reached by its own label
        # exactly, and by a producer label nested under it.
        self.assertIn("summary.sessions", protocol.sections_for(["sessionFacts"]))
        self.assertIn("summary.sessions", protocol.sections_for(["sessionFacts.rows"]))
        # A label the registry does not read reaches the sections it does read:
        # `journal` is read by the ledger, sync and aggregation blocks.
        self.assertIn("summary.sync", protocol.sections_for(["journal"]))

    def test_nothing_changed_names_nothing(self):
        """The caller with nothing to say sends nothing."""
        self.assertEqual(protocol.sections_for([]), [])
        self.assertEqual(protocol.sections_for(None), [])

    # The sections a changed *file* or journal entry never moves: the clock,
    # the server context, the policy table and the build root are not inputs a
    # producer writes. Naming them would be an `invalidate` the client cannot
    # act on, which is exactly the lie requirement 3.1 forbids.
    NOT_SOURCE_DRIVEN = frozenset({
        "allowRun", "evalTasks", "generatedAt", "revision", "sources",
        "summary.build", "summary.generatedAt", "summary.limits",
    })

    def test_every_answered_name_is_a_real_section(self):
        """An `invalidate` can be handed to `?sections=` unchanged."""
        reached = protocol.sections_for(["ledger", "journal", "overhead", "evals",
                                         "rules", "reviews", "pricing", "account",
                                         "orca", "sessionFacts", "agents", "logs",
                                         "proposals", "specs", "repos"])
        self.assertEqual(sorted(reached),
                         sorted(set(SECTION_REGISTRY) - self.NOT_SOURCE_DRIVEN))
        for name in reached:
            self.assertEqual(resolve(name), name)

    def test_the_result_is_stable_whatever_the_order(self):
        """Two frames of one change are equal, so a client sees one change twice."""
        first = protocol.sections_for(["ledger", "journal"])
        second = protocol.sections_for(["journal", "ledger"])
        self.assertEqual(first, second)
        self.assertEqual(first, sorted(first))

    def test_the_briefs_scope_vocabulary_reaches_the_registry(self):
        """The four names the brief uses as examples are registry keys."""
        for label in ("journal", "ledger", "overhead", "pricing", "account",
                      "rules", "reviews", "evals", "orca"):
            self.assertTrue(any(label in spec.sources
                                or any(source.startswith(label + ".")
                                       for source in spec.sources)
                                for spec in SECTION_REGISTRY.values()),
                            "%r reaches no section" % label)


class ProtocolIsTransportFreeTests(unittest.TestCase):
    """`protocol.py` and `bus.py` shape and carry; the framing is someone else's."""

    def test_the_modules_import_no_transport(self):
        """No `http.server`, no `socket`: SSE and WebSocket frame the same dict."""
        for name in ("protocol.py", "bus.py"):
            path = os.path.join(ROOT, "harness", "app", "realtime", name)
            with open(path, "r", encoding="utf-8") as handle:
                source = handle.read()
            for forbidden in ("import http", "import socket", "from http",
                              "from socket"):
                self.assertNotIn(forbidden, source, "%s imports a transport" % name)

    def test_a_subscriber_is_what_a_transport_drains(self):
        """`Subscriber` is the queue plus a leave; the bus is the only writer."""
        bus = Bus()
        subscriber = bus.subscribe(label="sse-1")
        self.assertIsInstance(subscriber, Subscriber)
        self.assertEqual(subscriber.label, "sse-1")
        self.assertFalse(subscriber.dropped)


if __name__ == "__main__":
    unittest.main(verbosity=2)
