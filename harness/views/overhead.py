"""`views/overhead.py` - `summary.overhead`, the orchestrator's own bill.

The residual, the sessions inside it and the task dispatches it already
subtracted, in rubles; the `kind=kiro` rows in credits. The two never meet: one
unit, one bill. W3b1 moves `build_overhead` verbatim, with the four helpers it
reads, and adds `build_overhead_block(snapshot)`: the file rows, the ledger and
the dispatches all come off the `Snapshot`, and the price file is the one the
summary validated, so a broken file can null `perRepo[].creditsRub` downstream
(`priced_kiro_repo_credits`) exactly as before.
"""
from __future__ import annotations

from harness.domain.credits import rate_at
from harness.views.state import OVERHEAD_BY_DESIGN, OVERHEAD_HOT_RUB
from harness.util.numbers import round2, round4
from harness.views.spend import _sum_known, credit_split


def build_overhead(rows, ledger_rows, dispatches, pricing=None):
    """The overhead bucket, exactly the contract in design.md.

    `ledger_rows` is accepted and deliberately not read: property 5 says an
    overhead file must leave the task bill (`costRub`, `perMergedRub`) and every
    existing summary field untouched, so this function cannot see them.

    `pricing` only adds `creditsRub` to `perRepo[]`: the Kiro estimate for that
    repository's `kind=kiro` rows, priced by `rate_at` on each row's own date,
    exactly as the aggregate and the project pages are. No other field moves.

    A duplicate `key` keeps the last row - the producer rewrites `account` in
    place - and says so in a warning. Rubles and Kiro credits are summed apart:
    an account bill in one unit and a subscription bill in another never meet.
    """
    by_key, duplicates = {}, []
    for row in rows:
        key = row.get("key")
        if key in by_key and key not in duplicates:
            duplicates.append(key)
        by_key[key] = row
    unique = list(by_key.values())

    warnings = ["overhead-duplicate-key: %s" % key for key in duplicates]

    def cost(row):
        return row.get("costRub") if row.get("priced") else None

    sessions = [row for row in unique if row.get("kind") == "session"]
    residuals = [row for row in unique if row.get("kind") == "residual"]
    kiro = [row for row in unique if row.get("kind") == "kiro"]
    covered = [row for row in sessions if row.get("unpricedReason") == "covered-by-residual"]
    priced_sessions = [row for row in sessions if row.get("priced")]
    unpriced_sessions = [row for row in sessions
                         if not row.get("priced")
                         and row.get("unpricedReason") != "covered-by-residual"]

    session_rub = _sum_known([cost(row) for row in sessions])
    residual_rub = _sum_known([cost(row) for row in residuals])
    total_rub = _sum_known([session_rub, residual_rub])
    credits = _sum_known([row.get("credits") for row in kiro])

    denominator = len(sessions) - len(covered)
    coverage_pct = round2(100.0 * len(priced_sessions) / denominator) if denominator > 0 else None

    residual_days = sorted({row["at"] for row in residuals})
    priced_days = sorted({row["at"] for row in residuals if row.get("priced")})

    # The period is every date that carries money or credits: a dispatch started
    # on one of those days is already subtracted inside the residual, elsewhere
    # it belongs to another period. The account row is a balance snapshot, not a
    # day, so it neither appears in perDay nor widens the period to today.
    dates = sorted({row["at"] for row in unique if row.get("kind") != "account"})
    period = (dates[0], dates[-1]) if dates else None

    def in_period(dispatch):
        day = dispatch.get("day")
        return bool(period and day and period[0] <= day <= period[1])

    scoped = [dispatch for dispatch in dispatches if in_period(dispatch)]
    window = [dispatch for dispatch in scoped
              if dispatch.get("costSource") == "plusvibe-window"]
    task_rub = _sum_known([dispatch.get("costRub") for dispatch in window])
    task_bill_rub = _sum_known([dispatch.get("costRub") for dispatch in scoped])
    task_priced_rows = sum(1 for dispatch in scoped if dispatch.get("costRub") is not None)

    bill_total_rub = _sum_known([total_rub, task_bill_rub])
    share_of_bill_pct = None
    if total_rub is not None and bill_total_rub is not None and bill_total_rub > 0:
        share_of_bill_pct = round2(100.0 * total_rub / bill_total_rub)

    per_repo = {}
    for row in sessions + kiro:
        repo = row.get("repo") or "(unknown)"
        bucket = per_repo.setdefault(repo, {"repo": repo, "sessions": 0, "pricedSessions": 0,
                                            "cost": [], "credits": [], "kiro": []})
        if row.get("kind") == "session":
            bucket["sessions"] += 1
            if row.get("priced"):
                bucket["pricedSessions"] += 1
            bucket["cost"].append(cost(row))
        else:
            bucket["credits"].append(row.get("credits"))
            bucket["kiro"].append(row)
    per_repo_list = [{
        "repo": bucket["repo"],
        "sessions": bucket["sessions"],
        "pricedSessions": bucket["pricedSessions"],
        "costRub": round4(_sum_known(bucket["cost"])),
        "credits": round2(_sum_known(bucket["credits"])),
        # Requirement 9.6: the Kiro estimate for this repo's `kind=kiro` rows, by
        # the same `rate_at` on each row's own date. It is priced here only when
        # a price file was handed in; `build_summary` re-prices it from these
        # rows, because only it knows whether the file passed validation.
        "creditsRub": round4(credit_split(bucket["kiro"], pricing)[2]),
        "_kiro": bucket["kiro"],
    } for bucket in per_repo.values()]
    per_repo_list.sort(key=lambda item: (-(item["costRub"] or 0.0), -item["sessions"], item["repo"]))

    per_day = []
    for day in dates:
        todays = [row for row in unique if row["at"] == day]
        day_sessions = [row for row in todays if row.get("kind") == "session"]
        day_residuals = [row for row in todays if row.get("kind") == "residual"]
        day_kiro = [row for row in todays if row.get("kind") == "kiro"]
        per_day.append({
            "at": day,
            "sessionRub": round4(_sum_known([cost(row) for row in day_sessions])),
            "residualRub": round4(_sum_known([cost(row) for row in day_residuals])),
            "kiroCredits": round2(_sum_known([row.get("credits") for row in day_kiro])),
            "providerTotalRub": round4(_sum_known([
                row.get("providerTotalRub") for row in day_residuals if row.get("priced")])),
            "taskRub": round4(_sum_known([
                dispatch.get("costRub") for dispatch in window if dispatch.get("day") == day])),
        })

    top = sorted(sessions, key=lambda row: (
        row.get("costRub") is None, -(row.get("costRub") or 0.0)))[:10]
    top_sessions = [{
        "at": row["at"],
        "agent": row.get("agent"),
        "model": row.get("model"),
        "repo": row.get("repo"),
        "title": row.get("title"),
        "costRub": round4(cost(row)),
        "priced": bool(row.get("priced")),
        "tokensIn": row.get("tokensIn"),
        "tokensOut": row.get("tokensOut"),
        "cacheRead": row.get("cacheRead"),
        "hot": bool(cost(row) is not None and cost(row) >= OVERHEAD_HOT_RUB),
        "unpricedReason": row.get("unpricedReason"),
    } for row in top]

    account_rows = [row for row in unique if row.get("kind") == "account"]
    account = None
    if account_rows:
        row = account_rows[-1]
        account = {"at": row["at"], "balanceRub": row.get("balanceRub"),
                   "providerTotalRub": row.get("providerTotalRub")}

    # A gap is a day whose provider total is measured: the difference between
    # the provider and the tasks is exactly the residual, and it is shown as is.
    gaps = [{"at": day["at"], "providerTotalRub": day["providerTotalRub"],
             "taskRub": day["taskRub"], "residualRub": day["residualRub"]}
            for day in per_day if day["providerTotalRub"] is not None]

    for row in residuals:
        if cost(row) is not None and cost(row) < 0:
            warnings.append("overhead-negative-residual: %s" % row["at"])
    reasons = []
    for row in unique:
        reason = row.get("unpricedReason")
        if row.get("priced") or not reason or reason in OVERHEAD_BY_DESIGN:
            continue
        if reason not in reasons:
            reasons.append(reason)
    for reason in reasons:
        count = sum(1 for row in unique
                    if not row.get("priced") and row.get("unpricedReason") == reason)
        warnings.append("overhead-unpriced: %s (%d row(s))" % (reason, count))

    return {
        "totalRub": round4(total_rub),
        "sessionRub": round4(session_rub),
        "residualRub": round4(residual_rub),
        "credits": round2(credits),
        "sessions": len(sessions),
        "pricedSessions": len(priced_sessions),
        "unpricedSessions": len(unpriced_sessions),
        "coveredSessions": len(covered),
        "coveragePct": coverage_pct,
        "days": len(residual_days),
        "pricedDays": len(priced_days),
        "taskBillRub": round4(task_bill_rub),
        "taskRub": round4(task_rub),
        "billTotalRub": round4(bill_total_rub),
        "shareOfBillPct": share_of_bill_pct,
        "taskPricedRows": task_priced_rows,
        "taskRows": len(scoped),
        "perRepo": per_repo_list,
        "perDay": per_day,
        "topSessions": top_sessions,
        "account": account,
        "gaps": gaps,
        "warnings": warnings,
    }


def build_overhead_block(snapshot):
    """`summary.overhead` for a `Snapshot`: file rows, ledger, dispatches, prices.

    The overhead rows are `snapshot.overhead`, the ledger is the snapshot's own
    list, and the dispatches are what the source read: the three inputs the
    carrier handed `build_overhead` from `build_state`, now taken off the
    snapshot so the block cannot be built from a different read.
    """
    return build_overhead(snapshot.overhead, snapshot.ledger, snapshot.dispatches,
                          snapshot.pricing)

