"""`views/spec_budget.py` - `summary.specBudget`: the full price of one spec.

`.opencode/specs/spec-budget/design.md` («Сервер», «Правила», «Data Models») is
the contract and this module is the whole of it. The section answers one
question - what a spec cost in total, split into the three disjoint pieces that
paid for it - and it names the one trap it may never fall into:

**the three parts are disjoint session sets.** The task half is the ledger's
provider billing (`costRub`); the credits half is the same rows' Kiro *estimate*
(`creditsEstimate.rub`) - a parallel valuation, never an addition to `costRub`,
because Kiro never passes through the provider; the conductor half comes from
the spec-run record. The producer's window search is bounded by the repository
root and excludes the task worktree paths (`orca-orch.ps1 spec-run -Done`), so a
session is billed to exactly one of the three. This module does not re-check the
sets - it takes the record as the producer measured it - but it keeps the two
halves of the task side apart so nothing here can add the estimate to the bill.

Rules, verbatim from the design:

* `tasksRub` = the sum of `costRub` over the spec's priced ledger rows;
* `tasksCreditsRub` = the sum of `creditsEstimate.rub` over the same rows - a
  parallel Kiro estimate, **never** an addition to `tasksRub`;
* `conductorRub` from the run record, `null` for `unmarked`/`unknown`
  (`runningSince` while the marker is still open);
* `provenance` = `{"tasks": "ledger", "credits": "estimate", "conductor": ...}`,
  where the conductor's provenance is `"spec-run"`, `"unmarked"` or `"unknown"`;
* `gates` = the count of the spec's `gates` rows inside the run window, `null`
  without a marker;
* `totalRub` = the sum of the three only when all three are known, else the sum
  of what is known with a warning;
* `perMergeRub` = `totalRub / merged`, `null` when nothing was merged.

No file is opened here: the ledger's rows arrive on the `Snapshot`, the run
records in the block's `specRuns` read, and the repositories' `gates` in the
block's `specs` read (the `summary.specsOnDisk` block's own scan carries each
task's `gates` rows) - `harness.sources` never enters `views/` (requirement 2.7).
"""
from __future__ import annotations

import re

from harness.util.numbers import as_num, round2
from harness.util.timeutil import parse_ts

# The provenances the section prints, one per part (`provenance`).
PROVENANCE_TASKS = "ledger"
PROVENANCE_CREDITS = "estimate"
PROVENANCE_CONDUCTOR_RUN = "spec-run"

# The conductor statuses a record may carry. `ok`/`done` are a closed marker with
# a measured conductor; `unknown` measured nothing; a missing marker is
# `unmarked`. `running` is an open marker (`finishedAt` null).
STATUS_OK = "ok"
STATUS_UNKNOWN = "unknown"
STATUS_UNMARKED = "unmarked"
STATUS_RUNNING = "running"

# The warning the total carries when one of its parts is unknown: a `totalRub`
# cut short is still printed, and the list says which piece is missing.
WARNING_UNMARKED = "spec-unmarked"
WARNING_CONDUCTOR_UNKNOWN = "conductor-unknown"


def build_spec_budget(rows, spec_runs):
    """The `summary.specBudget` section: `{items, totals, warnings}`.

    `rows` is the ledger's rows (the `Snapshot`); `spec_runs` is the block's
    `specRuns` read (`{"runs", "warnings"}` or a bare list of records).

    A spec that has ledger rows is one `items[]` row; a spec that has a run
    record but no ledger row is one too (its task half is zero, not missing).
    The rows are grouped by `(repo, spec name)` - the same join `summary.specs`
    uses - so an absolute `...\\specs\\<name>\\tasks.md` and a bare `<name>` meet.
    """
    runs = _records(spec_runs)
    task_groups = _task_groups(rows)
    run_groups = _run_groups(runs)
    keys = _ordered_keys(task_groups, run_groups)
    items = [_item(key, task_groups.get(key) or [], run_groups.get(key))
             for key in keys]
    warnings = _warnings(items)
    return {"items": items, "totals": _totals(items), "warnings": warnings}


# -- the records ---------------------------------------------------------- #


def _records(spec_runs):
    """The run records of a `specRuns` read: a `{"runs"}` dict or a bare list."""
    if spec_runs is None:
        return []
    if isinstance(spec_runs, dict):
        return list(spec_runs.get("runs") or ())
    return list(spec_runs)


def _run_groups(runs):
    """`(repo, spec-name) -> [record, ...]`, oldest first.

    A spec may have several completed runs (each its own window); the section
    attributes them all to the spec, but only an **open** marker changes the
    conductor's meaning - so the last completed record and any open one are
    what `_conductor_of` reads.
    """
    groups = {}
    for record in runs:
        if not isinstance(record, dict):
            continue
        key = _spec_identity(record.get("repo"), record.get("spec"))
        if key[1] == "":
            continue
        groups.setdefault(key, []).append(record)
    for records in groups.values():
        records.sort(key=_record_sort_key)
    return groups


def _record_sort_key(record):
    """The order two runs of one spec are read in: by start, then by status rank."""
    return (str(record.get("startedAtParsed") or record.get("startedAt") or ""),
            _status_rank(record))


def _status_rank(record):
    """An open marker sorts after every closed one: it is the current run."""
    return 1 if _is_open(record) else 0


def _is_open(record):
    """True when a record is an open marker: `status="running"` or no finish."""
    status = str(record.get("status") or "").strip().lower()
    if status == STATUS_RUNNING:
        return True
    return parse_ts(record.get("finishedAt")) is None and status not in ("done", "closed")


# -- the task side -------------------------------------------------------- #


def _task_groups(rows):
    """`(repo, spec-name) -> [ledger row, ...]` over the ledger's priced rows."""
    groups = {}
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        key = _spec_identity(row.get("repo"), row.get("spec"))
        if key[1] == "":
            continue
        groups.setdefault(key, []).append(row)
    return groups


def _spec_identity(repo, spec):
    """`(repo lower, spec name)` - the join key matching a path against a name.

    The ledger stores a spec as a path (`...\\specs\\<name>\\tasks.md`), the run
    record as a directory name (`<name>`), and the same spec may be spelled with
    any separator or case: both go through `spec_join_name` so a path and a name
    land on the same row instead of a row apiece.
    """
    return ((repo or "").strip().lower(), spec_join_name(spec).lower())


def spec_join_name(spec):
    """A spec path or name reduced to its name (matching `views/projects`).

    `E:\\...\\specs\\v3-x\\tasks.md` and `.opencode/specs/v3-x/tasks.md` both yield
    `v3-x`; a bare name stays itself. Case is kept (the identity lowers it).
    """
    if spec is None:
        return ""
    text = str(spec).strip().rstrip("/\\")
    if not text:
        return ""
    parts = [part for part in re.split(r"[\\/]+", text) if part and part != "."]
    if not parts:
        return ""
    if parts[-1].endswith(".md") and len(parts) > 1:
        return parts[-2]
    return parts[-1]


def _tasks_of(task_rows):
    """`(tasksRub, tasksCreditsRub, merged)` for one spec's ledger rows."""
    tasks_rub = 0.0
    has_tasks = False
    credits_rub = 0.0
    has_credits = False
    merged = 0
    for row in task_rows:
        cost = as_num(row.get("costRub"))
        if cost is not None:
            tasks_rub += cost
            has_tasks = True
        estimate = row.get("creditsEstimate")
        if isinstance(estimate, dict):
            rub = as_num(estimate.get("rub"))
            if rub is not None:
                credits_rub += rub
                has_credits = True
        if str(row.get("outcome") or "").strip().lower() == "merged":
            merged += 1
    return (round2(tasks_rub) if has_tasks else 0.0,
            round2(credits_rub) if has_credits else 0.0,
            merged)


# -- the conductor side --------------------------------------------------- #


def _conductor_of(records):
    """`(conductorRub, conductorStatus, runningSince, provenanceWord)` for a spec.

    An open marker answers `runningSince` and a `null` conductor: the run has no
    measured total yet. A closed marker with `conductorStatus="ok"` (or a
    numeric `conductorRub`) answers its rubles. A record that measured nothing -
    `conductorStatus="unknown"`, or a `null` ruble with a finish - is `unknown`.
    A spec with no record at all is `unmarked`.
    """
    if not records:
        return None, STATUS_UNMARKED, None, STATUS_UNMARKED
    latest = records[-1]
    if _is_open(latest):
        started = latest.get("startedAt")
        return None, STATUS_RUNNING, _stamp(started), PROVENANCE_CONDUCTOR_RUN
    status = str(latest.get("conductorStatus") or "").strip().lower()
    conductor = as_num(latest.get("conductorRub"))
    if conductor is not None and status not in (STATUS_UNKNOWN, STATUS_UNMARKED):
        return round2(conductor), STATUS_OK, None, PROVENANCE_CONDUCTOR_RUN
    if status == STATUS_UNMARKED:
        # An explicit "the marker did not measure the conductor": no figure.
        return None, STATUS_UNMARKED, None, STATUS_UNMARKED
    # No figure and not an explicit `unmarked`: the conductor was not measured.
    return None, STATUS_UNKNOWN, None, STATUS_UNKNOWN


def _stamp(value):
    """The ISO shape a `runningSince` is printed in (the row's own start)."""
    parsed = parse_ts(value)
    return parsed.isoformat().replace("+00:00", "Z") if parsed else None


def as_int(value):
    """An integer value or `None`: a gate count, never a fractional number."""
    number = as_num(value)
    return None if number is None else int(number)


def _gates_of(records):
    """The gate count inside the run window, `null` without a marker.

    The producer counts the spec's gates inside `[startedAt, finishedAt]` at
    `-Done` and writes the number on the record (`spec-run.ps1`: "Gates inside
    the run window: without the marker there is no window, so the count stays
    null"), so the section reads that figure rather than re-walking the state
    file: one owner for the window, and a gate added after the run does not
    retroactively change a closed row's count.
    """
    if not records:
        return None
    marker = _window_record(records)
    if marker is None:
        return None
    return as_int(marker.get("gates"))


def _window_record(records):
    """The record whose window gates are counted against: the latest closed one."""
    closed = [record for record in records if not _is_open(record)]
    if closed:
        return closed[-1]
    return records[-1] if records else None


# -- the row -------------------------------------------------------------- #


def _ordered_keys(task_groups, run_groups):
    """Every spec key, a spec with a run record first, then by repo and name."""
    keys = set(task_groups) | set(run_groups)
    return sorted(keys, key=lambda key: (key[0], key[1]))


def _item(key, task_rows, records):
    """One `items[]` row: the three parts, the total and the provenance."""
    tasks_rub, tasks_credits_rub, merged = _tasks_of(task_rows)
    conductor_rub, conductor_status, running_since, conductor_prov = _conductor_of(records)
    gates = _gates_of(records or [])
    total, complete = _total(tasks_rub, tasks_credits_rub, conductor_rub)
    return {
        "repo": _repo_of(key, task_rows, records),
        "spec": _name_of(key, task_rows, records),
        "tasksRub": tasks_rub,
        "tasksCreditsRub": tasks_credits_rub,
        "conductorRub": conductor_rub,
        "totalRub": total,
        # A total cut short by an unknown conductor is still printed; the flag
        # beside it says the sum is missing a piece (the client prints the `≈`).
        "totalComplete": complete,
        "merged": merged,
        "perMergeRub": round2(total / merged) if merged and total is not None else None,
        "conductorStatus": conductor_status,
        "runningSince": running_since,
        "gates": gates,
        "provenance": {
            "tasks": PROVENANCE_TASKS,
            "credits": PROVENANCE_CREDITS,
            "conductor": conductor_prov,
        },
    }


def _total(tasks_rub, tasks_credits_rub, conductor_rub):
    """`(totalRub, complete)`: the sum of the three, or of what is known.

    All three known -> the full sum, `complete=True`. The conductor unknown
    (`null`) -> the sum of the two task halves, `complete=False`: a total cut
    short is printed and the section's `warnings` names the missing piece.
    """
    parts = [tasks_rub, tasks_credits_rub, conductor_rub]
    known = [value for value in parts if value is not None]
    total = round2(sum(known)) if known else None
    return total, all(value is not None for value in parts)


def _repo_of(key, task_rows, records):
    """The repository's original spelling: from a row if there is one, else the record."""
    for row in task_rows:
        repo = str(row.get("repo") or "").strip()
        if repo:
            return repo
    for record in records or ():
        repo = str(record.get("repo") or "").strip()
        if repo:
            return repo
    return key[0]


def _name_of(key, task_rows, records):
    """The spec name as written: a task row's own spelling, else the record's."""
    for row in task_rows:
        name = spec_join_name(row.get("spec"))
        if name:
            return name
    for record in records or ():
        name = spec_join_name(record.get("spec"))
        if name:
            return name
    return key[1]


# -- the section totals --------------------------------------------------- #


def _totals(items):
    """`totals` of the section: the three parts summed, `null` when nothing is known."""
    tasks_rub = sum(item["tasksRub"] for item in items)
    tasks_credits_rub = sum(item["tasksCreditsRub"] for item in items)
    conductor_values = [item["conductorRub"] for item in items
                        if item["conductorRub"] is not None]
    conductor_rub = round2(sum(conductor_values)) if conductor_values else None
    total = sum(item["totalRub"] for item in items if item["totalRub"] is not None)
    return {
        "tasksRub": round2(tasks_rub),
        "tasksCreditsRub": round2(tasks_credits_rub),
        "conductorRub": conductor_rub,
        "totalRub": round2(total) if items else None,
    }


def _warnings(items):
    """The section's own warnings: which specs a total could not be completed for."""
    warnings = []
    if any(item["conductorStatus"] == STATUS_UNMARKED for item in items):
        warnings.append(WARNING_UNMARKED)
    if any(item["conductorStatus"] == STATUS_UNKNOWN for item in items):
        warnings.append(WARNING_CONDUCTOR_UNKNOWN)
    return warnings
