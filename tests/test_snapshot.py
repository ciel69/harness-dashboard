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
                          "orcaKeys", "journal"])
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
            self.assertEqual(getattr(early, field.name), getattr(late, field.name),
                             "%s must not read the clock" % field.name)
        # The journal is the same read of the same file; only its elapsed
        # minutes (measured from `now`) are allowed to move.
        self.assertEqual(set(early.journal) - {"claims"},
                         set(late.journal) - {"claims"})
        for key in early.journal["claims"]:
            self.assertEqual(early.journal["claims"][key].keys(),
                             late.journal["claims"][key].keys())


if __name__ == "__main__":
    unittest.main(verbosity=2)
