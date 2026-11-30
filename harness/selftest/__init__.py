"""The selftests: one group per contract, and `run_all` for `--selftest`.

`.opencode/specs/backend-structure/requirements.md` requirement 4.5: `--selftest`
prints one line per property, a line per failing source, and exits non-zero on a
failure; its whole output is pinned by `tests/fixtures/golden/selftest.txt`.
W5b moved the ten groups out of the old `serve.py` into this
package and deleted the carrier.

The layout follows the groups, not the old file:

* `pricing.py`   - the credit valuation, and the Requirement 9 totals;
* `credit.py`    - the credit tables those two read (`credit_rows`, the estimate);
* `spend/`       - `summary.spend` and `summary.activity`, split by block;
* `sync/`        - the journal read path, split by concern;
* `specs.py`, `freshness.py`, `status.py`, `account.py`, `overhead.py`;
* `reconcile.py` - the dispatch reconcile's own numbers (reports, never judges);
* `kiro.py`     - the Kiro credit reconciliation (journal vs an independent
  recount of the store's `creditSplit.main`; `metrics-kiro-ingest` 4);
* `kiro_section.py` - the `summary.kiro` section's own numbers (group
  `kiro-section`, its own flag `--selftest-kiro-section`; `metrics-sections` 4);
* `support.py`   - the adapters and the summary call shape every group was
  written against (the output is pinned, so the shapes stay);
* `fixtures.py`  - the module-level fixtures: commands, field lists, paths, DDL.

`run_all(paths)` is what `--selftest` calls; `GROUPS` names the groups and
maps each to its callable, so `--selftest-<group>` in `harness/app/cli.py` and
this dispatcher never disagree about what a group is called.
"""
import os
import sys

from harness.selftest import account as account_group, agents as agents_group, \
    credit as credit_group, \
    freshness as freshness_group, kiro as kiro_group, \
    kiro_section, \
    overhead as overhead_group, \
    pricing as pricing_group, reconcile as reconcile_group, specs as specs_group, \
    stall as stall_group, status as status_group
from harness.selftest.spend import spend as spend_group
from harness.selftest.sync import sync as sync_group
from harness.selftest.support import (SourceCache, build_overhead, load_evals, load_ledger,
                                      load_overhead, load_pricing, load_reviews, load_rules,
                                      _built_payload, _sum_known)

__all__ = ["GROUPS", "run_all"]

# The sources are opened here through the same adapters the groups use, so
# `DataError` is the class a source raises (`harness/sources/cache.py`) - a
# second, selftest-owned class would look the same and catch nothing.
from harness.sources.cache import DataError  # noqa: E402

# One callable per group, keyed by the name `--selftest-<group>` uses. The two
# groups that also run inside `run_all` take no arguments; `overhead` takes the
# fixture directory it has always taken, and `pricing` the resolved path map.
GROUPS = {
    "pricing": pricing_group.pricing,
    "spend": spend_group,
    "sync": sync_group,
    "specs": specs_group.specs,
    "account": account_group.account,
    "overhead": overhead_group.overhead,
    "freshness": freshness_group.freshness,
    "status": status_group.status,
    "credit": credit_group.credit,
    # A group that reports rather than judges (metrics-reconcile task 3): it
    # prints the reconcile's own counts and has no ceiling to fail against.
    "reconcile": reconcile_group.reconcile,
    # The Kiro credit reconciliation (metrics-kiro-ingest task 4): the journal's
    # `creditSplit` credits against an independent recount of the store, with a
    # 1% tolerance as the one line that can fail.
    "kiro": kiro_group.kiro,
    # The role section's own numbers (metrics-sections task 2): what
    # `summary.agents` says about the live journal, one line per role. It
    # reports - a role with sixty dispatches is a fact, not a defect - and it
    # runs on its own flag only: its output is one line per role of the owner's
    # machine, which would pin `--selftest`'s golden to this machine's profiles.
    "agents": agents_group.agents,
    # The stall section's own numbers (metrics-sections task 3): what
    # `summary.stall` says about the live journal, one line per repository. It
    # reports, like `agents`, and runs on its own flag only: the lines carry the
    # owner's own repositories and their idle hours, which would pin the
    # `--selftest` golden to this machine.
    "stall": stall_group.stall,
    # The Kiro section's own numbers (metrics-sections task 4): what
    # `summary.kiro` says about the live journal, one line per (kind, model). It
    # reports, like `agents` and `stall`, and runs on its own flag only: the lines
    # carry the owner's own Kiro calls, which would pin the `--selftest` golden to
    # this machine and push the run past its 60 s budget.
    "kiro-section": kiro_section.kiro_section,
}


def run_all(paths):
    """Everything `--selftest` prints: the source lines, the groups, the summary."""
    cache = SourceCache()
    failures = 0

    def report(ok, source, text, stream=None):
        nonlocal failures
        prefix = "[ok]  " if ok else "[fail]"
        if not ok:
            failures += 1
        print("%s %-9s %s" % (prefix, source, text), file=stream or sys.stdout)

    try:
        ledger, problems = load_ledger(cache, paths["ledger"], strict=True)
        by_outcome = {}
        for row in ledger:
            by_outcome[row["outcome"]] = by_outcome.get(row["outcome"], 0) + 1
        detail = ", ".join("%s=%d" % (key, by_outcome[key]) for key in sorted(by_outcome))
        report(True, "ledger", "%d rows (%s)" % (len(ledger), detail or "empty"))
    except DataError as exc:
        report(False, "ledger", str(exc), sys.stderr)

    try:
        rules, _ = load_rules(cache, paths["rules"], strict=True)
        by_status = {}
        for rule in rules:
            by_status[rule["status"]] = by_status.get(rule["status"], 0) + 1
        detail = ", ".join("%s=%d" % (key, by_status[key]) for key in sorted(by_status))
        report(True, "rules", "%d rules (%s)" % (len(rules), detail or "empty"))
    except DataError as exc:
        report(False, "rules", str(exc), sys.stderr)

    try:
        reviews, review_problems = load_reviews(cache, paths["reviews_dir"], strict=True)
        latest = reviews[-1]["date"] if reviews else "none"
        absence = "" if os.path.isdir(paths["reviews_dir"]) else " (directory missing, empty state)"
        report(True, "reviews", "%d file(s), latest %s%s" % (len(reviews), latest, absence))
        for review in reviews:
            for index, entry in enumerate(review["decide"], 1):
                if not str(entry.get("id") or "").strip():
                    report(False, "reviews", "%s: decide[%d] has no id" % (review["file"], index))
    except DataError as exc:
        report(False, "reviews", str(exc), sys.stderr)

    try:
        if os.path.exists(paths["evals"]):
            evals, _ = load_evals(cache, paths["evals"], strict=True)
            report(True, "evals", "%d rows" % len(evals))
        else:
            report(True, "evals", "not found - empty state allowed (%s)" % paths["evals"])
    except DataError as exc:
        report(False, "evals", str(exc), sys.stderr)

    try:
        if os.path.exists(paths["overhead"]):
            overhead_rows, _ = load_overhead(cache, paths["overhead"], strict=True)
            overhead = build_overhead(overhead_rows, [], [])
            report(True, "overhead",
                   "%d row(s): %d session(s), %d priced, %d covered, %d unpriced; "
                   "residual %s RUB over %d priced day(s) of %d; credits %s" % (
                       len(overhead_rows), overhead["sessions"], overhead["pricedSessions"],
                       overhead["coveredSessions"], overhead["unpricedSessions"],
                       "n/a" if overhead["residualRub"] is None else "%.2f" % overhead["residualRub"],
                       overhead["pricedDays"], overhead["days"],
                       "n/a" if overhead["credits"] is None else "%.2f" % overhead["credits"]))
            for warning in overhead["warnings"]:
                print("       warning: %s" % warning)
            # Property 2 of design.md, on the live payload: what the project
            # pages show adds up to the account-level session sum, to a kopeck.
            # The residual has no repository dimension and is outside both sides.
            built = _built_payload(paths, cache)
            projects = built["summary"]["projects"]
            summed = _sum_known([item.get("overheadRub") for item in projects])
            session_rub = built["summary"]["overhead"]["sessionRub"]
            same = (summed is None and session_rub is None) or (
                summed is not None and session_rub is not None
                and abs(summed - session_rub) <= 0.01)
            report(same, "overhead-sum",
                   "sum(projects[].overheadRub) %s == overhead.sessionRub %s over %d project(s)" % (
                       "n/a" if summed is None else "%.4f" % summed,
                       "n/a" if session_rub is None else "%.4f" % session_rub,
                       len(projects)))
            # Requirement 9.4 on the live payload: every project's total is the
            # sum of the parts that are known, to a kopeck. A project with no
            # credit line is checked on the measured parts it does have.
            checked, mismatched = 0, []
            for item in projects:
                parts = [item.get(name) for name in
                         ("costRub", "overheadRub", "creditsRub") if item.get(name) is not None]
                if not parts:
                    continue
                checked += 1
                if item.get("totalRub") is None or abs(item["totalRub"] - sum(parts)) > 0.01:
                    mismatched.append(item.get("repo") or "(no repo)")
            report(checked > 0 and not mismatched, "credits-sum",
                   "%d project(s): totalRub == costRub + overheadRub + creditsRub within "
                   "0.01%s" % (checked, "" if not mismatched else "; broken: " + ", ".join(mismatched)))
        else:
            report(True, "overhead", "not found - empty state allowed (%s)" % paths["overhead"])
    except DataError as exc:
        report(False, "overhead", str(exc), sys.stderr)

    from harness.selftest.support import load_pricing
    live_pricing = load_pricing(cache, paths["pricing"])[0] if paths.get("pricing") else None
    failures += pricing_group.pricing(paths)
    failures += specs_group.specs()
    failures += freshness_group.freshness()
    failures += sync_group()
    failures += status_group.status()
    failures += account_group.account()
    failures += spend_group(live_pricing)
    # The reconcile's numbers, so the blind spot the ingest can only name once
    # per pass (`.opencode/specs/metrics-reconcile` task 3) is visible here too.
    failures += reconcile_group.reconcile(paths)
    # The Kiro credit reconciliation (`.opencode/specs/metrics-kiro-ingest` 4):
    # the journal's `creditSplit` sum against an independent recount of the store.
    failures += kiro_group.kiro(paths)
    from harness.selftest.sessions import session_window; failures += session_window(paths)
    # `agents` is not called here: it prints one line per role (81 today) and pushes
    # the run past the design's 60 s budget («Стоимость»). It is its own flag,
    # `--selftest-agents`, like the `overhead` group that needs a fixture.

    try:
        state = _built_payload(paths, cache)
        summary = state["summary"]
        work = summary["workP90"]
        fix = summary["fixShare"]
        report(True, "summary",
               "merged=%d workP90=%s (n=%d, %s) fixShare=%s (%s) violations=%d credits=%.2f" % (
                   summary["counts"]["merged"],
                   "n/a" if work["value"] is None else "%.1f min" % work["value"],
                   work["n"], work["status"],
                   "n/a" if fix["value"] is None else "%.1f%%" % fix["value"],
                   fix["status"],
                   summary["violations"]["total"],
                   summary["credits"]["total"] or 0.0))
        for warning in state["warnings"][:10]:
            print("       warning: %s" % warning)
    except DataError as exc:
        report(False, "summary", str(exc), sys.stderr)

    try:
        # `summary.freshness` and `summary.tokens` left the document with their
        # blocks (live-dashboard 18): the freshness group above already checks
        # that behaviour on its own fixtures, and the cost line carries the
        # priced rows the token counts were derived from.
        summary = _built_payload(paths, cache)["summary"]
        cost = summary["cost"]

        def rub(value):
            return "n/a" if value is None else "%.4f" % value

        share = "n/a" if cost["deepSharePct"] is None else "%.1f%%" % cost["deepSharePct"]
        coverage = "n/a" if cost["coveragePct"] is None else "%.1f%%" % cost["coveragePct"]
        report(True, "cost",
               "%d priced row(s), %s RUB (work %s, routine %s, deep %s = %s of the bill); "
               "coverage %s of %d row(s); %s foreign request(s); %d task(s) with %d unfiltered request(s)" % (
                   cost["pricedTasks"], rub(cost["totalRub"]), rub(cost["workRub"]),
                   rub(cost["gateRoutineRub"]), rub(cost["gateDeepRub"]), share,
                   coverage, cost["tasksWithCostField"],
                   "n/a" if cost["foreignRequests"] is None else cost["foreignRequests"],
                   cost["unfilteredTasks"],
                   "n/a" if cost["unfilteredRequests"] is None else cost["unfilteredRequests"]))
    except DataError as exc:
        report(False, "cost", str(exc), sys.stderr)

    if failures:
        print("SELFTEST failed: %d source(s) with problems" % failures, file=sys.stderr)
        return 1
    print("SELFTEST ok")
    return 0
