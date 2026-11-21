"""Parity gate for the dashboard payload (W0b).

`--dump-state` is the whole contract of the board in one JSON object, so the
test compares that object against a golden copy of itself, captured from the
fixture in `tests/fixtures/state-dir` with a frozen clock
(`--now 2026-11-20T12:00:00Z`). Anything that drifts - a renamed key, a
reordered list, a rounded number - fails here instead of on the page.

Every field that cannot be frozen is listed in `VOLATILE` with the reason it
moves: the request clock, the mtime-derived blocks, the two blocks that read
this machine instead of the fixture, and the blocks that carry this checkout's
absolute paths (folded to `<FIXTURE>` before the comparison). `normalize`
replaces exactly those with `<volatile>`, so a listed path that replaces
*nothing* is a failure too - a stale entry would quietly mute the field it
names.
"""
import contextlib
import copy
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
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
PLACEHOLDER = "<volatile>"
FIXTURE_MARK = "<FIXTURE>"
# A drive-letter path into this checkout - the only part that differs between
# machines. Both slash styles are accepted, a path inside a JSON string arrives
# with doubled backslashes, and the match runs to the end of the line so
# `--selftest`'s cut column and a trailing `tests/fixtures` are both covered.
ABS_PATH = re.compile('[A-Za-z]:(?:\\\\\\\\|\\\\|/)[^"\\r\\n]*')

if FIXTURES not in sys.path:
    sys.path.insert(0, FIXTURES)
import stamp_fixture  # noqa: E402  (the fixture's one path helper)

# JSON path -> why it must never reach the golden. `*` replaces every value of
# the object it names, `[]` walks every element of the list.
VOLATILE = {
    "generatedAt": "wall clock of the request",
    "summary.build.*": "block describes dist/: presence, source mtimes, manifest builtAt",
    "summary.freshness.*": "block derived from state-file mtimes",
    "summary.specsOnDisk.items[].mtime": "file mtime in this checkout",
    "summary.specsOnDisk.items[].stale": "that mtime against 'today'",
    "summary.specsOnDisk.stale": "count of the same",
    "orcaSpaces": "reads the machine's orca-orch.json, not a file of the fixture",
    "evalTasks": "reads the harness-lab tasks.json, not a file of the fixture",
}

# `--selftest` prints the same moving values as prose, so they are folded out
# of its text too - the JSON paths above cannot reach a plain string line.
VOLATILE_TEXT = [
    # `freshness ledger <stamp> / orca <stamp>` - both state-file mtimes
    (r"^(?P<lead>\s*\[ok\]\s+freshness ledger ).*$", r"\g<lead><volatile>"),
    # a spec's own mtime in the counters line
    (r"mtime \d{4}-\d{2}-\d{2}T[\d:.]+Z", "mtime <volatile>"),
]


def parse_path(spec):
    """`summary.specsOnDisk.items[].mtime` -> ['summary', 'specsOnDisk', ...].

    `items[].mtime` is `items` -> element -> `mtime`: the element step comes
    after the key it iterates, never before.
    """
    steps = []
    for part in spec.split("."):
        elements = part.count("[]")
        steps.append(("key", part.replace("[]", "")))
        steps.extend([("element", None)] * elements)
    return steps


def _replace(node, steps, count):
    """Walk `steps` into `node`, replacing whatever the path reaches."""
    if not steps:
        count.append(1)
        return
    kind, name = steps[0]
    rest = steps[1:]
    if kind == "element":
        if isinstance(node, list):
            for item in node:
                _replace(item, rest, count)
        return
    if not isinstance(node, dict):
        return
    if name == "*":
        # `summary.build.*` names the keys *inside* `summary.build`, so the
        # wildcard replaces the values of `node` itself: every one moves and
        # the keys stay, so a renamed block still shows in the diff.
        for key in list(node):
            node[key] = PLACEHOLDER
            count.append(1)
        return
    if name not in node:
        return
    if not rest:
        node[name] = PLACEHOLDER
        count.append(1)
        return
    _replace(node[name], rest, count)


def replace_path(state, steps):
    """Replace every node `steps` reaches; return how many were replaced."""
    count = []
    _replace(state, steps, count)
    return len(count)


def normalize(state):
    """Deep copy of `state` with every `VOLATILE` entry replaced by `<volatile>`."""
    copy_state = copy.deepcopy(state)
    for spec in VOLATILE:
        replace_path(copy_state, parse_path(spec))
    return copy_state


def replaced_counts(state):
    """{spec: how many nodes that spec replaced} - every count must be non-zero."""
    return {spec: replace_path(copy.deepcopy(state), parse_path(spec))
            for spec in VOLATILE}


def folded(text):
    """Every absolute path in `text` -> `<FIXTURE>`, in JSON escaping too.

    Folded per line: the pattern runs to the end of a line and has no newline
    in its character class, so substituting over a whole document would
    collapse it into one line. Two passes: the first turns a JSON-escaped path
    into plain separators, the second reaches what the first left behind.
    """
    lines = text.split("\n")
    for _ in range(2):
        lines = [ABS_PATH.sub(FIXTURE_MARK, line) for line in lines]
    return "\n".join(lines)

def fold_text(text):
    """`folded` plus the two moving values `--selftest` prints as prose.

    The carrier writes its own line endings, so they are normalised here: a
    golden that depended on the platform's would not be a golden.
    """
    text = folded(text.replace("\r\n", "\n").replace("\r", "\n"))
    for pattern, replacement in VOLATILE_TEXT:
        text = re.sub(pattern, replacement, text, flags=re.MULTILINE)
    return text

def selftest_text(text):
    """The output normalised to `\\n`, the way the golden is read.

    `fold_text` already unifies the carrier's line endings; this is the second
    half of the same guarantee on the other side of the comparison, so neither
    a CRLF nor an LF checkout can decide the result.
    """
    return fold_text(text.replace("\r\n", "\n").replace("\r", "\n"))


def reference_now():
    """The frozen reference clock (`NOW`) as the carrier's `now` argument."""
    moment = NOW[:-1] + "+00:00" if NOW.endswith("Z") else NOW
    return dt.datetime.fromisoformat(moment)


@contextlib.contextmanager
def unstamped_fixture():
    """The fixture with `<FIXTURE>/repos/demo-showcase` on disk, put back after.

    The exact bytes read before the run are written back on the way out, so a
    run leaves the tree as it found it: unstamped when it started unstamped,
    and still stamped when the caller had stamped it by hand. Restoring a
    re-serialization instead would end every run with a modified tracked file,
    and a later `git add -A` would commit this checkout's absolute path.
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

    `load_orca_repos` resolves a repository only from an existing absolute
    path, and a committed fixture may not carry one, so `orca-orch.json` is
    stamped for the duration of the run - the CLI reads it twice, so patching
    a single read is not enough - and put back on the way out, even when the
    run raises.

    The restore writes back the exact bytes read before stamping, not a
    re-serialization: `stamp` round-trips the JSON through `json.dump`, which
    changes line endings and spacing, and this fixture is a tracked file -
    every run would leave a modification behind, and a later `git add -A`
    would commit this checkout's absolute path. A run therefore ends with the
    tree exactly as it started, stamped by hand or not.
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

    Folded on the serialized text and only then parsed: the fold has to see
    the JSON escaping of every path, which the in-memory form does not carry.
    """
    with stamped_fixture():
        out, code = run_serve("--dump-state", STATE_DIR, "--evals", EVALS,
                              "--now", NOW)
    if code != 0:
        raise AssertionError("--dump-state exited %d: %s" % (code, out[-400:]))
    return json.loads(folded(out.strip()))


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

    Run against the fixture exactly as committed: `orca-orch.json` carries
    `<FIXTURE>/repos/demo-showcase`, which resolves nowhere, so the carrier
    reports `repo-missing:demo-showcase` and the spec scan finds nothing. That
    is the state the golden records - a stamped run would bake this machine's
    directory listing into a file meant for every checkout.
    """
    with unstamped_fixture():
        out, code = run_serve("--state-dir", STATE_DIR, "--evals", EVALS,
                              "--selftest")
    return fold_text(out), code


def read_golden_state():
    with open(GOLDEN_STATE, "rb") as handle:
        return json.loads(handle.read().decode("utf-8"))


def read_golden_selftest():
    """The reference text with universal newlines.

    Read through `io.open(..., newline=None)`, so a checkout that rewrote the
    golden to CRLF (`core.autocrlf=true`) and one that kept it LF both arrive
    as `\\n`. The bytes on disk stay the contract; only the comparison is
    line-ending blind, because the diff it would otherwise report is 113 lines
    of `\\r` and nothing else.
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
        """The revision must not depend on the process that computed it.

        The snapshot carries sets, and `json.dumps(..., default=str)` renders a
        set's `repr` in the process's hash-seed order - so two runs of the very
        same command used to print two different revisions. A same-process test
        cannot catch that: two snapshots built in one interpreter share one seed,
        so they agree whether or not the hash is canonical. This test therefore
        runs `--dump-state` twice as two separate subprocesses and compares the
        two revisions to each other and to the golden's.
        """
        first = dumped_revision()
        second = dumped_revision()
        self.assertEqual(first, second, "two processes printed two revisions")
        self.assertEqual(first, self.golden["revision"],
                         "a separate process disagreed with the golden's revision")

    def test_every_volatile_entry_replaces_something(self):
        empty = [spec for spec, count in replaced_counts(self.state).items() if not count]
        self.assertEqual(empty, [], "volatile paths replaced nothing: %s" % empty)

    def test_selftest_matches_golden(self):
        text, code = selftest_run()
        expected = read_golden_selftest()
        self.assertEqual(selftest_text(text).strip(), expected.split("# exit:")[0].strip())
        self.assertEqual("# exit: %d" % code, expected.rstrip().splitlines()[-1])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
