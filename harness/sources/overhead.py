"""The overhead source: `harness-overhead.jsonl`, the money paid outside a task.

Moved verbatim from `_legacy/serve_core.py` (W2) except for the return type
(`SourceResult`) and the problems (`Problem`, `overhead-row-<line>`).

The reader is stricter than the others on purpose: a row is skipped, not
repaired, when it is broken. A missing `kind` would be summed into the wrong
bucket, and a price that contradicts its own `priced` flag would turn "unknown"
into a number in one direction and hide a measurement in the other. A missing
file is an empty state, not a problem - the producer has simply not run yet.
"""
import json
import re

from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.cache import DataError
from harness.util.numbers import as_num

OVERHEAD_FILE = "harness-overhead.jsonl"
OVERHEAD_REQUIRED = ("key", "kind", "at")
OVERHEAD_KINDS = ("session", "residual", "kiro", "account")
OVERHEAD_HOT_RUB = 10.0
OVERHEAD_NUMERIC = (
    "costRub", "tokensIn", "tokensOut", "cacheRead",
    "providerTotalRub", "dispatchesRub", "requests",
    "credits", "turns", "balanceRub",
)
# Reasons that are not defects: the money is measured in the residual bucket,
# the unit is Kiro credits (never rubles), or the row is account metadata.
OVERHEAD_BY_DESIGN = ("covered-by-residual", "credits-are-not-rubles", "informational")


def as_bool(value):
    """`true`/`1`/`yes` (any case) is true; anything else that is not a bool is None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return None


def overhead_problem(lineno, detail, path=""):
    """One `overhead-row-<line>` problem for the line at `lineno`."""
    return Problem(code="overhead-row-%d" % lineno, source=path, detail=detail)


def fingerprint(path):
    """`(mtime_ns, size)` of the overhead file, or None when it is absent."""
    return file_fingerprint(path)


def load_overhead(cache, path, strict=False):
    """The overhead source: one JSON object per line, read-only.

    A missing file is an empty state, not a problem - the producer has simply
    not run yet. A broken line is a problem, never a crash: --selftest exits 1
    and names the line, the running server skips the row and keeps a warning.
    """
    text = cache.read_text(path)
    if text is None:
        return SourceResult(data=[], problems=[], present=False)
    rows, problems = [], []
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            value = json.loads(stripped)
        except json.JSONDecodeError as exc:
            problems.append(overhead_problem(lineno, "overhead row %d: %s" % (lineno, exc), path))
            continue
        if not isinstance(value, dict):
            problems.append(overhead_problem(
                lineno, "overhead row %d: expected a JSON object" % lineno, path))
            continue
        missing = [name for name in OVERHEAD_REQUIRED if not str(value.get(name) or "").strip()]
        if missing:
            problems.append(overhead_problem(
                lineno, "overhead row %d: missing %s" % (lineno, ", ".join(missing)), path))
            continue
        kind = value.get("kind")
        if kind not in OVERHEAD_KINDS:
            problems.append(overhead_problem(
                lineno, "overhead row %d: unknown kind %r" % (lineno, kind), path))
            continue
        row = dict(value)
        row["key"] = str(value.get("key")).strip()
        row["at"] = str(value.get("at")).strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["at"]):
            problems.append(overhead_problem(
                lineno, "overhead row %d: at is not YYYY-MM-DD (%r)" % (lineno, row["at"]), path))
            continue
        row["repo"] = str(value.get("repo") or "")
        row["priced"] = bool(as_bool(value.get("priced")))
        for field in OVERHEAD_NUMERIC:
            row[field] = as_num(value.get(field))
        reason = value.get("unpricedReason")
        row["unpricedReason"] = str(reason).strip() if reason not in (None, "") else None
        # A price that contradicts its own flag would turn "unknown" into a
        # number in one direction and hide a measurement in the other.
        if row["priced"] and row["costRub"] is None:
            problems.append(overhead_problem(
                lineno, "overhead row %d: priced=true without a cost" % lineno, path))
        if not row["priced"] and row["costRub"] is not None:
            problems.append(overhead_problem(
                lineno, "overhead row %d: priced=false with costRub %r" % (lineno, row["costRub"]),
                path))
        rows.append(row)
    if problems and strict:
        raise DataError("%s:\n  %s" % (path, "\n  ".join(p.render() for p in problems[:10])))
    return SourceResult(data=rows, problems=problems, present=True)
