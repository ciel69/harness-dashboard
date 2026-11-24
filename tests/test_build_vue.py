#!/usr/bin/env python3
"""Owner test for the Vite build: the manifest it writes and what it says about itself.

    py -3 tests/test_build_vue.py

`.opencode/specs/frontend-vue` task 1. The build is `scripts/build.mjs` over the
Vite JS API; its product is `dist/app.js` plus `dist/build.json`, and the
manifest is the only thing `build_status()` reads. So each case pins one clause
of that contract:

* the manifest has the shape `{builtAt, entry, bundler, files[]}` - no
  `esbuild` key, and every `files[]` path is a real source under `web/`, POSIX,
  without a query and without `node_modules`;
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

    def test_manifest_has_exactly_the_contract_keys(self):
        """No `esbuild` key: the bundler is named once, as `vite@<version>`."""
        self.assertEqual(set(self.manifest), {"builtAt", "entry", "bundler", "files"})
        self.assertEqual(self.manifest["entry"], ENTRY)
        self.assertRegex(self.manifest["bundler"], r"^vite@\d")
        self.assertIsInstance(self.manifest["builtAt"], str)

    def test_every_listed_path_is_a_web_source(self):
        """`files[]` is `web/**`: POSIX, no query, no virtual id, no dependency."""
        files = self.manifest["files"]
        self.assertTrue(files, "the build listed no inputs at all")
        paths = [row["path"] for row in files]
        self.assertIn(ENTRY, paths, "the entry itself must be a listed input")
        for row in files:
            self.assertEqual(set(row), {"path", "size", "mtimeMs"}, row)
            path = row["path"]
            self.assertTrue(path.startswith("web/"), "%s is not under web/" % path)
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
        """A temp repository holding `scripts/build.mjs`, and modules only if asked."""
        holder = tempfile.TemporaryDirectory(prefix="build-vue-exit-")
        self.addCleanup(holder.cleanup)
        root = Path(holder.name)
        (root / "scripts").mkdir()
        shutil.copy2(BUILD, root / "scripts" / "build.mjs")
        (root / "web").mkdir()
        shutil.copy2(ROOT / "web" / "vite.config.ts", root / "web" / "vite.config.ts")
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
