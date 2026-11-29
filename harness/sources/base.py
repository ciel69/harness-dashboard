"""What every source returns, and what tells a caller a source has not moved.

`.opencode/specs/backend-structure/requirements.md` requirement 4.2: every
source hands back `SourceResult{data, problems, present}` and answers
`fingerprint()`, without changing the shape of its data.

Three things live here and nowhere else:

* `Problem` - one finding about a source, as a code, the file it is about and
  the human half of the sentence. `render()` is the *exact* string the client
  sees today (`"ledger row 3: missing task"`, `"spec-unreadable:<path>"`), so
  moving a source out of the carrier cannot move a byte of `/api/state`:
  the carrier's adapter renders every problem back into the string it used to
  append to `warnings` itself.
* `SourceResult` - frozen and generic. `present` is False when the file or the
  directory does not exist: an absent source is an empty state, never an error,
  so a caller can tell "nothing to read" from "read, and empty".
* The fingerprint protocol - `(mtime_ns, size)` for a file, `MAX(events.id)`
  for the journal, a tuple of per-file fingerprints for a directory, and
  `None` for a missing file. It is what a cache keys on and what the freshness
  block quotes, so the two can never disagree about what "the same file" means.

Read-only by construction: this module parses nothing and opens nothing.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Generic, TypeVar

T = TypeVar("T")

# The kind of a fingerprint. A file is `(mtime_ns, size)`, a directory is a
# tuple of `(name, fingerprint)` pairs, and the journal answers with its newest
# event id. `None` means "there is nothing there".
Fingerprint = tuple | None


@dataclass(frozen=True)
class Problem:
    """One finding about a source, in the two halves it is made of.

    `code` is what a program branches on (`ledger-missing`, `ledger-row-3`,
    `spec-unreadable`), `source` is the file or the directory the finding is
    about, and `detail` is the human half. The three are kept apart because a
    renamed message is a documentation change, while a renamed code is a
    contract change - and only the second one should be able to break a client.
    """

    code: str
    source: str
    detail: str = ""

    def render(self) -> str:
        """The exact string the client sees today; `warnings` must not change."""
        return self.detail or self.code


@dataclass(frozen=True)
class SourceResult(Generic[T]):
    """One source read: its data, what went wrong, and whether it was there.

    `present` is False for a file or a directory that does not exist. That is
    an empty state on purpose - the producer has simply not run yet - so the
    data is the empty value of the source and `problems` adds nothing. A
    source that is there and broken is `present=True` with problems: the page
    keeps rendering and the warning names the line.
    """

    data: T
    problems: list = field(default_factory=list)
    present: bool = True


def file_fingerprint(path: str) -> Fingerprint:
    """`(mtime_ns, size)` of one file, or None when it cannot be read.

    Exactly what a parsed-file cache keys on and what the freshness block
    quotes, so "the cache would re-read it" and "the summary says it moved"
    are one decision instead of two that drift apart.
    """
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def directory_fingerprint(path: str) -> Fingerprint:
    """`((name, file_fingerprint), ...)` for every file under a directory tree.

    Sorted by relative name, so two listings of an unchanged tree compare equal:
    a directory has no mtime of its own that a file edit updates on every
    platform, so the entry list is the fingerprint. The walk goes all the way
    down, because the interesting files (a spec's `tasks.md`) sit one level below
    the directory a caller names.

    The relative name is carried down the recursion instead of being derived per
    file with `os.path.relpath`, which runs `abspath` + `normcase` on every entry
    and cost about as much as the `stat` itself. The value is unchanged: the same
    entries in `os.walk`'s order (names sorted inside a directory, files before
    the subdirectories, depth-first), and a symlinked directory is never entered,
    which is what `followlinks=False` did.
    """
    try:
        os.listdir(path)
    except OSError:
        return None
    parts = []
    _scan_directory(path, "", parts)
    return tuple(parts)


def _scan_directory(directory: str, prefix: str, parts: list) -> None:
    """One level of `directory_fingerprint`, appending in `os.walk`'s order."""
    try:
        with os.scandir(directory) as stream:
            entries = sorted(stream, key=lambda one: one.name)
    except OSError:
        return                      # an unreadable subdirectory contributes nothing
    subdirectories = []
    for entry in entries:
        try:
            is_directory = entry.is_dir(follow_symlinks=True)
        except OSError:
            is_directory = False
        if is_directory:
            subdirectories.append(entry)
            continue
        relative = prefix + entry.name
        try:
            stat = entry.stat(follow_symlinks=True)
        except OSError:
            parts.append((relative, None))
            continue
        parts.append((relative, (stat.st_mtime_ns, stat.st_size)))
    for entry in subdirectories:
        if entry.is_symlink():
            continue                # `os.walk(followlinks=False)`: listed, not entered
        _scan_directory(entry.path, prefix + entry.name + "/", parts)
