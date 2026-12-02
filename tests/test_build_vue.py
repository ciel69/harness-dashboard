#!/usr/bin/env python3
"""Owner test for the Vite build: the manifest it writes and what it says about itself.

    py -3 tests/test_build_vue.py

`.opencode/specs/frontend-vue` task 1. The build is `scripts/build.mjs` over the
Vite JS API; its product is three names in `dist/` - `app.js`, `app.css` and
`app.js.map` - plus `dist/build.json`, and the manifest is the only thing
`build_status()` reads. So each case pins one clause of that contract, and the
first of them is the one that was missing: the stylesheet is really emitted, not
just named in the contract:

* `dist/` holds all three artefacts on disk **and** `files[]` carries all three
  as build outputs; the deletion proof is a case of its own - a manifest and a
  directory differing by one product must go red and name that product;
* the manifest has the shape `{builtAt, entry, bundler, defines, files[]}` - no
  `esbuild` key; `defines` is what the bundler substituted into the client
  (`__GRAFANA_BASE__`, R11.2 of otel-metrics), recorded so a check need not
  parse minified source; a `files[]` row is either a module of the build graph
  that lives in the repository (most under `web/`, plus `ops/otel/*.json` reached
  through the `@ops` alias) or one of the three `dist/` products, POSIX, without a
  query and without `node_modules`;
* `build_status()` says `ok` after a build, and **adding** a type declaration
  or a test file next to the entry does not make it `stale` - those are not in
  the build graph;
* **editing** a file the manifest lists does make it `stale`, and the path is
  named;
* a manifest for the legacy `src/` entry keeps the directory walk: an unlisted
  `src/foo.js` is stale (the behaviour the old pipeline had);
* a copy of `build.mjs` without `node_modules` exits **2** and says
  `npm install`;
* a build that fails exits **1** and leaves the previous `build.json`
  **byte-identical**.

The real build is run once for the class - it takes a second and it is the
thing under test - and the manifest is restored afterwards so a test run never
leaves a repository in a state it did not find. Stdlib only, no network.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "scripts" / "build.mjs"
MANIFEST = ROOT / "dist" / "build.json"
DIST_APP = ROOT / "dist" / "app.js"
ENTRY = "web/src/app/main.ts"

# The three names task 1's contract puts in `dist/`: the bundle, the stylesheet
# the entry imports, and the source map. All of them are build products, so the
# manifest lists them in `files[]` and the build leaves them on disk; the
# server's routes (`/app.js`, `/app.css`, `/app.js.map`) are those names.
DIST_NAMES = ("app.js", "app.css", "app.js.map")


def manifest_names_products(manifest, dist_dir):
    """The `dist/` rows of a manifest whose file is really on disk, in contract order.

    This is the assertion the blocker lacked. It reads a manifest and a
    directory and nothing else, so it can be handed a manifest that names an
    artefact the build never emitted - which is exactly the state task 1 was in
    while it looked green: `dist/app.css` in the contract and in no directory.
    A product that is absent from `files[]` or from disk raises with its name.
    """
    listed = {row["path"] for row in manifest.get("files", [])}
    found = []
    for name in DIST_NAMES:
        artefact = Path(dist_dir) / name
        if not artefact.is_file():
            raise AssertionError("%s is part of the contract and is not on disk" % artefact)
        if artefact.stat().st_size == 0:
            raise AssertionError("%s is empty" % artefact)
        path = "dist/%s" % name
        if path not in listed:
            raise AssertionError("%s is on disk but files[] does not name it: %s"
                                 % (path, sorted(listed)))
        found.append(path)
    return found

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.views.status import build_status  # noqa: E402


def node(*args, cwd=None):
    """(returncode, stdout, stderr) for one `node` run."""
    result = subprocess.run(["node", *args], cwd=str(cwd or ROOT),
                            capture_output=True, text=True, timeout=300)
    return result.returncode, result.stdout, result.stderr


def manifest_of(root=None):
    """`dist/build.json` under `root` (or this repository), parsed."""
    path = Path(root or ROOT) / "dist" / "build.json"
    return json.loads(path.read_text(encoding="utf-8"))


class ManifestContractTests(unittest.TestCase):
    """The manifest a build writes, read against the spec's shape."""

    @classmethod
    def setUpClass(cls):
        cls.saved = MANIFEST.read_bytes() if MANIFEST.exists() else None
        code, _out, err = node("scripts/build.mjs")
        cls.build_code = code
        cls.build_err = err
        cls.manifest = manifest_of() if code == 0 else None

    @classmethod
    def tearDownClass(cls):
        if cls.saved is None:
            MANIFEST.unlink(missing_ok=True)
        else:
            MANIFEST.write_bytes(cls.saved)

    def test_build_succeeds_and_writes_both_artefacts(self):
        """`node scripts/build.mjs` is code 0 and leaves the bundle and manifest."""
        self.assertEqual(self.build_code, 0, self.build_err)
        self.assertTrue(DIST_APP.is_file(), "dist/app.js was not written")
        self.assertTrue(MANIFEST.is_file(), "dist/build.json was not written")

    def test_the_three_contract_names_are_on_disk_and_in_the_manifest(self):
        """`app.js`, `app.css` and `app.js.map` are emitted *and* listed.

        Both halves matter and each was missing in turn: a stylesheet nobody
        imports never reaches `dist/` (the blocker this case was written for),
        while a file on disk that `files[]` does not name is not something
        `build_status()` can judge - so each name is checked on disk and against
        the manifest, and a missing one names itself in the failure.
        """
        self.assertEqual(self.build_code, 0, self.build_err)
        self.assertEqual(manifest_names_products(self.manifest, ROOT / "dist"),
                         ["dist/%s" % name for name in DIST_NAMES])

    def test_deleting_a_contract_artefact_turns_the_check_red(self):
        """The stylesheet deleted from `dist/` is a failure that names `app.css`.

        This is the proof the blocker asked for, kept as a case rather than a
        one-off run: the same manifest, the same directory, one product removed
        must fail - and name the product - instead of passing over what the
        contract lost. `app.css` is the one that was missing in the first place.
        """
        holder = tempfile.TemporaryDirectory(prefix="build-vue-artefacts-")
        self.addCleanup(holder.cleanup)
        dist = Path(holder.name)
        for name in DIST_NAMES:
            (dist / name).write_text("/*%s*/\n" % name, encoding="utf-8")
        manifest = {"files": [{"path": "dist/%s" % name, "size": 1, "mtimeMs": 0.0}
                              for name in DIST_NAMES]}
        self.assertEqual(len(manifest_names_products(manifest, dist)), 3)

        (dist / "app.css").unlink()
        with self.assertRaisesRegex(AssertionError, r"app\.css is part of the contract"):
            manifest_names_products(manifest, dist)

        # A product the manifest forgets is equally red, and equally named.
        (dist / "app.css").write_text("/*css*/\n", encoding="utf-8")
        without_css = [row for row in manifest["files"] if row["path"] != "dist/app.css"]
        with self.assertRaisesRegex(AssertionError,
                                    r"dist/app\.css is on disk but files\[\] does not name it"):
            manifest_names_products({"files": without_css}, dist)

    def test_manifest_has_exactly_the_contract_keys(self):
        """No `esbuild` key: the bundler is named once, as `vite@<version>`.

        `defines` is part of the shape and not an extra: it is where the build
        says which values it substituted into the client, so "the base URL
        reached the bundle" is answerable from the manifest instead of from
        minified source. It was `defines` under the esbuild wrapper and it kept
        the key when the bundler changed; the one entry is R11.2's address.
        """
        self.assertEqual(set(self.manifest), {"builtAt", "entry", "bundler", "defines", "files"})
        self.assertEqual(self.manifest["entry"], ENTRY)
        self.assertRegex(self.manifest["bundler"], r"^vite@\d")
        self.assertIsInstance(self.manifest["builtAt"], str)
        declares = subprocess.run(
            ["py", "-3", "-c", "import harness.config as c; print(c.GRAFANA_BASE)"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        self.assertEqual(declares.returncode, 0, declares.stderr)
        self.assertEqual(self.manifest["defines"],
                         {"__GRAFANA_BASE__": declares.stdout.strip()},
                         "the recorded define is not what harness/config.py declares")

    def test_every_listed_path_is_a_repository_module(self):
        """`files[]` is the build graph's in-repo modules plus `dist/**` products, nothing else.

        A row is either a module the bundler actually read that lives in the
        repository - most under `web/`, plus `ops/otel/*.json` reached through
        the `@ops` alias - or one of the artefacts the build writes into `dist/`;
        a path that climbs out of the repository is refused, and a dependency, a
        virtual id or the same file under a query stays out. Paths are POSIX.
        """
        files = self.manifest["files"]
        self.assertTrue(files, "the build listed no inputs at all")
        paths = [row["path"] for row in files]
        self.assertIn(ENTRY, paths, "the entry itself must be a listed input")
        for row in files:
            self.assertEqual(set(row), {"path", "size", "mtimeMs"}, row)
            path = row["path"]
            if path.startswith("dist/"):
                self.assertIn(path, {"dist/%s" % name for name in DIST_NAMES},
                              "%s is not one of the built artefacts" % path)
            else:
                self.assertFalse(path.startswith("../") or path.startswith("/"),
                                 "%s is outside the repository" % path)
            self.assertNotIn("\\", path, "%s is not POSIX" % path)
            self.assertNotIn("?query", path)
            self.assertNotIn("\0", path)
            self.assertNotIn("node_modules", path)
            self.assertTrue((ROOT / path).is_file(), "%s is not a file" % path)

    def test_status_is_ok_right_after_a_build(self):
        """The manifest describes the bundle on disk, so nothing is stale."""
        status = build_status(str(ROOT))
        self.assertEqual(status["status"], "ok", status)
        self.assertEqual(status["changed"], [])


class ClientModeStatusTests(unittest.TestCase):
    """`build_status()` for a `web/src/` entry judges `files[]` only."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory(prefix="build-vue-")
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        self.entry = self.root / "web" / "src" / "app" / "main.ts"
        self.entry.parent.mkdir(parents=True)
        self.entry.write_text("import { createApp } from 'vue';\n", encoding="utf-8")
        (self.root / "dist").mkdir()
        (self.root / "dist" / "app.js").write_text("var app = 1;\n", encoding="utf-8")
        self.write_manifest()

    def write_manifest(self, **overrides):
        """A manifest listing `main.ts`, with `overrides` merged in."""
        stat = self.entry.stat()
        manifest = {
            "builtAt": "2026-11-24T10:00:00.000Z",
            "entry": ENTRY,
            "bundler": "vite@8.3.8",
            "files": [{"path": ENTRY, "size": stat.st_size, "mtimeMs": stat.st_mtime * 1000.0}],
        }
        manifest.update(overrides)
        (self.root / "dist" / "build.json").write_text(json.dumps(manifest),
                                                       encoding="utf-8")

    def test_files_outside_the_graph_do_not_make_it_stale(self):
        """A `.d.ts` and a `*.test.ts` next to the entry are not build inputs.

        This is why a `web/src/` entry is not judged by walking the directory:
        the walk would see these two files, find them unlisted and call a fresh
        build stale - every time, for every author who writes a test.
        """
        (self.root / "web" / "src" / "vite-env2.d.ts").write_text("/// <reference />\n",
                                                                  encoding="utf-8")
        (self.root / "web" / "src" / "app" / "x.test.ts").write_text("export {};\n",
                                                                     encoding="utf-8")
        self.assertEqual(build_status(str(self.root))["status"], "ok")

    def test_editing_a_listed_file_is_stale_and_named(self):
        """The module the bundle carries was edited after the build: stale."""
        self.entry.write_text(self.entry.read_text(encoding="utf-8") + "// edited\n",
                              encoding="utf-8")
        status = build_status(str(self.root))
        self.assertEqual(status["status"], "stale")
        self.assertEqual(status["changed"], [ENTRY])

    def test_legacy_entry_still_walks_src(self):
        """A `src/` entry keeps the walk: an unlisted `src/foo.js` is stale."""
        (self.root / "src").mkdir()
        (self.root / "src" / "foo.js").write_text("export const a = 1;\n", encoding="utf-8")
        self.write_manifest(entry="src/main.js", files=[])
        status = build_status(str(self.root))
        self.assertEqual(status["status"], "stale")
        self.assertEqual(status["changed"], ["src/foo.js"])


class ExitCodeTests(unittest.TestCase):
    """The two failure exits, each in its own copy of the repository."""

    def copy_build(self, *, with_modules):
        """A temp repository holding `scripts/build.mjs`, and modules only if asked.

        The address the build inlines is asked of `harness/config.py` through
        `scripts/grafana-base.mjs`, so both go in as well: a copy missing them
        would fail on the address before it ever reached the case under test.
        """
        holder = tempfile.TemporaryDirectory(prefix="build-vue-exit-")
        self.addCleanup(holder.cleanup)
        root = Path(holder.name)
        (root / "scripts").mkdir()
        shutil.copy2(BUILD, root / "scripts" / "build.mjs")
        shutil.copy2(BUILD.parent / "grafana-base.mjs", root / "scripts" / "grafana-base.mjs")
        (root / "web").mkdir()
        shutil.copy2(ROOT / "web" / "vite.config.ts", root / "web" / "vite.config.ts")
        # `harness/config.py` imports names from `harness/sources/`, so the
        # package goes in whole: a copy that pruned it would fail on the import
        # before it reached the case under test.
        shutil.copytree(ROOT / "harness", root / "harness",
                        ignore=shutil.ignore_patterns("__pycache__"))
        if with_modules:
            self.link_modules(root)
        return root

    def link_modules(self, root):
        """`node_modules` in `root`, linked to this repository's copy.

        A directory symlink needs elevation on Windows; a junction does not, so
        the junction is tried second and a copy is the last resort.
        """
        target = root / "node_modules"
        try:
            os.symlink(ROOT / "node_modules", target, target_is_directory=True)
            return
        except OSError:
            pass
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(target),
                               str(ROOT / "node_modules")],
                              capture_output=True, text=True)
        if made.returncode != 0:
            shutil.copytree(ROOT / "node_modules", target, symlinks=True)

    def test_no_node_modules_is_exit_two_with_the_install_command(self):
        """Nothing to build with is a setup step: exit 2 and `npm install`."""
        root = self.copy_build(with_modules=False)
        code, _out, err = node("scripts/build.mjs", cwd=root)
        self.assertEqual(code, 2, err)
        self.assertIn("npm install", err)

    def test_failed_build_exits_one_and_keeps_the_manifest_bytes(self):
        """A broken entry is exit 1, and `build.json` is untouched to the byte."""
        root = self.copy_build(with_modules=True)
        source = (ROOT / ENTRY).read_text(encoding="utf-8")
        (root / ENTRY).parent.mkdir(parents=True)
        (root / ENTRY).write_text(source, encoding="utf-8")
        (root / "dist").mkdir()
        (root / "dist" / "app.js").write_text("var app = 1;\n", encoding="utf-8")
        previous = b'{"builtAt": "before", "entry": "web/src/app/main.ts", "files": []}\n'
        (root / "dist" / "build.json").write_bytes(previous)

        # A build that cannot resolve its entry fails the same way a type error
        # does; the point under test is the exit code and the untouched file.
        (root / ENTRY).unlink()
        code, _out, err = node("scripts/build.mjs", cwd=root)
        self.assertEqual(code, 1, err)
        self.assertEqual((root / "dist" / "build.json").read_bytes(), previous)

    def test_missing_address_is_exit_two_naming_the_file_and_constant(self):
        """No `GRAFANA_BASE` is a setup failure (2), and it names the source.

        The address is inlined, so a build that cannot learn it must not invent
        one - a bundle with a guessed base URL links into whatever owns that
        port. The config module is removed from the copy, and the failure has to
        name `harness/config.py` and the constant rather than a bare traceback.
        """
        root = self.copy_build(with_modules=True)
        (root / ENTRY).parent.mkdir(parents=True)
        (root / ENTRY).write_text((ROOT / ENTRY).read_text(encoding="utf-8"), encoding="utf-8")
        (root / "harness" / "config.py").unlink()

        code, _out, err = node("scripts/build.mjs", cwd=root)
        self.assertEqual(code, 2, err)
        self.assertIn("GRAFANA_BASE", err)
        self.assertIn("harness/config.py", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
