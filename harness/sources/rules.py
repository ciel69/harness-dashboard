"""The rules source: `harness-rules.jsonl`, one rule per line.

Moved verbatim from `_legacy/serve_core.py` (W2) except for the return type
(`SourceResult`) and the problems (`Problem`, rendered as `rule 2: missing id`).
`costPerTaskMin` and `kind` are derived here, as they always were: the writer
stores the raw row, the board needs the reading.
"""
from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.cache import DataError
from harness.util.numbers import as_num

RULES_FILE = "harness-rules.jsonl"
RULES_REQUIRED = ("id", "status", "metric", "text")
RULE_STATUSES = ("legacy", "proposed", "active", "reverted")


def rule_problem(index, detail, path=""):
    """One `rule-row-<n>` problem for the rule at `index` (1-based)."""
    return Problem(code="rule-row-%d" % index, source=path, detail=detail)


def fingerprint(path):
    """`(mtime_ns, size)` of the rules file, or None when it is absent."""
    return file_fingerprint(path)


def load_rules(cache, path, strict=False, outcome_of=None):
    """The rules, one per line; `outcome_of` names the metric reader.

    `harness.domain.violations.outcome_of` is handed in for the same reason the
    ledger's rule reader is (requirement 2.1): the derived `kind` of a rule comes
    from it, and the carrier passes the very function it always imported.
    """
    raw = cache.read_jsonl(path)
    if raw is None:
        if strict:
            raise DataError("missing rules file: %s" % path)
        return SourceResult(data=[], problems=[], present=False)
    rules, problems = [], []
    for index, row in enumerate(raw, 1):
        missing = [name for name in RULES_REQUIRED if not str(row.get(name) or "").strip()]
        if missing:
            problems.append(rule_problem(
                index, "rule %d: missing %s" % (index, ", ".join(missing)), path))
        status = row.get("status")
        if status and status not in RULE_STATUSES:
            problems.append(rule_problem(
                index, "rule %d: unknown status %r" % (index, status), path))
        thresholds = row.get("thresholds")
        if thresholds is not None and not isinstance(thresholds, dict):
            problems.append(rule_problem(
                index, "rule %d: thresholds is not an object" % index, path))
        normalized = dict(row)
        normalized["thresholds"] = thresholds if isinstance(thresholds, dict) else {}
        normalized["costPerTaskMin"] = as_num(row.get("cost_per_task_min"))
        normalized["kind"] = outcome_of(row.get("metric"))
        rules.append(normalized)
    if problems and strict:
        raise DataError("%s:\n  %s" % (path, "\n  ".join(p.render() for p in problems[:10])))
    return SourceResult(data=rules, problems=problems, present=True)
