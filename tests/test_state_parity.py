"""Parity gate for the dashboard payload (W0b): `--dump-state` against its golden."""

import contextlib
import copy
import datetime as dt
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
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
STATE_DIR = os.path.join(FIXTURES, "state-dir")
ORCA_STATE = os.path.join(STATE_DIR, "orca-orch.json")
EVALS = os.path.join(STATE_DIR, "harness-evals.jsonl")
GOLDEN_DIR = os.path.join(FIXTURES, "golden")
GOLDEN_STATE = os.path.join(GOLDEN_DIR, "state.json")
GOLDEN_SELFTEST = os.path.join(GOLDEN_DIR, "selftest.txt")
NOW = "2026-11-20T12:00:00Z"
PLACEHOLDER = "<volatile>"
FIXTURE_MARK = "<FIXTURE>"
# A drive-letter path into this checkout - the only part that differs between
# machines. Both slash styles are accepted, a path inside a JSON string arrives
# with doubled backslashes, and the match runs to the end of the line so
# `--selftest`'s cut column and a trailing `tests/fixtures` are both covered.
ABS_PATH = re.compile('[A-Za-z]:(?:\\\\\\\\|\\\\|/)[^"\\r\\n]*')

if FIXTURES not in sys.path:
    sys.path.insert(0, FIXTURES)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import stamp_fixture  # noqa: E402  (the fixture's one path helper)

# The store row whose directory names the fixture worktree: a read-only reader
# cannot open a placeholder, so a copy of the store is given the real path before
# it is read (`stamp_fixture.restore_marker_path`).
STORE_FILE = "opencode.db"

# The volatile paths have exactly one definition, in `harness/views/volatile.py`:
# this gate masks the fields a golden may not carry, and `build_state` hashes
# the payload with the same mask, so the revision can never read a field the
# golden already treats as moving. `VOLATILE`, `parse_path`, `replace_path`,
# `normalize`, `replaced_counts` and `PLACEHOLDER` are that module's.
from harness.views.volatile import (  # noqa: E402
    PLACEHOLDER, VOLATILE, normalize, normalize_volatile, parse_path, replace_path,
    replaced_counts)

# `--selftest` prints the same moving values as prose, so they are folded out of
# its text too - the JSON paths above cannot reach a plain string line.
VOLATILE_TEXT = [
    (r"^(?P<lead>\s*\[ok\]\s+freshness ledger ).*$", r"\g<lead><volatile>"),
    (r"mtime \d{4}-\d{2}-\d{2}T[\d:.]+Z", "mtime <volatile>"),
]

def folded(text):
    """Every absolute path in `text` -> `<FIXTURE>`, JSON escaping included.

    Per line, twice: the pattern runs to end of line, so a whole document would
    collapse into one line.
    """
    lines = text.split("\n")
    for _ in range(2):
        lines = [ABS_PATH.sub(FIXTURE_MARK, line) for line in lines]
    return "\n".join(lines)

def fold_text(text):
    """`folded` plus the two moving values `--selftest` prints as prose.

    Line endings are normalised first: a golden that depended on the platform's
    would not be a golden.
    """
    text = folded(text.replace("\r\n", "\n").replace("\r", "\n"))
    for pattern, replacement in VOLATILE_TEXT:
        text = re.sub(pattern, replacement, text, flags=re.MULTILINE)
    return text

# The mtime a relocated copy is stamped with. `git` writes the checkout time on
# every file it creates, so a fresh clone carries mtimes no other copy has - and
# that is the whole point of the copy below. One value for every file keeps the
# copy's derived fields quiet too: stamped after the fixture's own files, the
# copy is not `stale` and its `freshness.command` is `None` - the single state
# the fixture only reaches while its files are newer than its last run - so the
# two payloads differ in the timestamps and in no value derived from them.
FRESH_MTIME = 1794000000.0     # 2026-11-06, ahead of the fixture's own files


def fresh_mtimes(root):
    """Stamp every file under `root` with `FRESH_MTIME`, parents last.

    Bottom-up, so a parent directory's own mtime is not refreshed by a later
    `utime` of a child: every mtime under the copy is the one value that no
    checkout of the same bytes carries.
    """
    for directory, _, names in os.walk(root, topdown=False):
        for name in names:
            os.utime(os.path.join(directory, name), (FRESH_MTIME, FRESH_MTIME))
        os.utime(directory, (FRESH_MTIME, FRESH_MTIME))


def relocated_fixture(destination):
    """Copy the committed state dir and the demo repos into `destination`.

    The whole fixture: `orca-orch.json` records the repository as a path, so a
    copy that left `repos/demo-showcase` behind would read no spec file at all
    and prove less than the fixture it stands for. The copy is a whole `tests/fixtures`
    tree - `<copy>/tests/fixtures/{state-dir,repos}` - because a revision folds the
    fixtures root of the state dir it read, and a copy laid out that way is what a
    second checkout of the repository looks like. It carries a real `.git`
    directory too (a checkout creates one, and the spec scan only walks a real
    repository): `git` refuses to track a path named `.git`, so it is made here.

    The fresh mtimes are stamped **after** the copy's configuration is written:
    `stamp_fixture` rewrites `orca-orch.json` with the wall clock, and a mtime
    stamped before that would leave that one file carrying the run's own time -
    which is exactly the field this test must not let into the revision.
    """
    fixtures = destination / "tests" / "fixtures"
    shutil.copytree(STATE_DIR, fixtures / "state-dir")
    shutil.copytree(os.path.join(FIXTURES, "repos"), fixtures / "repos")
    (fixtures / "repos" / "demo-showcase" / ".git").mkdir(exist_ok=True)
    stamp_fixture.stamp(str(fixtures / "repos" / "demo-showcase")
                        .replace(os.sep, "/"))
    try:
        with open(ORCA_STATE, "rb") as handle:
            stamped = handle.read()
        with open(fixtures / "state-dir" / "orca-orch.json", "wb") as handle:
            handle.write(stamped)
    finally:
        stamp_fixture.unstamp()
    fresh_mtimes(destination)
    return fixtures / "state-dir"


def store_for(root):
    """A copy of the store whose worktree row names a directory under `root`.

    `read_session_facts` opens the store read-only, so a placeholder directory
    cannot be replaced at read time. This is the only writer: the fixture's store
    is copied into a temp dir, and the row that names the launcher worktree is
    rewritten to `<root>/repos/demo-showcase/worktree-mt-sessions` - `root` is
    the fixtures tree the dump will read (this checkout, or the relocated copy
    `test_revision_describes_what_the_client_is_served` builds). A row already
    carrying the placeholder (`MARKER_PLACEHOLDER`) or another checkout's
    absolute path is rewritten the same way, so a copy of a copy is not a
    special case.
    """
    directory = tempfile.mkdtemp(prefix="harness-store-")
    copy = os.path.join(directory, STORE_FILE)
    shutil.copyfile(os.path.join(STATE_DIR, STORE_FILE), copy)
    worktree = os.path.join(str(root), "repos", "demo-showcase",
                            "worktree-mt-sessions").replace(os.sep, "/")
    connection = sqlite3.connect(copy)
    try:
        connection.execute(
            "UPDATE session_v2 SET directory = ? WHERE directory LIKE ?",
            (worktree, "%worktree-mt-sessions%"))
        connection.commit()
    finally:
        connection.close()
    return copy


def payload_of(state_dir, evals=None, store=None):
    """`--dump-state`'s payload for one state dir, exactly as the CLI prints it.

    The same code path the CLI takes - `run_serve("--dump-state", ...)` in a
    child, exactly as `dump_state` runs it - because `--dump-state` can only name
    one state dir, and a copy has to be read through its own name to be a copy.
    Nothing is folded: this is the document the revision is taken over, and the
    revision folds the roots itself. The test folds the copy only to compare it
    with the fixture (`fold_root`), never to compare it with the golden.

    `store` points the read at another `opencode.db`: the fixture's own row names
    the worktree the launcher marker ships in, and only an absolute copy of the
    store can open it (see `rewritten_store`). The path is passed through
    `HARNESS_OPENCODE_DB`, the one override the store resolution already has.
    """
    environment = {"HARNESS_OPENCODE_DB": store} if store else None
    with stamped_fixture(environment):
        out, code = run_serve("--dump-state", state_dir, "--evals",
                              evals or os.path.join(str(state_dir), "harness-evals.jsonl"),
                              "--now", NOW)
    if code != 0:
        raise AssertionError("--dump-state exited %d: %s" % (code, out[-400:]))
    return json.loads(out.strip())


def served(state):
    """`state` with this checkout's absolute paths folded - the golden's read.

    `state` is a payload (one dict) or the payload's text (`dump_state` has not
    parsed it yet): folded on the serialized text and only then parsed, because
    the in-memory form does not carry the JSON escaping the fold has to see.
    """
    parsed = state if isinstance(state, dict) else json.loads(state)
    return json.loads(folded(json.dumps(parsed)))


def reference_now():
    """The frozen reference clock (`NOW`) as the carrier's `now` argument."""
    moment = NOW[:-1] + "+00:00" if NOW.endswith("Z") else NOW
    return dt.datetime.fromisoformat(moment)


@contextlib.contextmanager
def unstamped_fixture():
    """The fixture with `<FIXTURE>/repos/demo-showcase` on disk, put back after.

    The exact bytes read are written back, so a run leaves the tree as it found
    it: re-serializing would end every run with a modified tracked file.
    """
    with open(ORCA_STATE, "rb") as handle:
        original = handle.read()
    try:
        stamp_fixture.unstamp()
        yield
    finally:
        with open(ORCA_STATE, "wb") as handle:
            handle.write(original)


@contextlib.contextmanager
def stamped_fixture(environment=None):
    """The fixture with a real repository path on disk, put back afterwards.

    `load_orca_repos` resolves a repository only from an existing absolute path
    and a committed fixture may not carry one, so the file is stamped for the
    run and the exact bytes read are restored, even when it raises.

    `environment` is merged into the child's environment (`payload_of` uses it to
    point the store read at the rewritten copy and nothing else), and the parent
    environment is put back afterwards so no later read inherits the override.
    """
    stamp_fixture.ensure_git()
    with open(ORCA_STATE, "rb") as handle:
        original = handle.read()
    saved = dict(os.environ)
    try:
        stamp_fixture.stamp()
        os.environ.update(environment or {})
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)
        with open(ORCA_STATE, "wb") as handle:
            handle.write(original)


def dump_state():
    """The `--dump-state` payload with this checkout's paths folded.

    Folded on the serialized text and only then parsed: the in-memory form does
    not carry the JSON escaping the fold has to see. The read goes through a
    rewritten copy of the store, so the fixture's join path is the real one (see
    `store_for`); the copy is removed once the payload is in hand.
    """
    store = store_for(str(FIXTURES))
    try:
        return served(payload_of(STATE_DIR, EVALS, store))
    finally:
        shutil.rmtree(os.path.dirname(store), ignore_errors=True)


def run_serve(*args):
    """(decoded stdout, exit code) of `py -3 serve.py <args>` from the repo root."""
    command = [sys.executable, os.path.join(ROOT, "serve.py")] + list(args)
    done = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=False)
    return done.stdout.decode("utf-8"), done.returncode


def dumped_revision():
    """The `revision` field of one fresh `--dump-state` subprocess."""
    store = store_for(str(FIXTURES))
    try:
        return served(payload_of(STATE_DIR, EVALS, store))["revision"]
    finally:
        shutil.rmtree(os.path.dirname(store), ignore_errors=True)


def selftest_run():
    """(`--selftest` output with the fixture path folded, exit code).

    Run against the fixture as committed: `orca-orch.json` carries
    `<FIXTURE>/repos/demo-showcase`, which resolves nowhere, so the carrier
    reports `repo-missing:demo-showcase`. That is the state the golden records.
    """
    with unstamped_fixture():
        out, code = run_serve("--state-dir", STATE_DIR, "--evals", EVALS,
                              "--selftest")
    return fold_text(out), code


def read_golden_state():
    with open(GOLDEN_STATE, "rb") as handle:
        return json.loads(handle.read().decode("utf-8"))


def read_golden_selftest():
    """The reference text read with universal newlines.

    Read with `newline=None`, so a CRLF checkout and an LF one both arrive as
    `\\n`: the bytes on disk stay the contract, only the comparison is
    line-ending blind.
    """
    with io.open(GOLDEN_SELFTEST, "r", encoding="utf-8", newline=None) as handle:
        return handle.read()


class StateParityTest(unittest.TestCase):
    """The dump is reproducible, machine-independent, and matches its golden."""

    @classmethod
    def setUpClass(cls):
        cls.state = dump_state()
        cls.golden = read_golden_state()

    def test_dump_matches_golden(self):
        self.assertEqual(normalize(self.state), self.golden)

    def test_two_dumps_are_json_identical(self):
        self.assertEqual(normalize(dump_state()), normalize(dump_state()))

    def test_revision_is_equal_across_two_processes(self):
        """The revision is a property of the content, not of the process that hashed it."""
        first = dumped_revision()
        second = dumped_revision()
        self.assertEqual(first, second, "two processes printed two revisions")
        self.assertEqual(first, self.golden["revision"],
                         "a separate process disagreed with the golden's revision")

    def test_revision_describes_what_the_client_is_served(self):
        """A copy with fresh mtimes, in another directory, is the same revision.

        The property a fresh checkout needs, stated in the payload's own terms.
        `payload_of` is the CLI's own output, folded only to compare it with the
        fixture (`served`) - the two directories have to be shown equal in
        content before their revisions are compared. The copy lives outside the
        checkout and every file in it is stamped with `FRESH_MTIME`, so a
        revision that hashed a raw file mtime (or the directory around it)
        prints a different number for the same data. The golden's number is the
        third to agree.
        """
        here_store = store_for(str(FIXTURES))
        try:
            here = payload_of(STATE_DIR, EVALS, here_store)
        finally:
            shutil.rmtree(os.path.dirname(here_store), ignore_errors=True)
        self.assertNotEqual(here.get("revision"), 0, "no revision was computed at all")
        # The copy lives under a path the store reads as a project: the session
        # facts name a repo through `PROJECT_MARKERS`, and a temp dir without one
        # would move a real session into the catalog row instead of proving that
        # the two payloads are one document.
        with tempfile.TemporaryDirectory(prefix="relocated-") as tmp:
            root = Path(tmp) / "orca" / "workspaces" / "harness-dashboard"
            root.mkdir(parents=True)
            copy_dir = relocated_fixture(root)
            # The relocated fixture reads its own fixtures tree, so the store row
            # it names must point under that copy, not at this checkout.
            there_store = store_for(str(root / "tests" / "fixtures"))
            try:
                there = payload_of(copy_dir, EVALS, there_store)
            finally:
                shutil.rmtree(os.path.dirname(there_store), ignore_errors=True)
            self.assertNotEqual(os.path.normcase(str(STATE_DIR)),
                                os.path.normcase(str(copy_dir)),
                                "the copy landed in the same directory as the fixture")
            # The precondition of the comparison below: once the volatile fields
            # and the two directories are taken out, the payloads are one
            # document - so "same revision" cannot be an artefact of two
            # different payloads that happened to hash alike.
            self.assertEqual(normalize(served(here)), normalize(served(there)),
                             "the two payloads differ in content, so the test proves nothing")
            self.assertNotEqual(here["summary"]["freshness"]["orcaAt"],
                                there["summary"]["freshness"]["orcaAt"],
                                "the copy carries the fixture's mtimes, so nothing was stamped")
            self.assertEqual(here["revision"], there["revision"],
                             "the revision described the machine, not the payload")
        self.assertEqual(here["revision"], self.golden["revision"],
                         "the payload's revision is not the golden's")

    def test_every_volatile_entry_replaces_something(self):
        empty = [spec for spec, count in replaced_counts(self.state).items() if not count]
        self.assertEqual(empty, [], "volatile paths replaced nothing: %s" % empty)

    def test_the_agents_block_is_aggregated_from_the_dumped_sessions(self):
        """tp-10a: the contract and the KPIs come through the real pipeline.

        Not a hand-built dict: the block is read off `--dump-state`, so the facts
        it aggregates are the ones `read_session_facts` produced from the fixture
        store. Three things have to hold for the KPI path to be reachable at all:
        the contract is found, at least one dispatch session joins strongly, and
        its cells are computed (or say why not) rather than every one being an
        empty sample.

        Round three: `ttft` has two states, and the fixture is pinned on both.
        OpenCode holds the stamp (`time.firstToken`) and no read captures it yet,
        so its cell says `not-captured` - not "the runtime cannot"; a runtime
        nobody publishes a capability for gets `not-runtime`. Sharing one word
        for the two was the blocker this pins shut.
        """
        block = self.state["summary"]["agents"]
        self.assertNotIn("agents-contract-missing", block["warnings"],
                         "the fixture ships no contract, so the KPI path is untested")
        self.assertGreaterEqual(len(block["agents"]), 1)
        self.assertGreaterEqual(block["samples"]["counted"], 1,
                                "no dispatch session was counted in the raw dump")
        reviewer = next(row for row in block["agents"] if row["agent"] == "reviewer")
        self.assertEqual(reviewer["dispatches"], 1)
        cells = {cell["id"]: cell for cell in reviewer["kpis"]}
        self.assertEqual(cells["turns"]["state"], "partial",
                         "one session is under MIN_SAMPLE and must say so")
        self.assertEqual(cells["turns"]["n"], 1)
        self.assertEqual(cells["ttft"]["state"], "not-captured",
                         "opencode holds time.firstToken; our missing read is not a runtime gap")
        self.assertEqual(cells["ttft"]["word"], "not captured yet")
        # One word per state, and the two are different words: a screen that
        # printed "not in runtime" for our own missing read was the lie.
        self.assertNotEqual(cells["ttft"]["state"], "not-in-runtime")

    def test_a_task_the_journal_closes_without_merging_is_not_merged(self):
        """`merged` is the ledger's fact, joined to the marker's task key.

        The fixture's dispatched session names `demo-showcase/mt-sessions`, and
        neither the ledger nor the journal names that task, so the fact carries
        no outcome at all and is not merged - the rule for a task that was closed
        without merging, and for one nobody recorded. It is a dispatch all the
        same, and `agents/samples.cancelled` reports it, so the difference
        between "merged" and "not merged" is visible rather than assumed.
        """
        block = self.state["summary"]["agents"]
        reviewer = next(row for row in block["agents"] if row["agent"] == "reviewer")
        self.assertEqual(reviewer["dispatches"], 1)
        self.assertEqual(reviewer["merged"], 0,
                         "a dispatch with no merge record is not a merge")
        self.assertEqual(block["samples"]["cancelled"], 1,
                         "a dispatch that did not merge must be visible, not silently merged")
        # The reviewer declares turns and ttft, not a cost KPI, and its one
        # dispatch's price is not on the row: on this pipeline the row's
        # `totalRub` comes only from merged, priced dispatches, and this one is
        # neither. What matters for the round-three rule is that the two figures
        # are consistent - a sum with no unpriced left out, or no sum at all.
        self.assertIn(reviewer["unpriced"], (0, 1))
        if reviewer["totalRub"] is None:
            self.assertEqual(reviewer["unpriced"], 0,
                             "no sum, so no priced dispatch was left out of one")

    def test_a_regenerated_store_equals_the_committed_one(self):
        """Item 5: the refresher and the committed store agree, row for row.

        This is the one test that keeps a regenerated fixture from drifting: the
        script builds its store into a temporary file (`write`), and the rows are
        compared with the tree's own (`rows_of`). The placeholder row is where
        the two disagreed last time, and a message id derived from a row's index
        is how the drift reached the store - so both are inside this comparison.
        """
        import sqlite3  # noqa: F401  (the script's own dependency, named where it is used)
        sys.path.insert(0, FIXTURES)
        import refresh_sessions
        self.assertEqual(refresh_sessions.WORKTREE_PLACEHOLDER,
                         "orca/workspaces/demo-showcase/worktree-mt-sessions",
                         "the refresher's placeholder moved")
        with tempfile.TemporaryDirectory() as tmp:
            fresh = refresh_sessions.write(os.path.join(tmp, STORE_FILE))
            committed = os.path.join(STATE_DIR, STORE_FILE)
            self.assertEqual(refresh_sessions.rows_of(fresh),
                             refresh_sessions.rows_of(committed),
                             "a regenerated store differs from the committed one")
            self.assertEqual(refresh_sessions.same_as_committed(fresh), 0,
                             "--check must pass on a store the script just wrote")
            # The placeholder is the store's own fact, not only the script's: the
            # row the gate rewrites is the one both sides agree on.
            connection = sqlite3.connect(committed)
            try:
                stored = [row[0] for row in connection.execute(
                    "select directory from session_v2 where directory LIKE ?",
                    ("%worktree-mt-sessions%",))]
            finally:
                connection.close()
        self.assertEqual(stored, [refresh_sessions.WORKTREE_PLACEHOLDER])

    def test_the_selftest_matches_golden(self):
        text, code = selftest_run()
        expected = read_golden_selftest()
        self.assertEqual(fold_text(text).strip(), expected.split("# exit:")[0].strip())
        self.assertEqual("# exit: %d" % code, expected.rstrip().splitlines()[-1])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
