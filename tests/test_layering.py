#!/usr/bin/env python3
"""Owner test for the layer boundaries of the `harness/` package.

`.opencode/specs/backend-structure/requirements.md` requirement 2 (2.1-2.6):

    py -3 tests/test_layering.py

`scan()` takes the scan root as a parameter so a planted file in a temporary
package is really picked up: the self-tests below are the proof that this file
can fail, not a wish.

An import statement yields a candidate *set*, not one collapsed name: ``from
harness import domain`` offers ``harness`` and ``harness.domain``, and a rule is
satisfied when any candidate is. That is what keeps an alias legal - ``sources``
may reach ``domain.models`` - while an edge that is legal in no reading is still
reported. An empty target (the bare package root) is never allowed by default.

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
    "views": frozenset({"util", "domain", "sources", "views"}),
    "telemetry": frozenset({"util", "domain", "sources.base", "telemetry"}),
    "app": frozenset({"util", "domain", "sources", "views", "telemetry", "app"}),
    # W8: the writer is its own layer and imports nothing but itself and `util`.
    # It is not `app`: it may not reach views, sources or the HTTP transport, and
    # it opens the journal for writing, which no other layer is allowed to do.
    "journal_writer": frozenset({"util", "journal_writer"}),
    # W5b: the selftests exercise the whole package - a check builds a `Snapshot`
    # through `app/payload.py`, reads a source through its adapter and renders the
    # blocks the page renders - so the layer reaches everything it tests. It is
    # not `app`: nothing in the package may import it, and it may not import
    # `http.server`, so a check can never serve a request. It reads
    # `harness/config.py` too, which is the name table a check needs to find a
    # fixture and build a throwaway state dir; no other row admits it.
    "selftest": frozenset({"util", "domain", "sources", "views", "app", "config",
                           "selftest"}),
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
CARRIER, CARRIER_ALLOWED_LAYER = "_legacy", "app"

# Requirement 2.3 - the exact module the transport layer owns, not the whole
# `http` distribution: `import http.client` is nobody's business here.
HTTP_MODULE = "http.server"

# Requirement 2.7 - the reading half of `views/`. The row above opens `views ->
# sources` for the snapshot builder; every other module of `views/` renders and
# must take a `Snapshot` instead of reading a source. Exact file match: a
# sibling such as `views/state_cache.py` is a rendering module, not the builder.
SOURCES_READER = "views/state.py"
SOURCES_LAYER = "sources"

# Money-truth 2.3: the allocation's weight source is `ccusage`, and the only
# place in the package that may run it is `sources/external/` (requirement 2.4).
# `views/summary.py` is the second reader by design: the shell-out has to happen
# once per build, before the block is assembled, and `views/state.py` only builds
# the snapshot - it cannot know what the block needs. The allowance is that one
# file and that one directory, so a second renderer reaching for the CLI is still
# reported.
EXTERNAL_READER = "views/summary.py"
EXTERNAL_TARGET = "sources.external"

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


# One import statement as ``(candidate_names, lineno, shown_name)``: a candidate
# *set* per statement, never one collapsed name. ``shown`` is what a message
# names when the statement itself is malformed (a relative escape).
Candidates = tuple[list[str], int, str]


def _candidates(tree: ast.AST, rel: str) -> list[Candidates]:
    """Every import statement as ``(candidate_names, lineno, shown_name)``.

    ``import a.b``        -> ``{a.b}``
    ``from a.b import c`` -> ``{a.b, a.b.c}``: the AST cannot tell a submodule
    from a class, so both readings are offered and a rule may accept either.
    ``from a import *``   -> ``{a}``

    A relative import is resolved against the importing file's package to an
    absolute dotted name *first*, then read the same way, so ``from .. import
    domain`` in ``sources/`` is the same statement as ``from harness import
    domain``. A level that walks above the package root is reported as its own
    violation instead of being dropped.
    """
    statements: list[Candidates] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                statements.append(([alias.name], node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = node.module or ""
            else:
                resolved = _resolve_relative(rel, node.level, node.module)
                if resolved is None:
                    dots = "." * node.level
                    escaped = f"{dots}{node.module or ''}"
                    statements.append(
                        ([f"{ESCAPES_PACKAGE}{escaped}"], node.lineno, escaped)
                    )
                    continue
                base = resolved
            names = [base] if base else []
            names += [
                f"{base}.{a.name}" if base else a.name
                for a in node.names
                if a.name != "*"
            ]
            shown = base or "*"
            statements.append((names, node.lineno, shown))
    return statements


def _edge_target(name: str) -> str | None:
    """If ``name`` is an intra-package import, return the target's package path."""
    if name == PACKAGE_NAME:
        return ""  # the package root itself - app-level, always legal
    if not name.startswith(PACKAGE_NAME + "."):
        return None
    return name[len(PACKAGE_NAME) + 1:]


def _layer_entry_allows(entries: frozenset[str], target: str) -> bool:
    """True when one candidate target path is admitted by a row's entries.

    The table name in a row is either a package (``domain``) or a single module
    (``domain.models``, ``sources.base``). A legal target must start with one of
    the source layer's entries: ``sources`` importing ``domain.models.money`` is
    legal, ``sources`` importing ``domain.money`` is not, and ``util`` importing
    ``domain`` is not. An empty target (the bare package root) is admitted by no
    row, which is why it is never a free pass.
    """
    parts = target.split(".")
    return any(".".join(parts[:size]) in entries for size in range(len(parts), 0, -1))


def _edges_of(names: list[str]) -> list[str]:
    """The intra-package targets among a statement's candidates, in order."""
    targets = []
    for name in names:
        target = _edge_target(name)
        if target is not None and target not in targets:
            targets.append(target)
    return targets


def _is_allowed(source_layer: str, targets: list[str]) -> bool:
    """True when at least one candidate target is an allowed edge.

    A statement is legal when *any* of its readings is: ``sources`` importing
    ``from harness.domain import models`` offers ``domain`` and ``domain.models``
    and the second one is in the row. An empty target (the bare package root)
    is not allowed by default - it is admitted only when it is genuinely one of
    the candidates and the row names the root, which no row does.
    """
    entries = ALLOWED_EDGES.get(source_layer)
    if not entries:
        return False  # an unknown layer has no edges at all
    if source_layer == DOUBLED_LAYER:
        return True  # app imports everything
    return any(_layer_entry_allows(entries, target) for target in targets)


def _shortest(names: list[str]) -> str:
    """The shortest candidate: what a violation message names."""
    return min(names, key=lambda name: (len(name), name))


def _path_allowed(rel: str, allowed: str) -> bool:
    """Requirement 2.4: exact file match, or a directory prefix that ends in ``/``.

    ``app/jobs.py`` is one file; a bare ``startswith`` would also admit
    ``app/jobs.pyextra.py``. ``sources/external/`` is a directory, so the
    trailing slash makes the prefix match a real subdirectory and not a
    sibling such as ``sources/external_probe.py``.
    """
    return rel.startswith(allowed) if allowed.endswith("/") else rel == allowed


def _blocked_suffix(name: str, blocked: str) -> bool:
    """True when ``blocked`` appears in ``name`` at a package-segment boundary.

    ``http.server`` matches ``import http.server`` and ``from http import
    server``, and would match a further submodule; it never matches
    ``http.client``, whose segments do not start with it.
    """
    parts = name.split(".")
    size = len(blocked.split("."))
    return any(".".join(parts[i:i + size]) == blocked for i in range(len(parts) - size + 1))


def _reads_sources(names: list[str]) -> bool:
    """True when a statement's candidates reach into ``harness.sources``.

    Requirement 2.7 is about reading a source, not about one spelling of the
    import: ``import harness.sources``, ``from harness import sources`` and
    ``from ..sources import account`` all offer ``sources`` or one of its
    submodules as a candidate.
    """
    return any(target.split(".")[0] == SOURCES_LAYER for target in _edges_of(names))


def _reads_only(names: list[str], allowed: str) -> bool:
    """True when every intra-package target of a statement sits under ``allowed``.

    The money-truth 2.3 allowance is for one directory, not for the layer: a
    statement that reaches ``sources.external.ccusage`` is admitted, while one
    that names ``sources.journal`` beside it is not - the second half of the
    pair is a reader the snapshot already owns.
    """
    targets = _edges_of(names)
    return all(target == allowed or target.startswith(allowed + ".") for target in targets)


def _violation_message(
    rel: str, layer: str, names: list[str], lineno: int, shown: str
) -> str | None:
    """The message for one import statement, or None when the statement is legal.

    Every rule reads the statement's candidate *set*, so ``from harness import
    domain`` is judged as the same edge as ``import harness.domain``. Section 2
    is one branch per requirement, in order; the carrier (2.6) lives outside the
    package and never matches as an intra-package edge, and a branch whose
    allowance applies leaves the rest of the statement alone.
    """
    if any(name.startswith(ESCAPES_PACKAGE) for name in names):
        return f"{rel}:{lineno}: relative import {shown!r} escapes the package root"

    heads = [name.split(".")[0] for name in names]

    if layer == "domain":
        for head in heads:
            if head in DOMAIN_FORBIDDEN:
                return (
                    f"{rel}:{lineno}: domain imports {head!r} "
                    f"(domain must not import os, json or sqlite3)"
                )

    if layer != "app" and any(_blocked_suffix(name, HTTP_MODULE) for name in names):
        return f"{rel}:{lineno}: {layer} imports {HTTP_MODULE!r} (only app may import http.server)"

    if "subprocess" in heads:
        allowed = any(_path_allowed(rel, path) for path in SUBPROCESS_FILES + SUBPROCESS_DIRS)
        if not allowed:
            return (
                f"{rel}:{lineno}: {layer} imports 'subprocess' "
                f"(allowed only in app/jobs.py and sources/external/)"
            )
    elif CARRIER in heads and layer != CARRIER_ALLOWED_LAYER:
        return f"{rel}:{lineno}: {layer} imports {CARRIER!r} (allowed only from app/)"

    targets = _edges_of(names)
    if not targets:
        return None  # an external import: not an intra-package edge

    # Requirement 2.7 runs before the table: `views -> sources` is in the row,
    # so the allowance is per file, and a sibling that renders gets its own
    # message instead of the generic one, naming what it should take instead.
    # The one exception is `summary.py` reaching `sources/external/` for the
    # `ccusage` weight (money-truth 2.3), and only that directory.
    if (layer == "views" and rel != SOURCES_READER and _reads_sources(names)
            and not (rel == EXTERNAL_READER
                     and _reads_only(names, EXTERNAL_TARGET))):
        return (
            f"{rel}:{lineno}: views imports {_shortest(names)!r} outside "
            f"{SOURCES_READER} (only {SOURCES_READER} may read a source; "
            f"the presentation layer takes a Snapshot)"
        )

    if _is_allowed(layer, targets):
        return None
    # Name the module the statement reaches for, not the root it unwinds to:
    # `from harness import domain` is a statement about `harness.domain`, even
    # though its candidate set holds the bare `harness` as well.
    offending = [
        _shortest([n for n in names if _edge_target(n) == t])
        for t in targets
        if t or len(names) == 1
    ] or [_shortest(names)]
    allowed = ", ".join(sorted(ALLOWED_EDGES.get(layer, ()))) or "none"
    return (
        f"{rel}:{lineno}: {layer} imports {_shortest(offending)!r} "
        f"(allowed edges for {layer}: {allowed})"
    )


def scan(root: Path) -> list[str]:
    """Walk ``<root>/**/*.py`` and return one message per violated rule.

    ``root`` may be missing or empty (W0 ships before the package fills up):
    no file means no violation.
    """
    root = Path(root)
    violations: list[str] = []
    if not root.is_dir():
        return violations

    paths = [p for p in root.rglob("*.py") if "__pycache__" not in p.parts]
    for path in sorted(paths):
        rel = _rel(root, path)
        layer = _layer(rel)
        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:  # a file that does not parse is not inspectable
            violations.append(f"{rel}: does not parse ({exc.msg}, line {exc.lineno})")
            continue

        for names, lineno, shown in _candidates(tree, rel):
            message = _violation_message(rel, layer, names, lineno, shown)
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

    def test_package_alias_import_is_reported(self):
        """Requirement 2.1: `from harness import domain` is the sources -> domain edge."""
        found = self.scan_files(**{"sources/usage.py": "from harness import domain\n"})
        self.assert_one(found, "sources/usage.py:1", "sources imports 'harness.domain'")

    def test_relative_package_alias_import_is_reported(self):
        """Requirement 2.1/2.5: `from .. import domain` resolves to the same edge."""
        found = self.scan_files(**{"sources/usage.py": "from .. import domain\n"})
        self.assert_one(found, "sources/usage.py:1", "sources imports 'harness.domain'")

    def test_aliased_http_server_import_is_reported(self):
        """Requirement 2.3: `from http import server` names http.server as plainly as `import`."""
        found = self.scan_files(**{"views/page.py": "from http import server\n"})
        self.assert_one(found, "views/page.py:1", "http.server")

    def test_relative_package_alias_of_a_sibling_is_not_reported(self):
        """Requirement 2.1: `from . import util` in sources/ is sources -> sources."""
        found = self.scan_files(**{"sources/usage.py": "from . import util\n"})
        self.assertEqual(found, [])

    def test_relative_import_above_package_root_is_reported(self):
        """Requirement 2.1: a level that walks above the root cannot be ignored."""
        found = self.scan_files(**{"sources/usage.py": "from ... import x\n"})
        self.assert_one(found, "sources/usage.py:1", "escapes the package root")

    def test_aliased_submodule_of_an_allowed_package_is_not_reported(self):
        """Requirement 2.1: sources may import domain.models, so the alias stays green."""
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

    def test_planted_views_summary_reading_a_source_is_reported(self):
        """Requirement 2.7: a rendering module of views/ must take a Snapshot."""
        found = self.scan_files(
            **{"views/summary.py": "from harness.sources import account\n"}
        )
        self.assert_one(found, "views/summary.py:1", "harness.sources", "Snapshot")

    def test_planted_views_state_reading_a_source_is_not_reported(self):
        """Requirement 2.7: views/state.py is the one file that builds the snapshot."""
        found = self.scan_files(
            **{
                "views/state.py": "from harness.sources import account\n",
                "views/summary.py": "from harness.views.state import Snapshot\n",
            }
        )
        self.assertEqual(found, [])

    def test_views_sources_allowance_does_not_leak_by_prefix(self):
        """Requirement 2.7: the file is exact - `views/state_cache.py` is a renderer."""
        found = self.scan_files(
            **{"views/state_cache.py": "from ..sources import journal\n"}
        )
        self.assert_one(found, "views/state_cache.py:1", "Snapshot")

    def test_summary_may_reach_the_external_weight_source(self):
        """Money-truth 2.3: `ccusage` is read by `summary.py` and by no other renderer."""
        found = self.scan_files(
            **{
                "views/summary.py": "from harness.sources.external import ccusage\n",
                "views/money.py": "from harness.sources.external import ccusage\n",
            }
        )
        self.assert_one(found, "views/money.py:1", "Snapshot")

    def test_the_external_allowance_does_not_open_the_rest_of_sources(self):
        """2.7 still holds: a second source beside the CLI read is reported."""
        found = self.scan_files(
            **{"views/summary.py":
               "from harness.sources.external import ccusage\n"
               "from harness.sources import journal\n"}
        )
        self.assert_one(found, "views/summary.py:2", "Snapshot")

    def test_empty_package_is_clean(self):
        """W0 ships before the package fills up: an empty or missing root is silent."""
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(scan(Path(tmp)), [])
            self.assertEqual(scan(Path(tmp) / "does-not-exist"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
