"""The evals source: `evals.jsonl` from the harness lab, one run per line.

Moved verbatim from `_legacy/serve_core.py` (W2) except for the return type
(`SourceResult`) and the problems (`Problem`). The file is documented as
optional: a missing one is `present=False`, an empty list and no problem - the
loop starts with an empty matrix, and `summary` renders that as such.

W5a also moved the eval picker's task list here: `load_eval_tasks` reads the
lab's `tasks.json`, which is the same fixture the runs come from, and the CLI
reads it without touching the carrier. The task-id pattern it validates with
belongs to the runner, but `sources` may not import `app` (requirement 2.1), so
the pattern is spelled here: `harness/app/jobs.py` validates with this one, and
`tests/test_sources_evals.py` pins the two against each other.
"""
import json
import os
import re

from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.cache import DataError
from harness.util.numbers import as_num
from harness.util.timeutil import parse_ts

EVALS_REQUIRED = ("run", "task", "result", "at")
EVAL_RESULTS = ("pass", "fail")
# What the runner accepts as a task id: the one pattern `app/jobs.py` matches.
TASK_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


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


def load_eval_tasks(lab_dir):
    """Task ids the runner knows, for the picker. Missing file is not an error."""
    path = os.path.join(lab_dir, "tasks.json")
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return []
    tasks = data.get("tasks") if isinstance(data, dict) else data
    if not isinstance(tasks, list):
        return []
    out = []
    for item in tasks:
        if isinstance(item, dict):
            task_id = item.get("id") or item.get("task") or item.get("name")
        else:
            task_id = item
        if isinstance(task_id, str) and TASK_ID.match(task_id):
            out.append(task_id)
    return sorted(set(out))
