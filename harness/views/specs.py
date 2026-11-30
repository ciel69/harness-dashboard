"""`views/specs.py` - `summary.specsOnDisk`: the disk scan joined with the ledger.

The scan keeps a spec as a directory and a row keeps it as a path, so the join
normalises both through `_spec_key`, the same key the claim join uses. W3b1
moves `build_specs_on_disk` verbatim and adds `build_specs_on_disk_block`:
the scanned items, the ledger rows and the join key all come off the
`Snapshot`, and only the clock and the problem strings stay explicit because
they describe the request rather than the read.

The converge evidence (`_converge`, `_gap_count`) lives here too: it is view
shaped - one role-call row in, `(state, gaps, text)` out - and the collector
that asks it carries the 400-line budget of `tests/test_module_budget.py`, so
the helper belongs beside the other spec views instead of inside the block.
"""
from __future__ import annotations

import datetime as dt

from harness.views.state import SPEC_STALE_DAYS, _spec_key
from harness.util.timeutil import parse_ts


# `SPEC_STALE_DAYS` is the scan's own cut - the two modules share it so a plan
# can never be stale on the page and fresh in the scan.


def build_specs_on_disk(items, rows, warnings=None, now=None):
    """`summary.specsOnDisk`: the disk scan joined with the ledger by repository.

    The ledger keeps a spec as a path and a disk entry is a directory name, so
    the name goes through `spec_join_name`: the parent directory of
    `.../<name>/tasks.md`, a bare name as is. The join key is `(repo, name)`,
    the very normalisation `_spec_key` uses for the claim join, both parts
    lowercased and trimmed: a name may repeat across repositories, and a ledger
    row of one repository must never label the same-named spec of another.
    `dispatched` is "the ledger knows this spec in this repository"; a plan
    untouched for 30 days without a dispatch is marked stale.

    The `sif-block` fields (`hasRequirements`, `hasDesign`, `hasTasks`, `wave`,
    `openOptional`, `openRequired`) are proxied as the scan answered them and
    never recounted: the counts have one owner, `scan_spec_dir` (R4.1, R4.2). An
    item that does not carry one (a caller's hand-built entry) answers `None`,
    which is what "the scan did not say" means - never a second sum.
    """
    counts = {}
    for row in rows:
        key = _spec_key(row.get("repo"), row.get("spec"))
        if key[1]:
            counts[key] = counts.get(key, 0) + 1
    now = now or dt.datetime.now(dt.timezone.utc)
    out = []
    for item in items:
        key = _spec_key(item.get("repo"), item.get("spec") or item.get("path"))
        ledger_rows = counts.get(key, 0)
        dispatched = ledger_rows > 0
        moment = parse_ts(item["mtime"])
        stale = bool(moment and not dispatched
                     and now - moment > dt.timedelta(days=SPEC_STALE_DAYS))
        out.append({
            "repo": item["repo"],
            "spec": item["spec"],
            "path": item["path"],
            "mtime": item["mtime"],
            "mode": item["mode"],
            "total": item["total"],
            "open": item["open"],
            "inProgress": item["inProgress"],
            "done": item["done"],
            "optional": item["optional"],
            "openOptional": item.get("openOptional"),
            "openRequired": item.get("openRequired"),
            "hasRequirements": item.get("hasRequirements"),
            "hasDesign": item.get("hasDesign"),
            "hasTasks": item.get("hasTasks"),
            "wave": item.get("wave"),
            "ledgerRows": ledger_rows,
            "dispatched": dispatched,
            "stale": stale,
        })
    return {
        "items": out,
        "count": len(out),
        "undispatched": sum(1 for item in out if not item["dispatched"]),
        "stale": sum(1 for item in out if item["stale"]),
        "warnings": list(warnings or []),
    }


def build_specs_on_disk_block(snapshot, items, warnings, now):
    """`summary.specsOnDisk` for a `Snapshot`.

    `items` are the scanned specs already re-marked from the journal
    (`apply_journal_markers`), `warnings` the repo and spec scan problems and
    `now` the request clock - the three values the caller owns, because they
    describe this request and not the read. The ledger rows are the snapshot's.
    """
    return build_specs_on_disk(items or [], snapshot.ledger, warnings, now=now)


# -- the converge evidence: one verdict row as the stage it proves ---------- #

# `CONVERGED` proves the stage and `GAPS` carries its count; the writer records
# both beside the text (`harness/sources/role_calls.py` normalises the row).
CONVERGED = "CONVERGED"


def _converge(row):
    """`(state, gaps, text)` of the converge stage from its newest row (R2.5).

    The evidence is the pair the writer records, `verdict` beside `gaps`
    (`harness/sources/role_calls.py` normalises both): `verdict: "GAPS"` and
    `gaps: 2` answer two, `verdict: "CONVERGED"` and `gaps: 0` answer zero. The
    count is read off the `gaps` field, never out of the verdict text; only a
    pre-canon line, which carries the count inside the text (`"GAPS 2"`) and no
    `gaps` at all, is read as that text - the same fact in one shape older, and
    never a reason to answer "unknown".
    """
    if row is None:
        return "missing", None, None
    verdict = str(row.get("verdict") or "").strip() or None
    if str(row.get("status") or "").strip().lower() == "failed" or verdict is None:
        return "missing", None, verdict
    upper = verdict.upper()
    if upper == CONVERGED:
        return "proven", 0, verdict
    if upper.startswith("GAPS"):
        return "gaps", _gap_count(row, verdict), verdict
    return "gaps", None, verdict


def _gap_count(row, verdict):
    """`GAPS`'s `n`: the structured `gaps` field first, the verdict text after.

    `bool` first, because `True` is an `int` in Python and a stray flag must not
    turn into a count of one.
    """
    gaps = row.get("gaps")
    if isinstance(gaps, bool):
        gaps = None
    elif isinstance(gaps, float) and gaps.is_integer():
        gaps = int(gaps)
    if isinstance(gaps, int):
        return gaps
    parts = verdict.split()
    if len(parts) > 1:
        try:
            return int(parts[1])
        except ValueError:
            return None
    return None

