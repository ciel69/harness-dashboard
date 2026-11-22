"""Parsed JSON keyed by (mtime_ns, size). Re-reads only when the file moves.

Moved verbatim from the old `serve.py` (W2): the class is the cache every
source reads through, so a page request with nothing changed pays one `stat`
per file instead of one parse. `_signature` is now the shared
`base.file_fingerprint`, which is the same `(mtime_ns, size)` pair the
freshness block quotes - one definition instead of two.
"""
import json
import threading

from harness.sources.base import file_fingerprint


class DataError(Exception):
    """A source could not be parsed or violates the documented contract."""


class SourceCache:
    """Parsed JSON keyed by (mtime_ns, size). Re-reads only when the file moves."""

    def __init__(self):
        self._lock = threading.Lock()
        self._entries = {}

    def _signature(self, path):
        return file_fingerprint(path)

    def stat(self, path):
        """(mtime_ns, size) for a source, or None when it cannot be read at all.

        Freshness compares exactly what the cache keys on, so a file the cache
        would re-read is a file whose mtime the summary quotes.
        """
        return self._signature(path)

    def read_jsonl(self, path):
        signature = self._signature(path)
        if signature is None:
            return None
        with self._lock:
            hit = self._entries.get(path)
            if hit and hit[0] == signature:
                return hit[1]
        rows = []
        with open(path, "r", encoding="utf-8-sig") as handle:
            for lineno, line in enumerate(handle, 1):
                text = line.strip()
                if not text:
                    continue
                try:
                    value = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise DataError("%s:%d: %s" % (path, lineno, exc)) from exc
                if not isinstance(value, dict):
                    raise DataError("%s:%d: expected a JSON object per line" % (path, lineno))
                rows.append(value)
        with self._lock:
            self._entries[path] = (signature, rows)
        return rows

    def read_json(self, path):
        signature = self._signature(path)
        if signature is None:
            return None
        with self._lock:
            hit = self._entries.get(path)
            if hit and hit[0] == signature:
                return hit[1]
        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                value = json.load(handle)
        except json.JSONDecodeError as exc:
            raise DataError("%s: %s" % (path, exc)) from exc
        with self._lock:
            self._entries[path] = (signature, value)
        return value

    def derived(self, key, signature, build):
        """`build()` kept under `key` while `signature` stays equal (a parsed log)."""
        with self._lock:
            hit = self._entries.get(("derived", key))
            if hit and hit[0] == signature:
                return hit[1]
        value = build()
        with self._lock:
            self._entries[("derived", key)] = (signature, value)
        return value

    def read_text(self, path):
        signature = self._signature(path)
        if signature is None:
            return None
        with self._lock:
            hit = self._entries.get(("text", path))
            if hit and hit[0] == signature:
                return hit[1]
        with open(path, "r", encoding="utf-8-sig") as handle:
            value = handle.read()
        with self._lock:
            self._entries[("text", path)] = (signature, value)
        return value
