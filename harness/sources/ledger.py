"""The ledger source: `harness-ledger.jsonl`, one task row per line.

Moved verbatim from `_legacy/serve_core.py` (W2) except for the two edits
requirement 4.2 allows: the return value is a `SourceResult` instead of a
`(data, problems)` tuple, and each problem is a `Problem` whose `render()` is
the string the client saw before (`ledger row 3: missing task`).

A missing file is `present=False` with an empty list and no problem - the
producer has not run yet. In `strict` mode (the selftest and the CLI) it is a
`DataError` instead, which is how `--selftest` exits non-zero on a missing
ledger rather than printing a quiet zero.
"""
from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.cache import DataError
from harness.util.numbers import as_num
from harness.util.timeutil import parse_ts

LEDGER_FILE = "harness-ledger.jsonl"
LEDGER_REQUIRED = ("key", "repo", "task", "outcome", "createdAt")
LEDGER_NUMERIC = (
    "attempts", "continuations", "workFailed", "workWithExit", "gateRounds",
    "fixRounds", "deepGates", "minutesToFirstGate", "minutesTotal",
    "workMinutesSum", "workMinutesMax", "credits", "creditsWork",
    "creditsGate", "creditCap",
    # Rubles and tokens travel separately from Kiro credits: they are a
    # different unit and are never added together.
    "tokensIn", "tokensOut", "cacheRead",
    "costRub", "costReported", "costWorkRub", "costGateRoutineRub",
    "costGateDeepRub", "costPriced", "costUnpriced", "costForeign", "costUnfiltered",
)
LEDGER_BOOL = ("tzUnknown", "overCap")
OUTCOMES = ("merged", "closed", "active", "open")


def as_bool(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return None


def row_problem(index, detail, path=""):
    """One `ledger-row-<n>` problem: the code is the row, the detail the sentence."""
    return Problem(code="ledger-row-%d" % index, source=path, detail=detail)


def fingerprint(path):
    """`(mtime_ns, size)` of the ledger file, or None when it is absent."""
    return file_fingerprint(path)


def load_ledger(cache, path, strict=False, violations_of=None):
    """Rows of the ledger, one per line, normalized and checked.

    `violations_of` is `harness.domain.violations.row_violations`: a source may
    import `harness.util` and `harness.domain.models` only (requirement 2.1), so the
    rule reader is handed in. The carrier passes its own imported copy, which is why
    every row keeps the very `violationKinds` list it always had.
    """
    raw = cache.read_jsonl(path)
    if raw is None:
        if strict:
            raise DataError("missing ledger file: %s" % path)
        return SourceResult(data=[], problems=[], present=False)
    rows, problems = [], []
    for index, row in enumerate(raw, 1):
        missing = [name for name in LEDGER_REQUIRED if not str(row.get(name) or "").strip()]
        if missing:
            problems.append(row_problem(
                index, "ledger row %d: missing %s" % (index, ", ".join(missing)), path))
        for field in LEDGER_NUMERIC:
            value = row.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                continue
            if isinstance(value, bool) or as_num(value) is None:
                problems.append(row_problem(
                    index, "ledger row %d: %s is not numeric (%r)" % (index, field, value), path))
        outcome = row.get("outcome")
        if outcome and outcome not in OUTCOMES:
            problems.append(row_problem(
                index, "ledger row %d: unknown outcome %r" % (index, outcome), path))
        normalized = dict(row)
        for field in LEDGER_NUMERIC:
            normalized[field] = as_num(row.get(field))
        for field in LEDGER_BOOL:
            normalized[field] = as_bool(row.get(field))
        normalized["createdAtParsed"] = None
        stamp = parse_ts(row.get("createdAt"))
        if stamp is None:
            problems.append(row_problem(
                index, "ledger row %d: unparsable createdAt %r" % (index, row.get("createdAt")),
                path))
        else:
            normalized["createdAtParsed"] = stamp.isoformat()
        normalized["violationKinds"] = violations_of(normalized)
        rows.append(normalized)
    if problems and strict:
        raise DataError("%s:\n  %s" % (path, "\n  ".join(p.render() for p in problems[:10])))
    return SourceResult(data=rows, problems=problems, present=True)
