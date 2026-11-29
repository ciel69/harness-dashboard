#!/usr/bin/env python3
"""Owner test for the module budget of the `harness/` package.

`.opencode/specs/backend-structure/requirements.md` requirement 5 (5.1-5.5):

    py -3 tests/test_module_budget.py

Every module of the package must stay a module, not a second `serve.py`: at most
400 lines and at most three top-level classes. A module over either limit fails
unless it is listed in ``ALLOWED`` with the reason it is over and the wave that
splits it. The list starts empty: the package is meant to be born inside the
budget, and an entry is added only together with its reason, so it is visible
in the acceptance diff (5.3) and removed by the wave that splits the module
(5.4).

The scan is `harness/**/*.py` and nothing else: the carrier that used to sit
outside it is deleted (W5b), so the budget now covers every line the dashboard
runs.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "harness"

MAX_LINES = 400
MAX_CLASSES = 3

# Closed list: package-relative path -> reason and the wave that splits it.
ALLOWED: dict[str, str] = {
    "app/blocks/reads.py": (
        "412 lines: the module sat at exactly its 400-line budget when the cpu-idle "
        "scheduler work needed `WALK_LABELS` + `WALK_SECONDS` and `Reads.interval_of` "
        "here - `Reads` is the layer that knows which label's fingerprint walks a "
        "directory tree, and the scheduler must not carry that list. The split - a "
        "module owning the label fingerprint protocol - is a wave of its own and is "
        "not opened by the cpu-idle task"
    ),
    "app/jobs.py": (
        "461 lines: the terminal job frame (output_tail) added by the otel work and the "
        "realtime task-7 job events both land here; the split belongs to the realtime wave "
        "that owns the job lifecycle, not to the frontend rebuild"
    ),
    "journal_writer/backfill.py": (
        "the dispatch reconcile of .opencode/specs/metrics-reconcile landed here because the "
        "writer is the one layer that owns the journal's rows; it shares the module with the "
        "ledger/overhead/state translation, and the natural split - a `reconcile.py` of its "
        "own - belongs to the wave after this one, when the selftest group that reports the "
        "counts exists and can be read against it"
    ),
}


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def count_lines(text: str) -> int:
    """Physical lines, trailing newline not counted as a line."""
    return len(text.splitlines())


def count_top_classes(tree: ast.AST) -> int:
    """Classes defined at module level (not nested inside a class or function).

    "Module level" includes what runs at module level through a guard:
    ``if TYPE_CHECKING:``, ``try: ... except ImportError:`` and
    ``with ...:`` blocks all execute at import time, so a class wrapped in one
    still counts towards the budget. Only class bodies and function bodies stop
    the walk - a class nested in a class is a part of its outer class.
    """
    counter = 0
    stack: list[ast.AST] = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.ClassDef):
            counter += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        else:
            stack.extend(ast.iter_child_nodes(node))
    return counter


def allowed_problems(allowed: dict[str, str]) -> list[str]:
    """Requirement 5.3: every entry names a ``.py`` module and a non-blank reason.

    A function, not an inline loop, so the closed list is judged by the same
    rule the self-test proves can fail.
    """
    problems: list[str] = []
    for path, reason in allowed.items():
        if not path.endswith(".py"):
            problems.append(f"{path}: not a .py module path")
        if not reason.strip():
            problems.append(f"{path}: empty reason or missing wave")
    return problems


def scan(root: Path, allowed: dict[str, str] | None = None) -> list[str]:
    """Walk ``<root>/**/*.py`` and return one message per over-budget module.

    ``allowed`` defaults to the module-level ``ALLOWED`` list; the self-test
    passes its own synthetic map so the admission mechanism is exercised
    instead of assumed.
    """
    root = Path(root)
    allowed = ALLOWED if allowed is None else allowed
    violations: list[str] = []
    if not root.is_dir():
        return violations

    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = _rel(root, path)
        if rel in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        lines = count_lines(text)
        try:
            tree = ast.parse(text, filename=str(path))
        except SyntaxError as exc:
            violations.append(f"{rel}: does not parse ({exc.msg}, line {exc.lineno})")
            continue
        classes = count_top_classes(tree)

        if lines > MAX_LINES:
            violations.append(
                f"{rel}: {lines} lines (budget {MAX_LINES}) - split it, "
                f"or add it to ALLOWED with the wave that splits it"
            )
        if classes > MAX_CLASSES:
            violations.append(
                f"{rel}: {classes} top-level classes (budget {MAX_CLASSES}) - "
                f"split it, or add it to ALLOWED with a reason"
            )

    return violations


class ModuleBudgetTests(unittest.TestCase):
    def test_real_package_is_within_budget(self):
        """Requirement 5.1/5.2: every shipped module is inside the budget."""
        self.assertEqual(scan(PACKAGE), [])

    def test_long_module_is_reported(self):
        """Requirement 5.1: 401 lines fails the budget."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "big.py").write_text("x = 1\n" * 401, encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 1, found)
            self.assertIn("big.py: 401 lines", found[0])

    def test_many_classes_are_reported(self):
        """Requirement 5.2: four top-level classes fail the budget."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = "".join(f"class C{i}:\n    pass\n\n" for i in range(4))
            (root / "classes.py").write_text(source, encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 1, found)
            self.assertIn("classes.py: 4 top-level classes", found[0])

    def test_module_just_inside_budget_is_not_reported(self):
        """Requirement 5.1/5.2: 399 lines with three classes is legal."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = "".join(f"class C{i}:\n    pass\n\n" for i in range(3))
            source += "x = 1\n" * (399 - count_lines(source))
            (root / "ok.py").write_text(source, encoding="utf-8")
            self.assertEqual(count_lines(source), 399)
            self.assertEqual(scan(root), [])

    def test_nested_classes_do_not_count(self):
        """Requirement 5.2: only top-level classes count towards the budget."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = (
                "class Outer:\n"
                "    class A:\n        pass\n"
                "    class B:\n        pass\n"
                "    class C:\n        pass\n"
            )
            (root / "nested.py").write_text(source, encoding="utf-8")
            self.assertEqual(scan(root), [])

    def test_allowed_list_is_closed(self):
        """Requirement 5.3: every entry names a module and its splitting wave."""
        self.assertEqual(allowed_problems(ALLOWED), [])
        self.assertTrue(allowed_problems({"big.py": ""}), "a blank reason passed the check")
        self.assertTrue(allowed_problems({"big.txt": "W5"}), "a non-.py path passed the check")
        self.assertEqual(allowed_problems({"big.py": "W5"}), [], "a well-formed entry was rejected")

    def test_allowed_entry_admits_an_over_budget_module(self):
        """Requirement 5.3/5.4: a listed module passes, its unlisted twin does not."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "carrier.py").write_text("x = 1\n" * 401, encoding="utf-8")
            (root / "other.py").write_text("x = 1\n" * 401, encoding="utf-8")
            allowed = {"carrier.py": "split in W5, the day the carrier moves"}
            found = scan(root, allowed)
            self.assertEqual(len(found), 1, found)
            self.assertIn("other.py: 401 lines", found[0])

    def test_classes_guarded_by_if_or_try_still_count(self):
        """Requirement 5.2: a class under a module-level `if` or `try` is still top-level."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = (
                "class A:\n    pass\n\n"
                "if True:\n    class B:\n        pass\n\n"
                "try:\n    class C:\n        pass\nexcept ImportError:\n    pass\n\n"
                "class D:\n    pass\n"
            )
            (root / "guarded.py").write_text(source, encoding="utf-8")
            self.assertEqual(count_top_classes(ast.parse(source)), 4)
            found = scan(root)
            self.assertEqual(len(found), 1, found)
            self.assertIn("guarded.py: 4 top-level classes", found[0])

    def test_empty_package_is_clean(self):
        """W0 ships before the package fills up: an empty root is silent."""
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(scan(Path(tmp)), [])
            self.assertEqual(scan(Path(tmp) / "does-not-exist"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
