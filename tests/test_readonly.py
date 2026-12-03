#!/usr/bin/env python3
"""Owner test for the read-only property of the `harness/` package.

`.opencode/specs/backend-structure/requirements.md` requirement 3 (3.1, 3.2):

    py -3 tests/test_readonly.py

Read-only is a construction property, not a discipline: no module of the package
may write. The scanner reads every ``harness/**/*.py`` with ``ast`` and reports

* ``open(...)`` whose mode is a write mode (``w``, ``a``, ``x``, ``+``);
* ``os.remove``, ``os.unlink``, ``os.rename``, ``os.replace``, ``shutil.rmtree``;
* ``sqlite3.connect(...)`` without ``file:...?mode=ro`` in a URI connection string.

``EXCEPTIONS`` is a closed path -> reason map. It starts empty and grows only
with an entry that carries its own one-line reason in the same dict, so adding
one shows up in the acceptance diff (requirement 3.2). W8 added the two files of
`harness/journal_writer/` that hold the write connection and the outbox.

The self-test below plants a writing ``domain/x.py`` in a temporary package and
proves the scanner catches it - and that ``mode=ro`` stays quiet.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "harness"

# Closed list: package-relative path -> one line on why the write is required.
# W8: the journal writer (moved out of `scripts/harness-db.py`) is the one writer
# of `state/harness.db`; the dashboard only ever reads it, so these are the only
# modules of the package that may open a connection for writing.
EXCEPTIONS: dict[str, str] = {
    "journal_writer/schema.py": ("harness-in-vm 8: the ingest's one write connection to the "
                                 "journal in the `harness-store` volume, /var/lib/harness/harness.db"),
    "journal_writer/outbox.py": "W8: the writer queues a lost write in the outbox",
    # W5b: `selftest/` is the check suite, not the board. A check builds its
    # fixture in a temp directory (a ledger, an oracle state, a synthetic repo),
    # and the journal cases open a throwaway database for writing because they
    # have to *create* the journal the reader is then tested against. Nothing
    # here is reachable from a request: `--selftest` is the only caller, and it
    # never opens the owner's real files for writing.
    "selftest/account.py": "W5b: the account check writes its one-line account fixture",
    "selftest/freshness.py": "W5b: the freshness check builds a temp state dir",
    "selftest/status.py": "W5b: the build-status check builds a synthetic repository",
    "selftest/sync/claims.py": "W5b: the sync check removes a temp journal to prove 'files'",
    "selftest/sync/journal.py": "W5b: the sync check creates its throwaway journal for writing",
    # metrics-reconcile 3: the report's idempotence line is a real second pass,
    # so it needs the ingest's write path on a throwaway journal (temp dir,
    # created and removed by the check); the live journal is only ever read.
    "selftest/reconcile.py": "metrics-reconcile 3: the reconcile check writes its throwaway journal",
    # harness-in-vm 9.5: a foreign WAL store is read from a copy, and the copy is
    # a write of the reader's own: it lands under `HARNESS_SNAPSHOT_DIR` and
    # nowhere else (`_inside`), and the store itself is only ever opened `mode=ro`.
    "sources/sqlite_snapshot.py": "читательская копия: пишет только под HARNESS_SNAPSHOT_DIR",
}

WRITE_MODES = ("w", "a", "x", "+")

OS_WRITERS = frozenset({"remove", "unlink", "rename", "replace"})
SHUTIL_WRITERS = frozenset({"rmtree"})


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _callee(node: ast.AST) -> str:
    """Dotted name of a call target: ``os.remove``, ``shutil.rmtree``, ``open``."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _literal_mode(call: ast.Call) -> str | None:
    """The literal mode string of an ``open`` call, or None when not literal.

    ``open(path)`` with no mode, or ``open(path, mode_var)`` with an unknown
    value, is not reported: the test flags a provable write, not a guess.
    """
    mode = call.args[1] if len(call.args) > 1 else None
    if mode is None:
        for keyword in call.keywords:
            if keyword.arg == "mode":
                mode = keyword.value
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return mode.value
    return None


def _module_strings(tree: ast.AST) -> dict[str, str]:
    """Module-level ``NAME = "literal"`` assignments, for `READ_ONLY % path`.

    The mode is often written once as a constant near the top of the file and
    formatted at the call site, so the template has to be resolved through the
    name. Only a plain string constant counts: a name bound to anything computed
    stays unknown, and an unknown template is reported (the rule stays strict).
    """
    strings: dict[str, str] = {}
    for node in getattr(tree, "body", []):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (isinstance(target, ast.Name)
                        and isinstance(node.value, ast.Constant)
                        and isinstance(node.value.value, str)):
                    strings[target.id] = node.value.value
        elif (isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            strings[node.target.id] = node.value.value
    return strings


def _uri_template(node: ast.AST, module_strings: dict[str, str] | None = None) -> str | None:
    """The template text of a connection string built at runtime, or None.

    A read-only URI is written once as a constant (`READ_ONLY = "file:%s?mode=ro"`)
    and formatted with the encoded path at the call site, so the literal alone is
    not the whole story. Four spellings reach the same string and all are read
    here:

    * `"file:%s?mode=ro" % path` - a `BinOp` with a `%` operator;
    * `READ_ONLY % path` - the same, through a module-level string constant;
    * `"file:{0}?mode=ro".format(path)` - an attribute call named `format`;
    * `f"file:{path}?mode=ro"` - a `JoinedStr`.

    For the first three the template is the literal left of the formatting, and
    the substituted value contributes nothing (a path never decides the mode). An
    f-string is flattened back to its constant parts with the fields left out, so
    `mode=ro` written in the literal half of it is still seen. Anything else - a
    plain variable, a bare path - is None: the rule stays strict, and the test
    proves a plain path is still reported.
    """
    strings = module_strings or {}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        left = node.left
        if isinstance(left, ast.Constant) and isinstance(left.value, str):
            return left.value
        if isinstance(left, ast.Name):
            return strings.get(left.id)
        return None
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "format"
            and isinstance(node.func.value, ast.Constant)
            and isinstance(node.func.value.value, str)):
        return node.func.value.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value for part in node.values
            if isinstance(part, ast.Constant) and isinstance(part.value, str))
    return None


def _connect_uri_arguments(call: ast.Call) -> list[ast.AST]:
    """Every expression a ``sqlite3.connect`` call may take its URI from.

    The first positional argument is the connection target; ``database=`` is the
    same thing by keyword. ``uri=True`` is the flag that makes it a URI at all,
    and it is checked separately - a ``mode=ro`` string handed to a non-URI
    connect is a path with a name, not a read-only connection.
    """
    arguments = list(call.args[:1])
    for keyword in call.keywords:
        if keyword.arg == "database":
            arguments.append(keyword.value)
    return arguments


def _is_uri_connection(call: ast.Call) -> bool:
    """True when ``sqlite3.connect`` was told its target is a URI (``uri=True``).

    The flag is decided by the argument, never by the arity of the call: a
    ``connect`` with seven positional arguments and no ``uri=True`` opens a
    plain path, and the old ``len(call.args) > 5`` guess would have called that a
    URI. ``uri=True`` as a positional argument is the sixth parameter of
    ``sqlite3.connect`` (``database, timeout, detect_types, isolation_level,
    check_same_thread, factory, ...``): ``uri`` is the seventh, so a positional
    ``True`` at that slot is honoured too. Anything else - an unknown value, a
    missing flag - is not a URI connection.
    """
    if len(call.args) > 6:
        return isinstance(call.args[6], ast.Constant) and call.args[6].value is True
    for keyword in call.keywords:
        if keyword.arg == "uri":
            return isinstance(keyword.value, ast.Constant) and keyword.value.value is True
    return False


def _is_readonly_uri(call: ast.Call, module_strings: dict[str, str] | None = None) -> bool:
    """True when ``sqlite3.connect`` opens a ``mode=ro`` URI, literal or formatted.

    The string may be a literal (``"file:x?mode=ro"``) or built from a template
    that contains ``mode=ro`` (``"file:%s?mode=ro" % path``, a module constant,
    ``.format(...)``, an f-string) - see ``_uri_template``. The result must also
    be a URI connection (``uri=True``), because ``mode=ro`` only constrains a
    URI. A plain path, formatted or not, has no ``mode=ro`` in its template and
    is still reported.
    """
    if not _connect_uri_arguments(call):
        return False
    for argument in _connect_uri_arguments(call):
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
            text = argument.value
        else:
            text = _uri_template(argument, module_strings)
        if text is not None and text.startswith("file:") and "mode=ro" in text:
            return _is_uri_connection(call)
    return False


def exception_problems(exceptions: dict[str, str]) -> list[str]:
    """Requirement 3.2: every entry names a ``.py`` path and a non-blank reason.

    The check is a function so the closed list is judged by the same rule the
    self-test proves can fail, instead of a loop that iterates an empty dict and
    asserts nothing.
    """
    problems: list[str] = []
    for path, reason in exceptions.items():
        if not path.endswith(".py"):
            problems.append(f"{path}: not a .py module path")
        if not reason.strip():
            problems.append(f"{path}: empty reason")
    return problems


def scan(root: Path, exceptions: dict[str, str] | None = None) -> list[str]:
    """Walk ``<root>/**/*.py`` and return one message per write operation found.

    ``exceptions`` defaults to the module-level ``EXCEPTIONS`` list; the
    self-test passes its own synthetic map so the suppression mechanism is
    exercised instead of assumed.
    """
    root = Path(root)
    exceptions = EXCEPTIONS if exceptions is None else exceptions
    violations: list[str] = []
    if not root.is_dir():
        return violations

    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = _rel(root, path)
        if rel in exceptions:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            violations.append(f"{rel}: does not parse ({exc.msg}, line {exc.lineno})")
            continue

        module_strings = _module_strings(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _callee(node.func)
            lineno = node.lineno

            if name == "open" or name == "io.open":
                mode = _literal_mode(node)
                if mode is not None and any(flag in mode for flag in WRITE_MODES):
                    violations.append(
                        f"{rel}:{lineno}: open(...) with write mode {mode!r}"
                    )
                continue

            if name == "sqlite3.connect" and not _is_readonly_uri(node, module_strings):
                violations.append(
                    f"{rel}:{lineno}: sqlite3.connect without mode=ro "
                    f"(read-only connections must use a file:...?mode=ro URI)"
                )
                continue

            head, _, leaf = name.rpartition(".")
            if head == "os" and leaf in OS_WRITERS:
                violations.append(f"{rel}:{lineno}: os.{leaf}()")
            elif head == "shutil" and leaf in SHUTIL_WRITERS:
                violations.append(f"{rel}:{lineno}: shutil.{leaf}()")

    return violations


# The planted violation, written into a temporary package by the self-test.
PLANTED = (
    'import os\n'
    'import sqlite3\n'
    '\n'
    'def touch(path, db):\n'
    '    open(path, "w").close()\n'
    '    os.remove(path)\n'
    '    sqlite3.connect(db)\n'
)

CLEAN = (
    'import sqlite3\n'
    '\n'
    'def read(path, db):\n'
    '    open(path, "r").close()\n'
    '    sqlite3.connect("file:x.db?mode=ro", uri=True)\n'
)

# A formatted read-only URI: the mode is written once in the template and the
# encoded path is filled in at the call site. This is what `sources/journal.py`
# does, and it is correct, so the scanner must stay quiet.
FORMATTED_CLEAN = (
    'import sqlite3\n'
    'READ_ONLY = "file:%s?mode=ro"\n'
    '\n'
    'def read(uri, plain):\n'
    '    sqlite3.connect(READ_ONLY % uri, uri=True)\n'
    '    sqlite3.connect("file:%s?mode=ro" % uri, uri=True)\n'
    '    sqlite3.connect("file:{}?mode=ro".format(uri), uri=True)\n'
    '    sqlite3.connect(f"file:{uri}?mode=ro", uri=True)\n'
)

# The same formatting without a read-only mode: a plain path is still a write
# connection however it is spelled, and must still be reported.
PLAIN_FORMATTED = (
    'import sqlite3\n'
    '\n'
    'def write(db, uri):\n'
    '    sqlite3.connect("%s" % db)\n'
    '    sqlite3.connect(f"{uri}")\n'
)


# The arity of the call says nothing about the connection: a plain path handed
# to a many-argument `connect` (the old `len(args) > 5` guess called that a URI)
# is still a write connection, and a URI whose target has no `mode=ro` is still
# reported even though `uri=True` was passed.
ARITY_IS_NOT_A_URI = (
    'import sqlite3\n'
    '\n'
    'def write(db):\n'
    '    sqlite3.connect(db, 30.0, 0, None, False, None, False)\n'
    '    sqlite3.connect(db, uri=True)\n'
    '    sqlite3.connect("file:x.db?mode=rw", uri=True)\n'
)


class ReadOnlyTests(unittest.TestCase):
    def test_real_package_does_not_write(self):
        """Requirement 3.1: the shipped package holds no write operation."""
        self.assertEqual(scan(PACKAGE), [])

    def test_planted_writes_are_all_reported(self):
        """Requirement 3.1/3.3: open(w), os.remove and bare connect all fail."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "domain").mkdir()
            (root / "domain" / "x.py").write_text(PLANTED, encoding="utf-8")
            found = scan(root)
            joined = "\n".join(found)
            self.assertEqual(len(found), 3, found)
            self.assertIn("domain/x.py:5: open(...) with write mode 'w'", joined)
            self.assertIn("domain/x.py:6: os.remove()", joined)
            self.assertIn("domain/x.py:7: sqlite3.connect without mode=ro", joined)

    def test_readonly_uri_is_not_reported(self):
        """Requirement 3.1: a `mode=ro` connection and a read open stay quiet."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "domain").mkdir()
            (root / "domain" / "x.py").write_text(CLEAN, encoding="utf-8")
            self.assertEqual(scan(root), [])

    def test_formatted_readonly_uri_is_not_reported(self):
        """Requirement 3.1: `%`, `.format` and f-string `mode=ro` URIs stay quiet.

        The read-only mode is a constant in the template and only the path is
        substituted, so all four spellings are the same read-only connection.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sources").mkdir()
            (root / "sources" / "journal.py").write_text(FORMATTED_CLEAN, encoding="utf-8")
            self.assertEqual(scan(root), [])

    def test_plain_formatted_path_is_still_reported(self):
        """Requirement 3.1: formatting without `mode=ro` is not an exemption.

        The detector accepts a *template that names the mode*, not the act of
        formatting, so a plain path built with `%` or an f-string still fails.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sources").mkdir()
            (root / "sources" / "x.py").write_text(PLAIN_FORMATTED, encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 2, found)
            self.assertTrue(
                all("sqlite3.connect without mode=ro" in item for item in found), found
            )


    def test_arity_does_not_decide_uri_ness(self):
        """Requirement 3.1: a plain path with many arguments is still a write.

        The detector reads the arguments - `mode=ro` in the target *and*
        `uri=True` - instead of guessing from the number of arguments, so a
        seven-argument `connect` on a plain path, `uri=True` on a path, and a
        `mode=rw` URI are all reported.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sources").mkdir()
            (root / "sources" / "x.py").write_text(ARITY_IS_NOT_A_URI, encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 3, found)
            self.assertTrue(
                all("sqlite3.connect without mode=ro" in item for item in found), found
            )

    def test_exception_list_is_closed(self):
        """Requirement 3.2: every exception carries its own reason, none is blank."""
        self.assertEqual(exception_problems(EXCEPTIONS), [])

    def test_exception_entry_suppresses_its_finding(self):
        """Requirement 3.1/3.2: a listed path is skipped, everything else still fires."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "domain").mkdir()
            (root / "domain" / "x.py").write_text(PLANTED, encoding="utf-8")
            (root / "domain" / "y.py").write_text(PLANTED, encoding="utf-8")
            exceptions = {"domain/x.py": "self-test: the listed path is exempted"}
            found = scan(root, exceptions)
            self.assertEqual(len(found), 3, found)
            self.assertTrue(all(f.startswith("domain/y.py:") for f in found), found)

    def test_blank_exception_reason_is_rejected(self):
        """Requirement 3.2: an exception without a reason is not an exception."""
        self.assertTrue(exception_problems(EXCEPTIONS) == [], exception_problems(EXCEPTIONS))
        self.assertTrue(exception_problems({"domain/x.py": "   "}), "a blank reason passed the check")
        self.assertTrue(exception_problems({"domain/x.txt": "reason"}), "a non-.py path passed the check")
        self.assertEqual(
            exception_problems({"domain/x.py": "why"}), [], "a well-formed entry was rejected"
        )

    def test_empty_package_is_clean(self):
        """W0 ships before the package fills up: an empty root is silent."""
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(scan(Path(tmp)), [])
            self.assertEqual(scan(Path(tmp) / "does-not-exist"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
