#!/usr/bin/env python3
"""Owner test for the realtime bus and protocol: `realtime/bus.py`, `realtime/protocol.py`.

`.opencode/specs/realtime/requirements.md` requirements 1.2, 4.2 and 4.3, task 2:

    py -3 tests/test_bus.py

The bus is fan-out with one bounded queue per subscriber, and the protocol is
the shape of what it carries:

* one publish reaches every live subscriber once (and a second publish is a
  second message, not a duplicate of the first);
* a subscriber that never drains overflows to **exactly one** `reload` and an
  empty queue - and it keeps collapsing, one `reload` each time, instead of
  growing;
* a broken subscriber is removed, `count()` returns to zero, and republishing
  to the removed one is a no-op that does not raise;
* publishing with no subscribers is a no-op and does not raise;
* an envelope stays **under 4 KB**, even with a long scope list - and a list
  that cannot fit becomes one `reload`, not a bigger frame.

Two more tests pin the parts a transport will lean on: a slow subscriber does
not stall the publisher or its peers (requirement 4.2's "non-blocking"), and the
`hello`/`sections_for` pair speaks the registry's own section keys, so an
`invalidate` can be handed to `?sections=` unchanged.

No threads are created: "non-blocking" is proved by `publish` returning in the
publisher's own call with a full queue waiting behind it, which is a stronger
statement than a timing bound and cannot flake on a loaded machine.

Stdlib only, no network, no writes.
"""

from __future__ import annotations

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.app.realtime import protocol  # noqa: E402
from harness.app.realtime.bus import Bus, Subscriber, QUEUE_SIZE  # noqa: E402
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
        """Removing a subscriber takes it out of the fan-out, not just out of the count."""
        bus = Bus()
        kept, gone = bus.subscribe(), bus.subscribe()
        bus.drop(gone)
        self.assertEqual(bus.publish(invalidate()), 1)
        self.assertEqual(gone.qsize(), 0)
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
        messages are gone and one `reload` is in their place. A publish after
        that appends normally (the queue is one message deep again) and fills
        on the eighth, so when the drafter finally reads it sees the `reload`
        followed by at most `QUEUE_SIZE - 1` newer messages - never the twenty
        it missed.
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

        for revision in range(QUEUE_SIZE + 1, 20):   # twelve more, unread
            bus.publish(invalidate(revision))

        waiting = subscriber.messages()
        self.assertEqual(waiting[0]["type"], protocol.RELOAD)
        self.assertEqual(waiting[0]["payload"]["reason"], protocol.BEHIND)
        self.assertLessEqual(len(waiting), QUEUE_SIZE)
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

        After the first collapse the queue is one message deep and refills one
        per publish, so the bound is eight *after* the collapse - the subscriber
        is a bounded window on the last eight messages, not an eight-message
        history of everything since it stopped reading. The check is on the
        total: twenty publishes never produce more than one queue's worth.
        """
        bus = Bus()
        subscriber = bus.subscribe()
        for revision in range(QUEUE_SIZE):
            bus.publish(invalidate(revision))
        bus.publish(invalidate(100))         # first collapse
        self.assertEqual(subscriber.qsize(), 1)

        for revision in range(200, 200 + 2 * QUEUE_SIZE):
            bus.publish(invalidate(revision))
        self.assertLessEqual(subscriber.qsize(), QUEUE_SIZE)   # bounded, not 20

        waiting = subscriber.messages()
        self.assertLessEqual(len(waiting), QUEUE_SIZE)
        self.assertEqual(waiting[-1]["revision"], 200 + 2 * QUEUE_SIZE - 1)
        self.assertGreaterEqual(subscriber.overflowed, 1)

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
        """Four types, four payloads, all of them valid frames."""
        messages = {
            protocol.HELLO: protocol.hello_envelope(1, True, AT),
            protocol.INVALIDATE: invalidate(2, ["ledger", "summary.spend"]),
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
        self.assertNotIn("summary.agents", reached)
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
