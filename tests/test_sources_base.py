#!/usr/bin/env python3
"""Owner test for `harness/sources/base.py`: the directory fingerprint.

    py -3 tests/test_sources_base.py

`directory_fingerprint` is the expensive half of a scheduler pass: the `specs`
label walks every repo's `.kiro/specs` and `.opencode/specs`. It used to be
`os.walk` + `os.path.relpath` per file, which cost about as much again as the
`stat` itself; it is now an `os.scandir` recursion that carries the relative
name down.

This test is the proof that the rewrite changed the cost and not the value: the
answer is compared to the `os.walk` + `relpath` algorithm it replaced, entry by
entry **and in order** - a fingerprint that reorders is a fingerprint that
claims the tree moved.

Stdlib only, no network, no writes outside a temporary tree.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources.base import directory_fingerprint  # noqa: E402


def reference(path):
    """The previous implementation, kept here as the oracle it is."""
    parts = []
    for base, dirnames, filenames in os.walk(path):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(base, name)
            relative = os.path.relpath(full, path).replace(os.sep, "/")
            try:
                stat = os.stat(full)
            except OSError:
                parts.append((relative, None))
                continue
            parts.append((relative, (stat.st_mtime_ns, stat.st_size)))
    return tuple(parts)


def build_tree(root):
    """A small tree with nesting, an empty directory and files at both levels."""
    (root / "alpha" / "nested").mkdir(parents=True)
    (root / "beta").mkdir()
    (root / "a.txt").write_text("one", encoding="utf-8")
    (root / "alpha" / "b.md").write_text("two", encoding="utf-8")
    (root / "alpha" / "nested" / "c.json").write_text("three", encoding="utf-8")
    (root / "alpha" / "nested" / "deep").mkdir()
    (root / "alpha" / "nested" / "deep" / "d.txt").write_text("four", encoding="utf-8")


class DirectoryFingerprintTests(unittest.TestCase):
    """The value equals the `os.walk` + `relpath` answer, order included."""

    def test_it_equals_the_walk_and_relpath_reference(self):
        """Same entries, same `(mtime_ns, size)` pairs, same sequence."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build_tree(root)
            value = directory_fingerprint(str(root))
            self.assertIsNotNone(value)
            self.assertEqual(value, reference(str(root)))
            self.assertIn("alpha/nested/deep/d.txt", [name for name, _ in value])

    def test_a_missing_path_is_none(self):
        """A directory that does not exist is absent, never an empty listing."""
        with tempfile.TemporaryDirectory() as directory:
            missing = os.path.join(directory, "nowhere")
            self.assertIsNone(directory_fingerprint(missing))

    def test_an_unchanged_tree_fingerprints_identically(self):
        """Two calls over an untouched tree compare equal, so nothing "moved"."""
        with tempfile.TemporaryDirectory() as directory:
            build_tree(Path(directory))
            self.assertEqual(directory_fingerprint(directory),
                             directory_fingerprint(directory))


if __name__ == "__main__":
    unittest.main(verbosity=2)
