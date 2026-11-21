"""`views/projects.py` - `summary.projects`, and the spec table it is cut from.

`build_projects` turns the task rows into per-repository totals; it reads the
per-spec table for its `specs`/`specList` members, so `build_specs` вЂ” the table
`summary.specs` *is* вЂ” lives here too. W3b1 moves both bodies verbatim, with
`spec_name` and `OVERHEAD_PROJECT_FIELDS` as the two constants they read, and
adds one entry point, `build_projects_block(snapshot, overhead, credits)`.

`overhead` (the built block) and `credits` (the per-repo credit index) stay
explicit: both are derived, not stored, and the summary that derives them is the
one caller. Nothing here reads a source or a file: `Snapshot` is the input.
"""
from __future__ import annotations

import re

from harness.domain.money import row_is_priced
from harness.util.numbers import round2, round4
# The totals a project joins from the overhead block, and the money helpers the
# credit halves are cut with, come from the money module unchanged.
from harness.views.spend import _total_rub, credit_repo_index, credit_rows, \
    credit_split, cost_sum


def cost_sum(rows, field):
    """Sum of one money field over the priced rows, `None` when nothing is priced."""
    values = [row.get(field) for row in rows
              if row_is_priced(row) and row.get(field) is not None]
    return sum(values) if values else None


def spec_name(spec):
    """Turn a spec path into a stable, readable name.

    The ledger stores the same spec as `E:\\...\\specs\\v3-room-pressure\\tasks.md`,
    `e:/.../v3-room-pressure/tasks.md` and `.kiro/specs/v3-room-pressure/tasks.md`,
    so grouping must ignore separators, case and the file name.
    """
    if not spec:
        return "", ""
    parts = [part for part in re.split(r"[\\/]+", str(spec).strip()) if part and part != "."]
    if not parts:
        return "", ""
    if "." in parts[-1]:
        parts = parts[:-1]
    if not parts:
        return "", ""
    name = parts[-1]
    return name.lower(), name


def build_specs(rows, credits=None, pricing=None):
    """Per-spec totals. Rubles and tokens follow the same rules as everywhere:
    only priced rows carry a price, and coverage is reported next to the sum.

    `pricing` is the loaded price file: a spec takes the **task** half of the
    credits of its own rows, priced row by row with `rate_at`, so it never picks
    up overhead that no task of it paid for. `credits` is the per-repo credit
    index from `project_credit_index`, whose task half is the same number cut by
    repository - the owner test compares the two. Without a price file both stay
    `null` and `totalRub` falls back to the measured `costRub` alone.
    """
    rows = list(rows)
    credits = credits or {}
    groups = {}
    # A spec prices its own `credits` rows, not the repo's total: the per-repo
    # index is for projects, its task half would still mix two specs of one repo.
    per_spec = {}
    for row in rows:
        key, name = spec_name(row.get("spec"))
        bucket_key = f"{row.get('repo') or ''}/{key}"
        per_spec.setdefault(bucket_key, []).append(row)
        bucket = groups.get(bucket_key)
        if bucket is None:
            bucket = {
                "key": bucket_key,
                "name": name,
                "repo": row.get("repo") or "",
                "tasks": 0,
                "merged": 0,
                "priced": 0,
                "unpriced": 0,
                "pricedMerged": 0,
                "costRub": 0.0,
                "workRub": 0.0,
                "gateRub": 0.0,
                "tokens": 0,
                "tasksWithTokens": 0,
            }
            groups[bucket_key] = bucket
        bucket["tasks"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        if row_is_priced(row):
            bucket["priced"] += 1
            bucket["costRub"] += row.get("costRub") or 0.0
            bucket["workRub"] += row.get("costWorkRub") or 0.0
            bucket["gateRub"] += (row.get("costGateRoutineRub") or 0.0) + (row.get("costGateDeepRub") or 0.0)
            if row.get("outcome") == "merged":
                bucket["pricedMerged"] += 1
        elif row.get("costReported") is not None:
            bucket["unpriced"] += 1
        if (row.get("tokensIn") or 0) or (row.get("tokensOut") or 0):
            bucket["tokens"] += (row.get("tokensIn") or 0) + (row.get("tokensOut") or 0) + (row.get("cacheRead") or 0)
            bucket["tasksWithTokens"] += 1

    specs = []
    for bucket in groups.values():
        bucket["costRub"] = round4(bucket["costRub"]) if bucket["priced"] else None
        bucket["workRub"] = round4(bucket["workRub"]) if bucket["priced"] else None
        bucket["gateRub"] = round4(bucket["gateRub"]) if bucket["priced"] else None
        bucket["tokens"] = bucket["tokens"] if bucket["tasksWithTokens"] else None
        task_credits = credit_split(per_spec[bucket["key"]], pricing)[1]
        bucket["creditsRub"] = round4(task_credits) if task_credits is not None else None
        bucket["totalRub"] = _total_rub(bucket["costRub"], bucket["creditsRub"])
        # `pricedMerged` keeps its own inputs: a spec with credits but no priced
        # task still has no rubles per merge, exactly as before.
        bucket["perMergedRub"] = (
            round4(bucket["totalRub"] / bucket["pricedMerged"])
            if bucket["totalRub"] is not None and bucket["pricedMerged"] else None)
        specs.append(bucket)

    specs.sort(key=lambda item: (-(item["costRub"] or 0), -item["tasks"]))
    return specs
OVERHEAD_PROJECT_FIELDS = (
    ("overheadRub", "costRub"),
    ("overheadCredits", "credits"),
    ("overheadSessions", "sessions"),
    ("overheadPricedSessions", "pricedSessions"),
)


def overhead_by_repo(overhead):
    """`summary.overhead.perRepo` indexed by repository name.

    The residual is account-level: it carries no repository and stays out of
    this lookup. A repo missing from the index has no overhead rows at all,
    which is not the same as zero, so callers get `None` and never 0.
    """
    per_repo = (overhead or {}).get("perRepo") or []
    return {item.get("repo"): item for item in per_repo if isinstance(item, dict)}


def build_projects(rows, specs, overhead=None, credits=None):
    """Per-repo totals plus the specs that make them up. Same rules as the spec
    table: rubles only from priced rows, coverage next to the sum.

    `overhead` is read for its `perRepo` block only: a project gains the cost
    of the sessions outside its tasks as four separate `overhead*` fields,
    while `costRub`, `tasks`, `merged`, `priced`, `specs` and `tokens` keep the
    values the task bill gives them.

    `credits` is the per-repo credit index (`project_credit_index`). A project
    gains `creditsRub` - its tasks **plus** its overhead `kind=kiro` rows, priced
    row by row - and `totalRub = costRub + overheadRub + creditsRub` over the
    parts that are known. `perMergedRub` is then recomputed from that total and
    stays approximate, as Requirement 9.8 spells out.

    A repo shows up here when it has a ledger row or an overhead session: a
    project page that hides its sessions outside tasks is exactly the blind spot
    this block exists to close. Such a repo has no task row, so `tasks`,
    `merged`, `priced`, `specs` and `tokens` stay 0 and `costRub` stays null,
    and property 2 closes over the live payload.
    """
    credits = credits or {}
    projects = {}
    for row in rows:
        repo = row.get("repo") or ""
        bucket = projects.get(repo)
        if bucket is None:
            bucket = {
                "repo": repo,
                "tasks": 0,
                "merged": 0,
                "priced": 0,
                "unpriced": 0,
                "pricedMerged": 0,
                "costRub": 0.0,
                "workRub": 0.0,
                "gateRub": 0.0,
                "tokens": 0,
                "tasksWithTokens": 0,
                "specs": 0,
            }
            projects[repo] = bucket
        bucket["tasks"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        if row_is_priced(row):
            bucket["priced"] += 1
            bucket["costRub"] += row.get("costRub") or 0.0
            bucket["workRub"] += row.get("costWorkRub") or 0.0
            bucket["gateRub"] += (row.get("costGateRoutineRub") or 0.0) + (row.get("costGateDeepRub") or 0.0)
            if row.get("outcome") == "merged":
                bucket["pricedMerged"] += 1
        elif row.get("costReported") is not None:
            bucket["unpriced"] += 1
        if (row.get("tokensIn") or 0) or (row.get("tokensOut") or 0):
            bucket["tokens"] += (row.get("tokensIn") or 0) + (row.get("tokensOut") or 0) + (row.get("cacheRead") or 0)
            bucket["tasksWithTokens"] += 1

    by_repo = {}
    for spec in specs:
        by_repo.setdefault(spec["repo"], []).append(spec)
        projects[spec["repo"]]["specs"] = projects[spec["repo"]].get("specs", 0)

    repo_overhead = overhead_by_repo(overhead)
    for name in repo_overhead:
        if name in projects:
            continue
        projects[name] = {
            "repo": name,
            "tasks": 0,
            "merged": 0,
            "priced": 0,
            "unpriced": 0,
            "pricedMerged": 0,
            "costRub": 0.0,
            "workRub": 0.0,
            "gateRub": 0.0,
            "tokens": 0,
            "tasksWithTokens": 0,
            "specs": 0,
        }

    out = []
    for repo, bucket in projects.items():
        bucket["specs"] = len(by_repo.get(repo, []))
        bucket["costRub"] = round4(bucket["costRub"]) if bucket["priced"] else None
        bucket["workRub"] = round4(bucket["workRub"]) if bucket["priced"] else None
        bucket["gateRub"] = round4(bucket["gateRub"]) if bucket["priced"] else None
        bucket["tokens"] = bucket["tokens"] if bucket["tasksWithTokens"] else None
        entry = repo_overhead.get(repo) or {}
        for field, source in OVERHEAD_PROJECT_FIELDS:
            bucket[field] = entry.get(source)
        # Both halves come from the same index, so a project's credit part is
        # exactly its tasks plus its overhead: no row is priced twice or lost.
        credit = credits.get(repo) or {}
        task_credits = credit.get("creditsRubTasks")
        overhead_credits = credit.get("creditsRubOverhead")
        # Neither half priced -> no credit line at all, never a fake zero.
        bucket["creditsRub"] = round4(credit.get("creditsRub")) \
            if credit.get("creditsRub") is not None else None
        bucket["totalRub"] = _total_rub(bucket["costRub"], bucket["overheadRub"],
                                        bucket["creditsRub"])
        # Requirement 9.8: the same approximate level, now over the full total.
        # Without a priced merged task there is no denominator, as before.
        bucket["perMergedRub"] = (
            round4(bucket["totalRub"] / bucket["pricedMerged"])
            if bucket["totalRub"] is not None and bucket["pricedMerged"] else None)
        bucket["creditParts"] = {
            "tasks": round4(task_credits) if task_credits is not None else None,
            "overhead": round4(overhead_credits) if overhead_credits is not None else None}
        bucket["specList"] = by_repo.get(repo, [])
        out.append(bucket)

    out.sort(key=lambda item: (-(item["costRub"] or 0), -item["tasks"]))
    return out


def build_projects_block(snapshot, overhead, credits, rows=None):
    """`summary.projects` for a `Snapshot`, plus the spec list it is cut from.

    Returns `(specs, projects)`: the spec table is built first because the
    project rows carry its members, and `summary.specs` is the same table. Both
    are the carrier's own functions on the snapshot's ledger rows.
    """
    rows = snapshot.ledger if rows is None else rows
    specs = build_specs(rows, pricing=snapshot.pricing)
    projects = build_projects(rows, specs, overhead, credits)
    return specs, projects


def build_cost_block(snapshot, overhead, rows=None):
    """`summary.cost`: the measured bill of the tasks, split work and gate.

    Kiro credits and rubles never meet: different unit, different bill, so the
    measured fields are the whole of this block's first half and the credit
    estimate only ever appears as a labelled sibling of the same account. The
    overhead block travels next to the task bill and never inside it: the four
    money fields are copies, `perMergedRub` keeps its own inputs.

    The credit parts are priced with the snapshot's price file, cut exactly as
    `credits` cuts them (Requirement 9.3/9.7): without a file every credit part
    is `null` and `totalWithCreditsRub` falls back to the measured total alone.
    `rows` defaults to the snapshot's ledger; the assembly passes the
    lifecycle rows it was given, the list every money block is cut from.
    """
    rows = snapshot.ledger if rows is None else rows
    credit_pricing = snapshot.pricing if snapshot.pricing is not None else None
    credit_source = credit_rows(rows, snapshot.overhead,
                                credit_repo_index(rows))
    task_credit_rub = credit_split([row for row in credit_source if row.get("ledger")],
                                   credit_pricing)[1]
    overhead_credit_rub = credit_split(
        [row for row in credit_source if not row.get("ledger")], credit_pricing)[2]
    # The account total adds the measured bill to both halves; `totalRub` itself
    # is left exactly as measured (Requirement 9.3).
    credit_total = credit_split(credit_source, credit_pricing)[0]
    cost_credit_rub = round4(credit_total) if credit_total is not None else None
    cost_total = cost_sum(rows, "costRub")
    total_with_credits = _total_rub(cost_total, cost_credit_rub)

    priced = [row for row in rows if row_is_priced(row)]
    cost_rows = [row for row in rows if row.get("costReported") is not None]
    priced_merged = [row for row in priced if row.get("outcome") == "merged"]
    cost_work = cost_sum(rows, "costWorkRub")
    cost_routine = cost_sum(rows, "costGateRoutineRub")
    cost_deep = cost_sum(rows, "costGateDeepRub")
    foreign_values = [row.get("costForeign") for row in priced
                      if row.get("costForeign") is not None]
    unfiltered_values = [row.get("costUnfiltered") for row in rows
                         if row.get("costUnfiltered") is not None]
    unfiltered_total = sum(unfiltered_values) if unfiltered_values else 0

    return {
        "totalRub": round4(cost_total),
        "workRub": round4(cost_work),
        "gateRoutineRub": round4(cost_routine),
        "gateDeepRub": round4(cost_deep),
        "pricedTasks": len(priced),
        "rows": len(rows),
        "unpricedTasks": sum(
            1 for row in rows
            if row.get("costReported") is not None and not row_is_priced(row)),
        "tasksWithCostField": len(cost_rows),
        "coveragePct": round2(100.0 * len(priced) / len(cost_rows)) if cost_rows else None,
        "deepSharePct": round2(100.0 * (cost_deep or 0) / cost_total) if cost_total else None,
        "foreignRequests": int(sum(foreign_values)) if foreign_values else None,
        # Requests whose model was unknown: their rubles are counted, but the
        # work/gate split is approximate, and the UI says so per task.
        "unfilteredTasks": sum(
            1 for row in rows if (row.get("costUnfiltered") or 0) > 0),
        "unfilteredRequests": int(unfiltered_total) if unfiltered_values else None,
        "pricedMergedTasks": len(priced_merged),
        "perMergedRub": round4(cost_total / len(priced_merged))
        if cost_total is not None and priced_merged else None,
        # Requirement 9.3: the credit side of the same account. `totalRub`
        # above stays the measured number; these two only add the estimate,
        # and both are null when there is no valuation at all.
        "creditsRub": cost_credit_rub,
        "creditsTasksRub": round4(task_credit_rub) if task_credit_rub is not None else None,
        "creditsOverheadRub": round4(overhead_credit_rub)
        if overhead_credit_rub is not None else None,
        "totalWithCreditsRub": total_with_credits,
        # The same level as `perMergedRub`, now over the credit-inclusive
        # total, and approximate for the same reason (Requirement 9.8). It is
        # null whenever the credit part is: no credits, no credit-inclusive
        # level - the measured `perMergedRub` above is the whole story then.
        "perMergedWithCreditsRub": round4(total_with_credits / len(priced_merged))
        if cost_credit_rub is not None and total_with_credits is not None
        and priced_merged else None,
        # The same period, the other half of the bill. Kept apart from the
        # task sums so `rubles per merge` never absorbs the orchestrator.
        "billTotalRub": overhead.get("billTotalRub"),
        "shareOfBillPct": overhead.get("shareOfBillPct"),
        "taskPricedRows": overhead.get("taskPricedRows"),
        "taskRows": overhead.get("taskRows"),
    }

