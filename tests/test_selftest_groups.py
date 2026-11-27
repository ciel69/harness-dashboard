#!/usr/bin/env python3
"""Owner test for the selftest surface `harness/selftest/` publishes (W5b).

    py -3 tests/test_selftest_groups.py

`tests/test_state_parity.py` owns the *content* of `--selftest`: its whole output
is compared to `tests/fixtures/golden/selftest.txt` byte for byte. This file owns
the *surface* around that content - the part a caller reaches without running the
full pass:

1. `GROUPS` names exactly the nine groups the spec lists, no more and no fewer;
2. every group callable returns an exit code rather than raising (the groups are
   run in one process by `run_all`, so a `TypeError` in one would take the whole
   pass down);
3. the CLI accepts `--selftest-<group>` for every one of them (the parser builds
   its switches from `GROUPS`, so an added group is reachable the day it exists);
4. `--selftest-overhead` keeps its own contract: it takes the fixture directory,
   prints one line per property and says `ok` at the end;
5. no module of the package imports the deleted carrier, which is what makes the
   deletion checkable instead of hoped for.

Each test drives the real `harness.app.cli.main` or the real package, not a
copy. Stdlib only, no network, no writes outside temp dirs.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
STATE_DIR = os.path.join(FIXTURES, "state-dir")
EVALS = os.path.join(STATE_DIR, "harness-evals.jsonl")
OVERHEAD = os.path.join(FIXTURES, "overhead", "overhead.sample.jsonl")

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness import selftest as selftest_package  # noqa: E402
from harness.app import cli  # noqa: E402
from harness.journal_writer import schema, tables  # noqa: E402

# The ten groups `.opencode/specs/backend-structure/tasks.md` task 6 names, plus
# `reconcile` (`.opencode/specs/metrics-reconcile` task 3), which reports the
# dispatch reconcile's own numbers, `kiro` (`.opencode/specs/metrics-kiro-ingest`
# task 4), the credit reconciliation against the store, `agents`
# (`.opencode/specs/metrics-sections` task 2), which prints the role section's own
# numbers, and `stall` (`.opencode/specs/metrics-sections` task 3), which prints the
# idle-time section's. `agents` and `stall` run on their flags only, never inside
# `run_all`. `kiro-section` (`.opencode/specs/metrics-sections` task 4) prints
# the `summary.kiro` section's own numbers, in a module of its own, and runs
# on its flag `--selftest-kiro-section` only, for the same reason.
SPEC_GROUPS = {"pricing", "spend", "sync", "specs", "account", "overhead",
               "freshness", "status", "credit", "reconcile", "kiro", "agents",
               "stall", "kiro-section"}

# A group that prints without ending the process: `main` returns an int.
RETURNS_CODE = re.compile(r"^\d+$")


class GroupRegistryTests(unittest.TestCase):
    """`GROUPS` is the one place a group is named, and the CLI reads it."""

    def test_groups_are_exactly_the_spec_groups(self):
        """Every group the spec lists is published, and nothing else is."""
        self.assertEqual(set(selftest_package.GROUPS), SPEC_GROUPS)

    def test_every_group_is_callable(self):
        """A name that is not a callable is a name the CLI would crash on."""
        for name, runner in selftest_package.GROUPS.items():
            self.assertTrue(callable(runner), "%s is not callable" % name)

    def test_cli_accepts_every_group_flag(self):
        """`--selftest-<group>` parses for every group but the fixture one.

        `overhead` is the exception by contract: its flag takes the fixture
        directory, so it is parsed through `--selftest-overhead <dir>` and the
        one below proves that path end to end.
        """
        for name in sorted(SPEC_GROUPS - {"overhead"}):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = cli.main(["--selftest-%s" % name])
            self.assertEqual(code, 0, "--selftest-%s exited %s" % (name, code))
            self.assertIn("[ok]", out.getvalue(),
                          "--selftest-%s printed no property line" % name)

    def test_an_unknown_group_is_not_a_flag(self):
        """The parser does not invent a switch for a name the package lacks."""
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit):
                cli.main(["--selftest-nosuchgroup"])
        self.assertIn("unrecognized", stderr.getvalue())


class GroupRuntimeTests(unittest.TestCase):
    """The groups that need no state directory run on the sample fixtures."""

    def test_credit_group_reads_its_own_fixture(self):
        """`--selftest-credit` needs no `--state-dir`: the sample file is enough."""
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = selftest_package.GROUPS["credit"]()
        self.assertEqual(code, 0)
        lines = [line for line in buffer.getvalue().splitlines() if line.startswith("[ok]")]
        self.assertTrue(lines, "the credit group printed no property")

    def test_a_failing_group_returns_a_code_instead_of_raising(self):
        """A group fed a missing live price file reports, never raises.

        `pricing` reads the live file from the path map it is handed; a path that
        does not exist is the documented empty state, so the group still answers.
        """
        paths = {"pricing": os.path.join(ROOT, "does-not-exist", "pricing.json")}
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = selftest_package.GROUPS["pricing"](paths)
        self.assertIsInstance(code, int)
        self.assertIn("empty state allowed", buffer.getvalue())


class ReconcileGroupTests(unittest.TestCase):
    """`--selftest-reconcile` reports the reconcile's numbers, and never judges them.

    `.opencode/specs/metrics-reconcile` task 3. The group is the one in
    `SPEC_GROUPS` that reads the live journal, so every case below runs it
    against a temp state dir whose `harness.db` the test writes itself - never
    against the owner's.
    """

    def state_dir(self, running_status="running"):
        """A temp state dir with a one-row journal: `demo/t` settled, `d-live` running."""
        holder = tempfile.mkdtemp(prefix="reconcile-group-")
        self.addCleanup(shutil.rmtree, holder, True)
        path = os.path.join(holder, "harness.db")
        connection = sqlite3.connect(path)
        try:
            connection.executescript(
                "CREATE TABLE tasks (key TEXT PRIMARY KEY, repo TEXT, status TEXT, "
                "merged_at TEXT, closed_at TEXT, updated_at TEXT NOT NULL);"
                "CREATE TABLE dispatches (id TEXT PRIMARY KEY, task_key TEXT NOT NULL, "
                "status TEXT, started_at TEXT, finished_at TEXT, updated_at TEXT NOT NULL);"
                "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, "
                "kind TEXT, task_key TEXT, payload TEXT);"
                "CREATE TABLE schema_meta (version INTEGER NOT NULL);")
            connection.execute("INSERT INTO schema_meta VALUES (2)")
            connection.execute(
                "INSERT INTO tasks VALUES ('demo/t', 'harness-dashboard', 'merged', "
                "'2026-11-27T10:30:00.000000Z', NULL, '2026-11-27T10:30:00.000000Z')")
            connection.execute(
                "INSERT INTO dispatches VALUES ('d-live', 'demo/t', ?, "
                "'2026-11-27T10:00:00.000000Z', NULL, '2026-11-27T10:00:00.000000Z')",
                (running_status,))
            connection.execute(
                "INSERT INTO events (at, kind, task_key, payload) VALUES "
                "('2026-11-27T11:00:00Z', 'dispatch-reconciled', 'demo/t', ?)",
                ('{"dispatch": "d-old", "reason": "task-closed"}',))
            connection.commit()
        finally:
            connection.close()
        return {"db": path, "state_dir": holder}

    def run_group(self, paths):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = selftest_package.GROUPS["reconcile"](paths)
        out = buffer.getvalue()
        marks = [line.split()[2] for line in out.splitlines()
                 if line.startswith(("[ok]", "[fail]"))]
        return code, out, marks

    def test_reconcile_group_reports_its_numbers_without_a_ceiling(self):
        """Counts, reasons, threshold - and a running row is a fact, not a failure."""
        code, out, marks = self.run_group(self.state_dir())

        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(marks),
                         ["fact", "idempotent", "left", "running", "settled", "threshold"],
                         out)
        self.assertIn("1 running now (harness-dashboard=1)", out)
        self.assertIn("settled so far 1 (task-merged=0, task-closed=1, stale=0)", out)
        self.assertIn("1 left running after a pass", out)
        self.assertIn(
            "DISPATCH_AGE_SECONDS=3600 == sync.SYNC_LIVE_DISPATCH_AGE_SECONDS=3600", out)
        self.assertIn("harness-dashboard running now: 1 of 1 journal row(s)", out)

    def test_reconcile_group_is_a_report_not_a_verdict(self):
        """Zero running rows and zero events still pass: there is no ceiling."""
        paths = self.state_dir(running_status="exited")
        connection = sqlite3.connect(paths["db"])
        try:
            connection.execute("DELETE FROM events")
            connection.commit()
        finally:
            connection.close()

        code, out, marks = self.run_group(paths)

        self.assertEqual(code, 0, out)
        self.assertIn("0 running now (none)", out)
        self.assertIn("settled so far 0 (task-merged=0, task-closed=0, stale=0)", out)

    def test_an_absent_journal_is_the_empty_state(self):
        """A state dir with no `harness.db` is allowed, and says so."""
        holder = tempfile.mkdtemp(prefix="reconcile-group-")
        self.addCleanup(shutil.rmtree, holder, True)

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = selftest_package.GROUPS["reconcile"]({"db": os.path.join(holder, "none.db")})

        self.assertEqual(code, 0, buffer.getvalue())
        self.assertIn("absent - empty state allowed", buffer.getvalue())

    def test_a_broken_journal_is_a_failure(self):
        """A journal that exists but cannot be read is reported, not read as absent."""
        holder = tempfile.mkdtemp(prefix="reconcile-group-")
        self.addCleanup(shutil.rmtree, holder, True)
        path = os.path.join(holder, "harness.db")
        with io.open(path, "wb") as handle:
            handle.write(b"this is not a sqlite file at all")
        # `db_available` presents any file `sqlite3` can open; a header that is
        # not SQLite's is the one it refuses, so the file is staged to be opened
        # and the read of its tables is what fails.
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), \
                mock.patch("harness.selftest.reconcile.db_available",
                           return_value={"present": True}):
            code = selftest_package.GROUPS["reconcile"]({"db": path})

        self.assertEqual(code, 1, buffer.getvalue())
        self.assertIn("[fail]", buffer.getvalue())


class KiroCreditGroupTests(unittest.TestCase):
    """`--selftest-kiro` reconciles the journal's Kiro credits against the store.

    `.opencode/specs/metrics-kiro-ingest` task 4. The group reads the live state
    directory and the live Kiro store, so every case below builds a **temp journal**
    (the writer's own schema and `tables.upsert`) and a **temp Kiro store**
    (`<root>/<hash>/<session>/messages.jsonl`), never the owner's. `now` is pinned
    so the 30-day window is a fact of the fixture, not of the clock.
    """

    NOW = "2026-11-27T12:00:00Z"
    # Inside the window (`now - 30 days`); a start before it is out of scope.
    INSIDE = "2026-11-20T10:00:00.000Z"
    OUTSIDE = "2026-01-01T10:00:00.000Z"

    def build(self):
        """A temp state dir with an empty journal; returns `(state_dir, db_path)`."""
        holder = tempfile.mkdtemp(prefix="kiro-group-")
        self.addCleanup(shutil.rmtree, holder, True)
        db = os.path.join(holder, "harness.db")
        connection = sqlite3.connect(db)
        connection.row_factory = sqlite3.Row
        try:
            schema.ensure_schema(connection)
            connection.commit()
        finally:
            connection.close()
        root = os.path.join(holder, "sessions")
        os.makedirs(root)
        return holder, db, root

    def add_store_session(self, root, session_id, split_values):
        """A Kiro session directory whose stream carries `split_values` as splits.

        The **last** value is the anchor; an earlier one proves the recount reads
        the last and not the first. A folder-level session (no hash level) is
        written, which the store reader accepts just as the adapter does.
        """
        directory = os.path.join(root, session_id)
        os.makedirs(directory)
        lines = [json.dumps({
            "id": "%s-split-%d" % (session_id, index),
            "timestamp": "2026-11-20T10:00:%02d.000Z" % index,
            "payload": {"type": "session_metadata", "key": "creditSplit",
                        "value": {"main": value}}})
            for index, value in enumerate(split_values, start=1)]
        with open(os.path.join(directory, "messages.jsonl"), "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        with open(os.path.join(directory, "session.json"), "w", encoding="utf-8") as handle:
            json.dump({"id": session_id}, handle)

    def add_journal_row(self, db, session_id, credits, source, started_at=None):
        """One `runtime='kiro'` row with the stored credits and its `credit_source`."""
        connection = sqlite3.connect(db)
        connection.row_factory = sqlite3.Row
        try:
            tables.upsert(connection, "sessions", {
                "id": "kiro:" + session_id,
                "runtime": "kiro",
                "session_id": session_id,
                "origin": "interactive",
                "capability": "transcript",
                "started_at": started_at or self.INSIDE,
                "credits": credits,
                "credit_kind": "measured",
                "attrs_json": json.dumps({"credit_source": source}),
            })
            connection.commit()
        finally:
            connection.close()

    def run_group(self, db, root):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = selftest_package.GROUPS["kiro"]({"db": db}, root=root, now=self.NOW)
        out = buffer.getvalue()
        marks = {line.split()[2]: line for line in out.splitlines()
                 if line.startswith(("[ok]", "[fail]"))}
        return code, out, marks

    def test_the_two_sides_agree_when_the_journal_is_honest(self):
        """Journal credits equal the store's last `creditSplit.main`: `delta% == 0`.

        Two sessions, so the sum is a real two-term sum; the store's earlier splits
        are lower than the last, so a reader taking the *first* value would fail.
        """
        state_dir, db, root = self.build()
        self.add_store_session(root, "sess_a", [1.0, 2.5])
        self.add_store_session(root, "sess_b", [0.5, 0.75, 1.5])
        self.add_journal_row(db, "sess_a", 2.5, "creditSplit")
        self.add_journal_row(db, "sess_b", 1.5, "creditSplit")

        code, out, marks = self.run_group(db, root)

        self.assertEqual(code, 0, out)
        self.assertIn("journal 4.0000 vs anchor 4.0000", out)
        self.assertIn("delta% 0.0000", marks["delta%"])

    def test_a_journal_credit_off_by_more_than_one_percent_fails(self):
        """A stored figure 5% above the store's anchor is a failing `delta%` line."""
        state_dir, db, root = self.build()
        self.add_store_session(root, "sess_a", [100.0])
        # The journal says 105 where the store's last split is 100: +5%, over 1%.
        self.add_journal_row(db, "sess_a", 105.0, "creditSplit")

        code, out, marks = self.run_group(db, root)

        self.assertEqual(code, 1, out)
        self.assertTrue(marks["delta%"].startswith("[fail]"), out)
        self.assertIn("delta% 5.0000", out)

    def test_usage_summary_and_unpriced_sessions_sit_outside_the_delta(self):
        """`usageSummary` is a counter, `none` is `unpriced`, neither enters the delta.

        The journal has one `creditSplit` session that agrees with the store, one
        `usageSummary` session whose credits no anchor confirms, and one `none`
        session whose credits are unknown. If either the summary or the unpriced
        figure entered the delta, the sum would move and the line would leave 0%.
        """
        state_dir, db, root = self.build()
        self.add_store_session(root, "sess_split", [3.0])
        self.add_journal_row(db, "sess_split", 3.0, "creditSplit")
        # No stream for these two: they are counted apart, never recounted.
        self.add_journal_row(db, "sess_usage", 9.0, "usageSummary")
        self.add_journal_row(db, "sess_none", None, "none")

        code, out, marks = self.run_group(db, root)

        self.assertEqual(code, 0, out)
        # The delta covers the one split session and nothing else.
        self.assertIn("journal 3.0000 vs anchor 3.0000", out)
        self.assertIn("delta% 0.0000", marks["delta%"])
        self.assertIn("1 session(s) from usage_summary, outside the delta",
                      marks["usageSummarySessions"])
        self.assertIn("1 session(s) with credit_source='none'", marks["unpriced"])
        self.assertIn("warning: kiro-credits-unmeasured:1", out)

    def test_a_session_outside_the_window_is_not_counted(self):
        """The window is `started_at >= now - 30 days`; an older row is out of scope."""
        state_dir, db, root = self.build()
        self.add_store_session(root, "sess_old", [10.0])
        self.add_journal_row(db, "sess_old", 10.0, "creditSplit", started_at=self.OUTSIDE)

        code, out, marks = self.run_group(db, root)

        self.assertEqual(code, 0, out)
        self.assertIn("journal 0.0000 vs anchor 0.0000", out)

    def test_a_split_row_with_no_stream_is_not_quietly_confirmed(self):
        """A `creditSplit` row whose stream is gone is left out of the anchor.

        The journal claims credits; the store has nothing to recount. Counting the
        row's own figure on the anchor side would make the two agree by
        construction, so the anchor stays short and the `delta%` line fails.
        """
        state_dir, db, root = self.build()
        self.add_journal_row(db, "sess_gone", 4.0, "creditSplit")

        code, out, marks = self.run_group(db, root)

        self.assertEqual(code, 1, out)
        self.assertIn("journal 4.0000 vs anchor 0.0000", out)
        self.assertTrue(marks["delta%"].startswith("[fail]"), out)

    def test_an_absent_journal_or_store_is_the_empty_state(self):
        """A state dir with no journal, and a journal with no store, both pass."""
        holder = tempfile.mkdtemp(prefix="kiro-group-")
        self.addCleanup(shutil.rmtree, holder, True)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = selftest_package.GROUPS["kiro"](
                {"db": os.path.join(holder, "none.db")}, now=self.NOW)
        self.assertEqual(code, 0, buffer.getvalue())
        self.assertIn("absent - empty state allowed", buffer.getvalue())

        state_dir, db, root = self.build()
        shutil.rmtree(root)
        code, out, marks = self.run_group(db, root)
        self.assertEqual(code, 0, out)
        self.assertIn("store absent - empty state allowed", out)


class OverheadFixtureTests(unittest.TestCase):
    """`--selftest-overhead <dir>` keeps the contract it always had."""

    def test_overhead_group_checks_a_fixture_directory(self):
        """One line per property, `SELFTEST-OVERHEAD ok`, exit 0 - a subprocess.

        The group prints its own banner and reads a real file, so it runs as the
        CLI runs it, and the exit code is the one `serve.py` would return.
        """
        out, code = run_serve("--selftest-overhead", OVERHEAD)
        self.assertEqual(code, 0, out[-400:])
        self.assertIn("SELFTEST-OVERHEAD ok", out)
        self.assertTrue(any(line.startswith("[ok]") for line in out.splitlines()))

    def test_overhead_group_fails_a_missing_fixture(self):
        """A fixture that is not there is a failure, not a silent pass."""
        out, code = run_serve("--selftest-overhead",
                              os.path.join(ROOT, "does-not-exist.jsonl"))
        self.assertEqual(code, 1, out[-400:])


class CarrierGoneTests(unittest.TestCase):
    """W5b's point: the transitional carrier is deleted, not shadowed."""

    def test_the_carrier_module_is_not_importable(self):
        """The transitional carrier fails to import: the directory is gone.

        The walk below proves the same fact from the other side - no module of
        the package has a statement that would reach for it - so a file left
        behind in an ignored directory cannot pass either half.
        """
        name = "_" + "legacy"  # spelled in halves: this body is not an import of it
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(ImportError):
                __import__(name)

    def test_no_package_module_imports_the_carrier(self):
        """No module of `harness/` has an import statement for the carrier.

        Parse-free on purpose: the docstrings that record where a body came from
        are history worth keeping, so only a statement-shaped line is reported.
        """
        name = "_" + "legacy"  # spelled in halves: this file's own body is not an import
        offenders = []
        for directory, dirs, names in os.walk(os.path.join(ROOT, "harness")):
            dirs[:] = [item for item in dirs if item != "__pycache__"]
            for item in names:
                if not item.endswith(".py"):
                    continue
                path = os.path.join(directory, item)
                with io.open(path, "r", encoding="utf-8") as handle:
                    for lineno, line in enumerate(handle, 1):
                        stripped = line.strip()
                        if stripped.startswith(("import %s" % name, "from %s" % name)):
                            offenders.append("%s:%d" % (os.path.relpath(path, ROOT), lineno))
        self.assertEqual(offenders, [])

    def test_serve_entry_point_stays_short(self):
        """`serve.py` hands over to `harness.app.cli.main` within 25 lines."""
        with io.open(os.path.join(ROOT, "serve.py"), "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertLessEqual(len(lines), 25)


def run_serve(*args):
    """(decoded stdout, exit code) of `py -3 serve.py <args>` from the repo root."""
    command = [sys.executable, os.path.join(ROOT, "serve.py")] + list(args)
    done = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=False)
    return done.stdout.decode("utf-8"), done.returncode


if __name__ == "__main__":
    unittest.main(verbosity=2)
