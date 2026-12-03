"""`sources/sqlite_snapshot.py` - the one place a SQLite file is opened read-only.

`.opencode/specs/harness-in-vm/requirements.md` 9.1-9.8: a foreign writer's WAL
database (`opencode.db`) cannot be read across a machine boundary. WAL mode
keeps its byte-range locks and its `-shm` mapping in the kernel of the machine
that writes, so a reader on the other side of a bind mount gets stale pages or
`database disk image is malformed` - and a checkpoint of the writer can make the
result undefined with no message at all. So a foreign database is read from a
copy under `HARNESS_SNAPSHOT_DIR`, while the harness's own journal is read
directly: one process writes it and reads it, and a copy would copy from nobody.

`?immutable=1` is refused on purpose: it ignores `-wal`, which silently loses
every commit not yet checkpointed into the main file - and those commits are
exactly what the board renders. `tests/test_sqlite_snapshot.py` shows the two
side by side (`R9.6`).

The mode is a parameter of the call, never a global state: `open_readonly(path,
mode=None)` resolves `None` to `HARNESS_SQLITE_MODE` and then to `"direct"`, so
one caller reads the journal directly while the next one snapshots a foreign
store.

Two rules keep the copy honest (R9.3): the `-wal` is copied **after** the main
file, and the copy is accepted only when the main file's
`(mtime_ns, size, inode, ctime_ns)` stamp and the first 32 bytes of `-wal` (the
header with the salts) are the same before and after the copy. Up to three
attempts, then `sqlite3.OperationalError("snapshot-torn")`. `-shm` is never
copied: SQLite recreates it itself in the writable snapshot directory.

The stamp carries the inode and the ctime on top of `(mtime_ns, size)` because a
VM's filesystems are coarse: a jiffy-timestamped 9p/virtiofs mount, or FAT, can
keep both the size and the mtime when a checkpoint and the next write land in the
same tick, and a stale copy would then be reused for a database that has changed.
The inode catches a replaced file, the ctime a metadata-only touch (R9.4).

Each copy is written to its own `mkstemp` name in the target directory and
renamed into place, so two processes sharing `HARNESS_SNAPSHOT_DIR` - the two
servers `stack-accept.py --probe-ingest` starts - never write the same half-copy.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import threading
from urllib.parse import quote

# `HARNESS_SQLITE_MODE`: "direct" | "snapshot". It is the *default* a call
# without an explicit mode resolves through, not a process-wide switch (R9.2).
MODE_ENV = "HARNESS_SQLITE_MODE"
# `HARNESS_SNAPSHOT_DIR`: where the copies live; the container mounts its
# `harness-snapshots` volume here, a bare process gets a temp directory.
SNAPSHOT_DIR_ENV = "HARNESS_SNAPSHOT_DIR"

DIRECT = "direct"
SNAPSHOT = "snapshot"
MODES = (DIRECT, SNAPSHOT)

# The size of a WAL header: the field that changes when the writer starts a new
# WAL generation, and the one the consistency check compares (R9.3).
WAL_HEADER_BYTES = 32
# Three attempts on a torn copy, then the caller gets `snapshot-torn`.
ATTEMPTS = 3
WAL_SUFFIX = "-wal"

# The one connection string this module opens. Both the direct read and the
# snapshot copy go through `file:...?mode=ro`, so no caller chooses a mode here.
URI = "file:%s?mode=ro"

# One record per source file: its last accepted stamp and how many times the
# main file has been copied (the counter the test reads). `-shm` is never copied
# and has no entry here: SQLite recreates it in the writable snapshot directory.
_STATE: dict[str, dict] = {}
# One snapshot at a time: the copy is a file write, and two threads copying the
# same source into the same path would tear it for each other.
_LOCK = threading.Lock()


def snapshot_dir():
    """`HARNESS_SNAPSHOT_DIR`, or `<tempdir>/harness-snapshots` when unset."""
    return os.environ.get(SNAPSHOT_DIR_ENV) or os.path.join(
        tempfile.gettempdir(), "harness-snapshots")


def db_uri(path):
    """The percent-encoded path half of a read-only URI, or None when absent.

    Every path part is percent-encoded, because a `?` or `#` in a folder name
    would otherwise become a query string and open the wrong file. A Windows
    drive letter is given a leading slash, which is the form SQLite reads as an
    absolute path under `file:`.
    """
    if not path or not os.path.isfile(path):
        return None
    full = os.path.abspath(str(path)).replace(os.sep, "/")
    if re.match(r"^[A-Za-z]:/", full):
        full = "/" + full
    return quote(full, safe="/:")


def copies(path):
    """How many times this source's main file has been copied in this process."""
    record = _STATE.get(os.path.abspath(str(path)))
    return int(record["copies"]) if record else 0


def open_readonly(path, timeout=5.0, mode=None):
    """A read-only `sqlite3.Connection` to `path`.

    `mode=None` resolves to `MODE_ENV` and then to `"direct"`. `direct` is
    today's `file:<uri-path>?mode=ro`. `snapshot` opens a current copy of the
    database and its `-wal` under `SNAPSHOT_DIR`, also `mode=ro`.

    A missing or unreadable source raises `sqlite3.OperationalError`, exactly as
    the direct read always has. A copy that cannot be proven consistent after
    three attempts raises `sqlite3.OperationalError("snapshot-torn")`. An
    explicit `mode` that is not one of `MODES` raises `ValueError`; a typo in
    `MODE_ENV` is a deployment problem and takes the same
    `sqlite3.OperationalError` path as a missing source (`_resolve_mode`).
    """
    chosen = _resolve_mode(mode)
    target = _freeze(path) if chosen == SNAPSHOT else str(path)
    uri = db_uri(target)
    if uri is None:
        raise sqlite3.OperationalError("unable to open database file: %s" % path)
    return sqlite3.connect(URI % uri, uri=True, timeout=timeout)


def _resolve_mode(mode):
    """The mode for this call: an explicit one, else `MODE_ENV`, else `direct`.

    An unknown *explicit* mode is a caller's bug and raises `ValueError`, loudly.
    An unknown value in `MODE_ENV` is a deployment typo, so it raises
    `sqlite3.OperationalError` - the same class a missing source raises - and
    every reader's existing "never raises" path degrades the source to
    unavailable instead of taking the board down. It never falls back to
    `direct`: reading a foreign WAL database across the machine boundary is
    exactly the corruption this module exists to prevent (R9.1).
    """
    if mode:
        chosen = str(mode).strip().lower()
        if chosen not in MODES:
            raise ValueError("unknown sqlite mode: %r (expected %s)"
                             % (mode, " or ".join(MODES)))
        return chosen
    chosen = (os.environ.get(MODE_ENV) or DIRECT).strip().lower()
    if chosen not in MODES:
        raise sqlite3.OperationalError(
            "unknown sqlite mode in %s: %r (expected %s)"
            % (MODE_ENV, os.environ.get(MODE_ENV), " or ".join(MODES)))
    return chosen


def _freeze(path):
    """Copy `path` (and its `-wal`) into `SNAPSHOT_DIR`; return the copy's path.

    The stamp of the main file decides whether the copy is re-made (R9.4): a WAL
    append leaves the main file alone, so an unchanged stamp re-copies only the
    `-wal` and the main copy is reused. Before and after every attempt the stamp
    and the WAL header are read again; any movement is a torn copy and the next
    attempt starts over.
    """
    source = os.path.abspath(str(path))
    if not os.path.isfile(source):
        raise sqlite3.OperationalError("unable to open database file: %s" % path)
    with _LOCK:
        main = _copy_path(source)
        wal = main + WAL_SUFFIX
        record = _STATE.setdefault(source, {"stamp": None, "copies": 0})
        for _attempt in range(ATTEMPTS):
            before = _stamp(source)
            header_before = _header(source + WAL_SUFFIX)
            if before is not None and (record["stamp"] != before
                                       or not os.path.isfile(main)):
                _copy(source, main)
                record["stamp"] = before
                record["copies"] = int(record["copies"]) + 1
            _swap(source + WAL_SUFFIX, wal)
            if before is not None and _stamp(source) == before \
                    and _header(source + WAL_SUFFIX) == header_before:
                return main
        raise sqlite3.OperationalError("snapshot-torn")


def _copy_path(source):
    """The main-file copy path for one source, under `snapshot_dir()`.

    One directory per source (a hash of its absolute path), so two stores never
    overwrite each other's copy and the directory name carries no path part that
    a source could choose.
    """
    digest = hashlib.sha1(os.path.normcase(source).encode("utf-8")).hexdigest()[:16]
    directory = os.path.join(snapshot_dir(), digest)
    if not _inside_snapshot(directory):
        raise sqlite3.OperationalError("snapshot-outside: %s" % directory)
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, os.path.basename(source))


def _inside(path, root):
    """True when `path` is `root` or sits under it (case-insensitive on Windows)."""
    root = os.path.abspath(str(root))
    target = os.path.abspath(str(path))
    try:
        common = os.path.commonpath([os.path.normcase(root), os.path.normcase(target)])
    except ValueError:                  # a different drive: nothing is inside
        return False
    return common == os.path.normcase(root)


def _inside_snapshot(path):
    """True when the **resolved** `path` is under the resolved snapshot directory.

    `realpath` resolves a symlink or a junction first, so a link inside
    `HARNESS_SNAPSHOT_DIR` that points out is refused instead of followed: the
    copy is the module's only write, and it must land under the directory the
    operator named (R9.3).
    """
    return _inside(os.path.realpath(str(path)),
                   os.path.realpath(snapshot_dir()))


def _stamp(path):
    """`(mtime_ns, size, inode, ctime_ns)` of a file, or None when unreadable.

    Four fields, not two (R9.4): a coarse filesystem can hold `(mtime_ns, size)`
    across a checkpoint and the next write in the same tick, and a reused copy
    would then be stale. The inode catches a file replaced in place, the ctime a
    metadata-only touch.
    """
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino, stat.st_ctime_ns)


def _header(path):
    """The first 32 bytes of a file, or b"" when it is absent (R9.3)."""
    try:
        with open(path, "rb") as stream:
            return stream.read(WAL_HEADER_BYTES)
    except OSError:
        return b""


def _copy(source, destination):
    """Copy one file into `destination`, only ever under `SNAPSHOT_DIR`.

    The bytes go to a unique `mkstemp` name in the destination's own directory
    and `os.replace` publishes them, so a reader never opens a half-copied file
    and two processes never share a temporary name: an interrupted copy leaves
    the previous snapshot in place, and one process's half-copy cannot clobber
    another's. Both the directory and the temporary file are checked by their
    resolved path, so a symlink pointing out of the snapshot directory is
    refused, not followed.
    """
    if not _inside_snapshot(destination):
        raise sqlite3.OperationalError("snapshot-outside: %s" % destination)
    directory = os.path.dirname(os.path.abspath(str(destination)))
    partial = None
    stream = None
    try:
        descriptor, partial = tempfile.mkstemp(
            prefix=os.path.basename(str(destination)) + ".",
            suffix=".partial", dir=directory)
        if not _inside_snapshot(partial):
            raise sqlite3.OperationalError("snapshot-outside: %s" % partial)
        stream = os.fdopen(descriptor, "wb")
        with open(source, "rb") as origin:
            shutil.copyfileobj(origin, stream)
        stream.flush()
        os.fsync(stream.fileno())
        stream.close()
        stream = None
        os.replace(partial, destination)
        partial = None
    except OSError as exc:
        raise sqlite3.OperationalError("snapshot-copy: %s" % exc) from exc
    finally:
        if stream is not None:
            stream.close()
        if partial is not None:
            try:
                os.remove(partial)
            except OSError:
                pass


def _swap(source, destination):
    """Copy `source` onto `destination`, or drop a stale copy when it is gone.

    A `-wal` that disappeared (the writer checkpointed and removed it) must not
    leave yesterday's copy beside today's main file: the pair would be replayed
    as if it belonged together, which is the corruption this module exists to
    avoid.
    """
    if os.path.isfile(source):
        _copy(source, destination)
    elif os.path.isfile(destination):
        if not _inside_snapshot(destination):
            raise sqlite3.OperationalError("snapshot-outside: %s" % destination)
        os.remove(destination)
