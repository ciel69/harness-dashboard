#!/usr/bin/env python3
"""Owner test for the shared reads and the derived values.

`.opencode/specs/live-dashboard/tasks.md` task 2, the reads half:

    py -3 tests/test_blocks_reads.py

Five behaviours, one test each:

1. **single-flight** - two threads asking for one label run the source once and
   get the same answer (design, "Чтения": one lock per label);
2. **the key is the fingerprint** - an unchanged file is not re-read, an edited
   one is;
3. **two blocks share one read** - the second guarded view is served from the
   first one's result;
4. **derived values** - `rows` is `rows_of`'s answer, and it is cached;
5. **the clock buckets** - `day` is the calendar day, `minute` the minute, and
   the clock-keyed `journal` read is re-executed when the minute moves.

The state dir is a temporary one holding a two-row ledger and nothing else: a
missing journal is the files path, exactly as the retired snapshot builder read
it.

Stdlib only, no network, writes only under a temp directory.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app.blocks import reads as reads_mod  # noqa: E402
from harness.app.blocks.guarded import GuardedReads  # noqa: E402
from harness.app.blocks.reads import Reads  # noqa: E402

NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.timezone.utc)

LEDGER_ROWS = [
    {"key": "task-1", "task": "1", "spec": "demo", "repo": "demo",
     "outcome": "merged", "createdAt": "2026-11-19T10:00:00Z",
     "workMinutesMax": 12},
]


def ledger_line(row):
    return json.dumps(row) + "\n"


class ReadsTestCase(unittest.TestCase):
    """A temporary state dir with one ledger; each test owns its own copy."""

    def setUp(self):
        self.holder = tempfile.TemporaryDirectory(prefix="blocks-reads-")
        self.addCleanup(self.holder.cleanup)
        self.state_dir = self.holder.name
        self.ledger = Path(self.state_dir) / "harness-ledger.jsonl"
        self.write_ledger(LEDGER_ROWS)
        self.paths = {
            "state_dir": self.state_dir,
            "ledger": str(self.ledger),
            "rules": str(Path(self.state_dir) / "harness-rules.jsonl"),
            "reviews_dir": str(Path(self.state_dir) / "harness-reviews"),
            "evals": str(Path(self.state_dir) / "harness-evals.jsonl"),
            "overhead": str(Path(self.state_dir) / "harness-overhead.jsonl"),
            "orca": str(Path(self.state_dir) / "orca-orch.json"),
            "pricing": str(Path(self.state_dir) / "harness-credits-pricing.json"),
            "account": str(Path(self.state_dir) / "harness-account.jsonl"),
            "db": str(Path(self.state_dir) / "harness.db"),
        }

    def write_ledger(self, rows):
        with open(self.ledger, "w", encoding="utf-8") as handle:
            handle.writelines(ledger_line(row) for row in rows)

    def reads(self, now=NOW):
        return Reads(self.paths, clock=lambda: now)


class CountingLoader:
    """A stand-in for `load_ledger` that counts calls and can be held open."""

    def __init__(self, original):
        self.original = original
        self.calls = 0
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def __call__(self, *args, **kwargs):
        self.calls += 1
        self.entered.set()
        self.release.wait(5)
        return self.original(*args, **kwargs)


class SingleFlightTests(ReadsTestCase):
    """1. Two threads, one read of one label."""

    def test_two_threads_share_one_execution(self):
        loader = CountingLoader(reads_mod.ledger_source.load_ledger)
        loader.release.clear()
        original = reads_mod.ledger_source.load_ledger
        reads_mod.ledger_source.load_ledger = loader
        self.addCleanup(setattr, reads_mod.ledger_source, "load_ledger", original)
        reads = self.reads()
        results = []

        def ask():
            results.append(reads.read("ledger"))

        first = threading.Thread(target=ask)
        second = threading.Thread(target=ask)
        first.start()
        loader.entered.wait(5)
        second.start()
        loader.release.set()
        first.join(10)
        second.join(10)
        self.assertEqual(loader.calls, 1, "the source was read twice")
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0], results[1])


class FingerprintKeyTests(ReadsTestCase):
    """2. The read is cached until the file moves."""

    def test_an_unchanged_file_is_read_once(self):
        loader = CountingLoader(reads_mod.ledger_source.load_ledger)
        original = reads_mod.ledger_source.load_ledger
        reads_mod.ledger_source.load_ledger = loader
        self.addCleanup(setattr, reads_mod.ledger_source, "load_ledger", original)
        reads = self.reads()
        self.assertEqual(len(reads.read("ledger").data), 1)
        self.assertEqual(len(reads.read("ledger").data), 1)
        self.assertEqual(loader.calls, 1)

    def test_an_edited_file_is_read_again(self):
        reads = self.reads()
        self.assertEqual(len(reads.read("ledger").data), 1)
        self.write_ledger(LEDGER_ROWS + [dict(LEDGER_ROWS[0], key="task-2")])
        self.assertEqual(len(reads.read("ledger").data), 2)


class SessionFactsCacheTests(ReadsTestCase):
    """The `sessionFacts` label is keyed on both files it reads.

    The store is where the derivation falls back to, and `harness.db` is where
    the table the block is served from actually lives. Without the store in the
    key the section would answer the process's first read until a restart:
    `count`, `byCaller` and `liveness` would freeze while the store moves under
    them (metrics-caller 1+2, deep-gate round 1); without the journal an ingest
    write moves nothing the key can see, and the tab keeps the table from before
    it (deep-gate round 2).
    """

    def setUp(self):
        super().setUp()
        self.store = Path(self.state_dir) / "opencode.db"
        self.store.write_text("one", encoding="utf-8")
        self.paths["store"] = str(self.store)
        self.calls = 0
        original = reads_mod.sessions_source.read_session_facts

        def counting(*args, **kwargs):
            self.calls += 1
            return {"sessions": [{"id": "ses_%d" % self.calls}], "warnings": []}

        reads_mod.sessions_source.read_session_facts = counting
        self.addCleanup(setattr, reads_mod.sessions_source, "read_session_facts", original)

    def test_an_unchanged_store_is_read_once(self):
        reads = self.reads()
        self.assertEqual(reads.read("sessionFacts").data["sessions"][0]["id"], "ses_1")
        self.assertEqual(reads.read("sessionFacts").data["sessions"][0]["id"], "ses_1")
        self.assertEqual(self.calls, 1)

    def test_a_moved_store_is_read_again(self):
        reads = self.reads()
        reads.read("sessionFacts")
        self.store.write_text("a longer store file", encoding="utf-8")
        self.assertEqual(reads.read("sessionFacts").data["sessions"][0]["id"], "ses_2")

    def test_a_moved_journal_is_read_again(self):
        """The ingest's write moves `harness.db-wal`, and that alone moves the key.

        The journal runs in WAL mode: an append lands in the `-wal` sibling and
        leaves the main file alone (`sources/journal._stamp`, which is the pair
        this key uses). The store does not move here and neither does the main
        file, so an answer other than the first one can only come from the `-wal`
        stamp being part of the fingerprint - the exact case a key on `harness.db`
        alone missed.
        """
        reads = self.reads()
        self.assertEqual(reads.read("sessionFacts").data["sessions"][0]["id"], "ses_1")
        Path(self.paths["db"] + "-wal").write_text("the ingest appended a row", encoding="utf-8")
        self.assertEqual(reads.read("sessionFacts").data["sessions"][0]["id"], "ses_2")

    def test_the_block_asks_for_the_thirty_day_window_and_only_it_does(self):
        """The window is the block's request: `window_days=WINDOW_DAYS` here.

        The reader's default is all time (`test_sessions_origin`), so this label
        is the one caller that must pass the bound - and passing it here is what
        keeps `summary.sessions` off a fifteen-gigabyte history.
        """
        seen = {}
        original = reads_mod.sessions_source.read_session_facts

        def capture(**kwargs):
            seen.update(kwargs)
            return {"sessions": [], "warnings": []}

        reads_mod.sessions_source.read_session_facts = capture
        self.addCleanup(setattr, reads_mod.sessions_source, "read_session_facts", original)
        self.reads().read("sessionFacts")
        self.assertEqual(seen.get("window_days"),
                         reads_mod.sessions_source.WINDOW_DAYS)


class SharedReadTests(ReadsTestCase):
    """3. One read, two blocks."""

    def test_two_guarded_views_share_the_ledger_read(self):
        loader = CountingLoader(reads_mod.ledger_source.load_ledger)
        original = reads_mod.ledger_source.load_ledger
        reads_mod.ledger_source.load_ledger = loader
        self.addCleanup(setattr, reads_mod.ledger_source, "load_ledger", original)
        reads = self.reads()
        first = GuardedReads(reads, ("ledger",))
        second = GuardedReads(reads, ("ledger", "journal"))
        self.assertEqual(first.read("ledger"), second.read("ledger"))
        self.assertEqual(loader.calls, 1)


class DerivedTests(ReadsTestCase):
    """4. `derived` caches by needs and hands back the shared value."""

    def test_rows_is_rows_of_and_is_cached(self):
        reads = self.reads()
        rows = reads.derived("rows")
        self.assertEqual([row["key"] for row in rows], ["task-1"])
        self.assertEqual(rows[0]["source"], "files")
        self.assertIn("claim", rows[0])
        self.assertIs(reads.derived("rows"), rows, "the derived value was rebuilt")


class ClockBucketTests(ReadsTestCase):
    """5. Buckets are the only clock coupling a key has."""

    def test_the_day_and_minute_buckets_follow_the_clock(self):
        reads = self.reads()
        self.assertEqual(reads.clock_bucket("day"), NOW.date())
        self.assertEqual(reads.clock_bucket("minute"), int(NOW.timestamp() // 60))
        self.assertIsNone(reads.clock_bucket("none"))

    def test_the_minute_keyed_journal_is_read_again_next_minute(self):
        counter = {"calls": 0}
        original = reads_mod.journal_source.load_db_state

        def counted(*args, **kwargs):
            counter["calls"] += 1
            return original(*args, **kwargs)

        reads_mod.journal_source.load_db_state = counted
        self.addCleanup(setattr, reads_mod.journal_source, "load_db_state", original)
        reads = self.reads()
        reads.read("journal")
        reads.read("journal")
        self.assertEqual(counter["calls"], 1, "the minute bucket did not hold")
        later = self.reads(now=NOW + dt.timedelta(minutes=1))
        later.read("journal")
        self.assertEqual(counter["calls"], 2, "the next minute reused the last read")


if __name__ == "__main__":
    unittest.main(verbosity=2)
