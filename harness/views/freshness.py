"""`views/freshness.py` - `summary.freshness`: does the snapshot still describe Orca?

Two files and no thresholds: a snapshot older than the task state, or one with
fewer rows than there are tasks, is already behind. W3b1 moves `build_freshness`
verbatim, with the producer command it prints and `source_stamp`, and adds
`build_freshness_block(cache, paths, source)` for the assembly.

The block reads two files, so it needs a reader, and requirement 2.7 keeps
`harness.sources` out of `views/` except through `views/state.py`. That module
re-exports the three things this block actually needs - `DataError`, the
`SourceCache` every source is opened through, and `stamp_text`, the mtime shape
the payload prints - so this module names no source itself. The `stat` and
`read_jsonl` calls below are the cache's own methods, exactly what the carrier
handed `build_freshness`.
"""
from __future__ import annotations

import datetime as dt

from harness.views.state import DataError, SourceCache, stamp_text


def source_stamp(signature):
    """Cache signature -> the ISO mtime the payload carries, or None."""
    if not signature:
        return None
    return stamp_text(dt.datetime.fromtimestamp(signature[0] / 1e9, dt.timezone.utc))


# The producer of the ledger snapshot. `%USERPROFILE%` stays literal on purpose:
# the string is copied by the owner into a shell, not resolved by the server.
FRESHNESS_COMMAND = (
    "powershell -NoProfile -ExecutionPolicy Bypass -File "
    "%USERPROFILE%\\.config\\opencode\\scripts\\harness-ledger.ps1"
)


def build_freshness(cache, paths, source="files"):
    """`summary.freshness`: does the snapshot still describe the live Orca state?

    Two files and no thresholds: a snapshot older than the task state, or one
    with fewer rows than there are tasks, is already behind - a five-minute
    grace period is exactly the lie the owner complained about. Absent or
    unreadable data is `unknown`, never `fresh`: the numbers on the page would
    otherwise look as if they described today.

    `source` is the row source of the board, and it decides what this block
    claims. In `files` mode the snapshot *is* the lifecycle, so a lagging
    snapshot is stale and the command that rebuilds it is the fix. In `db` mode
    the journal owns the lifecycle and the snapshot is only the producer's
    money-and-history dump: `mode` says `history`, `usedFor` says
    `["money", "history"]`, and `stale` is always `false` - a snapshot that
    lagged cannot make a database-backed board stale. The real numbers
    (`ledgerAt`, `orcaAt`, `ledgerRows`, `orcaTasks`, `behind`, `warnings`) stay
    in place so nothing is hidden, and `command` stays the producer's command
    line, because the history is still worth refreshing.

    The client hides its warning line when `stale` is false
    (`renderFreshnessLine`), and that is intended here: a missing producer run
    now costs money accuracy only, never lifecycle truth.
    """
    db_mode = source == "db"
    ledger_stat = cache.stat(paths["ledger"])
    orca_stat = cache.stat(paths["orca"])
    warnings = []
    rows = None
    tasks = None
    if ledger_stat is not None:
        try:
            rows = cache.read_jsonl(paths["ledger"])
        except (OSError, UnicodeDecodeError, DataError):
            rows = None
        if rows is None:
            warnings.append("ledger-unreadable")
    else:
        warnings.append("ledger-missing")
    if orca_stat is not None:
        try:
            state = cache.read_json(paths["orca"])
        except (OSError, UnicodeDecodeError, DataError):
            state = None
        tasks = len(state.get("tasks") or {}) if isinstance(state, dict) else None
        if tasks is None:
            warnings.append("orca-unreadable")
    else:
        warnings.append("orca-missing")

    ledger_rows = len(rows or [])
    orca_tasks = tasks or 0
    known = rows is not None and tasks is not None
    lagging = True
    behind = None
    if known:
        behind = max(orca_tasks - ledger_rows, 0)
        lagging = ledger_stat[0] < orca_stat[0] or orca_tasks > ledger_rows
        if lagging and behind > 0:
            warnings.append("ledger-stale:%d" % behind)
    # The measured lag is what `warnings` reports in both modes; `stale` is the
    # claim about the board, and on the db path the snapshot cannot make one.
    stale = False if db_mode else lagging
    if known:
        status = "fresh" if db_mode else ("stale" if lagging else "fresh")
    else:
        status = "unknown"
    return {
        "status": status,
        # What the board runs on, and what the snapshot is still good for.
        "mode": "history" if db_mode else "lifecycle",
        "usedFor": ["money", "history"] if db_mode else ["lifecycle"],
        "ledgerAt": source_stamp(ledger_stat),
        "orcaAt": source_stamp(orca_stat),
        "ledgerRows": ledger_rows,
        "orcaTasks": orca_tasks,
        "behind": behind,
        "stale": stale,
        "command": FRESHNESS_COMMAND if lagging else None,
        "warnings": warnings,
    }


def build_freshness_block(cache, paths, source):
    """`summary.freshness` for one request: the `build_freshness` contract."""
    return build_freshness(cache, paths, source=source)

