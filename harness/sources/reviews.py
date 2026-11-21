"""The reviews source: `<state-dir>/harness-reviews/*.json` plus its markdown twin.

Moved verbatim from `_legacy/serve_core.py` (W2) except for the return type
(`SourceResult`) and the problems (`Problem`):

* a missing directory is `present=False` and no problem - a harness that never
  produced a review still gets a working dashboard;
* a JSON file that is not an object is `harness-review-<date>: expected a JSON
  object`;
* a file without `date`/`history`/`decide` is `harness-review-<date>: missing
  decide` and still lands on the board with its defaults filled in.

The markdown twin is read when it is there: `parse_review_md` pulls the
`History:` line and the `Next actions`/`Legacy` lists out of it, and a review
without a companion markdown simply carries `markdown=None`.
"""
import os
import re

from harness.sources.base import Problem, SourceResult, directory_fingerprint
from harness.sources.cache import DataError

REVIEWS_DIR = "harness-reviews"


def review_problem(name, detail, directory=""):
    """One `review-<file>` problem: the code names the file, the detail the fault."""
    return Problem(code="review-%s" % name, source=os.path.join(directory, name),
                   detail=detail)


def fingerprint(directory):
    """Per-file `(mtime_ns, size)` of the reviews directory, or None when absent."""
    return directory_fingerprint(directory)


def parse_review_md(text):
    """Pull the 'Next actions' and legacy lines out of the companion markdown."""
    result = {"historyLine": None, "nextActions": [], "legacyNotes": [], "sections": {}}
    if not text:
        return None
    section = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if line.startswith("History:"):
            result["historyLine"] = line[len("History:"):].strip()
            continue
        if line.startswith("## "):
            section = line[3:].strip().lower()
            result["sections"][section] = []
            continue
        if section == "next actions" and line.strip():
            item = re.sub(r"^\d+[.)]\s*", "", line.strip())
            result["nextActions"].append(item)
        elif section and section.startswith("legacy") and line.strip().startswith("- "):
            result["legacyNotes"].append(line.strip()[2:])
    return result


def load_reviews(cache, directory, strict=False):
    if not os.path.isdir(directory):
        # A harness that never produced a review still gets a working dashboard:
        # the Review view explains how to generate one.
        return SourceResult(data=[], problems=[], present=False)
    names = sorted(
        name for name in os.listdir(directory)
        if name.startswith("harness-review-") and name.endswith(".json")
    )
    reviews, problems = [], []
    for name in names:
        path = os.path.join(directory, name)
        data = cache.read_json(path)
        if not isinstance(data, dict):
            problems.append(review_problem(name, "%s: expected a JSON object" % name, directory))
            continue
        missing = [key for key in ("date", "history", "decide") if key not in data]
        if missing:
            problems.append(review_problem(
                name, "%s: missing %s" % (name, ", ".join(missing)), directory))
        review = {
            "file": name,
            "date": str(data.get("date") or ""),
            "history": data.get("history") if isinstance(data.get("history"), dict) else {},
            "propose": data.get("propose") if isinstance(data.get("propose"), list) else [],
            "decide": data.get("decide") if isinstance(data.get("decide"), list) else [],
            "revert": data.get("revert") if isinstance(data.get("revert"), list) else [],
            "regressions": data.get("regressions") if isinstance(data.get("regressions"), list) else [],
            "evals": data.get("evals") if isinstance(data.get("evals"), dict) else {},
            "markdown": None,
        }
        md_path = os.path.join(directory, name[:-5] + ".md")
        md_text = cache.read_text(md_path)
        if md_text:
            review["markdown"] = {"file": os.path.basename(md_path), "text": md_text}
            review["parsed"] = parse_review_md(md_text)
        reviews.append(review)
    reviews.sort(key=lambda item: item["date"])
    if problems and strict:
        raise DataError("%s:\n  %s" % (directory, "\n  ".join(p.render() for p in problems[:10])))
    return SourceResult(data=reviews, problems=problems, present=True)
