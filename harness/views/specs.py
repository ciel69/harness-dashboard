"""`views/specs.py` - `summary.specsOnDisk`: the disk scan joined with the ledger.

The scan keeps a spec as a directory and a row keeps it as a path, so the join
normalises both through `_spec_key`, the same key the claim join uses. W3b1
moves `build_specs_on_disk` verbatim and adds `build_specs_on_disk_block`:
the scanned items, the ledger rows and the join key all come off the
`Snapshot`, and only the clock and the problem strings stay explicit because
they describe the request rather than the read.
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

