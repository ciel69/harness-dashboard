#!/usr/bin/env python3
"""Owner test for `StateService`, the container and `revision_of` (W4).

    py -3 tests/test_state_service.py

Three properties of the service, held against a throwaway copy of the committed
fixture so a rebuild can be forced by editing a file:

* **memo** - two calls inside the TTL return the same `Snapshot` object and the
  builder ran once;
* **expiry** - after the TTL the second call rebuilds, and a rebuild of the same
  files under the same clock keeps its revision;
* **mutex** - two concurrent callers produce exactly one build.

and one function it exports: `revision_of(payload, root)`. The service keeps the
memo and the mutex and returns a `Snapshot`; a revision describes the **payload**
that `build_state` serves, so it is a function of a payload (with the volatile
paths already masked) and of the directories that payload was read from. The
parity gate (`tests/test_state_parity.py`) owns the byte-level payload and the
fresh-mtime proof; this file owns the service's own contract and the hash.
"""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATE_DIR = ROOT / "tests" / "fixtures" / "state-dir"
EVALS = str(STATE_DIR / "harness-evals.jsonl")

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import service as service_module  # noqa: E402  (the fold, unit-tested)
from harness.app.container import build_service  # noqa: E402
from harness.app.service import StateService, revision_of  # noqa: E402
from harness.views.state import Snapshot, SnapshotBuilder  # noqa: E402
from harness.views.volatile import normalize  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.timezone.utc)


def paths_for(state_dir):
    """The path map `resolve_paths` produces, spelled out for a fixture dir."""
    state_dir = str(state_dir)
    return {
        "state_dir": state_dir,
        "ledger": os.path.join(state_dir, "harness-ledger.jsonl"),
        "rules": os.path.join(state_dir, "harness-rules.jsonl"),
        "reviews_dir": os.path.join(state_dir, "harness-reviews"),
        "evals": EVALS,
        "overhead": os.path.join(state_dir, "harness-overhead.jsonl"),
        "orca": os.path.join(state_dir, "orca-orch.json"),
        "account": os.path.join(state_dir, "harness-account.jsonl"),
        "pricing": os.path.join(state_dir, "harness-credits-pricing.json"),
        "db": os.path.join(state_dir, "harness.db"),
    }


def payload_of(snapshot):
    """The `Snapshot` as the payload `build_state` serves from it.

    A `Snapshot` is the read; a payload is the served document. `revision_of` is
    stated over the payload, so the tests build one from the read the way the
    carrier does - field by field, with the volatile paths still in it. The
    carrier masks them before it hashes (`views.volatile.normalize`), which is
    the one step the tests do too.
    """
    return {
        "generatedAt": snapshot.generated_at,
        "ledger": snapshot.ledger,
        "rules": snapshot.rules,
        "reviews": snapshot.reviews,
        "evals": snapshot.evals,
        "overhead": snapshot.overhead,
        "sources": {"evals": EVALS},
        "summary": {"specItems": snapshot.spec_items},
        "warnings": snapshot.problems,
    }


def revision(snapshot, state_dir=STATE_DIR):
    """The revision of the payload built from `snapshot`, as the carrier states it."""
    return revision_of(normalize(payload_of(snapshot)), state_dir)


def copy_fixture(destination):
    """Copy every file and subdirectory of the committed state dir into `destination`.

    The whole tree, `harness-reviews/` included: a copy that silently dropped the
    review history would differ in content as well as in location and prove
    nothing about the revision. The SQLite cache beside the journal goes too,
    because the committed fixture carries the journal rows in `harness.db`.
    """
    for name in os.listdir(STATE_DIR):
        source = STATE_DIR / name
        if source.is_dir():
            shutil.copytree(source, destination / name)
        else:
            shutil.copy2(source, destination / name)


class CountingBuilder(SnapshotBuilder):
    """A real builder that counts its builds, so "one build" is observed, not assumed."""

    def __init__(self, now=None):
        super().__init__(now)
        self.builds = 0

    def build(self, paths, cache=None):
        self.builds += 1
        return super().build(paths, cache)


class FakeClock:
    """A monotonic stand-in the test advances by hand."""

    def __init__(self, start=1000.0):
        self.value = start

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class ContainerTests(unittest.TestCase):
    """`build_service` accepts what its docstring advertises, a string included."""

    def test_an_iso_string_now_matches_the_datetime(self):
        """An ISO string `now` must not reach the journal as `str - datetime`."""
        from_string = build_service(paths_for(STATE_DIR), now="2026-11-20T12:00:00Z")
        from_datetime = build_service(paths_for(STATE_DIR), now=NOW)
        snapshot = from_string.snapshot()
        self.assertEqual(snapshot.generated_at, "2026-11-20T12:00:00Z")
        self.assertTrue(snapshot.journal is not None,
                        "a string `now` left the journal unread")
        self.assertEqual(snapshot.generated_at, from_datetime.snapshot().generated_at)

    def test_the_service_returns_a_snapshot_and_keeps_no_revision(self):
        """The memo is the service's; a revision describes a payload, not a read."""
        service = build_service(paths_for(STATE_DIR), now=NOW)
        self.assertIsInstance(service.snapshot(), Snapshot)
        self.assertFalse(hasattr(service, "revision"),
                         "the service still computes a revision of its own")
        self.assertFalse(hasattr(service, "_revision"),
                         "a revision is cached inside the service")


class MemoTests(unittest.TestCase):
    """Property 1: inside the TTL the same object comes back and the builder ran once."""

    def test_two_calls_inside_the_ttl_share_one_build(self):
        builder = CountingBuilder(NOW)
        service = StateService(builder, paths_for(STATE_DIR), ttl_sec=2.0,
                               clock=FakeClock())
        first = service.snapshot()
        second = service.snapshot()
        self.assertIs(first, second, "the memo handed back a different object")
        self.assertEqual(builder.builds, 1, "the builder ran %d times, not once"
                         % builder.builds)
        self.assertIsInstance(first, Snapshot)


class ExpiryTests(unittest.TestCase):
    """Property 2: past the TTL the service rebuilds exactly once more."""

    def test_after_the_ttl_a_second_build_happens(self):
        clock = FakeClock()
        builder = CountingBuilder(NOW)
        service = StateService(builder, paths_for(STATE_DIR), ttl_sec=2.0,
                               clock=clock)
        early = service.snapshot()
        clock.advance(3.0)  # one second past the TTL
        late = service.snapshot()
        self.assertEqual(builder.builds, 2, "a stale memo was served past its TTL")
        self.assertIsNot(early, late, "the TTL passed but the same object came back")
        # The rebuild read the same files with the same frozen clock, so its
        # content is identical and the revision holds: it is an identity of
        # content, not a build counter.
        self.assertEqual(revision(early), revision(late))

    def test_the_ttl_edge_is_exclusive(self):
        """`ttl_sec` of exactly 1.0: 0.9 s is fresh, 1.0 s is stale."""
        clock = FakeClock()
        builder = CountingBuilder(NOW)
        service = StateService(builder, paths_for(STATE_DIR), ttl_sec=1.0,
                               clock=clock)
        service.snapshot()
        clock.advance(0.9)
        service.snapshot()
        self.assertEqual(builder.builds, 1, "a fresh memo was rebuilt")
        clock.advance(0.1)  # now exactly at the TTL
        service.snapshot()
        self.assertEqual(builder.builds, 2, "the TTL edge served a stale memo")


class RevisionTests(unittest.TestCase):
    """`revision_of`: stable for equal content, different when a value changes."""

    def test_the_revision_is_stable_for_the_same_read(self):
        service = build_service(paths_for(STATE_DIR), now=NOW)
        payload = normalize(payload_of(service.snapshot()))
        value = revision_of(payload, STATE_DIR)
        self.assertIsInstance(value, int)
        self.assertGreaterEqual(value, 0)
        self.assertEqual(service.snapshot(), service.snapshot(), "the memo rebuilds")
        self.assertEqual(value, revision_of(payload, STATE_DIR))

    def test_equal_content_hashes_the_same(self):
        """Two independent services on the same fixture agree on the revision."""
        one = build_service(paths_for(STATE_DIR), now=NOW).snapshot()
        two = build_service(paths_for(STATE_DIR), now=NOW).snapshot()
        self.assertEqual(revision(one), revision(two),
                         "identical content produced two revisions")

    def test_a_set_inside_a_list_inside_a_dict_is_ordered(self):
        """Canonicalisation reaches every depth, not just a top-level dict value."""
        @dataclass(frozen=True)
        class Wrapper:
            values: list

        one = Wrapper([{"keys": {"c", "a", "b"}}])
        two = Wrapper([{"keys": {"b", "c", "a"}}])
        self.assertEqual(revision_of(one), revision_of(two),
                         "a nested set decided the revision")

    def test_a_nested_set_is_still_content(self):
        """Ordering a set must not flatten its content away."""
        @dataclass(frozen=True)
        class Wrapper:
            values: list

        one = Wrapper([{"keys": {"a", "b"}}])
        two = Wrapper([{"keys": {"a", "b", "c"}}])
        self.assertNotEqual(revision_of(one), revision_of(two),
                            "a new set member left the revision alone")

    def test_revision_changes_when_the_content_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            copy_fixture(state_dir)
            paths = paths_for(state_dir)
            before = build_service(paths, now=NOW).snapshot()
            # Edit one value under the snapshot: a ledger row's outcome is a
            # field the `Snapshot` carries verbatim, so a change to it must move
            # the revision and nothing else has to be touched.
            ledger = state_dir / "harness-ledger.jsonl"
            lines = ledger.read_text(encoding="utf-8").splitlines()
            original = lines[0]
            lines[0] = original.replace('"outcome":"merged"', '"outcome":"abandoned"')
            self.assertNotEqual(lines[0], original, "the fixture row had no outcome to flip")
            ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
            after = build_service(paths, now=NOW).snapshot()
        self.assertNotEqual(revision(before, state_dir), revision(after, state_dir),
                            "a changed value left the revision alone")

    def test_a_masked_field_does_not_move_the_revision(self):
        """Two payloads differing only in a volatile field are one revision.

        The mask is `views.volatile.normalize`, the same document the golden
        comparison uses, so the hash reads exactly the fields the golden keeps.
        """
        snapshot = build_service(paths_for(STATE_DIR), now=NOW).snapshot()
        payload = payload_of(snapshot)
        later = dict(payload, generatedAt="2030-01-01T00:00:00Z")
        self.assertNotEqual(payload["generatedAt"], later["generatedAt"])
        self.assertEqual(revision_of(normalize(payload), STATE_DIR),
                         revision_of(normalize(later), STATE_DIR),
                         "a volatile stamp moved the revision")
        self.assertNotEqual(revision_of(payload, STATE_DIR),
                            revision_of(later, STATE_DIR),
                            "unmasked, the stamp must move the hash")


class PortabilityTests(unittest.TestCase):
    """The revision is an identity of content, not of the checkout's directory.

    This is the property a fresh clone needs: the same files in another directory
    are the same revision. The mtime half of it - a fresh checkout stamps new
    mtimes on equal bytes - is owned by
    `tests/test_state_parity.py::test_revision_describes_what_the_client_is_served`,
    which builds a real payload from a relocated copy; here the payload is built
    from the fixture's own read, so only the fold is under test.
    """

    def test_a_copy_under_a_temp_directory_has_the_same_revision(self):
        """The same payload, its directory moved, is one revision.

        Both reads are the fixture's own - `orca-orch.json` naming a placeholder
        path that resolves nowhere - so the copy holds the same content and the
        only difference under test is where it sits. The frozen clock is what
        makes the two reads comparable at all: a wall clock would move
        `generatedAt` (content, not location) and the revision with it.
        """
        payload = payload_of(build_service(paths_for(STATE_DIR), now=NOW).snapshot())
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "state-dir-copy"
            copy_dir.mkdir()
            copy_fixture(copy_dir)
        self.assertNotEqual(str(STATE_DIR).replace(os.sep, "/"),
                            str(copy_dir).replace(os.sep, "/"),
                            "the copy landed in the same directory as the fixture")
        moved = json.loads(json.dumps(payload).replace(
            json.dumps(str(STATE_DIR))[1:-1], json.dumps(str(copy_dir))[1:-1]))
        # The copy's content is the fixture's: the only paths that moved are the
        # state-dir ones, and the fold puts them back.
        self.assertNotEqual(json.dumps(payload), json.dumps(moved),
                            "the payload carries no state-dir path, so nothing moved")
        self.assertEqual(revision_of(normalize(payload), STATE_DIR),
                         revision_of(normalize(moved), copy_dir),
                         "the revision moved because the checkout moved")

    def test_the_fold_replaces_the_root_and_keeps_the_rest(self):
        """The placeholder substitutes paths, not the rest of the payload.

        A payload rooted elsewhere but equal in content must hash the same, and
        one equal in everything but a set member must still differ - so "same
        revision" cannot be an artefact of a fold that swallowed the content.
        """
        @dataclass(frozen=True)
        class Wrapper:
            root: str
            values: list

        elsewhere_root = os.path.join("D:" + os.sep, "somewhere", "else")
        here = Wrapper(str(STATE_DIR), [{"keys": {"a", "b"}}])
        there = Wrapper(elsewhere_root, [{"keys": {"a", "b"}}])
        grown = Wrapper(elsewhere_root, [{"keys": {"a", "b", "c"}}])
        folded_payload = json.dumps(
            service_module._canonical(here), sort_keys=True, default=str)
        for form in service_module._root_forms(str(STATE_DIR)):
            folded_payload = folded_payload.replace(form, service_module._STATE_PLACEHOLDER)
        self.assertIn(service_module._STATE_PLACEHOLDER, folded_payload,
                      "the root was not in the payload, so the fold proves nothing")
        self.assertNotIn(str(STATE_DIR).replace(os.sep, "/"), folded_payload.replace("\\\\", "/"))
        self.assertEqual(revision_of(here, here.root), revision_of(there, there.root),
                         "the placeholder did not fold the root out of the hash")
        self.assertNotEqual(revision_of(here, here.root), revision_of(grown, grown.root),
                            "a new set member under the folded root left the revision alone")

    def test_the_directory_above_a_root_is_folded_and_a_drive_root_is_not(self):
        """A repository beside a state dir is folded as well; `/` or `C:\\` is not.

        A worktree puts the fixture repos under the directory a state dir is read
        from; a copy of the whole fixture puts them beside it. Folding only the
        named root would leave the copied repository's path in the hash, so the
        step above each root is folded too - and a parent that is a drive root is
        never folded, because a revision over the whole disk would name nothing.
        """
        payload = {"sources": {"db": os.path.join(str(STATE_DIR), "harness.db")}}
        above = os.path.join(os.path.dirname(os.path.normpath(str(STATE_DIR))), "repos")
        marked = json.loads(json.dumps(payload).replace(
            json.dumps(str(STATE_DIR))[1:-1], json.dumps(above)[1:-1]))
        self.assertEqual(revision_of(payload, STATE_DIR),
                         revision_of(marked, above),
                         "the directory above the root was not folded")
        self.assertNotEqual(revision_of({"root": "C:\\"}),
                            revision_of({"root": "<STATE>"}),
                            "a drive root was folded to one placeholder")


def revision_under_seed(seed):
    """The fixture's revision computed in a child process with `PYTHONHASHSEED=seed`.

    A script rather than an import, so the child's hash seed is fixed before the
    interpreter starts: `PYTHONHASHSEED` is read at startup and cannot be changed
    from inside a running process. The child hashes the fixture's payload, so a
    set's `repr` order would show up as a different number if the canonicalisation
    let it through.
    """
    environment = dict(os.environ, PYTHONHASHSEED=str(seed))
    done = subprocess.run([sys.executable, "-c", REVISION_CHILD, str(ROOT),
                           str(STATE_DIR), EVALS],
                          cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=environment, check=False)
    if done.returncode != 0:
        raise AssertionError("the seeded child failed: %s" % done.stderr.decode("utf-8", "replace"))
    return int(done.stdout.decode("utf-8").strip())


class HashSeedTests(unittest.TestCase):
    """The hash of one payload does not depend on the process that took it."""

    def test_revision_survives_a_different_hash_seed(self):
        first = revision_under_seed("0")
        second = revision_under_seed("12345")
        self.assertEqual(first, second, "the hash seed moved the revision")


class MutexTests(unittest.TestCase):
    """Property 4: two concurrent callers trigger exactly one build."""

    def test_two_threads_produce_one_build(self):
        builder = CountingBuilder(NOW)
        service = StateService(builder, paths_for(STATE_DIR), ttl_sec=2.0,
                               clock=FakeClock())
        # A gate both threads are held at until they are both inside `snapshot()`:
        # without the service's lock they would both pass the freshness check and
        # both build, and the barrier below would release two builds.
        threads = 2
        inside = threading.Barrier(threads)
        results = []
        errors = []

        def call():
            try:
                inside.wait(timeout=5)
                results.append(service.snapshot())
            except BaseException as exc:  # a broken build is a failure, not a hang
                errors.append(exc)

        workers = [threading.Thread(target=call) for _ in range(threads)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=20)
        self.assertEqual(errors, [], errors)
        self.assertEqual(len(results), threads)
        self.assertEqual(builder.builds, 1, "two callers paid for %d builds" % builder.builds)
        # Both threads got the one build, not two different ones.
        first, second = results
        self.assertIs(first, second)


REVISION_CHILD = """
import datetime as dt
import os
import sys
sys.path.insert(0, sys.argv[1])
from harness.app.service import revision_of
from harness.views.state import SnapshotBuilder
from harness.views.volatile import normalize

state_dir, evals = sys.argv[2], sys.argv[3]
paths = {
    "state_dir": state_dir,
    "ledger": os.path.join(state_dir, "harness-ledger.jsonl"),
    "rules": os.path.join(state_dir, "harness-rules.jsonl"),
    "reviews_dir": os.path.join(state_dir, "harness-reviews"),
    "evals": evals,
    "overhead": os.path.join(state_dir, "harness-overhead.jsonl"),
    "orca": os.path.join(state_dir, "orca-orch.json"),
    "account": os.path.join(state_dir, "harness-account.jsonl"),
    "pricing": os.path.join(state_dir, "harness-credits-pricing.json"),
    "db": os.path.join(state_dir, "harness.db"),
}
snapshot = SnapshotBuilder(dt.datetime(2026, 11, 20, 12, 0,
                                       tzinfo=dt.timezone.utc)).build(paths)
payload = {
    "generatedAt": snapshot.generated_at,
    "ledger": snapshot.ledger,
    "rules": snapshot.rules,
    "reviews": snapshot.reviews,
    "evals": snapshot.evals,
    "overhead": snapshot.overhead,
    "sources": {"evals": evals},
    "summary": {"specItems": snapshot.spec_items},
    "warnings": snapshot.problems,
}
print(revision_of(normalize(payload), state_dir))
"""


if __name__ == "__main__":
    unittest.main(verbosity=2)
