"""`views/summary.py` - the `summary` dict of `/api/state`, assembled from blocks.

Where the carrier had one 372-line `build_summary`, this module has the
assembling function: it takes a `Snapshot` and the few values the caller owns
and hands every block to its own module's builder; `build_frame` keeps the
payload's own frame - the window, `counts`, `workP90`, `fixShare`, `violations`,
`weeks`, `days`, `tokens`, `evals`, `limits`, `warnings` - as they describe the
presentation, not a subject.

The assignment is:

    spendByProject -> views/project_spend.build_block
    spend       -> views/spend.build_spend_block
    credits     -> views/spend.build_credits_block
    cost        -> views/spend.build_cost_block
    activity    -> views/activity.build_activity_block
    projects    -> views/projects.build_projects_block (and `specs`)
    overhead    -> views/overhead.build_overhead_block
    specsOnDisk -> views/specs.build_specs_on_disk_block
    sync        -> views/sync.build_sync_block
    build       -> views/status.build_status_block
    freshness   -> views/freshness.build_freshness_block
    money.warnings -> views/reconcile.warnings (the four codes)
    agents      -> views/agents.build_agents_block (`snapshot.agents`, task 10)
    efficiency  -> views/efficiency_matrix.build_efficiency_view (facts + rows, task 12)

Nothing is renamed, reordered within a block or recomputed: the numbers are the
carrier's, and `tests/test_state_parity.py` holds the golden byte for byte.
"""
from __future__ import annotations

import datetime as dt

from harness.domain.limits import limit_status
from harness.domain.violations import VIOLATION_KINDS
from harness.views.state import OUTCOMES
from harness.util.numbers import percentile, round2, round4
# The weekly and daily buckets, and the money they carry, are built here from
# the helpers the activity side already owns; nothing is copied a second time.
from harness.views.activity_buckets import add_bucket_cost, add_bucket_tokens, \
    bucket_efficiency, token_block
from harness.views import activity as activity_view, agents as agents_view, money as money_view, \
    overhead as overhead_view, projects as projects_view, specs as specs_view, \
    project_spend as spend_project_view, reconcile as reconcile_view, sessions as sessions_view, session_detail as detail_view, \
    spend as spend_view, spend_days as spend_days_view, status as status_view, sync as sync_view, efficiency_matrix as efficiency_view, logs as logs_view
from harness.views.freshness import build_freshness_block

# Limits are the ones the repo policy states, so the status chips and the
# violation counts cannot drift apart from the numbers the UI prints.
WORK_LIMIT_MINUTES = 30.0        # "no dispatch over 30 minutes"
FIX_SHARE_LIMIT_PCT = 10.0       # fix-round share ceiling
FIRST_GATE_LIMIT_MINUTES = 90.0  # time box to the first gate

def _reference(now):
    """`now` as an aware UTC datetime; the wall clock when it is None.

    A `date` is that day's midnight UTC, exactly as the carrier read it in
    `build_summary` - it is never promoted to the real clock.
    """
    if now is None:
        return dt.datetime.now(dt.timezone.utc)
    if isinstance(now, dt.datetime):
        return now.astimezone(dt.timezone.utc)
    return dt.datetime(now.year, now.month, now.day, tzinfo=dt.timezone.utc)


def build_summary(snapshot, overhead, spec_items, spec_problems=None, now=None,
                  account=None, rows=None, db_rows=None, cache=None, paths=None,
                  source=None, build_root=None):
    """The whole `summary` dict for a `Snapshot`, one block builder per subject.

    `overhead` is the block `views/overhead.build_overhead_block` built from the
    same snapshot, `spec_items` the scanned specs re-marked from the journal, and
    `rows` the lifecycle rows `build_state` assembled (the journal's, carrying
    their claims) - the ledger when nothing passed one. `db_rows`, `cache`,
    `paths`, `source` and `build_root` are the `sync`, `freshness` and `build`
    blocks' own inputs: they describe the request, not the read. The store's
    rows come off `snapshot.sessions`, weights off `snapshot.ccusage`.
    """
    rows = snapshot.ledger if rows is None else rows
    now = _reference(now)
    state = build_frame(snapshot, rows, spec_problems, now)
    session_rows = (snapshot.sessions or {}).get("rows") or []
    credits = spend_view.build_credits_block(snapshot, rows)
    block = overhead_block = spend_view.priced_kiro_repo_credits(overhead, snapshot.pricing)
    specs, projects = projects_view.build_projects_block(
        snapshot, block,
        spend_view.project_credit_index(
            spend_view.credit_rows(rows, snapshot.overhead,
                                   spend_view.credit_repo_index(rows)),
            snapshot.pricing),
        rows=rows)
    spend = spend_days_view.build_spend_block(
        snapshot, block, [bucket["start"] for bucket in state["days"]],
        account=account, now=now)
    money = money_view.build_money_block(
        snapshot, snapshot.overhead or (),
        dates=[bucket["start"] for bucket in state["days"]],
        estimator=spend_days_view.estimate_window,
        rates=spend_days_view.derive_model_rates(rows),
        account=snapshot.account)
    summary = {
        "generatedAt": now.isoformat().replace("+00:00", "Z"),
        "window": state["window"],
        "specs": specs,
        "projects": projects,
        "specsOnDisk": specs_view.build_specs_on_disk_block(snapshot, spec_items,
                                                           spec_problems, now),
        "counts": state["counts"],
        "workP90": state["workP90"],
        "fixShare": state["fixShare"],
        "violations": state["violations"],
        "weeks": state["weeks"],
        "days": state["days"],
        "credits": credits,
        "cost": projects_view.build_cost_block(snapshot, overhead_block, rows=rows),
        "overhead": overhead_block,
        # Requirement 3: the four sorts of number, additive beside `cost`. The estimate
        # half is the one `spend` already builds (the window's dates, the blended rate),
        # so the two blocks cannot price a session twice or name two different windows.
        # The account is the raw row `account.jsonl` gave the snapshot, **not** `spend.provider`:
        # that projection drops a row not from today (`account_block`), so a `--now` in the past would
        # take the bill away from a provider and change its sort: it must not depend on the clock.
        "money": money,
        # Requirement 4 and 5: one unit, one window. `spend` is what the
        # account paid in rubles, `activity` is what happened on the same days.
        "spend": spend,
        "activity": activity_view.build_activity_block(
            snapshot, spend, [bucket["start"] for bucket in state["days"]], now,
            rows=rows),
        "tokens": state["tokens"],
        "sessions": dict(sessions_view.build_sessions_block(snapshot.session_facts), detail=detail_view.from_snapshot(snapshot)),
        "agents": agents_view.build_agents_block(snapshot.agents, snapshot.session_facts, state["window"]),  # per agent, + owner
        "efficiency": efficiency_view.build_efficiency_view(snapshot.session_facts, rows, state["window"], (snapshot.journal or {}).get("spans") or (), snapshot.logs),
        **logs_view.build_panels(snapshot, now),  # logs per agent and window, and the proposals
        # Per project off the snapshot; `account` and `ccusage` are its reads (2.3).
        "spendByProject": spend_project_view.build_block(
            session_rows, money.get("confirmedRub"),
            day=now.date().isoformat(), pricing=snapshot.pricing,
            warnings=(snapshot.sessions or {}).get("warnings") or [],
            account=snapshot.account, external=snapshot.ccusage),
        "evals": state["evals"],
        "limits": state["limits"],
        "warnings": state["warnings"],
    }
    if cache is not None and paths is not None:
        summary["freshness"] = build_freshness_block(
            cache, paths, source or ("db" if db_rows else "files"))
    if db_rows is not None:
        summary["sync"] = sync_view.build_sync_block(snapshot, rows, db_rows, now)
    if build_root is not None:
        summary["build"] = status_view.build_status_block(build_root)
    money["warnings"] = (money.get("warnings") or []) + reconcile_view.warnings(summary)
    return summary


# --------------------------------------------------------------------------- #
# The frame: window, counts, KPI chips, both bucket series, tokens, evals
# --------------------------------------------------------------------------- #


def build_frame(snapshot, rows, spec_problems, now):
    """The payload's own frame: window, counts, KPI chips, both bucket series.

    Moved verbatim from the carrier's `build_summary`: the rows are the ones
    `build_state` assembled, `rules`, `reviews` and `evals` are the snapshot's
    own reads, and `now` is the reference clock of the request - the 14-day
    window and the 12-week series both count backwards from it.
    """
    rules = snapshot.rules
    reviews = snapshot.reviews
    evals = snapshot.evals
    # `spec_problems` is the scan's own list; on the db path the same
    # `repo-missing` string may already be in the flattened snapshot
    # list, and the carrier named it once. Append only what is new,
    # each list keeping its own order.
    warnings = list(snapshot.problems or [])
    for text in spec_problems or ():
        if text not in warnings:
            warnings.append(text)
    merged = [row for row in rows if row.get("outcome") == "merged"]
    work_values = [row.get("workMinutesMax") for row in rows if row.get("workMinutesMax") is not None]
    work_p90 = percentile(work_values, 0.9)

    fix_merged = [row for row in merged if (row.get("fixRounds") or 0) > 0]
    fix_share = (100.0 * len(fix_merged) / len(merged)) if merged else None

    kinds = {}
    for kind, spec in VIOLATION_KINDS.items():
        if spec["test"] is None:
            kinds[kind] = {"kind": kind, "label": spec["label"], "count": 0,
                           "computable": False, "limit": spec["limit"],
                           "ruleIds": []}
            continue
        count = sum(1 for row in rows if kind in row.get("violationKinds", ()))
        kinds[kind] = {"kind": kind, "label": spec["label"], "count": count,
                       "computable": True, "limit": spec["limit"],
                       "ruleIds": []}

    for rule in rules:
        kind = rule.get("kind")
        if kind and kind in kinds:
            kinds[kind]["ruleIds"].append(rule.get("id"))
    for entry in kinds.values():
        entry["registered"] = bool(entry["ruleIds"])

    by_rule = []
    for rule in rules:
        kind = rule.get("kind")
        if not kind:
            continue
        entry = kinds.get(kind)
        by_rule.append({
            "id": rule.get("id"),
            "kind": kind,
            "metric": rule.get("metric"),
            "count": entry["count"] if entry else 0,
            "computable": entry["computable"] if entry else False,
            "limit": entry["limit"] if entry else None,
        })
    total_violations = sum(entry["count"] for entry in kinds.values() if entry["computable"])

    stamps = [row.get("createdAtParsed") for row in rows if row.get("createdAtParsed")]
    days_seen = sorted({stamp[:10] for stamp in stamps})
    window = {
        "from": days_seen[0] if days_seen else None,
        "to": days_seen[-1] if days_seen else None,
        "days": len(days_seen),
        "rows": len(rows),
    }
    reference = max([now.date()] + [dt.date.fromisoformat(stamp[:10]) for stamp in stamps])

    counts = {name: 0 for name in OUTCOMES}
    for row in rows:
        outcome = row.get("outcome")
        if outcome in counts:
            counts[outcome] += 1
    counts["rows"] = len(rows)

    week_start = _iso_week_start(reference)
    week_starts = [week_start - dt.timedelta(weeks=offset) for offset in reversed(range(12))]
    weeks = []
    for start in week_starts:
        weeks.append({
            "key": "W%02d" % start.isocalendar()[1],
            "start": start.isoformat(),
            "end": (start + dt.timedelta(days=6)).isoformat(),
            "merged": 0, "fix": 0, "total": 0,
            "priced": 0, "pricedMerged": 0, "cost": 0.0, "costWork": 0.0, "costGate": 0.0,
            "tokens": 0, "tokensMerged": 0, "over30": 0, "contTasks": 0,
            "violationRows": 0, "workSum": 0.0, "workCount": 0, "slowGate": 0,
        })
    week_index = {dt.date.fromisoformat(bucket["start"]): bucket for bucket in weeks}
    for row in rows:
        stamp = row.get("createdAtParsed")
        if not stamp:
            continue
        day = dt.date.fromisoformat(stamp[:10])
        bucket = week_index.get(_iso_week_start(day))
        if bucket is None:
            continue
        bucket["total"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        if (row.get("fixRounds") or 0) > 0:
            bucket["fix"] += 1
        if (row.get("workMinutesMax") or 0) > WORK_LIMIT_MINUTES:
            bucket["over30"] += 1
        if (row.get("continuations") or 0) > 0:
            bucket["contTasks"] += 1
        if row.get("violationKinds"):
            bucket["violationRows"] += 1
        if row.get("workMinutesMax") is not None:
            bucket["workSum"] += row["workMinutesMax"]
            bucket["workCount"] += 1
        if (row.get("minutesToFirstGate") or 0) > FIRST_GATE_LIMIT_MINUTES:
            bucket["slowGate"] += 1
        add_bucket_cost(bucket, row)
        add_bucket_tokens(bucket, row)

    days = []
    for offset in reversed(range(14)):
        day = reference - dt.timedelta(days=offset)
        days.append({"key": day.strftime("%d"), "start": day.isoformat(), "merged": 0, "fix": 0, "total": 0,
                     "priced": 0, "pricedMerged": 0, "cost": 0.0, "costWork": 0.0, "costGate": 0.0,
                     "tokens": 0, "tokensMerged": 0, "over30": 0, "contTasks": 0,
                     "violationRows": 0, "workSum": 0.0, "workCount": 0, "slowGate": 0})
    day_index = {dt.date.fromisoformat(bucket["start"]): bucket for bucket in days}
    for row in rows:
        stamp = row.get("createdAtParsed")
        if not stamp:
            continue
        day = dt.date.fromisoformat(stamp[:10])
        bucket = day_index.get(day)
        if bucket is None:
            continue
        bucket["total"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        if (row.get("fixRounds") or 0) > 0:
            bucket["fix"] += 1
        if (row.get("workMinutesMax") or 0) > WORK_LIMIT_MINUTES:
            bucket["over30"] += 1
        if (row.get("continuations") or 0) > 0:
            bucket["contTasks"] += 1
        if row.get("violationKinds"):
            bucket["violationRows"] += 1
        if row.get("workMinutesMax") is not None:
            bucket["workSum"] += row["workMinutesMax"]
            bucket["workCount"] += 1
        if (row.get("minutesToFirstGate") or 0) > FIRST_GATE_LIMIT_MINUTES:
            bucket["slowGate"] += 1
        add_bucket_cost(bucket, row)
        add_bucket_tokens(bucket, row)

    for bucket in weeks + days:
        for name in ("cost", "costWork", "costGate"):
            bucket[name] = round4(bucket[name])
        score, factors = bucket_efficiency(bucket)
        bucket["eff"] = score
        bucket["effFactors"] = factors

    run_names = sorted({row.get("run") for row in evals if row.get("run")})
    last_run = None
    last_run_rows = []
    if evals:
        def stamp_of(row):
            return row.get("atParsed") or ""
        last_run_rows = []
        ordered = sorted(evals, key=stamp_of)
        last_run = ordered[-1].get("run")
        last_run_rows = [row for row in ordered if row.get("run") == last_run]
    last_pass = sum(1 for row in last_run_rows if row.get("result") == "pass")

    # Tokens are recorded independently of the price: an unpriced row can still
    # carry exact counts, so the block reads every row, not only the priced ones.
    token_rows = [row for row in rows
                  if row.get("tokensIn") is not None or row.get("tokensOut") is not None]
    tokens_in, tokens_out, tokens_cache, tokens_total, token_merged = token_block(
        rows, token_rows)

    return {
        "window": window,
        "counts": counts,
        "workP90": {
            "value": round2(work_p90),
            "n": len(work_values),
            "missing": len(rows) - len(work_values),
            "limit": WORK_LIMIT_MINUTES,
            "status": limit_status(work_p90, WORK_LIMIT_MINUTES, len(work_values)),
        },
        "fixShare": {
            "value": round2(fix_share),
            "merged": len(merged),
            "withFix": len(fix_merged),
            "limit": FIX_SHARE_LIMIT_PCT,
            "status": limit_status(fix_share, FIX_SHARE_LIMIT_PCT, len(merged)),
        },
        "violations": {
            "total": total_violations,
            "byKind": list(kinds.values()),
            "byRule": by_rule,
            # The registry targets zero violations, so any computable count is
            # above the limit; an unowned kind is red for the same reason.
            "status": "green" if total_violations == 0 else "red",
        },
        "weeks": weeks,
        "days": days,
        "tokens": {
            "in": tokens_in,
            "out": tokens_out,
            "cache": tokens_cache,
            "total": tokens_total,
            "tasksWithTokens": len(token_rows),
            "tasksWithTokensMerged": len(token_merged),
            "coveragePct": round2(100.0 * len(token_rows) / len(rows)) if rows else None,
            "perMerged": round(tokens_total / len(token_merged))
            if tokens_total is not None and token_merged else None,
        },
        "evals": {
            "runs": len(run_names),
            "rows": len(evals),
            "tasks": len({row.get("task") for row in evals if row.get("task")}),
            "lastRun": last_run,
            "lastRunPassRate": round2(100.0 * last_pass / len(last_run_rows)) if last_run_rows else None,
            "lastRunRows": len(last_run_rows),
        },
        "limits": {
            "workMinutes": WORK_LIMIT_MINUTES,
            "fixSharePct": FIX_SHARE_LIMIT_PCT,
            "firstGateMinutes": FIRST_GATE_LIMIT_MINUTES,
        },
        "warnings": warnings,
    }


def _iso_week_start(moment):
    """The Monday of `moment`'s week, the key of the weekly buckets."""
    day = moment.date() if isinstance(moment, dt.datetime) else moment
    return day - dt.timedelta(days=day.weekday())
