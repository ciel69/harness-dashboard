"""`views/spec_budget.py` - `summary.specBudget`: the full price of one spec.

`.opencode/specs/spec-budget/design.md` («Сервер», «Правила», «Data Models») is
the contract and this module is the whole of it. The section answers one
question - what a spec cost in total, split into the three disjoint pieces that
paid for it - and it names the one trap it may never fall into:

**the three parts are disjoint session sets.** A ledger row is either
provider-billed (`costRub`) or Kiro-credited (`creditsEstimate.rub`) - Kiro never
passes through the provider, so the two never describe the same work; the
conductor half comes from the spec-run records. The producer's window search is
bounded by the repository root and excludes the task worktree paths
(`orca-orch.ps1 spec-run -Done`), so a session is billed to exactly one of the
three. A row that carries **both** a measured `costRub` and a
`creditsEstimate.rub` is a producer defect: its credits are *not* added (the
estimate is a comparison figure) and the spec says so (`credits-also-measured`).

Rules, verbatim from the design:

* `tasksRub` = the sum of `costRub` over the spec's ledger rows;
* `tasksCreditsRub` = the sum of `creditsEstimate.rub` over the rows that carry
  **no** measured `costRub` (Kiro-billed work only) - never an addition to
  `tasksRub`; `null` when there is no such row (requirement 3.5);
* `conductorRub` from the run records, `null` for `unmarked`/`unknown`; the
  rubles of every `done` run add up, a `running` record sets `runningSince` and
  keeps the closed runs' money;
* `provenance` = `{"tasks": "ledger", "credits": "estimate", "conductor": ...}`,
  where the conductor's provenance is `"spec-run"`, `"unmarked"` or `"unknown"`;
* `gates` = the count of the spec's `gates` rows inside the run window, `null`
  without a marker;
* `totalRub` = the sum of the three only when all three are known, else the sum
  of what is known with a warning;
* `perMergeRub` = `totalRub / merged`, `null` (never `0`, never a partial
  quotient) when nothing was merged or a part is unknown, and
  `perMergeApprox=True` beside every number.

No file is opened here: the ledger's rows arrive on the `Snapshot`, the run
records in the block's `specRuns` read, and the repositories' `gates` in the
block's `specs` read (the `summary.specsOnDisk` block's own scan carries each
task's `gates` rows) - `harness.sources` never enters `views/` (requirement 2.7).
"""
from __future__ import annotations

import re

from harness.util.numbers import as_num, round2
from harness.util.timeutil import parse_ts

# The provenance word the conductor part carries when a run measured it.
PROVENANCE_CONDUCTOR_RUN = "spec-run"

STATUS_OK = "ok"
STATUS_UNKNOWN = "unknown"
STATUS_UNMARKED = "unmarked"
STATUS_RUNNING = "running"

# The warning the total carries when one of its parts is unknown, and the two
# row-level producer defects: a row priced twice, a merge without its stamp.
WARNING_UNMARKED = "spec-unmarked"
WARNING_CONDUCTOR_UNKNOWN = "conductor-unknown"
WARNING_CREDITS_MEASURED = "credits-also-measured"
WARNING_MERGE_STAMP = "merge-stamp-missing"


def build_spec_budget(rows, spec_runs):
    """The `summary.specBudget` section: `{items, totals, warnings}`.

    `rows` is the ledger's rows (the `Snapshot`); `spec_runs` is the `specRuns`
    read (`{"runs", "warnings"}` or a bare list). The rows are grouped by
    `(repo, spec name)` - the same join `summary.specs` uses - so an absolute
    `...\\specs\\<name>\\tasks.md` and a bare `<name>` meet.
    """
    runs = _records(spec_runs)
    task_groups = _groups_by_spec(rows or ())
    run_groups = _run_groups(runs)
    items = [_item(key, task_groups.get(key) or [], run_groups.get(key))
             for key in sorted(set(task_groups) | set(run_groups))]
    return {"items": items, "totals": _totals(items), "warnings": _warnings(items)}


def _records(spec_runs):
    """The run records of a `specRuns` read: a `{"runs"}` dict or a bare list."""
    if spec_runs is None:
        return []
    if isinstance(spec_runs, dict):
        return list(spec_runs.get("runs") or ())
    return list(spec_runs)


def _run_groups(runs):
    """`(repo, spec-name) -> [record, ...]` in **parsed** start order, open last.

    A spec may have several completed runs and one open marker: `_conductor_of`
    sums every closed run's rubles and reads the open marker for `runningSince`.
    The sort is on `parse_ts(startedAt)`, never the raw string - the producer
    writes seven fractional digits and a hand-written stamp six.
    """
    groups = _groups_by_spec(runs)
    for records in groups.values():
        records.sort(key=lambda record: (parse_ts(record.get("startedAt"))
                                        or parse_ts("1970-01-01T00:00:00Z"),
                                        1 if _is_open(record) else 0))
    return groups


def _groups_by_spec(values):
    """`[{repo, spec}] -> {(repo, spec-name): [row, ...]}`: the one join key."""
    groups = {}
    for value in values:
        if not isinstance(value, dict):
            continue
        key = ((value.get("repo") or "").strip().lower(),
               spec_join_name(value.get("spec")).lower())
        if key[1]:
            groups.setdefault(key, []).append(value)
    return groups


def spec_join_name(spec):
    """A spec path or name reduced to its name (matching `views/projects`).

    `E:\\...\\specs\\v3-x\\tasks.md` and `.opencode/specs/v3-x/tasks.md` both yield
    `v3-x`; a bare name stays itself. Case is kept (the identity lowers it).
    """
    if spec is None:
        return ""
    parts = [part for part in re.split(r"[\\/]+", str(spec).strip().rstrip("/\\"))
             if part and part != "."]
    if not parts:
        return ""
    return parts[-2] if parts[-1].endswith(".md") and len(parts) > 1 else parts[-1]


def _is_open(record):
    """True for an open marker: `status="running"`, or a finish that does not parse."""
    status = str(record.get("status") or "").strip().lower()
    return status == STATUS_RUNNING or (
        status not in ("done", "closed")
        and parse_ts(record.get("finishedAt")) is None)


def _probe_known(record):
    """True when a record's `conductorStatus` says it measured nothing."""
    return str(record.get("conductorStatus") or "").strip().lower() in (
        STATUS_UNKNOWN, STATUS_UNMARKED)


def has_merge_stamp(row):
    """True when a row carries the stamp its merge wrote (`mergedAt`/`mergeHead`)."""
    return bool(str(row.get("mergedAt") or "").strip()
                or str(row.get("mergeHead") or "").strip())


def _tasks_of(task_rows):
    """`(tasksRub, creditsRub, merged, both, unstamped)` for a spec's rows.

    A row is provider-billed or Kiro-credited, never both: `tasksCreditsRub`
    sums `creditsEstimate.rub` **only** over the rows with no measured
    `costRub`, and is `null` when no such row exists. A row with both is the
    producer defect counted in `both` - credits are never added to a bill.
    """
    cost = [as_num(row.get("costRub")) for row in task_rows]
    credit = [as_num(row["creditsEstimate"].get("rub"))
              if isinstance(row.get("creditsEstimate"), dict) else None
              for row in task_rows]
    kiro = [rub for rub, billed in zip(credit, cost)
            if billed is None and rub is not None]
    merged = [row for row in task_rows
              if str(row.get("outcome") or "").strip().lower() == "merged"]
    return (round2(sum(rub for rub in cost if rub is not None)),
            round2(sum(kiro)) if kiro else None,
            sum(1 for row in merged if has_merge_stamp(row)),
            sum(1 for rub, billed in zip(cost, credit)
                if rub is not None and billed is not None),
            sum(1 for row in merged if not has_merge_stamp(row)))


def _conductor_of(records):
    """`(conductorRub, conductorStatus, runningSince, provenance)` for a spec.

    The rubles of **every** closed run add up: a spec run twice paid twice, not
    only on its last run. An open record sets `runningSince` and keeps the
    closed runs' money - a running marker erases nothing. A run that explicitly
    measured nothing is `unknown` with `null`, never `0`; no record is
    `unmarked`.
    """
    if not records:
        return None, STATUS_UNMARKED, None, STATUS_UNMARKED
    closed = [record for record in records if not _is_open(record)]
    measured = [as_num(record.get("conductorRub")) for record in closed
                if not _probe_known(record)]
    measured = [value for value in measured if value is not None]
    if measured:
        answer = (round2(sum(measured)), STATUS_OK, PROVENANCE_CONDUCTOR_RUN)
    elif closed and all(str(record.get("conductorStatus") or "").strip().lower()
                        == STATUS_UNMARKED for record in closed):
        answer = (None, STATUS_UNMARKED, STATUS_UNMARKED)
    else:
        answer = (None, STATUS_UNKNOWN, STATUS_UNKNOWN)
    running = [record for record in records if _is_open(record)]
    if running:
        stamp = _stamp(running[0].get("startedAt"))
        return answer[0], STATUS_RUNNING, stamp, answer[2]
    return answer[0], answer[1], None, answer[2]


def _stamp(value):
    """The ISO shape a `runningSince` is printed in (the row's own start)."""
    parsed = parse_ts(value)
    return parsed.isoformat().replace("+00:00", "Z") if parsed else None


def as_int(value):
    """An integer value or `None`: a gate count, never a fractional number."""
    number = as_num(value)
    return None if number is None else int(number)


def _gates_of(records):
    """The gate count of the run window, `null` without a marker.

    The producer counts the gates inside `[startedAt, finishedAt]` at `-Done`
    and writes the number on the record, so the section reads that figure
    rather than re-walking the state file: a gate added later does not change a
    closed row's count.
    """
    closed = [record for record in records if not _is_open(record)]
    marker = closed[-1] if closed else (records[-1] if records else None)
    return None if marker is None else as_int(marker.get("gates"))


def _item(key, task_rows, records):
    """One `items[]` row: the three parts, the total and the provenance."""
    tasks_rub, credits_rub, merged, both, unstamped = _tasks_of(task_rows)
    conductor_rub, conductor_status, running_since, conductor_prov = _conductor_of(records)
    parts = (tasks_rub, credits_rub, conductor_rub)
    complete = all(value is not None for value in parts)
    total = round2(sum(value for value in parts if value is not None))
    per_merge = round2(total / merged) if merged and complete else None
    return {
        "repo": _repo_of(key, task_rows, records),
        "spec": _name_of(key, task_rows, records),
        "tasksRub": tasks_rub,
        "tasksCreditsRub": credits_rub,
        "conductorRub": conductor_rub,
        # A total cut short by an unknown part is still printed; the flag says
        # the sum is missing a piece (the client prints the `≈`).
        "totalRub": total,
        "totalComplete": complete,
        "merged": merged,
        "perMergeRub": per_merge,
        # Never `0` and never a partial quotient: no figure, no estimate flag.
        "perMergeApprox": per_merge is not None,
        "conductorStatus": conductor_status,
        "runningSince": running_since,
        "gates": _gates_of(records or []),
        # The specs whose rows raised a warning, so a warning names its spec.
        "creditsAlsoMeasured": both,
        "mergedUnstamped": unstamped,
        "provenance": {"tasks": "ledger", "credits": "estimate",
                       "conductor": conductor_prov},
    }


def _repo_of(key, task_rows, records):
    """The repository's original spelling: from a row if there is one, else the record."""
    return next((str(src.get("repo")).strip() for src in list(task_rows) + list(records or ())
                 if str(src.get("repo") or "").strip()), key[0])


def _name_of(key, task_rows, records):
    """The spec name as written: a task row's own spelling, else the record's."""
    return next((spec_join_name(src.get("spec"))
                 for src in list(task_rows) + list(records or ())
                 if spec_join_name(src.get("spec"))), key[1])


def _totals(items):
    """`totals` of the section: the three parts summed, `null` when nothing is known."""
    conductor = [item["conductorRub"] for item in items if item["conductorRub"] is not None]
    credits = [item["tasksCreditsRub"] for item in items
               if item["tasksCreditsRub"] is not None]
    total = [item["totalRub"] for item in items if item["totalRub"] is not None]
    return {
        "tasksRub": round2(sum(item["tasksRub"] for item in items)),
        # Requirement 3.5: no credits is `null`, never `0`.
        "tasksCreditsRub": round2(sum(credits)) if credits else None,
        "conductorRub": round2(sum(conductor)) if conductor else None,
        "totalRub": round2(sum(total)) if items else None,
    }


def _warnings(items):
    """The section's own warnings: which specs a total could not be completed for."""
    flags = []
    if any(item["conductorStatus"] == STATUS_UNMARKED for item in items):
        flags.append(WARNING_UNMARKED)
    if any(item["conductorStatus"] == STATUS_UNKNOWN for item in items):
        flags.append(WARNING_CONDUCTOR_UNKNOWN)
    if any(item["creditsAlsoMeasured"] for item in items):
        flags.append(WARNING_CREDITS_MEASURED)
    if any(item["mergedUnstamped"] for item in items):
        flags.append(WARNING_MERGE_STAMP)
    return flags
