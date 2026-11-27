"""`sources/spec_runs.py` - `harness-spec-runs.jsonl`, the spec lifecycle markers.

The producer is `orca-orch.ps1 spec-run` (`.opencode/specs/spec-budget`: task 1):
`-Start` writes a row with `status="running"` and `-Done` closes it with
`finishedAt`, the conductor's rubles (`conductorRub`), its status
(`conductorStatus`) and the gate count inside the run window (`gates`). The file
sits next to the ledger in the state directory and this reader is the whole of
the server's half of it.

`load_spec_runs(cache, path) -> (rows, problems)`:

* one record per line, blank lines skipped - the ordinary JSONL shape;
* **a malformed line is a problem, not a crash.** `SourceCache.read_jsonl`
  raises on the whole file at the first bad line; that would lose every good row
  behind it, so the file is read as text here and each line parsed on its own. A
  line that does not parse contributes an `unreadable` problem naming the line
  and nothing else; the rows around it still answer;
* **a missing file is the empty state** - `([], [])` and no problem: the
  producer has simply not run, and the section must say "unmarked", not "broken";
* the rows are normalized to the shape the design names, and their timestamps are
  parsed once (`startedAtParsed`/`finishedAtParsed`) so the section cuts windows
  without re-parsing every row.

Read-only by construction: the file is opened through `SourceCache`, which reads
`"r"` and never writes.
"""
from __future__ import annotations

import json

from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.util.numbers import as_num
from harness.util.timeutil import parse_ts

# The file the producer writes, beside the ledger (`spec-run.ps1`, `Get-SpecRunsPath`).
SPEC_RUNS_FILE = "harness-spec-runs.jsonl"

# The numeric fields a record may carry; every one is normalized through `as_num`,
# so a string-typed `"0.05"` from PowerShell compares as a number.
NUMERIC = ("conductorRub", "conductorCredits", "credits",
           "tokensIn", "tokensOut", "cacheRead", "gates")


def fingerprint(path):
    """`(mtime_ns, size)` of the runs file, or None when it is absent."""
    return file_fingerprint(path)


def unreadable_problem(lineno, detail, path=""):
    """One `spec-runs-row-<n>` problem: a line that did not parse."""
    return Problem(code="spec-runs-row-%d" % lineno, source=path, detail=detail)


def _normalized(row):
    """One record with the numeric fields as numbers and its stamps parsed."""
    normalized = dict(row)
    for field in NUMERIC:
        normalized[field] = as_num(row.get(field))
    started = parse_ts(row.get("startedAt"))
    finished = parse_ts(row.get("finishedAt"))
    normalized["startedAtParsed"] = started.isoformat() if started else None
    normalized["finishedAtParsed"] = finished.isoformat() if finished else None
    # `sessionIds` is the array `-Done` populates; `sessionId` is the singular id
    # `-Start` records. A reader that only wants "which sessions" takes the first
    # list that has anything in it, always as a list.
    normalized["sessionIds"] = _session_ids(row)
    return normalized


def _session_ids(row):
    """Every session id a record names, as a list; `sessionId` included."""
    ids = []
    for value in (row.get("sessionId"),):
        if value and str(value).strip():
            ids.append(str(value).strip())
    listed = row.get("sessionIds")
    if isinstance(listed, (list, tuple)):
        for value in listed:
            text = str(value or "").strip()
            if text and text not in ids:
                ids.append(text)
    return ids


def load_spec_runs(cache, path):
    """`(rows, problems)` for one runs file: tolerant of a bad line, empty when absent."""
    text = cache.read_text(path)
    if text is None:
        return [], []
    rows, problems = [], []
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            value = json.loads(stripped)
        except json.JSONDecodeError as exc:
            problems.append(unreadable_problem(
                lineno, "spec-runs row %d: unreadable (%s)" % (lineno, exc.msg), path))
            continue
        if not isinstance(value, dict):
            problems.append(unreadable_problem(
                lineno, "spec-runs row %d: expected a JSON object" % lineno, path))
            continue
        rows.append(_normalized(value))
    return rows, problems


def read_spec_runs(cache, path):
    """`SourceResult` over `load_spec_runs`: `{"runs", "warnings"}`, `present` set.

    `present` is False for a missing file (the same empty-state rule the ledger
    follows) and True otherwise; a file that is there but has a broken line is
    `present=True` with an `unreadable` problem, so the page keeps rendering.
    """
    rows, problems = load_spec_runs(cache, path)
    return SourceResult(data={"runs": rows, "warnings": [p.render() for p in problems]},
                        problems=problems, present=cache.stat(path) is not None)


__all__ = ["SPEC_RUNS_FILE", "fingerprint", "load_spec_runs", "read_spec_runs"]
