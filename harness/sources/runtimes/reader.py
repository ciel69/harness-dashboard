"""`reader.py` - the one piece of a transcript adapter that is already written.

`docs/telemetry-plane.md` section 8.2 makes an adapter a contract, and the
claude and codex adapters are deferred (section 13, P2). What is *not* deferred
is the first half every transcript adapter starts with: locate the newline
delimited session files under a runtime's root and hand them back as the raw
records the parser will read, one dict per line.

This module is that half, so the day a real parser arrives it is one file plus
one line in `__init__.py`, and the fixtures in `tests/fixtures/transcripts/`
are the samples it is exercised against today:

    load_records(directory) -> list[dict]
    load_records(directory, file_glob="**/*.jsonl.zst")

Three decisions are made here rather than left to the caller:

* **A missing directory is an empty list, not an exception.** `probe()` answers
  `available: False` for exactly this state, so it is a normal answer to "is the
  runtime here" and never an error a collector has to catch (section 8.3).
* **A line that is not a JSON object is reported, not dropped.** A truncated
  tail is a real property of a live transcript; a caller that silently skipped
  it would undercount turns with no signal. The bad line becomes
  `{"_error": "...", "_line": n}` in place, so the count stays equal to the
  lines the file holds and the parser can decide.
* **Files are opened read-only, and only under the directory given.** This is
  P5: a runtime's store is somebody else's file, and the loader never writes.

Read-only by construction: `open(..., "r", encoding="utf-8")` and `pathlib`
globbing, nothing else.
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_GLOB = "**/*.jsonl"


def load_records(directory, file_glob: str = DEFAULT_GLOB) -> list[dict]:
    """Every record of every ``directory/<file_glob>`` file, in file and line order.

    ``directory`` may be a string or a `Path`, and may not exist: a missing
    runtime root yields ``[]``, because an unavailable runtime is a normal state
    (section 8.3), not a failure to report. Files are read as UTF-8 text, the
    encoding the two CLIs write, and each non-blank line is decoded as one JSON
    object. A line that does not decode becomes an ``_error`` record that keeps
    its line number, so the record count still matches the file.
    """
    root = Path(directory)
    if not root.is_dir():
        return []

    records: list[dict] = []
    for path in sorted(root.glob(file_glob)):
        if not path.is_file():
            continue
        records.extend(_load_file(path))
    return records


def _load_file(path: Path) -> list[dict]:
    """One transcript file as a record list - a bad line becomes an `_error`."""
    records: list[dict] = []
    with open(path, "r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except json.JSONDecodeError as exc:
                record = {"_error": f"{path.name}: {exc.msg}", "_line": line_number}
            if not isinstance(record, dict):
                record = {"_error": f"{path.name}: not a JSON object", "_line": line_number}
            records.append(record)
    return records
