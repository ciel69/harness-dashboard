"""Parity gate for the block document (W0b, live-dashboard 18): `--dump-state` against its golden.

The dump is no longer a REST snapshot: `--dump-state` prints the union of every
block's `data`, the two stamps and the blocks' warnings (requirements 8.5). This
gate pins that document byte for byte against `golden/state.json`, and the
selftest text against `golden/selftest.txt`.
"""

import contextlib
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
# this gate masks the fields a golden may not carry, and the block revision
# hashes through the same table, so neither can read a field the other treats as
# moving. `normalize` is that module's.
from harness.views.volatile import normalize  # noqa: E402

# `--selftest` prints a moving value as prose as well, so it is folded out of its
# text too - the JSON paths above cannot reach a plain string line.
VOLATILE_TEXT = [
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

def store_for(root):
    """A copy of the store whose worktree row names a directory under `root`.

    The `sessions` read opens the store read-only and groups the bill by the
    session's directory, so a placeholder cannot be replaced at read time. This
    is the only writer: the fixture's store is copied into a temp dir, and the
    row that names the launcher worktree is rewritten to
    `<root>/repos/demo-showcase/worktree-mt-sessions`. A row already carrying
    the placeholder (`MARKER_PLACEHOLDER`) or another checkout's absolute path is
    rewritten the same way, so a copy of a copy is not a special case.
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


def payload_of(state_dir, evals=None, store=None, blocks=None):
    """`--dump-state`'s document for one state dir, exactly as the CLI prints it.

    The same code path the CLI takes - `run_serve("--dump-state", ...)` in a
    child, exactly as `dump_state` runs it. Nothing is folded here: `served`
    folds the document when it is compared with the golden.

    `store` points the read at another `opencode.db`: the fixture's own row names
    the worktree the launcher marker ships in, and the bill the `sessions` read
    groups by that directory. The path is passed through `HARNESS_OPENCODE_DB`,
    the one override the store resolution already has.

    `blocks` is `--blocks <id>`'s value: the dump then holds that block's paths
    and nothing else. It is spelled exactly as the CLI types it - a block id,
    never a document path - so a misspelling reaches `--dump-state` and comes
    back as its own refusal rather than being dropped here.
    """
    environment = {"HARNESS_OPENCODE_DB": store} if store else None
    command = ["--dump-state", state_dir, "--evals",
               evals or os.path.join(str(state_dir), "harness-evals.jsonl"),
               "--now", NOW]
    if blocks is not None:
        command.extend(["--blocks", blocks])
    with stamped_fixture(environment):
        out, code = run_serve(*command)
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
    """The `--dump-state` document with this checkout's paths folded.

    Folded on the serialized text and only then parsed: the in-memory form does
    not carry the JSON escaping the fold has to see. The read goes through a
    rewritten copy of the store, so the fixture's join path is the real one (see
    `store_for`); the copy is removed once the document is in hand.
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
        """Every value, and `warnings` as a set - requirement 8.5 names the order out."""
        state = normalize(self.state)
        golden = dict(self.golden)
        self.assertEqual(sorted(state.pop("warnings") or []),
                         sorted(golden.pop("warnings") or []))
        self.assertEqual(state, golden)

    def test_two_dumps_are_json_identical(self):
        self.assertEqual(normalize(dump_state()), normalize(dump_state()))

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


# `metrics-sections` 5: the four sections the golden now carries, and the block
# that publishes each. One owner per `summary.<section>` path is a registry rule
# (`registry.conflict`); this table is what pins the two names together, so a
# renamed block cannot leave a section unaddressable by `--blocks`.
SECTION_BLOCKS = (
    ("summary.sessions", "sessions.summary"),
    ("summary.agents", "agents.summary"),
    ("summary.stall", "stall.summary"),
    ("summary.kiro", "kiro.summary"),
)


def paths_of(value, prefix=""):
    """Every leaf path of one block fragment, dotted and sorted.

    A dict contributes its leaves, a list and a scalar are leaves themselves:
    the fragments are compared as shapes, so one section growing another's key
    is a difference even when both spell a dict at the top. Leaves are sorted,
    so a reordered list of keys is not mistaken for a changed shape.
    """
    if isinstance(value, dict):
        found = []
        for key in value:
            found.extend(paths_of(value[key], prefix + key + "."))
        return sorted(found)
    return [prefix[:-1]]


class BlockSelectionTest(unittest.TestCase):
    """`--blocks <id>` returns that block's paths and the two stamps, nothing else.

    The owner of "a section carries only its own keys" (task 5): the golden
    proves the four sections are *in* the document, this proves each one can be
    cut out of it alone. A block that started carrying another's path would
    fail here before it could ship a document two sections disagree about.
    """

    @classmethod
    def setUpClass(cls):
        cls.state = dump_state()

    def selected(self, block_id):
        """`--blocks <id>` on the fixture, folded exactly as the golden is."""
        store = store_for(str(FIXTURES))
        try:
            return served(payload_of(STATE_DIR, EVALS, store, blocks=block_id))
        finally:
            shutil.rmtree(os.path.dirname(store), ignore_errors=True)

    def test_each_section_block_returns_only_its_own_paths(self):
        for path, block_id in SECTION_BLOCKS:
            with self.subTest(block=block_id):
                document = self.selected(block_id)
                section, _, key = path.partition(".")
                # The two stamps the dump writes itself (`ROOT_STAMP`), at the
                # root and on `summary`, are the only keys besides the block's.
                self.assertEqual(sorted(document), ["generatedAt", "summary", "warnings"],
                                 "%s answered extra root keys" % block_id)
                summary = document["summary"]
                self.assertEqual(sorted(summary), sorted([key, "generatedAt"]),
                                 "%s answered a foreign summary key" % block_id)
                self.assertIsInstance(summary[key], dict)
                self.assertIsInstance(document["warnings"], list,
                                      "%s: warnings is not a list" % block_id)

    def test_a_selected_block_matches_the_whole_dump(self):
        """The cut-out fragment is the document's own, not a second reading."""
        for path, block_id in SECTION_BLOCKS:
            with self.subTest(block=block_id):
                section, _, key = path.partition(".")
                whole = self.state[section][key]
                alone = self.selected(block_id)["summary"][key]
                self.assertEqual(paths_of(alone), paths_of(whole),
                                 "%s: --blocks lost or added a path" % block_id)

    def test_an_unknown_block_id_is_refused(self):
        """A dump that silently lost a block would look like a document.

        A document path (`summary.agents`) is exactly the spelling that must not
        be accepted in place of a block id (`agents.summary`): the CLI refuses
        it before any collector runs, exits non-zero and prints no document.
        """
        with stamped_fixture(None):
            out, code = run_serve("--dump-state", STATE_DIR, "--evals", EVALS,
                                  "--now", NOW, "--blocks", "summary.agents")
        self.assertNotEqual(code, 0, "a document path was accepted as a block id")
        self.assertEqual(out.strip(), "", "the refusal must not print a document")


if __name__ == "__main__":
    unittest.main(verbosity=2)
