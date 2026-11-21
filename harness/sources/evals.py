"""The evals source: `evals.jsonl` from the harness lab, one run per line.

Moved verbatim from `_legacy/serve_core.py` (W2) except for the return type
(`SourceResult`) and the problems (`Problem`). The file is documented as
optional: a missing one is `present=False`, an empty list and no problem - the
loop starts with an empty matrix, and `summary` renders that as such.
"""
import os

from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.cache import DataError
from harness.util.numbers import as_num
from harness.util.timeutil import parse_ts

EVALS_REQUIRED = ("run", "task", "result", "at")
EVAL_RESULTS = ("pass", "fail")


def eval_problem(index, detail, path=""):
    """One `eval-row-<n>` problem for the eval run at `index` (1-based)."""
    return Problem(code="eval-row-%d" % index, source=path, detail=detail)


def fingerprint(path):
    """`(mtime_ns, size)` of the evals file, or None when it is absent."""
    return file_fingerprint(path)


def load_evals(cache, path, strict=False):
    if not os.path.exists(path):
        # Documented as optional: the loop starts with an empty matrix.
        return SourceResult(data=[], problems=[], present=False)
    raw = cache.read_jsonl(path)
    rows, problems = [], []
    for index, row in enumerate(raw or [], 1):
        missing = [name for name in EVALS_REQUIRED if not str(row.get(name) or "").strip()]
        if missing:
            problems.append(eval_problem(
                index, "eval row %d: missing %s" % (index, ", ".join(missing)), path))
        result = row.get("result")
        if result and result not in EVAL_RESULTS:
            problems.append(eval_problem(
                index, "eval row %d: unknown result %r" % (index, result), path))
        normalized = dict(row)
        normalized["minutes"] = as_num(row.get("minutes"))
        normalized["credits"] = as_num(row.get("credits"))
        normalized["gateRounds"] = as_num(row.get("gateRounds"))
        stamp = parse_ts(row.get("at"))
        normalized["atParsed"] = stamp.isoformat() if stamp else None
        rows.append(normalized)
    if problems and strict:
        raise DataError("%s:\n  %s" % (path, "\n  ".join(p.render() for p in problems[:10])))
    return SourceResult(data=rows, problems=problems, present=True)
