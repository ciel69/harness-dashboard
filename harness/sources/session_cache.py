"""`sources/session_cache.py` - one answer per store generation, and its inputs.

`sources/sessions.py` opens the owner's OpenCode store twice per build - once
for money (`read_sessions`), once for facts (`read_session_facts`) - and each
pass decodes every row of `session_message`. Measured on the real store (15 GB,
724 011 `json.loads` per request): 11.8 s and 7.2 s, so the two reads are the
build. A store whose content has not moved since the last answer does not need
to be read again, and `store_stamp` is what says whether it moved.

**The stamp is a content generation, not a file stamp.** `(mtime_ns, size)` is
useless for a live SQLite store: measured 2026-11-27, one read-only connection
moved `opencode.db-wal`'s mtime without changing a byte of the data, so a
dashboard that stamped the file invalidated its own answers on every request -
two consecutive `?refresh=1` over an unchanged 15 GB store cost 24.3 s and
20.4 s with the file stamps in the key. What a reader's answer is a fold of is
`session_message` and `session_v2`, so those tables' own generation is the key:
a message append moves `max(rowid)`, a delete moves the count, and a session
edit moves `time_updated` (the facts reader takes liveness, purpose and the
model seed from that table). Two small aggregates per request - measured 0.09 s
and 0.002 s on the real store - replace a 19 s scan.

What is cached is the reader's *answer*, not a parsed row cache: one row per
(session, provider) for the money reader and one row per session for the facts
reader are thousands of small dicts, while the message rows they came from are
millions of strings. A hit is a deep copy, so a caller that edits a row (a view
attaching an outcome) cannot edit the answer the next caller receives.

The cache is process-wide and bounded: past `CACHE_MAX` entries the least
recently used one is evicted, so a store that changes every minute cannot grow
the process without limit. Nothing is ever served for a stamp the reader did not
take, so a deleted or unreadable store is the reader's own unavailable answer.

`input_stamps()` is the same fingerprint for the snapshot memo in
`app/payload.py`: the store's generation plus every file these readers open -
each session directory's `.harness/dispatch.json` marker - as
`(path, mtime_ns, size)`. The marker list is recorded by the facts read itself,
because only that read knows which directories the store names; a session that
appears later arrives with a store generation that already invalidated the
answer. A marker path is stamped whether or not the file exists, so a marker
that *appears* under an existing session moves the fingerprint too.
"""
from __future__ import annotations

import copy
import os
import sqlite3
import threading
from collections import OrderedDict

# The answers kept before the least recently used one is evicted: two readers
# over a handful of store generations is every hit a dashboard can use, and a
# bound is what keeps a store that changes every minute from growing forever.
CACHE_MAX = 8

# What a reader's answer is folded from, as the aggregates that move when the
# data does. `max(rowid)` is a btree seek and the count rides the same scan;
# `session_v2` holds thousands of rows rather than millions. `time_updated` is
# deliberately NOT in the key: it is a heartbeat an open session bumps without
# changing anything the document shows as content (the liveness it feeds is a
# volatile field, masked from the revision and recomputed on every request).
# `time_archived` IS: it moves once, when a session ends, and the document
# prints it as `ended_at`. The session table's columns differ between stores
# (the committed fixture carries five), so the clocks are the probe's optional
# part.
STORE_PROBE = "select count(*), max(rowid) from session_message"
SESSION_CLOCKS = ("time_archived",)

_ANSWERS = OrderedDict()
_LOCK = threading.Lock()

# The marker paths the last facts read looked at, per store path (absolute
# already): a process that reads two stores must not answer one with the other's
# markers.
_MARKERS = {}


def file_stamp(path):
    """`(path, mtime_ns, size)` for one file, or `(path, None, None)` when absent."""
    try:
        info = os.stat(path)
    except OSError:
        return (str(path), None, None)
    return (str(path), info.st_mtime_ns, info.st_size)


def store_stamp(path):
    """The store's content generation, or `(path, None)` when it cannot be read.

    The probe opens the store `mode=ro` and closes it again: a long-lived
    connection reads the sharing rules here as "this file cannot be deleted or
    replaced while the dashboard runs" (measured on Windows: `os.remove` of an
    open store fails), and the store is explicitly allowed to vanish under this
    module.
    """
    if not path:
        return None
    try:
        connection = sqlite3.connect(
            "file:%s?mode=ro" % str(path).replace("\\", "/").replace("?", "%3f"),
            uri=True)
    except sqlite3.Error:
        return (str(path), None)
    try:
        stamp = [str(path)]
        stamp.extend(connection.execute(STORE_PROBE).fetchone() or ())
        columns = {row[1] for row in connection.execute("pragma table_info(session_v2)")}
        if not columns:
            return (str(path), None)
        parts = ["count(*)", "max(rowid)"] + [
            "max(%s)" % name for name in SESSION_CLOCKS if name in columns]
        stamp.extend(connection.execute(
            "select %s from session_v2" % ", ".join(parts)).fetchone() or ())
        return tuple(stamp)
    except sqlite3.Error:
        return (str(path), None)
    finally:
        connection.close()


def now_bucket(now):
    """The clock as a cache key: an exact moment, or the live clock's minute.

    A `now` the caller named is part of the identity of an answer - the facts
    reader measures liveness against it - so two calls at different moments are
    two answers. The live clock (no `now` at all) is bucketed to the minute
    instead: an age in whole minutes that is up to a minute old is still the
    answer the board shows, and the alternative is an answer no key can hit.
    """
    if now is None:
        import time
        return ("wall", int(time.time()) // 60)
    return ("moment", now.isoformat() if hasattr(now, "isoformat") else str(now))


def cached(key, stamp, build):
    """`build()`'s answer under `(key, stamp)`; a hit is a deep copy."""
    full = (key, stamp)
    with _LOCK:
        hit = _ANSWERS.get(full)
        if hit is not None:
            _ANSWERS.move_to_end(full)
            return copy.deepcopy(hit)
    value = build()
    with _LOCK:
        _ANSWERS[full] = copy.deepcopy(value)
        _ANSWERS.move_to_end(full)
        while len(_ANSWERS) > CACHE_MAX:
            _ANSWERS.popitem(last=False)
    return value


def record_markers(store, paths):
    """Remember the marker paths one store's facts read looked at."""
    with _LOCK:
        _MARKERS[str(store)] = {str(path) for path in paths if path}


def input_stamps(path):
    """The store's generation and every marker its facts read recorded."""
    stamps = list(store_stamp(path) or ())
    with _LOCK:
        markers = tuple(_MARKERS.get(str(path), ()))
    stamps.extend(file_stamp(marker) for marker in markers)
    return tuple(stamps)


def forget():
    """Forget every cached answer and marker (a test's cache, cleared on purpose)."""
    with _LOCK:
        _ANSWERS.clear()
        _MARKERS.clear()
