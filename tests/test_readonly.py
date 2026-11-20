#!/usr/bin/env python3
"""Owner test for the read-only property of the `harness/` package.

`.opencode/specs/backend-structure/requirements.md` requirement 3 (3.1, 3.2):

    py -3 tests/test_readonly.py

Read-only is a construction property, not a discipline: no module of the package
may write. The scanner reads every ``harness/**/*.py`` with ``ast`` and reports

* ``open(...)`` whose mode is a write mode (``w``, ``a``, ``x``, ``+``);
* ``os.remove``, ``os.unlink``, ``os.rename``, ``os.replace``, ``shutil.rmtree``;
* ``sqlite3.connect(...)`` without ``file:...?mode=ro`` in a URI connection string.

``EXCEPTIONS`` is a closed path -> reason map. It is empty on purpose: every
future entry has to carry its own one-line reason in the same dict, so adding
one shows up in the acceptance diff (requirement 3.2).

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
EXCEPTIONS: dict[str, str] = {}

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


def _is_readonly_uri(call: ast.Call) -> bool:
    """True when the first argument of ``sqlite3.connect`` is a ``mode=ro`` URI."""
    if not call.args:
        return False
    argument = call.args[0]
    if not (isinstance(argument, ast.Constant) and isinstance(argument.value, str)):
        return False
    return argument.value.startswith("file:") and "mode=ro" in argument.value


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

            if name == "sqlite3.connect" and not _is_readonly_uri(node):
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
