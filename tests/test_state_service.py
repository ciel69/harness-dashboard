#!/usr/bin/env python3
"""Owner test for `StateService` and the container (`harness/app/service.py`).

    py -3 tests/test_state_service.py

Four properties, held against a throwaway copy of the committed fixture so a
rebuild can be forced by editing a file:

* **memo** - two calls inside the TTL return the same `Snapshot` object and the
  builder ran once;
* **expiry** - after the TTL the second call rebuilds;
* **revision** - stable for equal content, different once one value changes,
  and independent of the process's hash seed;
* **mutex** - two concurrent callers produce exactly one build.

The parity gate (`tests/test_state_parity.py`) owns the byte-level payload; this
file owns the service's own contract.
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

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app import service as service_module  # noqa: E402  (the fold, unit-tested)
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


def normalised(snapshot, root):
    """`snapshot` as JSON text with `root` folded to `<STATE>`, both spellings.

    The stand-in for `revision_of`'s fold, written from the outside: a test that
    compared the two snapshots through the same helper the hash uses would agree
    with a broken helper.
    """
    text = json.dumps(service_module._canonical(snapshot), sort_keys=True, default=str)
    for form in (str(root), str(root).replace("\\", "/"), json.dumps(str(root))[1:-1]):
        text = text.replace(form, "<STATE>")
    return text


def normalised_without_fold(snapshot):
    """`snapshot` as JSON text, the raw paths left in, for the "it really moved" check."""
    return json.dumps(service_module._canonical(snapshot), sort_keys=True, default=str)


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
snapshot, revision = build_service(paths, now=now).snapshot()
# The service revision is the one the CLI prints; `revision_of` takes the same
# root the service folded, so the two must agree and the line proves both.
assert revision == revision_of(snapshot, state_dir), (revision, revision_of(snapshot, state_dir))
print(revision)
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
        """An ISO string `now` must not reach the journal as `str - datetime`."""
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
        self.assertEqual(revision, revision_of(first, STATE_DIR))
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
        """A set's `repr` order must not reach the hash, so two seeds give one revision."""
        first = revision_under_seed("0")
        second = revision_under_seed("12345")
        self.assertEqual(first, second, "the hash seed moved the revision")
        self.assertEqual(first, revision_of(build_service(paths_for(STATE_DIR), now=NOW).snapshot()[0],
                                            STATE_DIR),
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


class PortabilityTests(unittest.TestCase):
    """The revision is an identity of content, not of the checkout's directory.

    This is the property a fresh clone needs: the golden was generated in one
    worktree, and every other checkout - a second worktree, a clone under another
    drive, the main repository - reads the same files from a different absolute
    path. The parity gate stamps the fixture with its own checkout's path, so the
    snapshot's paths differ by construction; the revision must not.
    """

    def test_a_copy_under_a_temp_directory_has_the_same_revision(self):
        """Two services over equal content in two directories print one revision.

        Both are read with the committed fixture as it stands - `orca-orch.json`
        naming `<FIXTURE>/repos/demo-showcase`, which resolves nowhere - so the
        two differ in the state dir's location and in nothing else. The copy
        carries the whole tree (the review history and the journal included) and
        copies the SQLite cache beside the journal byte for byte: a recomputed
        cache would carry this run's timestamps and differ in content, which is
        the one thing this test must not confuse with a location difference.
        """
        original = build_service(paths_for(STATE_DIR), now=NOW).snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "state-dir-copy"
            copy_dir.mkdir()
            copy_fixture(copy_dir)
            copied = build_service(paths_for(copy_dir), now=NOW).snapshot()
        self.assertNotEqual(str(STATE_DIR).replace(os.sep, "/"),
                            str(copy_dir).replace(os.sep, "/"),
                            "the copy landed in the same directory as the fixture")
        self.assertEqual(normalised(original[0], STATE_DIR),
                         normalised(copied[0], copy_dir),
                         "the two snapshots differ in content, so the test proves nothing")
        self.assertNotEqual(normalised_without_fold(original[0]),
                            normalised_without_fold(copied[0]),
                            "the two snapshots are byte-identical, so nothing was relocated")
        self.assertEqual(original[1], copied[1],
                         "the revision moved because the checkout moved")

    def test_a_copy_that_differs_in_content_gets_a_different_revision(self):
        """Portability must not be won by hashing nothing: content still decides."""
        original = build_service(paths_for(STATE_DIR), now=NOW).snapshot()[1]
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "state-dir-copy"
            copy_dir.mkdir()
            copy_fixture(copy_dir)
            (copy_dir / "harness.db-shm").unlink(missing_ok=True)
            (copy_dir / "harness.db-wal").unlink(missing_ok=True)
            ledger = copy_dir / "harness-ledger.jsonl"
            lines = ledger.read_text(encoding="utf-8").splitlines()
            original_row = lines[0]
            lines[0] = original_row.replace('"outcome":"merged"', '"outcome":"abandoned"')
            self.assertNotEqual(lines[0], original_row,
                                "the fixture row had no outcome to flip")
            ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
            copied = build_service(paths_for(copy_dir), now=NOW).snapshot()[1]
        self.assertNotEqual(original, copied,
                            "content inside the copy moved and the revision did not")

    def test_the_fold_replaces_the_root_and_keeps_the_rest(self):
        """The placeholder substitutes paths, not the rest of the payload.

        A snapshot rooted elsewhere but equal in content must hash the same, and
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
