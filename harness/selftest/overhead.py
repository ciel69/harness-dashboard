"""Fixture checks for the overhead contract, one line per property (group:

    py -3 serve.py --selftest-overhead <dir>

The fixture is the owner test of tasks 1 and 2: it exercises the counting rules
the producer and the UI rely on, and any failing property exits 1.

`--selftest-overhead <fixture>` runs this group alone, against the directory the
caller names; `--selftest` runs it as part of the full pass.
"""
import os
import sys

from harness.selftest.support import SourceCache, build_overhead, build_summary, \
    load_overhead, _sum_known
from harness.sources.cache import DataError
from harness.views.projects import OVERHEAD_PROJECT_FIELDS, build_projects


def overhead(path):
    """Fixture checks for the overhead contract, one line per property."""
    cache = SourceCache()
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-12s %s" % ("[ok]  " if ok else "[fail]", name, text))

    try:
        rows, _ = load_overhead(cache, path, strict=True)
    except DataError as exc:
        report(False, "load", str(exc))
        print("SELFTEST-OVERHEAD failed", file=sys.stderr)
        return 1
    report(True, "load", "%d row(s) from %s" % (len(rows), os.path.basename(path)))

    block = build_overhead(rows, [], [])

    # Property 3: an unknown price stays unknown, and money measured inside the
    # residual is covered, not missing. Kiro rows are credits, not sessions.
    unpriced_honest = all(row.get("costRub") is None for row in rows if not row.get("priced"))
    unique_sessions = {row["key"] for row in rows if row.get("kind") == "session"}
    denominator = block["sessions"] - block["coveredSessions"]
    expected_coverage = round(100.0 * block["pricedSessions"] / denominator, 2) \
        if denominator > 0 else None
    counts_close = (block["unpricedSessions"] + block["coveredSessions"]
                    + block["pricedSessions"] == block["sessions"])
    report(unpriced_honest and counts_close
           and block["sessions"] == len(unique_sessions)
           and block["coveragePct"] == expected_coverage, "property-3",
           "priced=false => costRub null; unpriced %d + covered %d + priced %d == sessions %d; "
           "coverage %s; kiro rows add no session" % (
               block["unpricedSessions"], block["coveredSessions"],
               block["pricedSessions"], block["sessions"],
               "n/a" if block["coveragePct"] is None else "%.2f%%" % block["coveragePct"]))

    # Property 6: a truncated page is not a sum, and its reason is visible.
    paged = [row for row in rows if row.get("unpricedReason") == "paged-out"]
    warnings_text = " | ".join(block["warnings"])
    report(bool(paged) and all(row.get("costRub") is None for row in paged)
           and "paged-out" in warnings_text, "property-6",
           "%d paged-out row(s): costRub null and the reason is in warnings" % len(paged))

    # Property 2 (row level): a priced residual closes its own day.
    checked, identity_ok = [], True
    for row in rows:
        if row.get("kind") != "residual" or not row.get("priced"):
            continue
        cost_rub = row.get("costRub")
        dispatches_rub = row.get("dispatchesRub")
        provider_total = row.get("providerTotalRub")
        if cost_rub is None or dispatches_rub is None or provider_total is None:
            identity_ok = False
            continue
        checked.append(row["at"])
        if abs(cost_rub + dispatches_rub - provider_total) > 0.01:
            identity_ok = False
    report(bool(checked) and identity_ok, "property-2",
           "%d priced day(s): costRub + dispatchesRub == providerTotalRub within 0.01 (%s)" % (
               len(checked), ", ".join(checked) or "none"))

    # Property 5: passing the overhead block changes neither perMergedRub nor the
    # task cost of a single ledger row.
    ledger = [
        {"key": "fixture/t1", "repo": "fixture", "task": "t1", "outcome": "merged",
         "costReported": 1, "costRub": 5.0, "costWorkRub": 3.0,
         "costGateRoutineRub": 1.0, "costGateDeepRub": 1.0,
         "createdAt": "2026-11-17T10:00:00Z", "createdAtParsed": "2026-11-17T10:00:00+00:00"},
        {"key": "fixture/t2", "repo": "fixture", "task": "t2", "outcome": "merged",
         "costReported": 1, "costRub": 2.5, "costWorkRub": 2.5,
         "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0,
         "createdAt": "2026-11-17T12:00:00Z", "createdAtParsed": "2026-11-17T12:00:00+00:00"},
    ]
    before = [(row["key"], row["costRub"]) for row in ledger]
    without = build_summary(ledger, [], [], [], build_overhead([], [], []), [])
    with_overhead = build_summary(ledger, [], [], [], block, [])
    report(without["cost"]["perMergedRub"] == with_overhead["cost"]["perMergedRub"]
           and without["cost"]["totalRub"] == with_overhead["cost"]["totalRub"]
           and before == [(row["key"], row["costRub"]) for row in ledger], "property-5",
           "perMergedRub stays %s and task costRub stays untouched" % (
               with_overhead["cost"]["perMergedRub"],))

    # Requirement 2.8/2.9: only plusvibe-window dispatches make taskRub, the
    # bill takes every source, and the day comes from startedAt.
    dispatches = [
        {"repo": "fixture", "role": "work", "startedAt": "2026-11-17T08:00:00Z",
         "day": "2026-11-17", "costRub": 10.0, "costSource": "plusvibe-window"},
        {"repo": "fixture", "role": "work", "startedAt": "2026-11-16T23:55:00Z",
         "day": "2026-11-16", "costRub": 2.5, "costSource": "direct"},
        # Outside the overhead period: must not leak into the task bill.
        {"repo": "fixture", "role": "work", "startedAt": "2026-11-10T09:00:00Z",
         "day": "2026-11-10", "costRub": 99.0, "costSource": "plusvibe-window"},
        {"repo": "fixture", "role": "gate:routine", "startedAt": "2026-11-17T09:00:00Z",
         "day": "2026-11-17", "costRub": None, "costSource": "plusvibe-window"},
    ]
    priced = build_overhead(rows, ledger, dispatches)
    day17 = [day for day in priced["perDay"] if day["at"] == "2026-11-17"]
    report(priced["taskRub"] == 10.0 and priced["taskBillRub"] == 12.5
           and priced["taskRows"] == 3 and priced["taskPricedRows"] == 2
           and bool(day17) and day17[0]["taskRub"] == 10.0
           and priced["billTotalRub"] is not None, "task-attribution",
           "taskRub %s (plusvibe-window only), taskBillRub %s (all sources), %d/%d priced row(s), "
           "perDay taskRub %s, bill %s, share %s" % (
               priced["taskRub"], priced["taskBillRub"], priced["taskPricedRows"],
               priced["taskRows"], day17[0]["taskRub"] if day17 else "n/a",
               priced["billTotalRub"], priced["shareOfBillPct"]))

    # The duplicate key case: the last row wins and the file says so.
    keys = [row["key"] for row in rows]
    duplicate_keys = sorted({key for key in keys if keys.count(key) > 1})
    report(bool(duplicate_keys)
           and all("overhead-duplicate-key: %s" % key in block["warnings"]
                   for key in duplicate_keys)
           and len(set(keys)) < len(rows), "duplicate-key",
           "%d repeated key(s) kept the last row and are reported" % len(duplicate_keys))

    # Requirement 2.1/2.3/2.4: per-project overhead comes from perRepo, a repo
    # absent from it gets null and never 0, credits stay their own unit, and the
    # account residual is not spread over repos. The sum identity is checked on
    # the live payload in `run_all`; here the arithmetic is pinned to a fixture.
    repo_projects = build_projects(ledger, [], priced)
    by_name = {item["repo"]: item for item in repo_projects}
    with_sessions = by_name.get("cinderhold") or {}
    orbital = by_name.get("orbital") or {}
    ledger_only = by_name.get("fixture") or {}
    summed = _sum_known([item["overheadRub"] for item in repo_projects])
    identity_ok = (summed is None and priced["sessionRub"] is None) or (
        summed is not None and priced["sessionRub"] is not None
        and abs(summed - priced["sessionRub"]) <= 0.01)
    no_rows = build_projects(
        [{"repo": "no-sessions-at-all", "outcome": "merged", "costReported": 1,
          "costRub": 1.0}], [], priced)[0]
    report(with_sessions.get("overheadRub") == 16.75
           and with_sessions.get("overheadSessions") == 3
           and with_sessions.get("overheadPricedSessions") == 2
           and with_sessions.get("overheadCredits") is None
           and orbital.get("overheadCredits") == 1.2
           and orbital.get("overheadRub") is None
           and orbital.get("overheadSessions") == 1
           and ledger_only.get("costRub") == 7.5
           and all(ledger_only.get(field) is None for field, _ in OVERHEAD_PROJECT_FIELDS)
           and identity_ok
           and all(no_rows.get(field) is None for field, _ in OVERHEAD_PROJECT_FIELDS),
           "property-2.1", "cinderhold %s RUB / %s sessions, orbital %s cr; "
           "sum overheadRub %s == sessionRub %s; a repo without overhead rows gets null, not 0" % (
               with_sessions.get("overheadRub"), with_sessions.get("overheadSessions"),
               orbital.get("overheadCredits"),
               summed, priced["sessionRub"]))

    if failures:
        print("SELFTEST-OVERHEAD failed: %d propert(ies)" % failures, file=sys.stderr)
        return 1
    print("SELFTEST-OVERHEAD ok")
    return 0
