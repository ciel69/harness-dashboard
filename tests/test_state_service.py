#!/usr/bin/env python3
"""Owner test for `StateService` and the container (`harness/app/service.py`).

    py -3 tests/test_state_service.py

Four properties, one failing test each, held against a throwaway copy of the
committed fixture so a rebuild can be forced by editing a file:

* **memo** - two calls inside the TTL return the same `Snapshot` *object*
  (`is`) and the builder ran once: the build is counted by a wrapper around a
  real `SnapshotBuilder`;
* **expiry** - after the TTL the second call rebuilds, so the builder runs
  twice and the snapshot is a new object;
* **revision** - stable across the memoised pair and across a rebuild of
  identical content, and different once one value under the snapshot changes
  (a temp copy of the ledger is edited between two services);
* **mutex** - two threads that call `snapshot()` through a gate that holds both
  of them at the entry produce exactly one build, and both get that build.

Each property was also mutated out of the implementation to prove the test
catches it - the mutation and how it failed are recorded in the report, and the
shape of them is in the test names: drop the memo and `test_memo` sees two
builds; drop the TTL and `test_expiry` sees one; drop the hash and
`test_revision` sees one number for two contents; drop the lock and
`test_mutex` sees two builds.

Stdlib only, no network, no writes outside temp dirs. The parity gate
(`tests/test_state_parity.py`) owns the byte-level payload; this file owns the
service's own contract.
"""
import datetime as dt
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

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app.container import build_service  # noqa: E402
from harness.app.service import StateService, revision_of  # noqa: E402
from harness.views.state import Snapshot, SnapshotBuilder  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.timezone.utc)
LATER = dt.datetime(2026, 11, 21, 12, 0, tzinfo=dt.timezone.utc)


def paths_for(state_dir):
    """The path map `resolve_paths` produces, spelled out for a fixture dir."""
    state_dir = str(state_dir)
    return {
        "state_dir": state_dir,
        "ledger": os.path.join(state_dir, "harness-ledger.jsonl"),
        "rules": os.path.join(state_dir, "harness-rules.jsonl"),
        "reviews_dir": os.path.join(state_dir, "harness-reviews"),
        "evals": os.path.join(state_dir, "harness-evals.jsonl"),
        "overhead": os.path.join(state_dir, "harness-overhead.jsonl"),
        "orca": os.path.join(state_dir, "orca-orch.json"),
        "account": os.path.join(state_dir, "harness-account.jsonl"),
        "pricing": os.path.join(state_dir, "harness-credits-pricing.json"),
        "db": os.path.join(state_dir, "harness.db"),
    }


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


def copy_fixture(destination):
    """Copy every regular file of the committed fixture into `destination`."""
    for name in os.listdir(STATE_DIR):
        source = STATE_DIR / name
        if source.is_file():
            shutil.copy2(source, destination / name)


# A child that prints one revision for the fixture under its own process. It is
# a script rather than an import so the child's hash seed is fixed before the
# interpreter starts: `PYTHONHASHSEED` is read at startup and cannot be changed
# from inside a running process.
REVISION_CHILD = """
import datetime as dt
import os
import sys
sys.path.insert(0, sys.argv[1])
from harness.app.container import build_service
from harness.app.service import revision_of

state_dir = sys.argv[2]
paths = {
    "state_dir": state_dir,
    "ledger": os.path.join(state_dir, "harness-ledger.jsonl"),
    "rules": os.path.join(state_dir, "harness-rules.jsonl"),
    "reviews_dir": os.path.join(state_dir, "harness-reviews"),
    "evals": os.path.join(state_dir, "harness-evals.jsonl"),
    "overhead": os.path.join(state_dir, "harness-overhead.jsonl"),
    "orca": os.path.join(state_dir, "orca-orch.json"),
    "account": os.path.join(state_dir, "harness-account.jsonl"),
    "pricing": os.path.join(state_dir, "harness-credits-pricing.json"),
    "db": os.path.join(state_dir, "harness.db"),
}
now = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.timezone.utc)
snapshot, _ = build_service(paths, now=now).snapshot()
print(revision_of(snapshot))
"""


def revision_under_seed(seed):
    """The fixture's revision computed in a child process with `PYTHONHASHSEED=seed`."""
    environment = dict(os.environ, PYTHONHASHSEED=str(seed))
    done = subprocess.run([sys.executable, "-c", REVISION_CHILD, str(ROOT), str(STATE_DIR)],
                          cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=environment, check=False)
    if done.returncode != 0:
        raise AssertionError("the seeded child failed: %s" % done.stderr.decode("utf-8", "replace"))
    return int(done.stdout.decode("utf-8").strip())


class ContainerTests(unittest.TestCase):
    """`build_service` accepts what its docstring advertises, a string included."""

    def test_an_iso_string_now_matches_the_datetime(self):
        """The docstring says a string is accepted, so `str - datetime` must not happen.

        The builder's own `_moment` could read a string, but the journal's
        `claims` block subtracted `now` from a parsed stamp directly and raised
        `TypeError` on one. Normalising at the container's boundary makes the two
        spellings of the same moment produce the same payload and revision.
        """
        from_string = build_service(paths_for(STATE_DIR), now="2026-11-20T12:00:00Z")
        from_datetime = build_service(paths_for(STATE_DIR), now=NOW)
        snapshot, revision = from_string.snapshot()
        self.assertEqual(snapshot.generated_at, "2026-11-20T12:00:00Z")
        self.assertTrue(snapshot.journal is not None,
                        "a string `now` left the journal unread")
        self.assertEqual(revision, from_datetime.snapshot()[1])


class MemoTests(unittest.TestCase):
    """Property 1: inside the TTL the same object comes back and the builder ran once."""

    def test_two_calls_inside_the_ttl_share_one_build(self):
        builder = CountingBuilder(NOW)
        service = StateService(builder, paths_for(STATE_DIR), ttl_sec=2.0,
                               clock=FakeClock())
        first, first_revision = service.snapshot()
        second, second_revision = service.snapshot()
        self.assertIs(first, second, "the memo handed back a different object")
        self.assertEqual(first_revision, second_revision)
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
        early, early_revision = service.snapshot()
        clock.advance(3.0)  # one second past the TTL
        late, late_revision = service.snapshot()
        self.assertEqual(builder.builds, 2, "a stale memo was served past its TTL")
        self.assertIsNot(early, late, "the TTL passed but the same object came back")
        # The rebuild read the same files with the same frozen clock, so its
        # content is identical and the revision must hold: the revision is an
        # identity of content, not a build counter.
        self.assertEqual(early_revision, late_revision)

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
    """Property 3: stable for equal content, different when a value changes."""

    def test_revision_is_stable_within_the_ttl(self):
        service = build_service(paths_for(STATE_DIR), now=NOW)
        first, revision = service.snapshot()
        self.assertEqual(revision, revision_of(first))
        self.assertIsInstance(revision, int)
        self.assertGreaterEqual(revision, 0)
        # The memoised second call and the `revision()` probe agree without a build.
        self.assertEqual(service.snapshot()[1], revision)
        self.assertEqual(service.revision(), revision)

    def test_revision_before_the_first_build_is_zero(self):
        service = build_service(paths_for(STATE_DIR), now=NOW)
        self.assertEqual(service.revision(), 0, "no snapshot yet, so no revision yet")

    def test_equal_content_hashes_the_same(self):
        """Two independent services on the same fixture agree on the revision."""
        one = build_service(paths_for(STATE_DIR), now=NOW).snapshot()[1]
        two = build_service(paths_for(STATE_DIR), now=NOW).snapshot()[1]
        self.assertEqual(one, two, "identical content produced two revisions")

    def test_revision_survives_a_different_hash_seed(self):
        """A set's `repr` order must not reach the hash.

        The snapshot carries sets (`problem_lists[].data` is `load_orca_task_keys`'
        own key set), and a set iterates in an order derived from the process's
        hash seed. A same-process comparison cannot catch that - both snapshots
        are built under one seed - so this test spawns subprocesses with the seed
        pinned to two different values and insists on one revision.
        """
        first = revision_under_seed("0")
        second = revision_under_seed("12345")
        self.assertEqual(first, second, "the hash seed moved the revision")
        self.assertEqual(first, revision_of(build_service(paths_for(STATE_DIR), now=NOW).snapshot()[0]),
                         "a pinned seed disagreed with the default-seed revision")

    def test_revision_orders_a_set_inside_a_list_inside_a_dict(self):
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
            before = build_service(paths, now=NOW).snapshot()[1]
            # Edit one value under the snapshot: a ledger row's outcome is a
            # field the `Snapshot` carries verbatim, so a change to it must move
            # the revision and nothing else has to be touched.
            ledger = state_dir / "harness-ledger.jsonl"
            lines = ledger.read_text(encoding="utf-8").splitlines()
            original = lines[0]
            lines[0] = original.replace('"outcome":"merged"', '"outcome":"abandoned"')
            self.assertNotEqual(lines[0], original, "the fixture row had no outcome to flip")
            ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
            after = build_service(paths, now=NOW).snapshot()[1]
        self.assertNotEqual(before, after, "a changed value left the revision alone")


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
        self.assertIs(first[0], second[0])
        self.assertEqual(first[1], second[1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
