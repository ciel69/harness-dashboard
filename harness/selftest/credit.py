"""Requirement 9: credits in every total, and nowhere else (group:

    py -3 serve.py --selftest-credit

The check is one line per property on the sample price file. It needs no state
directory - the price file is a fixture and the ledger rows are synthetic - so
the group can be run on its own, and `--selftest-pricing` adds the same lines to
its own output (`credit_totals` is the second half of that contract).

The credit *tables* both groups read (`credit_rows`, `session_total_tokens`,
`estimate_session_rub`, `estimated_sessions`) live in `harness/selftest/support.py`
with the other adapters: their shape is what the pinned output was written
against, and importing one of them from here would make this file a dependency
of the spend group.
"""
import os
import sys

from harness.domain.credits import rate_at
from harness.selftest.fixtures import PRICING_FIXTURES, PRICING_SAMPLE
from harness.selftest.support import SourceCache, build_overhead, build_summary, \
    load_pricing
from harness.sources.pricing import PRICING_INVALID
from harness.util.numbers import round4


def credit(pricing_data=None):
    """The Requirement 9 totals, one line per property, on the sample file.

    With no price file in hand the sample fixture is read here, so the group can
    be run without a state directory.
    """
    if pricing_data is None:
        sample_path = os.path.join(PRICING_FIXTURES, PRICING_SAMPLE)
        pricing_data, problems = load_pricing(SourceCache(), sample_path)
        if pricing_data is None:
            print("SELFTEST-CREDITS-TOTAL failed: the sample fixture is unreadable",
                  file=sys.stderr)
            return 1
    return credit_totals(pricing_data)


def credit_totals(pricing_file):
    """Requirement 9 on a fixture: credits in every total, and nowhere else.

    The fixture is chosen so that every branch is exercised on purpose: one repo
    with a priced task row, a creditless task and an overhead `kind=kiro` row, one
    repo with only an overhead row, and a spec priced from its own task rows only.
    The rates are the sample file's, on the row's own date, so the expected
    numbers are computed here from `rate_at` instead of pasted.
    """
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-15s %-10s %s" % ("[ok]  " if ok else "[fail]", "credits-total", name, text))

    ledger = [
        {"key": "credit/t1", "repo": "credit-repo", "task": "t1", "spec": "credit-spec",
         "outcome": "merged", "costReported": 1, "costRub": 10.0, "costWorkRub": 8.0,
         "costGateRoutineRub": 2.0, "costGateDeepRub": 0.0, "credits": 100.0,
         "creditsWork": 60.0, "creditsGate": 40.0, "createdAt": "2026-10-20T10:00:00Z"},
        # No credits at all: the project keeps a credit line from its task row,
        # this row must simply add nothing to it.
        {"key": "credit/t2", "repo": "credit-repo", "task": "t2", "spec": "credit-spec",
         "outcome": "merged", "costReported": 1, "costRub": 2.0, "costWorkRub": 2.0,
         "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0,
         "createdAt": "2026-10-20T12:00:00Z"},
    ]
    kiro_rows = [
        {"key": "kiro:credit-overhead", "kind": "kiro", "at": "2026-10-20",
         "repo": "credit-repo", "credits": 50.0},
        # Overhead outside any task: the repo exists only because of it, so its
        # `costRub` is null and the total must still be the measured parts.
        {"key": "kiro:overhead-only", "kind": "kiro", "at": "2026-10-20",
         "repo": "kiro-only", "credits": 25.0},
    ]
    overhead_priced = build_overhead(kiro_rows, [], [], pricing_file)
    task_rate = rate_at(pricing_file, "2026-10-20")[0]
    want_task = round4(100.0 * task_rate)
    want_overhead = round4(50.0 * task_rate)
    summary = build_summary(ledger, [], [], [], overhead_priced, [],
                            pricing=pricing_file, overhead_rows=kiro_rows)
    projects = {item["repo"]: item for item in summary["projects"]}
    specs = {item["name"]: item for item in summary["specs"]}
    per_repo = {item["repo"]: item for item in summary["overhead"]["perRepo"]}
    task_project = projects.get("credit-repo") or {}
    only_project = projects.get("kiro-only") or {}
    spec = specs.get("credit-spec") or {}

    report(task_project.get("creditsRub") == round4(want_task + want_overhead)
           and task_project.get("creditParts", {}).get("tasks") == want_task
           and task_project.get("creditParts", {}).get("overhead") == want_overhead
           and task_project.get("totalRub") == round4(10.0 + 2.0 + want_task + want_overhead)
           and task_project.get("costRub") == 12.0
           and task_project.get("perMergedRub") == round4(task_project["totalRub"] / 2),
           "project", "credit-repo: costRub 12.0 + overheadRub null + creditsRub %s = %s RUB "
           "over 2 merged row(s) -> %s RUB each" % (
               task_project.get("creditsRub"), task_project.get("totalRub"),
               task_project.get("perMergedRub")))

    report(only_project.get("costRub") is None
           and only_project.get("overheadRub") is None
           and only_project.get("creditsRub") == round4(25.0 * task_rate)
           and only_project.get("totalRub") == round4(25.0 * task_rate)
           and only_project.get("perMergedRub") is None,
           "overhead-only", "kiro-only: no task and no rubles measured, creditsRub and totalRub "
           "carry the credit estimate alone (%s RUB), perMergedRub null" % (
               only_project.get("totalRub"),))

    report(spec.get("creditsRub") == want_task
           and spec.get("totalRub") == round4(12.0 + want_task)
           and spec.get("perMergedRub") == round4(spec["totalRub"] / 2),
           "spec", "credit-spec: costRub 12.0 + creditsRub %s = %s RUB - the task half only, "
           "no overhead" % (spec.get("creditsRub"), spec.get("totalRub")))

    cost = summary["cost"]
    report(cost["creditsRub"] == round4(want_task + want_overhead + 25.0 * task_rate)
           and cost["creditsTasksRub"] == want_task
           and cost["creditsOverheadRub"] == round4(want_overhead + 25.0 * task_rate)
           and cost["totalRub"] == 12.0
           and cost["totalWithCreditsRub"] == round4(12.0 + cost["creditsRub"])
           and cost["perMergedWithCreditsRub"] == round4(cost["totalWithCreditsRub"] / 2),
           "cost", "totalRub stays 12.0; creditsRub %s = tasks %s + overhead %s; "
           "totalWithCreditsRub %s RUB" % (
               cost["creditsRub"], cost["creditsTasksRub"], cost["creditsOverheadRub"],
               cost["totalWithCreditsRub"]))

    report(per_repo.get("credit-repo", {}).get("creditsRub") == want_overhead
           and per_repo.get("kiro-only", {}).get("creditsRub") == round4(25.0 * task_rate),
           "per-repo", "overhead.perRepo[] carries the Kiro estimate per repo: %s / %s RUB" % (
               per_repo.get("credit-repo", {}).get("creditsRub"),
               per_repo.get("kiro-only", {}).get("creditsRub")))

    # Requirement 9.7: a broken price file nulls every credit part and leaves the
    # totals at the measured sum, never at a partial estimate.
    broken = build_summary(ledger, [], [], [], overhead_priced, [],
                           pricing=None, pricing_problems=[PRICING_INVALID + "fx"],
                           overhead_rows=kiro_rows)
    broken_projects = {item["repo"]: item for item in broken["projects"]}
    broken_specs = {item["name"]: item for item in broken["specs"]}
    broken_cost = broken["cost"]
    report(broken["credits"]["valuationStatus"] == "invalid"
           and all(item.get("creditsRub") is None for item in broken["projects"])
           and all(item.get("creditsRub") is None for item in broken["specs"])
           and all(item.get("creditsRub") is None for item in broken["overhead"]["perRepo"])
           and broken_cost["creditsRub"] is None
           and broken_cost["totalWithCreditsRub"] == broken_cost["totalRub"] == 12.0
           and broken_cost["perMergedWithCreditsRub"] is None
           and broken_projects["credit-repo"]["totalRub"] == 12.0
           and broken_projects["kiro-only"]["totalRub"] is None
           and broken_specs["credit-spec"]["totalRub"] == 12.0,
           "no-valuation", "valuationStatus=invalid -> every creditsRub null, totals are the "
           "measured sum (12.0 RUB), an overhead-only repo totals null")

    # Requirement 9.4: with credits present the total is the sum of the known
    # parts, to a kopeck - the property the live payload is checked against too.
    known = [item for item in summary["projects"]
             if item.get("creditsRub") is not None]
    sums_ok = all(abs(item["totalRub"] - sum(
        part for part in (item.get("costRub"), item.get("overheadRub"), item.get("creditsRub"))
        if part is not None)) <= 0.01 for item in known)
    report(bool(known) and sums_ok,
           "total-sum", "%d project(s) with credits: totalRub == costRub + overheadRub + "
           "creditsRub within 0.01" % len(known))

    if failures:
        print("SELFTEST-CREDITS-TOTAL failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures
