#!/usr/bin/env python3
"""Owner test for `specs.in-flight`: `collectors/specs.py`.

`.opencode/specs/sif-block/tasks.md` task 1 step 10, and the data-layer half of
`.opencode/specs/specs-in-flight/tasks.md` item 3 (steps 1-2, behaviour 10):

    py -3 tests/test_views_specs_in_flight.py

Ten behaviours, one test each:

1. **stages show only what is recorded** - `written` from the three files,
   `gate`/`converge` from the newest attributed role-call row, `waves` from the
   task graph; `missing` when nothing was recorded, `gaps` when the record does
   not approve, and the numeric `stages[].gaps` only on `converge` (R2.1-R2.5);
2. **a verdict is attributed by (repository, spec)** - and attribution survives
   the worktree's removal through a surviving neighbour; a record no repository
   witness covers is named in `warnings` and proves nothing (R2.6, D-3);
3. **`closedLast24h` is "finished work", not "a fresh marker"** - a `[~]` row
   with a fresh `spec_items.updated_at` stays a card, and a closed spec with no
   journal stamp is not listed at all (R1.4);
4. **3 open required beside 5 closed optional is still work** - `open - optional`
   would call it closed; `openRequired` is the predicate (R1.1);
5. **idle is printed as an exact age** and the flag is the imported threshold
   (R3.4);
6. **live and stuck are the two imported rules** - one table of dispatch rows,
   both boundaries, and the four conditions of `running_dispatch_keys` (R3.1-R3.3);
7. **the card order is deterministic** - live dispatch first, then the last
   event, then `repo/spec`, with the input order permuted (R1.3);
8. **no second arithmetic** - `done/open/total/optional/mode` equal the
   `specsOnDisk` entry the same functions built (R4.1);
9. **a card carries one mark per task** (`sif-tasks`) - the rows in `tasks.md`
   order, each with its own number, title, state, live worker and last gate
   verdict; `blocked` wins over `progress`, and the mark's age is masked for the
   revision like the card's own.
10. **the scan owns the evidence fields** (`specs-in-flight` item 3, steps 1-2) -
    `hasRequirements`/`hasDesign`/`hasTasks`, `openOptional`, `openRequired` and
    `wave` are born in `scan_spec_dir` and proxied unchanged by
    `build_specs_on_disk`; an entry that predates them answers `None` instead of
    raising, which is the empty-dict call path `--selftest` relies on (R6.3).

Stdlib only, no network, no writes outside a temp dir.
"""
from __future__ import annotations

import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.app.blocks.collectors import specs as specs_collector  # noqa: E402
from harness.app.blocks.descriptor import BlockContext  # noqa: E402
from harness.app.blocks.reads import ReadResult  # noqa: E402
from harness.sources.cache import SourceCache  # noqa: E402
from harness.sources.specs_on_disk import (  # noqa: E402
    apply_journal_markers, scan_spec_dir, spec_stamp)
from harness.views import specs as specs_view, stall as stall_view  # noqa: E402
from harness.views.state import Snapshot  # noqa: E402

NOW = dt.datetime(2026, 11, 30, 12, 0, 0, tzinfo=dt.timezone.utc)
REPO = "harness-dashboard"
MINUTE = dt.timedelta(minutes=1)
HOUR = dt.timedelta(hours=1)

# `## Task Dependency Graph` as the spec writes it: waves of task numbers.
GRAPH = '{"waves": [{"id": 0, "tasks": ["1"]}, {"id": 1, "tasks": ["2"]}]}'
# One number in two waves is ambiguous, and ambiguity is `wave: null` (D-4).
AMBIGUOUS = '{"waves": [{"id": 0, "tasks": ["1"]}, {"id": 1, "tasks": ["1"]}]}'

EMPTY_JOURNAL = {"tasks": [], "dispatches": [], "specItems": [], "rows": [],
                 "gates": [], "claims": {}}

PLAN = "# Implementation Plan: %s\n\nMode: %s\n\n## Tasks\n\n"


def stamp(moment):
    """An aware datetime as the payload's ISO shape."""
    return spec_stamp(moment)


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def spec(root, name, tasks, extra=(), mode="stabilize", mtime=None, graph=None):
    """A spec directory on disk, scanned by the one function that counts it."""
    base = os.path.join(root, ".opencode", "specs")
    directory = os.path.join(base, name)
    os.makedirs(directory, exist_ok=True)
    text = PLAN % (name, mode) + "".join(line + "\n" for line in tasks)
    if graph is not None:
        text += "\n## Task Dependency Graph\n\n```json\n%s\n```\n" % graph
    path = os.path.join(directory, "tasks.md")
    write(path, text)
    for filename in extra:
        write(os.path.join(directory, filename), "# %s\n" % filename)
    if mtime is not None:
        os.utime(path, (mtime.timestamp(), mtime.timestamp()))
    entry, _ = scan_spec_dir(SourceCache(), REPO, base, name)
    return entry


def role_call(root, name, kind, verdict, status="ok", at=None, where=None,
              spec_path=None, gaps=None):
    """One `harness-role-calls.jsonl` row as `sif-reader` normalises it.

    `gaps` is the structured count the writer records beside the verdict: an
    `int` writes the field, `None` leaves the key out - the pre-canon row whose
    count lives in the verdict text alone (`"GAPS 2"`).
    """
    path = spec_path if spec_path is not None else os.path.join(
        root, ".opencode", "specs", name, "tasks.md")
    row = {"at": stamp(at or NOW), "kind": kind, "role": "architect",
           "caller": "conductor", "spec": path, "verdict": verdict,
           "status": status, "exit": 0, "model": "m",
           "runtime": "opencode", "durationSec": 1,
           "dir": where if where is not None else root}
    if gaps is not None:
        row["gaps"] = gaps
    return row


def task(key, spec_path, num="1", closed_at=None, merged_at=None):
    """One journal `tasks` row: the link a dispatch is reached through."""
    return {"key": key, "repo": REPO, "task": num, "task_num": num,
            "spec": spec_path, "status": "closed" if merged_at else "active",
            "closed_at": stamp(closed_at) if closed_at else None,
            "merged_at": stamp(merged_at) if merged_at else None}


def dispatch(dispatch_id, key, status="running", started=None, finished=None):
    """One journal `dispatches` row."""
    return {"id": dispatch_id, "task_key": key, "role": "backend",
            "agent": "backend", "runtime": "opencode", "model": "m",
            "started_at": stamp(started) if started else None,
            "finished_at": stamp(finished) if finished else None,
            "status": status}


def gate(key, verdict, started=None, kind="routine"):
    """One journal `gates` row: a diff gate run of one task's dispatch."""
    return {"id": "%s-%s" % (key, verdict), "task_key": key, "kind": kind,
            "model": "m", "verdict": verdict,
            "started_at": stamp(started) if started else None,
            "finished_at": None}


class Reads:
    """The `Reads` surface one collector call touches, over hand-built data."""

    def __init__(self, specs, journal, role_calls, repos):
        self.data = {
            "specs": list(specs),
            "journal": dict(EMPTY_JOURNAL, **journal),
            "roleCalls": {"rows": list(role_calls), "warnings": []},
            "repos": list(repos),
        }

    def read(self, label):
        return ReadResult(self.data.get(label), ())

    def stamped(self, label):
        return (("test", label), self.read(label))

    def problems(self):
        return ()

    def snapshot(self, labels=None, read=None):
        journal = self.data["journal"]
        return Snapshot(
            generated_at=stamp(NOW), ledger=[], rules=[], reviews=[], evals=[],
            overhead=[], dispatches=journal.get("dispatches") or [],
            journal=journal, pricing=None, account=None,
            spec_items=self.data["specs"], problems=[], problem_lists=[])

    def now(self):
        return NOW


def collect(specs, journal=None, role_calls=(), repos=()):
    """One collector call over the block's own reads."""
    reads = Reads(specs, journal or {}, role_calls, repos)
    context = BlockContext(reads=reads, now=NOW, paths={}, allow_run=False)
    return specs_collector.collect(context)


def cards(result):
    return result.data["summary"]["specsInFlight"]["cards"]


def closed(result):
    return result.data["summary"]["specsInFlight"]["closedLast24h"]


def card(result, name):
    for row in cards(result):
        if row["spec"] == name:
            return row
    raise AssertionError("%s is not a card: %s"
                         % (name, [row["spec"] for row in cards(result)]))


def stage(row, stage_id):
    for entry in row["stages"]:
        if entry["id"] == stage_id:
            return entry
    raise AssertionError("no stage %s in %s" % (stage_id, row["stages"]))


class Case(unittest.TestCase):
    """A temp directory that stands for the repository root."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def repos(self):
        return [(REPO, self.root)]


class StageTests(Case):
    """1. A stage is `proven` only by a record that says so."""

    def test_the_stages_show_only_what_is_recorded(self):
        entry = spec(self.root, "alpha", ["- [ ] 1. First"], 
                     extra=("requirements.md", "design.md"), graph=GRAPH)
        repos = self.repos()

        # Nothing recorded: only `written` has evidence, and `waves` has the graph.
        bare = card(collect([entry], repos=repos), "alpha")
        self.assertEqual([one["id"] for one in bare["stages"]],
                         ["written", "gate", "waves", "converge"])
        self.assertEqual(bare["wave"], {"id": 0, "numbers": ["1"]})
        self.assertEqual(stage(bare, "written")["state"], "proven")
        self.assertEqual(stage(bare, "waves")["state"], "proven")
        self.assertEqual(stage(bare, "gate")["state"], "missing")
        self.assertEqual(stage(bare, "converge")["state"], "missing")
        self.assertEqual(bare["verdicts"], {"gate": None, "converge": None})
        self.assertIsNone(stage(bare, "converge")["gaps"])

        # An approved gate, a converge that found two gaps.
        rows = [role_call(self.root, "alpha", "spec", "APPROVED"),
                role_call(self.root, "alpha", "converge", "GAPS 2")]
        found = card(collect([entry], role_calls=rows, repos=repos), "alpha")
        self.assertEqual(stage(found, "gate")["state"], "proven")
        self.assertEqual(found["verdicts"]["gate"], "APPROVED")
        self.assertEqual(stage(found, "converge")["state"], "gaps")
        self.assertEqual(stage(found, "converge")["gaps"], 2)
        self.assertEqual(found["verdicts"]["converge"], "GAPS 2")

        # A gate that did not approve: the state says so, the field stays null.
        rows = [role_call(self.root, "alpha", "spec", "CHANGES REQUESTED")]
        rejected = card(collect([entry], role_calls=rows, repos=repos), "alpha")
        self.assertEqual(stage(rejected, "gate")["state"], "gaps")
        self.assertIsNone(stage(rejected, "gate")["gaps"])
        self.assertEqual(rejected["verdicts"]["gate"], "CHANGES REQUESTED")

        # A failed run, and a row with no verdict, prove nothing.
        for row in (role_call(self.root, "alpha", "spec", None, status="failed"),
                    role_call(self.root, "alpha", "spec", None)):
            failed = card(collect([entry], role_calls=[row], repos=repos), "alpha")
            self.assertEqual(stage(failed, "gate")["state"], "missing")

        # A converged spec counts zero gaps.
        rows = [role_call(self.root, "alpha", "converge", "CONVERGED")]
        converged = card(collect([entry], role_calls=rows, repos=repos), "alpha")
        self.assertEqual(stage(converged, "converge")["state"], "proven")
        self.assertEqual(stage(converged, "converge")["gaps"], 0)

        # Every stage but `converge` answers no count at all.
        for row in (found, rejected, bare):
            for one in row["stages"]:
                if one["id"] != "converge":
                    self.assertIsNone(one["gaps"], one)

    def test_a_missing_or_ambiguous_graph_leaves_the_counters_alone(self):
        for graph, expected in ((None, None), (AMBIGUOUS, None),
                                ('{"waves": []}', None), ("not json", None)):
            entry = spec(self.root, "graph-%s" % (expected,), ["- [ ] 1. One"],
                         graph=graph)
            row = card(collect([entry], repos=self.repos()), entry["spec"])
            self.assertIsNone(row["wave"])
            self.assertEqual(stage(row, "waves")["state"], "missing")
            self.assertEqual(row["open"], 1)
            self.assertEqual(row["openRequired"], 1)

    def test_a_record_without_a_spec_is_never_attributed(self):
        entry = spec(self.root, "alpha", ["- [ ] 1. First"])
        row = role_call(self.root, "alpha", "spec", "APPROVED", spec_path=None)
        row["spec"] = None
        found = card(collect([entry], role_calls=[row], repos=self.repos()), "alpha")
        self.assertEqual(stage(found, "gate")["state"], "missing")


class StructuredConvergeTests(Case):
    """1b. The writer's `verdict` + `gaps` pair, not only the pre-canon text."""

    def test_a_structured_gaps_row_reports_its_count(self):
        entry = spec(self.root, "alpha", ["- [ ] 1. First"])
        row = role_call(self.root, "alpha", "converge", "GAPS", gaps=2)
        found = card(collect([entry], role_calls=[row], repos=self.repos()), "alpha")
        self.assertEqual(stage(found, "converge")["state"], "gaps")
        self.assertEqual(stage(found, "converge")["gaps"], 2)
        self.assertEqual(found["verdicts"]["converge"], "GAPS")

    def test_a_structured_converged_row_reports_no_gaps(self):
        entry = spec(self.root, "alpha", ["- [ ] 1. First"])
        row = role_call(self.root, "alpha", "converge", "CONVERGED", gaps=0)
        found = card(collect([entry], role_calls=[row], repos=self.repos()), "alpha")
        self.assertEqual(stage(found, "converge")["state"], "proven")
        self.assertEqual(stage(found, "converge")["gaps"], 0)
        self.assertEqual(found["verdicts"]["converge"], "CONVERGED")


class AttributionTests(Case):
    """2. (repository, spec) is the only attribution, and it survives `rm`."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.root, "repos", REPO)
        os.makedirs(os.path.join(self.repo, ".git"))
        self.container = os.path.join(self.root, "orca", "workspaces", REPO)
        # A surviving sibling that still points at the repository: `_git_root`
        # reads the worktree's `.git` file, which names `<repo>/.git/worktrees/…`.
        survivor = os.path.join(self.container, "wt-live")
        os.makedirs(survivor)
        write(os.path.join(survivor, ".git"),
              "gitdir: %s\n" % os.path.join(self.repo, ".git", "worktrees", "wt-live"))

    def test_a_verdict_is_attributed_after_its_worktree_is_gone(self):
        entry = spec(self.repo, "alpha", ["- [ ] 1. First"])
        gone = os.path.join(self.container, "wt-gone")
        row = role_call(self.repo, "alpha", "spec", "APPROVED", where=gone,
                        spec_path=os.path.join(gone, ".opencode", "specs", "alpha",
                                               "tasks.md"))
        self.assertFalse(os.path.exists(gone))
        found = card(collect([entry], role_calls=[row],
                             repos=[(REPO, self.repo)]), "alpha")
        self.assertEqual(stage(found, "gate")["state"], "proven")

    def test_a_record_no_witness_covers_is_named_and_proves_nothing(self):
        entry = spec(self.repo, "alpha", ["- [ ] 1. First"])
        elsewhere = os.path.join(self.root, "elsewhere", "x")
        spec_path = os.path.join(elsewhere, ".opencode", "specs", "alpha", "tasks.md")
        row = role_call(self.repo, "alpha", "spec", "APPROVED", where=elsewhere,
                        spec_path=spec_path)
        result = collect([entry], role_calls=[row], repos=[(REPO, self.repo)])
        found = card(result, "alpha")
        self.assertEqual(stage(found, "gate")["state"], "missing")
        named = [text for text in result.warnings if "spec-verdict-unattributed" in text]
        self.assertTrue(named, result.warnings)
        self.assertIn(spec_path, named[0])


class ClosedTests(Case):
    """3. `closedLast24h` is finished work plus a journal stamp inside 24 h."""

    def test_membership_is_finished_work_not_a_fresh_marker(self):
        done = spec(self.root, "done", ["- [x] 1. First"])
        working = spec(self.root, "working", ["- [~] 1. First"])
        quiet = spec(self.root, "quiet", ["- [x] 1. First"])
        optional = spec(self.root, "optional", ["- [ ]* 1. Optional"])
        journal = {
            "tasks": [task("harness-dashboard/done", ".opencode/specs/done/tasks.md",
                           merged_at=NOW - 2 * HOUR),
                      task("harness-dashboard/optional",
                           ".opencode/specs/optional/tasks.md", merged_at=NOW - 3 * HOUR)],
            "specItems": [
                {"repo": REPO, "spec": ".opencode/specs/done/tasks.md", "num": "1",
                 "marker": "x", "updated_at": stamp(NOW - 2 * HOUR)},
                # The `[~]` marker moves `updated_at` without closing the spec.
                {"repo": REPO, "spec": ".opencode/specs/working/tasks.md", "num": "1",
                 "marker": "~", "updated_at": stamp(NOW - 30 * MINUTE)},
            ],
        }
        rows = [role_call(self.root, "done", "converge", "CONVERGED")]
        result = collect([done, working, quiet, optional], journal=journal,
                         role_calls=rows, repos=self.repos())

        self.assertEqual([row["spec"] for row in cards(result)], ["working"])
        listed = {row["spec"]: row for row in closed(result)}
        self.assertEqual([row["spec"] for row in closed(result)],
                         ["done", "optional"])
        self.assertTrue(listed["done"]["converged"])
        self.assertFalse(listed["optional"]["converged"])
        self.assertEqual(listed["done"]["closedAt"], stamp(NOW - 2 * HOUR))
        self.assertNotIn("working", listed)
        self.assertNotIn("quiet", listed)


class WorkTests(Case):
    """4. `open - optional` is not the predicate; `openRequired` is."""

    def test_three_open_beside_five_closed_optional_stays_in_flight(self):
        tasks = ["- [x]* %d. Closed optional" % number for number in range(1, 6)]
        tasks += ["- [ ] %d. Open required" % number for number in range(6, 9)]
        entry = spec(self.root, "alpha", tasks)
        self.assertEqual(entry["open"], 3)
        self.assertEqual(entry["optional"], 5)
        self.assertEqual(entry["openOptional"], 0)
        self.assertEqual(entry["openRequired"], 3)

        result = collect([entry], repos=self.repos())
        row = card(result, "alpha")
        self.assertEqual((row["open"], row["optional"]), (3, 5))
        self.assertEqual((row["openRequired"], row["openOptional"]), (3, 0))
        self.assertEqual(closed(result), [])

    def test_optional_open_items_alone_are_not_work(self):
        entry = spec(self.root, "beta", ["- [ ]* 1. Optional"])
        self.assertEqual(entry["openRequired"], 0)
        result = collect([entry], repos=self.repos())
        self.assertEqual(cards(result), [])


class EvidenceFieldTests(Case):
    """10. `scan_spec_dir` is where the evidence fields are born (R6.3)."""

    def test_the_scan_borns_the_new_fields_on_a_parsed_graph(self):
        entry = spec(self.root, "alpha",
                     ["- [ ] 1. First", "- [x] 2. Second", "- [ ]* 3. Optional"],
                     extra=("requirements.md", "design.md"), graph=GRAPH)
        self.assertEqual((entry["hasRequirements"], entry["hasDesign"],
                          entry["hasTasks"]), (True, True, True))
        self.assertEqual(entry["open"], 2)
        self.assertEqual(entry["optional"], 1)
        self.assertEqual(entry["openOptional"], 1)
        self.assertEqual(entry["openRequired"], entry["open"] - entry["openOptional"])
        # Only the open mandatory numbers of the wave holding them: task 2 is
        # closed and task 3 is optional, so the wave answers its own list.
        self.assertEqual(entry["wave"], {"id": 0, "numbers": ["1"]})

        # `views/specs.py` proxies them as the scan answered - never a second sum.
        built = specs_view.build_specs_on_disk([entry], [], now=NOW)["items"][0]
        for field in ("hasRequirements", "hasDesign", "hasTasks", "openOptional",
                      "openRequired", "wave"):
            self.assertEqual(built[field], entry[field], field)

    def test_an_entry_without_the_new_fields_answers_none(self):
        entry = spec(self.root, "alpha", ["- [ ] 1. First"])
        # The entry exactly as it looked before the fields existed: every key of
        # the old shape, none of the six new ones. `--selftest` and
        # `tests/test_views_blocks.py` call `build_specs_on_disk` this way, so a
        # direct key access here is a red selftest, not a theory (R6.3).
        old = {key: entry[key] for key in
               ("repo", "spec", "path", "mtime", "mode", "total", "open",
                "inProgress", "done", "optional")}
        built = specs_view.build_specs_on_disk([old], [], now=NOW)["items"][0]
        self.assertEqual((built["hasRequirements"], built["hasDesign"],
                          built["hasTasks"]), (None, None, None))
        self.assertEqual((built["openOptional"], built["openRequired"]), (None, None))
        self.assertIsNone(built["wave"])
        self.assertEqual(built["open"], 1)


class IdleTests(Case):
    """5. The idle age is exact, and the flag is `stall`'s threshold."""

    def test_idle_prints_the_age_against_the_imported_threshold(self):
        slow = spec(self.root, "slow", ["- [ ] 1. First"], mtime=NOW - 41 * MINUTE)
        fast = spec(self.root, "fast", ["- [ ] 1. First"], mtime=NOW - 10 * MINUTE)
        result = collect([slow, fast], repos=self.repos())
        threshold = stall_view.GAP_MIN_HOURS * 60
        self.assertEqual((card(result, "slow")["idle"]["minutes"],
                          card(result, "fast")["idle"]["minutes"]),
                         (41, 10))
        self.assertIs(card(result, "slow")["idle"]["idle"], 41 > threshold)
        self.assertIs(card(result, "fast")["idle"]["idle"], 10 > threshold)
        self.assertTrue(card(result, "slow")["idle"]["idle"])
        self.assertFalse(card(result, "fast")["idle"]["idle"])
        self.assertEqual(card(result, "slow")["lastEventAt"], stamp(NOW - 41 * MINUTE))


class RunnerTests(Case):
    """6. One table of dispatch rows answers both `worker` and `stuck`."""

    def test_both_boundaries_are_the_imported_rules(self):
        entry = spec(self.root, "alpha", ["- [ ] 1. First"])
        path = ".opencode/specs/alpha/tasks.md"
        key = "harness-dashboard/1"
        stuck_age = int(stall_view.STUCK_HOURS * 60) + 1
        rows = [
            dispatch("live", key, started=NOW - 30 * MINUTE),
            dispatch("older", key, started=NOW - 45 * MINUTE),
            dispatch("hung", key, started=NOW - stuck_age * MINUTE,
                     finished=NOW - 1 * HOUR),
            dispatch("crashed", key, status="crashed", started=NOW - 20 * MINUTE),
            dispatch("phantom", key, status="active", started=NOW - 20 * MINUTE),
            dispatch("unstarted", key, started=None),
        ]
        journal = {"tasks": [task(key, path)], "dispatches": rows,
                   "rows": [{"key": key, "outcome": "open"}]}
        result = collect([entry], journal=journal, repos=self.repos())
        row = card(result, "alpha")

        self.assertEqual(row["worker"]["minutes"], 30)
        self.assertEqual(row["worker"]["others"], 1)
        self.assertEqual(row["worker"]["agent"], "backend")
        self.assertEqual(row["worker"]["role"], "backend")
        self.assertEqual(row["worker"]["runtime"], "opencode")
        self.assertEqual(row["worker"]["model"], "m")
        self.assertEqual(row["worker"]["taskNum"], "1")
        self.assertEqual(row["stuck"], {"count": 1, "oldestMinutes": stuck_age})

        # The same table without the live rows: `stuck` stays, `worker` goes.
        without = [one for one in rows if one["id"] not in ("live", "older")]
        hung = card(collect([entry], journal=dict(journal, dispatches=without),
                            repos=self.repos()), "alpha")
        self.assertIsNone(hung["worker"])
        self.assertEqual(hung["stuck"], {"count": 1, "oldestMinutes": stuck_age})

    def test_a_merged_task_turns_a_running_row_off(self):
        entry = spec(self.root, "alpha", ["- [ ] 1. First"])
        path = ".opencode/specs/alpha/tasks.md"
        key = "harness-dashboard/1"
        journal = {"tasks": [task(key, path, merged_at=NOW - HOUR)],
                   "dispatches": [dispatch("live", key, started=NOW - 10 * MINUTE)],
                   "rows": [{"key": key, "outcome": "merged"}]}
        row = card(collect([entry], journal=journal, repos=self.repos()), "alpha")
        self.assertIsNone(row["worker"])


class OrderTests(Case):
    """7. Live first, then the last event, then `repo/spec`."""

    def test_the_order_is_the_same_for_a_permuted_input(self):
        live = spec(self.root, "zeta", ["- [ ] 1. First"], mtime=NOW - 3 * HOUR)
        beta = spec(self.root, "beta", ["- [ ] 1. First"], mtime=NOW - 10 * MINUTE)
        alpha = spec(self.root, "alpha", ["- [ ] 1. First"], mtime=NOW - 10 * MINUTE)
        journal = {"tasks": [task("harness-dashboard/1", ".opencode/specs/zeta/tasks.md")],
                   "dispatches": [dispatch("live", "harness-dashboard/1",
                                           started=NOW - 5 * MINUTE)],
                   "rows": [{"key": "harness-dashboard/1", "outcome": "open"}]}
        forwards = collect([live, beta, alpha], journal=journal, repos=self.repos())
        backwards = collect([alpha, beta, live], journal=journal, repos=self.repos())
        expected = ["zeta", "alpha", "beta"]
        self.assertEqual([row["spec"] for row in cards(forwards)], expected)
        self.assertEqual([row["spec"] for row in cards(backwards)], expected)


class ParityTests(Case):
    """8. The card's counters are the `specsOnDisk` entry's, not a second sum."""

    def test_the_counters_are_the_specs_on_disk_ones(self):
        tasks = ["- [x] 1. Done", "- [~] 2. Running", "- [ ] 3. Open", "- [ ]* 4. Optional"]
        entries = [spec(self.root, "alpha", tasks, mode="mvp"),
                   spec(self.root, "beta", ["- [x] 1. Done"])]
        journal = {"tasks": [task("harness-dashboard/1", ".opencode/specs/alpha/tasks.md")],
                   "specItems": [{"repo": REPO, "spec": ".opencode/specs/alpha/tasks.md",
                                  "num": "2", "marker": "~",
                                  "updated_at": stamp(NOW - MINUTE)}]}
        result = collect(entries, journal=journal, repos=self.repos())
        items = apply_journal_markers(entries, journal["specItems"])
        on_disk = specs_view.build_specs_on_disk(items, [], now=NOW)
        by_spec = {item["spec"]: item for item in on_disk["items"]}

        self.assertEqual([row["spec"] for row in cards(result)], ["alpha"])
        row = card(result, "alpha")
        for field in ("done", "open", "total", "optional", "mode", "inProgress"):
            self.assertEqual(row[field], by_spec["alpha"][field], field)
        self.assertEqual(row["openRequired"], by_spec["alpha"]["openRequired"])
        self.assertEqual(row["openOptional"], by_spec["alpha"]["openOptional"])
        self.assertEqual(row["mode"], "mvp")


class TaskMarkTests(Case):
    """9. One mark per task: the row, its state, its own dispatch, its verdict."""

    path = ".opencode/specs/alpha/tasks.md"

    def marks(self, entry, journal=None, role_calls=()):
        """The card's marks for one spec and one journal."""
        result = collect([entry], journal=journal, role_calls=role_calls,
                         repos=self.repos())
        return card(result, "alpha")["tasks"]

    def test_the_marks_are_the_file_rows_in_order(self):
        entry = spec(self.root, "alpha", [
            "- [x] 1. First done",
            "  - Files: `serve.py`",
            "- [x] 2. Second done",
            "- [x] 3. Third done",
            "- [~] 4. In progress",
            "- [ ] 5. Open one",
            "- [ ]* 6. Open optional",
        ])
        marks = self.marks(entry)
        self.assertEqual([(one["num"], one["state"]) for one in marks],
                         [("1", "done"), ("2", "done"), ("3", "done"),
                          ("4", "progress"), ("5", "open"), ("6", "open")])
        # The sub-bullet under task 1 is not part of its title.
        self.assertEqual([one["title"] for one in marks],
                         ["First done", "Second done", "Third done",
                          "In progress", "Open one", "Open optional"])
        self.assertEqual([(one["worker"], one["gateVerdict"]) for one in marks],
                         [(None, None)] * 6)

    def test_a_mark_with_a_key_builds_its_tasks_link(self):
        entry = spec(self.root, "alpha", ["- [x] 1. Done", "- [ ] 2. Quiet"])
        journal = {"tasks": [task("harness-dashboard/1", self.path, num="1")]}
        marks = self.marks(entry, journal=journal)
        links = ["#/tasks/%s" % one["key"] if one["key"] else None for one in marks]
        self.assertEqual(links, ["#/tasks/harness-dashboard/1", None])

    def test_a_stuck_dispatch_turns_its_own_task_blocked(self):
        entry = spec(self.root, "alpha", ["- [~] 1. Hung", "- [~] 2. Moving"])
        stuck_age = int(stall_view.STUCK_HOURS * 60) + 5
        journal = {
            "tasks": [task("harness-dashboard/1", self.path, num="1"),
                      task("harness-dashboard/2", self.path, num="2")],
            "dispatches": [dispatch("hung", "harness-dashboard/1",
                                    started=NOW - stuck_age * MINUTE)],
        }
        marks = self.marks(entry, journal=journal)
        # `blocked` wins over the `[~]` marker; a `[~]` with no dispatch stays
        # `progress`, and neither row carries a worker.
        self.assertEqual([one["state"] for one in marks], ["blocked", "progress"])
        self.assertEqual([one["worker"] for one in marks], [None, None])

    def test_only_the_live_task_carries_its_own_worker(self):
        entry = spec(self.root, "alpha", ["- [~] 1. Live", "- [~] 2. Quiet"])
        journal = {
            "tasks": [task("harness-dashboard/1", self.path, num="1"),
                      task("harness-dashboard/2", self.path, num="2")],
            "dispatches": [dispatch("live", "harness-dashboard/1",
                                    started=NOW - 12 * MINUTE)],
        }
        marks = self.marks(entry, journal=journal)
        self.assertEqual(marks[0]["worker"],
                         {"role": "backend", "model": "m", "minutes": 12})
        self.assertIsNone(marks[1]["worker"])

    def test_the_verdict_is_the_tasks_own_and_never_the_specs(self):
        entry = spec(self.root, "alpha", ["- [x] 1. Reviewed", "- [~] 2. Unread"])
        journal = {
            "tasks": [task("harness-dashboard/1", self.path, num="1"),
                      task("harness-dashboard/2", self.path, num="2")],
            # Two rounds on task 1: the last one approves it.
            "gates": [gate("harness-dashboard/1", "CHANGES REQUESTED",
                           started=NOW - 2 * HOUR),
                      gate("harness-dashboard/1", "APPROVED",
                           started=NOW - HOUR),
                      # A run that recorded no verdict proves nothing.
                      gate("harness-dashboard/2", None, started=NOW - MINUTE)],
        }
        # The spec's own gate is APPROVED; that verdict belongs to no task.
        rows = [role_call(self.root, "alpha", "spec", "APPROVED")]
        marks = self.marks(entry, journal=journal, role_calls=rows)
        self.assertEqual([one["gateVerdict"] for one in marks], ["APPROVED", None])

    def test_a_card_without_tasks_carries_an_empty_list(self):
        entry = spec(self.root, "alpha", [])
        # A journal `[~]` marker alone keeps the card on the board: the file has
        # no rows, so the marks are an empty list, never a missing key.
        journal = {"specItems": [{"repo": REPO, "spec": self.path, "num": "1",
                                  "marker": "~",
                                  "updated_at": stamp(NOW - MINUTE)}]}
        self.assertEqual(self.marks(entry, journal=journal), [])

    def test_the_mark_age_is_masked_and_its_content_is_kept(self):
        from harness.views import volatile

        state = {"summary": {"specsInFlight": {"cards": [{"tasks": [
            {"num": "1", "state": "progress",
             "worker": {"role": "backend", "model": "m", "minutes": 7}},
            {"num": "2", "state": "open", "worker": None}]}]}}}
        paths = state["summary"]["specsInFlight"]["cards"][0]["tasks"]
        self.assertIn("summary.specsInFlight.cards[].tasks[].worker.minutes",
                      volatile.HASH_MASKS)
        # The golden keeps the age (the journal holds the start) ...
        self.assertEqual(volatile.normalize(state)["summary"]["specsInFlight"]
                         ["cards"][0]["tasks"][0]["worker"]["minutes"], 7)
        # ... and the revision never reads it, while the mark itself stays.
        masked = volatile.mask_for_hash(state)["summary"]["specsInFlight"]
        masked = masked["cards"][0]["tasks"]
        self.assertEqual(masked[0]["worker"]["minutes"], volatile.PLACEHOLDER)
        self.assertEqual(masked[0]["worker"]["role"], "backend")
        self.assertEqual(masked[0]["state"], "progress")
        self.assertIsNone(masked[1]["worker"])
        self.assertEqual(paths[0]["worker"]["minutes"], 7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
