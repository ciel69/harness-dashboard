"""Parity gate for the dashboard payload (W0b): `--dump-state` against its golden."""

import contextlib
import copy
import datetime as dt
import io
import json
import os
import re
import shutil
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


def payload_of(state_dir, evals=None):
    """`--dump-state`'s payload for one state dir, exactly as the CLI prints it.

    The same code path the CLI takes - `run_serve("--dump-state", ...)` in a
    child, exactly as `dump_state` runs it - because `--dump-state` can only name
    one state dir, and a copy has to be read through its own name to be a copy.
    Nothing is folded: this is the document the revision is taken over, and the
    revision folds the roots itself. The test folds the copy only to compare it
    with the fixture (`fold_root`), never to compare it with the golden.
    """
    with stamped_fixture():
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
def stamped_fixture():
    """The fixture with a real repository path on disk, put back afterwards.

    `load_orca_repos` resolves a repository only from an existing absolute path
    and a committed fixture may not carry one, so the file is stamped for the
    run and the exact bytes read are restored, even when it raises.
    """
    stamp_fixture.ensure_git()
    with open(ORCA_STATE, "rb") as handle:
        original = handle.read()
    try:
        stamp_fixture.stamp()
        yield
    finally:
        with open(ORCA_STATE, "wb") as handle:
            handle.write(original)


def dump_state():
    """The `--dump-state` payload with this checkout's paths folded.

    Folded on the serialized text and only then parsed: the in-memory form does
    not carry the JSON escaping the fold has to see.
    """
    return served(payload_of(STATE_DIR, EVALS))


def run_serve(*args):
    """(decoded stdout, exit code) of `py -3 serve.py <args>` from the repo root."""
    command = [sys.executable, os.path.join(ROOT, "serve.py")] + list(args)
    done = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=False)
    return done.stdout.decode("utf-8"), done.returncode


def dumped_revision():
    """The `revision` field of one fresh `--dump-state` subprocess."""
    with stamped_fixture():
        out, code = run_serve("--dump-state", STATE_DIR, "--evals", EVALS,
                              "--now", NOW)
    if code != 0:
        raise AssertionError("--dump-state exited %d: %s" % (code, out[-400:]))
    return json.loads(folded(out.strip()))["revision"]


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
        here = payload_of(STATE_DIR, EVALS)
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = relocated_fixture(Path(tmp))
            there = payload_of(copy_dir, EVALS)
            self.assertNotEqual(os.path.normcase(str(STATE_DIR)),
                                os.path.normcase(str(copy_dir)),
                                "the copy landed in the same directory as the fixture")
            self.assertNotEqual(here["revision"], 0, "no revision was computed at all")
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

    def test_selftest_matches_golden(self):
        text, code = selftest_run()
        expected = read_golden_selftest()
        self.assertEqual(fold_text(text).strip(), expected.split("# exit:")[0].strip())
        self.assertEqual("# exit: %d" % code, expected.rstrip().splitlines()[-1])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
