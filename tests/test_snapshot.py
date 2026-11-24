#!/usr/bin/env python3
"""Owner test for `Snapshot` and `SnapshotBuilder` (`harness/views/state.py`).

`.opencode/specs/backend-structure/requirements.md` requirement 4.3:

    py -3 tests/test_snapshot.py

Three properties, one test each:

* the builder fills every field of the dataclass from the committed fixture -
  every source it reads comes back non-empty, and the one field that is not a
  source (`generated_at`) is the stamp of the clock that was handed in;
* a missing source is an empty state, never an error: a state directory without
  a ledger still yields a `Snapshot` whose `ledger` is `[]`, and the problem the
  ledger source renders (`present=False` semantics) does not turn into a crash;
* `now` reaches exactly the clock-dependent fields: two builders with different
  clocks produce Snapshots that differ in `generated_at` (and in the journal's
  own elapsed-time claims) and nowhere else.

Stdlib only, no network, no writes outside temp dirs. The parity gate
(`tests/test_state_parity.py`) is the owner of the byte-level payload; this file
owns the builder's own contract.
"""
import datetime as dt
import os
import sys
import tempfile
import unittest
from dataclasses import fields
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATE_DIR = ROOT / "tests" / "fixtures" / "state-dir"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources.cache import DataError  # noqa: E402
from harness.views.state import Snapshot, SnapshotBuilder  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.timezone.utc)
LATER = dt.datetime(2026, 11, 21, 12, 0, tzinfo=dt.timezone.utc)

# The fields a different clock may move. `generated_at` is the stamp itself;
# `journal` and `problem_lists` carry `minutesSinceStart` claims measured from
# the same clock (the claims live in the journal, and `problem_lists` keeps the
# journal's data beside its problems for the carrier's lookup).
CLOCK_DEPENDENT = ("generated_at", "journal", "problem_lists")


def setUpModule():
    """A snapshot over an empty temp dir must not read the machine's own 34 MB log.

    `resolve_logs` falls back to the owner's real logs when the state dir has no
    `opencode.log`; pointing the override at the fixture's keeps every build here
    fast and machine-independent.
    """
    os.environ["HARNESS_OPENCODE_LOG"] = str(STATE_DIR / "opencode.log")


def tearDownModule():
    os.environ.pop("HARNESS_OPENCODE_LOG", None)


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

class SnapshotBuilderTests(unittest.TestCase):
    def test_fixture_fills_every_field(self):
        """Every dataclass field comes back filled from the committed fixture."""
        snapshot = SnapshotBuilder(NOW).build(paths_for(STATE_DIR))
        self.assertIsInstance(snapshot, Snapshot)
        self.assertEqual(snapshot.generated_at, "2026-11-20T12:00:00Z")
        for name in ("ledger", "rules", "reviews", "evals", "overhead"):
            self.assertTrue(getattr(snapshot, name), "%s came back empty" % name)
        # The fixture's repository path resolves nowhere in a checkout, so the
        # spec scan has nothing to walk: an empty state, not a missing field.
        self.assertEqual(snapshot.spec_items, [])
        self.assertEqual([entry["name"] for entry in snapshot.problem_lists],
                         ["ledger", "rules", "reviews", "evals", "overhead",
                          "dispatches", "repos", "specs", "pricing", "account",
                          "orcaKeys", "journal", "sessions", "sessionFacts",
                          "ccusage", "agents", "logs", "proposals"])
        # The CLI answered (`None` is a live run, and an absent tool is a state,
        # not an error): either way it is a plain dict and no warning.
        self.assertEqual(set(snapshot.ccusage), {"costs", "ids", "available"})
        self.assertEqual(snapshot.ccusage["ids"],
                         [session for session in snapshot.ccusage["costs"]],
                         "the ids are the sessions the weights cover")
        self.assertIsInstance(snapshot.journal, dict)
        self.assertTrue(snapshot.journal["info"]["present"], "the fixture ships a journal")
        self.assertTrue(snapshot.journal["rows"], "the journal knows the fixture tasks")
        self.assertIsInstance(snapshot.pricing, dict)
        self.assertIsNotNone(snapshot.account)
        self.assertEqual(snapshot.problems, ["repo-missing:demo-showcase"],
                         "the fixture's only problem is its placeholder repo path")
        # Every field is present on the instance, not only on the class.
        for field in fields(Snapshot):
            self.assertTrue(hasattr(snapshot, field.name), field.name)
        # A frozen value: the same reader cannot be mutated by a consumer.
        with self.assertRaises(Exception):
            snapshot.ledger = []

    def test_missing_ledger_is_an_empty_state_with_no_problem(self):
        """`present=False` stays an empty list, and a broken line raises the carrier's error."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = paths_for(Path(tmp))
            snapshot = SnapshotBuilder(NOW).build(paths)
        self.assertIsInstance(snapshot, Snapshot)
        self.assertEqual(snapshot.ledger, [])
        # An absent ledger contributes no problem string; the only one the empty
        # directory produces is its other absent optional source.
        self.assertEqual(snapshot.problems, ["account-missing"])
        # The journal is absent too, and says so without raising.
        self.assertFalse(snapshot.journal["info"]["present"])
        self.assertEqual(snapshot.journal["rows"], [])
        # A source that is there but broken raises the carrier's own error at the
        # same boundary it always did - the Snapshot never invents a payload out
        # of a file it could not parse.
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "harness-ledger.jsonl").write_text("{not json\n", encoding="utf-8")
            with self.assertRaises(DataError):
                SnapshotBuilder(NOW).build(paths_for(Path(tmp)))

    def test_now_reaches_only_the_clock_dependent_fields(self):
        """Two clocks: `generated_at` moves, the journal's claims move, the rest do not."""
        early = SnapshotBuilder(NOW).build(paths_for(STATE_DIR))
        late = SnapshotBuilder(LATER).build(paths_for(STATE_DIR))
        self.assertNotEqual(early.generated_at, late.generated_at)
        self.assertEqual(early.generated_at, "2026-11-20T12:00:00Z")
        self.assertEqual(late.generated_at, "2026-11-21T12:00:00Z")
        for field in fields(Snapshot):
            if field.name in CLOCK_DEPENDENT:
                continue
            if field.name == "logs":
                # The runtime log grows while the suite runs (the very sessions
                # these tests spawn write to it), so a live read is a read of a
                # moving file, not a clock-dependent field. `sources/logs` is
                # proved clock-free by the analyst bundle's owner test
                # (`test_bundle.py`), the reader that outlived the deleted panel.
                continue
            self.assertEqual(getattr(early, field.name), getattr(late, field.name),
                             "%s must not read the clock" % field.name)
        # The journal is the same read of the same file; only its elapsed
        # minutes (measured from `now`) are allowed to move. Every block but
        # `claims` is compared whole, and inside a claim only the one field the
        # clock writes is skipped - a new clock-dependent field shows up here as
        # a difference instead of hiding inside an excluded block.
        self.assertEqual(set(early.journal), set(late.journal))
        for block in early.journal:
            if block == "claims":
                continue
            self.assertEqual(early.journal[block], late.journal[block],
                             "journal[%r] must not read the clock" % block)
        self.assertEqual(set(early.journal["claims"]), set(late.journal["claims"]))
        for key in early.journal["claims"]:
            early_claim = early.journal["claims"][key]
            late_claim = late.journal["claims"][key]
            self.assertEqual(set(early_claim), set(late_claim), key)
            for field in early_claim:
                if field == "minutesSinceStart":
                    continue
                self.assertEqual(early_claim[field], late_claim[field],
                                 "claim %r field %r must not read the clock"
                                 % (key, field))
            # The elapsed minutes are the difference between the two clocks.
            if early_claim["minutesSinceStart"] is not None:
                self.assertEqual(late_claim["minutesSinceStart"]
                                 - early_claim["minutesSinceStart"], 24 * 60, key)
            else:
                self.assertIsNone(late_claim["minutesSinceStart"], key)

    def test_warnings_are_unique_and_in_the_carrier_order(self):
        """Broken sources: one string each, pricing before repos, journal last.

        The fixture's own state is clean enough that the parity gate never sees a
        journal warning or a multi-source ordering, so this builds the problems
        on purpose: an unreadable `harness.db`, a broken `harness-rules` row and
        a broken price file. The carrier rendered the journal's warning once and
        flattened the reads as `... + pricing + repos + specs + account + journal`
        - the read order would put `pricing` (read after `repos`) and the journal
        in the wrong places, and the journal's own `problems` would double its warning.
        """
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            for name in os.listdir(STATE_DIR):
                if name.endswith((".db-wal", ".db-shm")):
                    continue
                source = STATE_DIR / name
                if source.is_file():
                    (state_dir / name).write_bytes(source.read_bytes())
            # Not a SQLite file at all: `db_available` reports an error, which is
            # the `db-unreadable` problem and the same text in `journal["warning"]`.
            (state_dir / "harness.db").write_text("not a database\n", encoding="utf-8")
            rules = state_dir / "harness-rules.jsonl"
            broken = rules.read_text(encoding="utf-8").splitlines()
            broken[0] = '{"id": "", "status": "active", "metric": "m", "text": "t"}'
            rules.write_text("\n".join(broken) + "\n", encoding="utf-8")
            # Present but broken, not absent: an absent price file is a state and
            # adds no string, and the point here is a `pricing` string that the
            # read order (repos at 110, pricing at 119) would put after `repos`
            # while the carrier put it before.
            (state_dir / "harness-credits-pricing.json").write_text(
                "{not json\n", encoding="utf-8")
            problems = SnapshotBuilder(NOW).build(paths_for(state_dir)).problems

        self.assertEqual(len(problems), len(set(problems)),
                         "no string may appear twice: %r" % (problems,))
        self.assertEqual(problems[:3], ["rule 1: missing id",
                                        "credits-pricing-invalid:json",
                                        "repo-missing:demo-showcase"],
                         "the carrier's sequence, one source at a time: %r" % (problems,))
        journal_warnings = [text for text in problems
                            if text.startswith(("db-unreadable", "journal-absent"))]
        self.assertEqual(len(journal_warnings), 1,
                         "the journal warning is doubled: %r" % (problems,))
        self.assertEqual(problems[-1], journal_warnings[0], "the journal warning is last")

    def test_a_failing_log_collector_is_an_empty_report_and_a_problem(self):
        """A collector that raises yields an empty logs report, names the problem, builds on.

        The logs call used to sit outside `_read`, so an exception from
        `collect()` escaped the snapshot build instead of degrading the way every
        other source does. The collector is monkeypatched - production keeps no
        dead failure path - and the build must still return a `Snapshot` whose
        `logs` is the empty report and whose `warnings` name the failure.
        """
        from harness.sources import logs as logs_source

        original = logs_source.collect

        def raiser(*args, **kwargs):
            raise RuntimeError("collector exploded")

        logs_source.collect = raiser
        try:
            snapshot = SnapshotBuilder(NOW).build(paths_for(STATE_DIR))
        finally:
            logs_source.collect = original
        empty = logs_source._empty_report(present=False)
        self.assertIn(snapshot.logs, (empty,), "a failed read must be the empty report: %r"
                      % (snapshot.logs,))
        self.assertFalse(snapshot.logs["present"], "a failed read is not present")
        self.assertEqual(snapshot.logs["retries"], 0, "no retry may be invented")
        named = [text for text in snapshot.problems if text.startswith("logs unreadable")]
        self.assertEqual(len(named), 1,
                         "the failure must be named once in warnings: %r" % (snapshot.problems,))
        self.assertIn("collector exploded", named[0], "the problem names the exception")
        # The empty report is still a state a reader can scope: no error is
        # invented, and nothing else in the build was lost.
        self.assertEqual(snapshot.problems.count(named[0]), 1)
        self.assertTrue(snapshot.ledger, "one failed read did not empty the rest")

    def test_a_date_clock_is_that_day_midnight_utc(self):
        """`now` as a `date` is that day's midnight UTC, never the real wall clock."""
        day = dt.date(2026, 11, 20)
        midnight = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
        self.assertEqual(SnapshotBuilder(day)._moment(), midnight)
        self.assertEqual(SnapshotBuilder(day)._generated_at(), "2026-11-20T00:00:00Z")
        self.assertEqual(SnapshotBuilder(day)._today(), day)
        # The stamp `build` hands back is the one `_generated_at` writes: `build`
        # reads `self._moment()` first, so a `date` cannot reach the wall clock
        # there even though the journal read cannot take a bare `date` today.
        self.assertEqual(SnapshotBuilder(day)._generated_at(), "2026-11-20T00:00:00Z")
        self.assertEqual(SnapshotBuilder(NOW)._generated_at(), "2026-11-20T12:00:00Z")


if __name__ == "__main__":
    unittest.main(verbosity=2)
