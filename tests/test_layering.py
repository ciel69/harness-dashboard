#!/usr/bin/env python3
"""Owner test for the layer boundaries of the `harness/` package.

`.opencode/specs/backend-structure/requirements.md` requirement 2 (2.1-2.6):

    py -3 tests/test_layering.py

Layer rules, exactly as the spec table states them:

* ``util``      may import ``util`` only
* ``domain``    may import ``util``, ``domain``
* ``sources``   may import ``util``, ``domain.models``, ``sources``
* ``views``     may import ``util``, ``domain``, ``views``
* ``telemetry`` may import ``util``, ``domain``, ``sources.base``, ``telemetry``
* ``app``       may import anything (the shim is part of the transport layer)

A module sitting directly under ``harness/`` (``config.py``, ``__init__.py``) is app-level.

Any other intra-package edge is a violation. On top of the table:

* ``domain`` must not import ``os``, ``json`` or ``sqlite3`` (2.2);
* nothing outside ``app`` may import ``http.server`` (2.3);
* ``subprocess`` may appear only in ``app/jobs.py`` and under ``sources/external/`` (2.4);
* ``_legacy`` may be imported only from ``app/`` (2.6).

`scan()` takes the scan root as a parameter so a planted file in a temporary
package is really picked up: the self-test below is the proof that this file
can fail, not a wish.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "harness"

# Requirement 2.1 - the allowed intra-package edges.
ALLOWED_EDGES: dict[str, frozenset[str]] = {
    "util": frozenset({"util"}),
    "domain": frozenset({"util", "domain"}),
    "sources": frozenset({"util", "domain.models", "sources"}),
    "views": frozenset({"util", "domain", "views"}),
    "telemetry": frozenset({"util", "domain", "sources.base", "telemetry"}),
    "app": frozenset({"util", "domain", "sources", "views", "telemetry", "app"}),
}
# A module directly under harness/ is app-level.
DOUBLED_LAYER = "app"

# Requirement 2.2 - domain stays free of I/O and persistence.
DOMAIN_FORBIDDEN = frozenset({"os", "json", "sqlite3"})

# Requirement 2.4 - only the process runner and the external probes may spawn.
SUBPROCESS_ALLOWED = ("app/jobs.py", "sources/external/")

# Requirement 2.6 - the transitional carrier is reachable from the shim only.
CARRIER = "_legacy"
CARRIER_ALLOWED_LAYER = "app"


def _rel(root: Path, path: Path) -> str:
    """Package-relative POSIX path, e.g. ``domain/money.py``."""
    return path.relative_to(root).as_posix()


def _layer(rel: str) -> str:
    """Layer of a package-relative module path; a top-level module is app-level."""
    parts = rel.split("/")
    if len(parts) == 1:
        return DOUBLED_LAYER
    return parts[0]


def _imported_names(tree: ast.AST, rel: str) -> list[tuple[str, int]]:
    """Every module name this file imports, as ``(dotted_name, lineno)``.

    ``from x import y`` yields ``x`` and, when the leaf may be a module rather
    than a name, ``x.y`` too - the AST alone cannot tell ``from domain import
    money`` (module) from ``from domain import Snapshot`` (class). Both are
    reported, and a violation is only raised for the longer name when the
    shorter one would already be legal, so a legal import never turns red.
    """
    names: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.append((alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = node.module or ""
            else:
                # Relative import: resolve against this module's package.
                parts = rel.split("/")[:-1]
                if node.level > 1:
                    parts = parts[: len(parts) - (node.level - 1)] or []
                base = ".".join(parts + ([node.module] if node.module else []))
            if base:
                names.append((base, node.lineno))
            elif node.level and rel.split("/")[:-1]:
                names.append((".".join(rel.split("/")[:-1]), node.lineno))
            for alias in node.names:
                if alias.name != "*":
                    names.append((f"{base}.{alias.name}" if base else alias.name, node.lineno))
    return _dedupe(names)


def _dedupe(names: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """Drop a doubled name when its base is already in the list.

    ``from harness.domain import money`` yields both ``harness.domain`` and
    ``harness.domain.money``; ``from _legacy import serve_core`` yields
    ``_legacy`` and ``_legacy.serve_core``. One statement is one violation, so
    the shorter (base) name wins and the leaf is dropped.
    """
    bases = set(names)
    kept: list[tuple[str, int]] = []
    for name, lineno in names:
        if "." in name and (name.rsplit(".", 1)[0], lineno) in bases:
            continue
        kept.append((name, lineno))
    return kept


def _edge_target(name: str, layer: str) -> str | None:
    """If ``name`` is an intra-package import, return the target's package path."""
    if name == "harness":
        return ""  # the package root itself - app-level, always legal
    if not name.startswith("harness."):
        return None
    return name[len("harness."):]


def _is_allowed(source_layer: str, target: str) -> bool:
    """True when a module in ``source_layer`` may import ``target``.

    The table name in a row is either a package (``domain``) or a single module
    (``domain.models``, ``sources.base``). A legal target must start with one of
    the source layer's entries: ``sources`` importing ``domain.models.money`` is
    legal, ``sources`` importing ``domain.money`` is not, ``util`` importing
    ``domain`` is not, and ``app`` imports anything.
    """
    if not target:
        return True  # `import harness` - the package root
    entries = ALLOWED_EDGES.get(source_layer)
    if not entries:
        return False  # an unknown layer has no edges at all
    if source_layer == DOUBLED_LAYER:
        return True  # app imports everything
    parts = target.split(".")
    for size in range(len(parts), 0, -1):
        if ".".join(parts[:size]) in entries:
            return True
    return False


def scan(root: Path) -> list[str]:
    """Walk ``<root>/**/*.py`` and return one message per violated rule.

    ``root`` may be missing or empty (W0 ships before the package fills up):
    no file means no violation.
    """
    root = Path(root)
    violations: list[str] = []
    if not root.is_dir():
        return violations

    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = _rel(root, path)
        layer = _layer(rel)
        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:  # a file that does not parse is not inspectable
            violations.append(f"{rel}: does not parse ({exc.msg}, line {exc.lineno})")
            continue

        for name, lineno in _imported_names(tree, rel):
            target = _edge_target(name, layer)

            # Extra rule 2.2: domain must not import os/json/sqlite3.
            if layer == "domain" and name.split(".")[0] in DOMAIN_FORBIDDEN:
                violations.append(
                    f"{rel}:{lineno}: domain imports {name.split('.')[0]!r} "
                    f"(domain must not import os, json or sqlite3)"
                )
                continue

            # Extra rule 2.3: http.server only in app.
            if name.split(".")[0] == "http" and layer != "app":
                violations.append(
                    f"{rel}:{lineno}: {layer} imports {name!r} "
                    f"(only app may import http.server)"
                )
                continue

            # Extra rule 2.4: subprocess only in app/jobs.py and sources/external/.
            if name.split(".")[0] == "subprocess":
                if not any(rel == allowed or rel.startswith(allowed) for allowed in SUBPROCESS_ALLOWED):
                    violations.append(
                        f"{rel}:{lineno}: {layer} imports 'subprocess' "
                        f"(allowed only in app/jobs.py and sources/external/)"
                    )
                continue

            # Extra rule 2.6: the transitional carrier is app-only. It lives at
            # the repository root, outside the package, so it never matches as
            # an intra-package edge and must be checked before that `continue`.
            if name.split(".")[0] == CARRIER:
                if layer != CARRIER_ALLOWED_LAYER:
                    violations.append(
                        f"{rel}:{lineno}: {layer} imports {CARRIER!r} "
                        f"(allowed only from app/)"
                    )
                continue

            if target is None:
                continue  # an external import: not an intra-package edge

            if not _is_allowed(layer, target):
                violations.append(
                    f"{rel}:{lineno}: {layer} imports {name!r} "
                    f"(allowed edges for {layer}: "
                    f"{', '.join(sorted(ALLOWED_EDGES.get(layer, ()))) or 'none'})"
                )

    return violations


class LayeringTests(unittest.TestCase):
    def test_real_package_is_clean(self):
        """Requirement 2: the shipped package holds no forbidden edge."""
        self.assertEqual(scan(PACKAGE), [])

    def test_planted_domain_import_os_is_reported(self):
        """Requirement 2.2/2.5: the self-test - planted `import os` in domain fails."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "domain").mkdir()
            (root / "domain" / "x.py").write_text("import os\n", encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 1, found)
            self.assertIn("domain/x.py:1", found[0])
            self.assertIn("domain", found[0])

    def test_clean_module_is_not_reported(self):
        """Requirement 2.5: a clean module in util passes the same scanner."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "util").mkdir()
            (root / "util" / "y.py").write_text("import json\n", encoding="utf-8")
            self.assertEqual(scan(root), [])

    def test_planted_wrong_layer_edge_is_reported(self):
        """Requirement 2.1: util may not import domain."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "util").mkdir()
            (root / "util" / "a.py").write_text("from harness.domain import money\n", encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 1, found)
            self.assertIn("util imports", found[0])

    def test_http_server_outside_app_is_reported(self):
        """Requirement 2.3."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "views").mkdir()
            (root / "views" / "s.py").write_text("import http.server\n", encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 1, found)
            self.assertIn("http.server", found[0])

    def test_subprocess_only_in_allowed_places(self):
        """Requirement 2.4."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app").mkdir()
            (root / "sources" / "external").mkdir(parents=True)
            (root / "app" / "jobs.py").write_text("import subprocess\n", encoding="utf-8")
            (root / "sources" / "external" / "probe.py").write_text("import subprocess\n", encoding="utf-8")
            (root / "sources" / "usage.py").write_text("import subprocess\n", encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 1, found)
            self.assertIn("sources/usage.py:1", found[0])

    def test_carrier_is_app_only(self):
        """Requirement 2.6."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app").mkdir()
            (root / "domain").mkdir()
            (root / "app" / "shim.py").write_text("import _legacy.serve_core\n", encoding="utf-8")
            (root / "domain" / "z.py").write_text("from _legacy import serve_core\n", encoding="utf-8")
            found = scan(root)
            self.assertEqual(len(found), 1, found)
            self.assertIn("domain/z.py:1", found[0])

    def test_empty_package_is_clean(self):
        """W0 ships before the package fills up: an empty or missing root is silent."""
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(scan(Path(tmp)), [])
            self.assertEqual(scan(Path(tmp) / "does-not-exist"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
