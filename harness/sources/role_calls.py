"""`sources/role_calls.py` - `harness-role-calls.jsonl`, the role invocation log.

The producer lives outside this repository (`orca-orch.ps1`, `Write-RoleCall`):
one line per gate or `converge` run. `sif-writer` fixes the canon of a line in
its R1.1; `sif-reader` (this module) reads it back without inventing a second
shape. The file sits beside the ledger and the spec-run markers in the state
directory.

`load_role_calls(cache, path) -> (rows, problems)`:

* one record per line, blank lines skipped - the ordinary JSONL shape;
* **a malformed line is a problem, not a crash.** The whole file is read as text
  through `SourceCache.read_text` and each line is parsed on its own, so a line
  that does not parse contributes a `role-calls-row-<n>` problem and the rows
  around it still answer;
* **a missing file is the empty state** - `([], [])` and no problem: the producer
  has simply not run, and the section must say "nothing recorded", not "broken";
* every row is normalized to the canon `sif-writer` R1.1 names plus the derived
  `specName`: `at`, `kind`, `role`, `caller`, `spec`, `verdict`, `gaps`, `status`,
  `exit`, `model`, `runtime`, `durationSec` (an integer) and `dir`. The fields the
  canon does not carry (`credits`, `rub`, `tokensIn`, `tokensOut`, `cacheRead`,
  `sessionId`, `fallback`) are dropped on purpose: no consumer of this chain
  shows them, and a second full vocabulary would drift from `role-invocations`.

`caller` is carried **exactly as recorded** and never translated. Its one
vocabulary is `owner | conductor | unknown | agent:<name>` (`sif-writer` R1.4);
`views/sessions.caller_of` renders a different field as `<agent> (role call)`
for the human session row, and normalizing through it would write that string in
place of `agent:<name>`. A value outside the vocabulary is kept as the fact of
the line, never rewritten.

The reader never recovers a repository: `dir` and `spec` leave raw, because the
repository is restored by the collector (`sif-block`), which can read `repos`.
Deriving it here would take the directory above `.opencode` - a worktree name
for a dispatch - instead of the repository.

Read-only by construction: the file is opened through `SourceCache`, which reads
and never writes.
"""
from __future__ import annotations

import json

from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.util.numbers import as_num

# The file the producer writes, beside the ledger (`orca-orch.ps1`, `Write-RoleCall`).
ROLE_CALLS_FILE = "harness-role-calls.jsonl"


def fingerprint(path):
    """`(mtime_ns, size)` of the role-calls file, or None when it is absent."""
    return file_fingerprint(path)


def unreadable_problem(lineno, detail, path=""):
    """One `role-calls-row-<n>` problem: a line that did not parse."""
    return Problem(code="role-calls-row-%d" % lineno, source=path, detail=detail)


def _as_int(value):
    """A whole number, rounded the way the writer rounds it; None when absent."""
    number = as_num(value)
    return None if number is None else int(round(number))


def _spec_name(spec):
    """The directory above a `tasks.md`, or None when `spec` is not that path.

    `specName` is the only thing derived from `spec`; a directory or an
    unparsable value yields None and the row is still read (R1.4).
    """
    if not isinstance(spec, str):
        return None
    text = spec.strip()
    if not text:
        return None
    parts = [part for part in text.replace("\\", "/").split("/") if part]
    if len(parts) < 2 or parts[-1].lower() != "tasks.md":
        return None
    return parts[-2]


def _normalized(row):
    """One record in the canon `sif-writer` R1.1 names, plus `specName`.

    `gaps` belongs to `converge` only: a `kind: "spec"` row (or any row that does
    not carry it) answers `gaps: null`. An unknown `kind` is read as-is - the
    reader owns no vocabulary of kinds and does not drop a future one (R3.1).
    """
    kind = row.get("kind")
    spec = row.get("spec")
    gaps = None if kind == "spec" else _as_int(row.get("gaps"))
    return {
        "at": row.get("at"),
        "kind": kind,
        "role": row.get("role"),
        "caller": row.get("caller"),
        "spec": spec,
        "specName": _spec_name(spec),
        "verdict": row.get("verdict"),
        "gaps": gaps,
        "status": row.get("status"),
        "exit": _as_int(row.get("exit")),
        "model": row.get("model"),
        "runtime": row.get("runtime"),
        "durationSec": _as_int(row.get("durationSec")),
        "dir": row.get("dir"),
    }


def load_role_calls(cache, path):
    """`(rows, problems)` for one role-calls file: bad line tolerated, absent empty."""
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
                lineno, "role-calls row %d: unreadable (%s)" % (lineno, exc.msg), path))
            continue
        if not isinstance(value, dict):
            problems.append(unreadable_problem(
                lineno, "role-calls row %d: expected a JSON object" % lineno, path))
            continue
        rows.append(_normalized(value))
    return rows, problems


def read_role_calls(cache, path):
    """`SourceResult` over `load_role_calls`: `{"rows", "warnings"}`, `present` set.

    `present` is False for a missing file (the empty-state rule every source
    follows) and True otherwise; a file that is there but has a broken line is
    `present=True` with an `unreadable` problem, so the page keeps rendering.
    """
    rows, problems = load_role_calls(cache, path)
    return SourceResult(data={"rows": rows, "warnings": [p.render() for p in problems]},
                        problems=problems, present=cache.stat(path) is not None)


__all__ = ["ROLE_CALLS_FILE", "fingerprint", "load_role_calls", "read_role_calls"]
