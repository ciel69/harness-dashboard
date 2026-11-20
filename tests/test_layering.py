#!/usr/bin/env python3
"""Owner test for the layer boundaries of the `harness/` package.

`.opencode/specs/backend-structure/requirements.md` requirement 2 (2.1-2.6):

    py -3 tests/test_layering.py

`scan()` takes the scan root as a parameter so a planted file in a temporary
package is really picked up: the self-tests below are the proof that this file
can fail, not a wish.

Relative imports are resolved to the importing module's package before the
table is consulted - ``from ..domain import money`` in ``sources/usage.py`` is
the same edge as ``from domain import money``, and a level that walks above the
package root is reported rather than dropped.

Stdlib only, no network, no writes outside temp dirs.
"""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "harness"

# The package's own name: a resolved relative import is rewritten to carry it,
# so it goes through the same edge rules as an absolute import.
PACKAGE_NAME = PACKAGE.name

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
# A file is matched by its exact path; a directory only by a trailing-slash
# prefix, so `app/jobs.py` never admits `app/jobs.pyextra.py`.
SUBPROCESS_FILES = ("app/jobs.py",)
SUBPROCESS_DIRS = ("sources/external/",)

# Requirement 2.6 - the transitional carrier is reachable from the shim only.
CARRIER = "_legacy"
CARRIER_ALLOWED_LAYER = "app"

# Requirement 2.3 - the exact module the transport layer owns, not the whole
# `http` distribution: `import http.client` is nobody's business here.
HTTP_MODULE = "http.server"

# A relative import that walks above the package root cannot be resolved; it is
# reported under this prefix instead of being silently dropped.
ESCAPES_PACKAGE = "<escapes package: "


def _rel(root: Path, path: Path) -> str:
    """Package-relative POSIX path, e.g. ``domain/money.py``."""
    return path.relative_to(root).as_posix()


def _layer(rel: str) -> str:
    """Layer of a package-relative module path; a top-level module is app-level."""
    parts = rel.split("/")
    if len(parts) == 1:
        return DOUBLED_LAYER
    return parts[0]


def _package_of(rel: str) -> list[str]:
    """The package parts of a package-relative module path.

    ``sources/usage.py`` -> ``["sources"]``; ``config.py`` -> ``[]``.
    """
    return rel.split("/")[:-1]


def _resolve_relative(rel: str, level: int, module: str | None) -> str | None:
    """Resolve a relative import to a name measured from the package root.

    ``from ..domain import money`` in ``sources/usage.py``: one dot is the
    importing package itself, each further dot climbs one package, so
    ``level=2`` lands on the root and the base becomes ``harness.domain``.
    ``from . import util`` lands on ``harness.sources`` and the caller appends
    the alias. A level above the root returns None and is reported, never
    ignored.
    """
    parts = _package_of(rel)
    climb = level - 1
    if climb > len(parts):
        return None
    package = parts[: len(parts) - climb]
    if module:
        package = package + module.split(".")
    return PACKAGE_NAME + ("." + ".".join(package) if package else "")


def _imported_names(tree: ast.AST, rel: str) -> list[tuple[str, int, str | None]]:
    """Every module name this file imports, as ``(dotted_name, lineno, alias)``.

    ``from x import y`` yields ``x`` (alias None) and ``x.y`` (alias ``y``) too:
    the AST cannot tell ``from domain import money`` (a module) from ``from
    domain import Snapshot`` (a class), so ``_is_allowed`` judges both readings.

    A relative import is resolved *before* any rule looks at the name, so
    ``from ..domain import money`` in ``sources/`` is the same edge as ``from
    domain import money``. One that escapes the package root is reported as
    ``"<escapes package: ...>"``.
    """
    names: list[tuple[str, int, str | None]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.append((alias.name, node.lineno, None))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = node.module or ""
            else:
                resolved = _resolve_relative(rel, node.level, node.module)
                if resolved is None:
                    dots = "." * node.level
                    escaped = f"{dots}{node.module or ''}"
                    names.append((f"{ESCAPES_PACKAGE}{escaped}", node.lineno, None))
                    continue
                base = resolved
            if base:
                names.append((base, node.lineno, None))
            for alias in node.names:
                if alias.name != "*":
                    leaf = f"{base}.{alias.name}" if base else alias.name
                    names.append((leaf, node.lineno, alias.name))
    return _dedupe(names)


def _dedupe(names: list[tuple[str, int, str | None]]) -> list[tuple[str, int, str | None]]:
    """Keep the base of a doubled name and carry the leaf's alias onto it.

    ``from harness.domain import money`` yields ``harness.domain`` and
    ``harness.domain.money``; one statement is one violation, so the base wins -
    but its alias stays attached, so ``from domain import models`` is still
    judged as the submodule ``domain.models`` by ``_is_allowed``.
    """
    aliases: dict[tuple[str, int], str | None] = {}
    leaves: set[tuple[str, int]] = set()
    for name, lineno, alias in names:
        if "." in name:
            head = (name.rsplit(".", 1)[0], lineno)
            if any(other_name == head[0] and other_lineno == lineno for other_name, other_lineno, _ in names):
                leaves.add((name, lineno))
                aliases[head] = name.rsplit(".", 1)[1]
    kept: list[tuple[str, int, str | None]] = []
    for name, lineno, alias in names:
        if (name, lineno) in leaves:
            continue
        kept.append((name, lineno, aliases.get((name, lineno), alias)))
    return kept


def _edge_target(name: str, layer: str) -> str | None:
    """If ``name`` is an intra-package import, return the target's package path."""
    if name == "harness":
        return ""  # the package root itself - app-level, always legal
    if not name.startswith("harness."):
        return None
    return name[len("harness."):]


def _layer_entry_allows(entries: frozenset[str], target: str) -> bool:
    """True when one candidate target path is admitted by a row's entries.

    The table name in a row is either a package (``domain``) or a single module
    (``domain.models``, ``sources.base``). A legal target must start with one of
    the source layer's entries: ``sources`` importing ``domain.models.money`` is
    legal, ``sources`` importing ``domain.money`` is not, and ``util`` importing
    ``domain`` is not.
    """
    if not target:
        return True  # `import harness` - the package root
    parts = target.split(".")
    for size in range(len(parts), 0, -1):
        if ".".join(parts[:size]) in entries:
            return True
    return False


def _is_allowed(source_layer: str, target: str, alias: str | None = None) -> bool:
    """True when a module in ``source_layer`` may import ``target``.

    Judged both ways, because the AST cannot tell a submodule from a class: the
    base package must be allowed, or ``base + "." + alias`` (so ``sources``
    importing ``from domain import models`` stays green through
    ``domain.models``, while ``domain`` alone is not in its row).
    """
    entries = ALLOWED_EDGES.get(source_layer)
    if not entries:
        return False  # an unknown layer has no edges at all
    if source_layer == DOUBLED_LAYER:
        return True  # app imports everything
    if _layer_entry_allows(entries, target):
        return True
    if alias:
        return _layer_entry_allows(entries, f"{target}.{alias}" if target else alias)
    return False


def _path_allowed(rel: str, allowed: str) -> bool:
    """Requirement 2.4: exact file match, or a directory prefix that ends in ``/``.

    ``app/jobs.py`` is one file; a bare ``startswith`` would also admit
    ``app/jobs.pyextra.py``. ``sources/external/`` is a directory, so the
    trailing slash makes the prefix match a real subdirectory and not a
    sibling such as ``sources/external_probe.py``.
    """
    if allowed.endswith("/"):
        return rel.startswith(allowed)
    return rel == allowed


def _violation_message(
    rel: str, layer: str, name: str, lineno: int, alias: str | None
) -> str | None:
    """The message for one import, or None when the import is legal.

    Section 2 is one branch per requirement, and the carrier (2.6) is checked
    before the table because it lives outside the package and never matches as
    an intra-package edge.
    """
    if name.startswith(ESCAPES_PACKAGE):
        return (
            f"{rel}:{lineno}: relative import {name[len(ESCAPES_PACKAGE):-1]!r} "
            f"escapes the package root"
        )

    head = name.split(".")[0]

    if layer == "domain" and head in DOMAIN_FORBIDDEN:
        return f"{rel}:{lineno}: domain imports {head!r} (domain must not import os, json or sqlite3)"

    # Keyed on the exact module, so `import http.client` stays legal: the
    # message names what is actually checked.
    if name == HTTP_MODULE and layer != "app":
        return f"{rel}:{lineno}: {layer} imports {name!r} (only app may import http.server)"

    if head == "subprocess":
        if not any(_path_allowed(rel, allowed) for allowed in SUBPROCESS_FILES + SUBPROCESS_DIRS):
            return (
                f"{rel}:{lineno}: {layer} imports 'subprocess' "
                f"(allowed only in app/jobs.py and sources/external/)"
            )
        return None

    if head == CARRIER:
        if layer != CARRIER_ALLOWED_LAYER:
            return f"{rel}:{lineno}: {layer} imports {CARRIER!r} (allowed only from app/)"
        return None

    target = _edge_target(name, layer)
    if target is None:
        return None  # an external import: not an intra-package edge

    if _is_allowed(layer, target, alias):
        return None
    allowed = ", ".join(sorted(ALLOWED_EDGES.get(layer, ()))) or "none"
    return f"{rel}:{lineno}: {layer} imports {name!r} (allowed edges for {layer}: {allowed})"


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

        for name, lineno, alias in _imported_names(tree, rel):
            message = _violation_message(rel, layer, name, lineno, alias)
            if message:
                violations.append(message)

    return violations


class LayeringTests(unittest.TestCase):
    """Every planted case builds a throwaway package and scans it."""

    def scan_files(self, **files: str) -> list[str]:
        """Write ``{rel: source}`` into a temp package and return the violations."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel, source in files.items():
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding="utf-8")
            return scan(root)

    def assert_one(self, found: list[str], *fragments: str) -> None:
        self.assertEqual(len(found), 1, found)
        for fragment in fragments:
            self.assertIn(fragment, found[0])

    def test_real_package_is_clean(self):
        """Requirement 2: the shipped package holds no forbidden edge."""
        self.assertEqual(scan(PACKAGE), [])

    def test_planted_domain_import_os_is_reported(self):
        """Requirement 2.2/2.5: the self-test - planted `import os` in domain fails."""
        self.assert_one(self.scan_files(**{"domain/x.py": "import os\n"}), "domain/x.py:1", "domain")

    def test_clean_module_is_not_reported(self):
        """Requirement 2.5: a clean module in util passes the same scanner."""
        self.assertEqual(self.scan_files(**{"util/y.py": "import json\n"}), [])

    def test_planted_wrong_layer_edge_is_reported(self):
        """Requirement 2.1: util may not import domain."""
        found = self.scan_files(**{"util/a.py": "from harness.domain import money\n"})
        self.assert_one(found, "util imports")

    def test_http_server_outside_app_is_reported(self):
        """Requirement 2.3."""
        self.assert_one(self.scan_files(**{"views/s.py": "import http.server\n"}), "http.server")

    def test_other_http_modules_are_not_reported(self):
        """Requirement 2.3 keys on http.server exactly: http.client is fine."""
        found = self.scan_files(**{"views/s.py": "import http.client\nfrom http import client\n"})
        self.assertEqual(found, [])

    def test_relative_forbidden_edge_is_reported(self):
        """Requirement 2.5: `from ..domain import money` in sources/ is an edge."""
        found = self.scan_files(**{"sources/usage.py": "from ..domain import money\n"})
        self.assert_one(found, "sources/usage.py:1", "sources imports 'harness.domain'")

    def test_relative_legal_edge_is_not_reported(self):
        """Requirement 2.1: `from . import util` in sources/ resolves to sources.util."""
        self.assertEqual(self.scan_files(**{"sources/usage.py": "from . import util\n"}), [])

    def test_relative_import_above_package_root_is_reported(self):
        """Requirement 2.1: a level that walks above the root cannot be ignored."""
        found = self.scan_files(**{"sources/usage.py": "from ... import x\n"})
        self.assert_one(found, "sources/usage.py:1", "escapes the package root")

    def test_submodule_alias_of_an_allowed_package_is_not_reported(self):
        """Requirement 2.1: sources may import domain.models, so `from domain import models` passes."""
        source = "from harness.domain import models\nfrom ..domain import models\n"
        self.assertEqual(self.scan_files(**{"sources/usage.py": source}), [])

    def test_subprocess_only_in_allowed_places(self):
        """Requirement 2.4."""
        found = self.scan_files(
            **{
                "app/jobs.py": "import subprocess\n",
                "sources/external/probe.py": "import subprocess\n",
                "sources/usage.py": "import subprocess\n",
            }
        )
        self.assert_one(found, "sources/usage.py:1")

    def test_subprocess_allowlist_does_not_leak_by_prefix(self):
        """Requirement 2.4: `app/jobs.pyextra.py` is not `app/jobs.py`."""
        found = self.scan_files(
            **{
                "app/jobs.pyextra.py": "import subprocess\n",
                "sources/external_probe.py": "import subprocess\n",
            }
        )
        self.assertEqual(len(found), 2, found)
        self.assertIn("app/jobs.pyextra.py:1", found[0])
        self.assertIn("sources/external_probe.py:1", found[1])

    def test_carrier_is_app_only(self):
        """Requirement 2.6."""
        found = self.scan_files(
            **{
                "app/shim.py": "import _legacy.serve_core\n",
                "domain/z.py": "from _legacy import serve_core\n",
            }
        )
        self.assert_one(found, "domain/z.py:1")

    def test_empty_package_is_clean(self):
        """W0 ships before the package fills up: an empty or missing root is silent."""
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(scan(Path(tmp)), [])
            self.assertEqual(scan(Path(tmp) / "does-not-exist"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
