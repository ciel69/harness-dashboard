"""Fixture checks for the credit valuation, one line per property (group:

    py -3 serve.py --selftest-pricing

The fixtures are the owner test of this contract: a valid file with three
packages on one day and two FX dates, a broken file that must be refused naming
its field, and synthetic credit rows that prove the rate and the FX rate are
chosen independently. The live price file only has to be readable: absent is the
documented empty state, invalid is a failure.

The second half of the same contract - Requirement 9, credits in every total and
nowhere else - is `credit_totals` in `credit.py`, because it is the group
`--selftest-credit` runs on its own.
"""
import json
import os
import sys

from harness.config import BASE_DIR
from harness.domain.credits import attach_credit_estimates, build_valuation, rate_at, \
    rate_ref, rate_selection
from harness.selftest.credit import credit_totals
from harness.selftest.fixtures import CREDIT_COST_FIELDS, PRICING_BROKEN, \
    PRICING_FIXTURES, PRICING_INVALID_FIELD, PRICING_SAMPLE
from harness.selftest.support import SourceCache, build_overhead, build_summary, \
    credit_rows, load_overhead, load_pricing, _validate_pricing
from harness.sources.pricing import PRICING_INVALID
from harness.util.numbers import round2, round4


def pricing(paths):
    """Fixture checks for the credit valuation, one line per property."""
    cache = SourceCache()
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-15s %-10s %s" % ("[ok]  " if ok else "[fail]", "credits-pricing", name,
                                     text))

    live_path = paths.get("pricing")
    live, live_problems = load_pricing(cache, live_path) if live_path \
        else (None, [])
    live_invalid = any(str(code).startswith(PRICING_INVALID) for code in live_problems or ())
    if live:
        report(True, "live", "%d tier(s), %d fx rate(s) from %s" % (
            len(live["tiers"]), len(live["fx"]), live_path))
    elif live_invalid:
        report(False, "live", "the live price file is invalid: %s (%s)" % (
            (live_problems or ["?"])[0], live_path))
    else:
        report(True, "live", "not found - empty state allowed, valuationStatus=missing (%s)"
               % live_path)

    sample_path = os.path.join(PRICING_FIXTURES, PRICING_SAMPLE)
    sample, sample_problems = load_pricing(cache, sample_path)
    if sample is None:
        report(False, "sample", "fixture unusable: %s (%s)" % (
            (sample_problems or ["?"])[0], sample_path))
        print("SELFTEST-CREDITS-PRICING failed: the sample fixture is unreadable",
              file=sys.stderr)
        return failures
    tier_days = sorted({tier["validFrom"] for tier in sample["tiers"]})
    fx_days = sorted({entry["validFrom"] for entry in sample["fx"]})
    report(len(sample["tiers"]) == 3 and len(tier_days) == 1 and len(fx_days) == 2,
           "sample", "%d tier(s) on %s, %d fx rate(s) %s" % (
               len(sample["tiers"]), ", ".join(tier_days), len(fx_days),
               " -> ".join(fx_days)))

    # Synthetic credit rows: before the first period, between the FX dates, after
    # the later FX date, after a tier appended below, and one without a date.
    rows = [
        {"source": "synthetic/before-period", "date": "2026-09-20", "credits": 100.0},
        {"source": "synthetic/between-fx", "date": "2026-10-05", "credits": 1000.0},
        {"source": "synthetic/after-fx", "date": "2026-10-20", "credits": 500.0},
        {"source": "synthetic/november", "date": "2026-11-05", "credits": 400.0},
        {"source": "synthetic/no-date", "date": None, "credits": 100.0},
    ]
    valuation = build_valuation(rows, sample)
    first_tier = min(sample["tiers"], key=lambda item: item["id"])
    later_fx = max(sample["fx"], key=lambda entry: entry["validFrom"])

    # Property 2: the tier comes from the older period, the FX rate from the
    # newer one - one date would decide both if the selection were not separate.
    rate, ref = rate_at(sample, "2026-10-20")
    expected_ref = "tier:%s@%s/fx@%s" % (
        first_tier["id"], first_tier["validFrom"], later_fx["validFrom"])
    expected_rate = first_tier["usdPerCredit"] * later_fx["rubPerUsd"]
    report(first_tier["validFrom"] != later_fx["validFrom"]
           and ref == expected_ref and rate is not None
           and abs(rate - expected_rate) < 1e-12
           and any(item["rateRef"] == expected_ref for item in valuation["rateRefs"]),
           "select", "2026-10-20 -> %s at %.4f RUB/credit (tier dated %s, fx dated %s)" % (
               ref, rate or 0.0, first_tier["validFrom"], later_fx["validFrom"]))

    reasons = {item["source"]: item["unpricedReason"] for item in valuation["unpriced"]}
    report(reasons.get("synthetic/before-period") == "no-pricing-period"
           and reasons.get("synthetic/no-date") == "no-date"
           and len(valuation["unpriced"]) == 2
           and "synthetic/after-fx" not in reasons,
           "unpriced", "before the first period -> no-pricing-period, no date -> no-date; "
           "%.2f credit(s) stay out of the estimate" % valuation["unpricedCredits"])

    priced_rows = [row for row in rows if row["date"] and rate_at(sample, row["date"])[0]]
    want_credits = round4(sum(row["credits"] for row in rows))
    want_estimated = round4(sum(row["credits"] for row in priced_rows))
    want_rub = round2(sum(row["credits"] * rate_at(sample, row["date"])[0]
                          for row in priced_rows))
    empty = build_valuation([], sample)
    report(valuation["credits"] == want_credits
           and valuation["estimatedCredits"] == want_estimated
           and valuation["estimatedRows"] == len(priced_rows)
           and valuation["rows"] == len(rows)
           and valuation["estimatedRub"] == want_rub
           and valuation["coveragePct"] == round2(100.0 * want_estimated / want_credits)
           and valuation["unpricedCredits"] == round4(want_credits - want_estimated)
           and empty["estimatedRub"] is None and empty["coveragePct"] is None,
           "coverage", "%s of %s credit(s) priced (%.2f%%), %.2f RUB over %d of %d row(s); "
           "nothing priced -> estimatedRub null, coveragePct null" % (
               valuation["estimatedCredits"], valuation["credits"],
               valuation["coveragePct"], valuation["estimatedRub"],
               valuation["estimatedRows"], valuation["rows"]))

    # Property 4: the estimate is labelled everywhere it appears, and the block
    # has exactly the documented keys - no `costRub` alias, no stray field.
    rate_ref_keys = {"rateRef", "credits", "rub", "estimateConfidence",
                     "usdPerCredit", "rubPerUsd", "tierValidFrom", "fxValidFrom"}
    expected_keys = {"estimatedRub", "credits", "estimatedCredits", "estimatedRows", "rows",
                     "coveragePct", "rateRefs", "rowEstimates", "unpricedCredits", "unpriced",
                     "estimateConfidence", "periodStart", "periodEnd", "warnings"}
    refs_ok = all(entry["estimateConfidence"] == "estimate"
                  and set(entry) == rate_ref_keys
                  for entry in valuation["rateRefs"])
    unpriced_ok = all(set(item) == {"date", "source", "credits", "unpricedReason"}
                      for item in valuation["unpriced"])
    report(set(valuation) == expected_keys
           and valuation["estimateConfidence"] == "estimate"
           and refs_ok and unpriced_ok
           and valuation["periodStart"] == "2026-09-20"
           and valuation["periodEnd"] == "2026-11-05",
           "contract", "%d keys, every rateRef and the block are 'estimate', period %s..%s" % (
               len(valuation), valuation["periodStart"], valuation["periodEnd"]))

    # Property 6: the per-row estimate is the aggregate cut into ledger rows -
    # the same rate_at, the same UTC day, and a sum that cannot drift beyond one
    # rounding step per row.
    row_keys = {"key", "date", "credits", "rub", "rateRef", "estimateConfidence",
                "reason"}
    by_key = {item["key"]: item for item in valuation["rowEstimates"]}
    estimate_count = len(valuation["rowEstimates"])
    summed = round2(sum(item["rub"] for item in valuation["rowEstimates"]
                        if item["rub"] is not None))
    drift = abs(summed - (valuation["estimatedRub"] or 0.0))
    between_rate = rate_at(sample, "2026-10-05")[0]
    after_rate = rate_at(sample, "2026-10-20")[0]
    report(set(by_key) == {row["source"] for row in rows}
           and estimate_count == len(rows)
           and all(set(item) == row_keys and item["estimateConfidence"] == "estimate"
                   for item in valuation["rowEstimates"])
           and by_key["synthetic/between-fx"]["rub"] == round2(1000.0 * between_rate)
           and by_key["synthetic/after-fx"]["rub"] == round2(500.0 * after_rate)
           and by_key["synthetic/after-fx"]["rateRef"] == expected_ref
           and by_key["synthetic/before-period"]["reason"] == "no-pricing-period"
           and by_key["synthetic/before-period"]["rub"] is None
           and by_key["synthetic/no-date"]["reason"] == "no-date"
           and by_key["synthetic/no-date"]["rub"] is None
           and drift <= 0.005 * estimate_count,
           "per-row", "%d row estimate(s) sum to %s RUB against estimatedRub %s RUB "
           "(drift %.4f <= %.4f); before-period -> no-pricing-period, no date -> "
           "no-date, both null" % (
               estimate_count, summed, valuation["estimatedRub"], drift,
               0.005 * estimate_count))

    # Property 7: the join onto `/api/state` is by `key`, the last duplicate row
    # wins, and a creditless row says `no-credits` instead of a fake zero.
    join_ledger = [
        {"key": "fixture/t1", "costRub": 5.0, "credits": 4.0,
         "createdAt": "2026-11-17T10:00:00Z"},
        {"key": "fixture/t2", "costRub": 1.0, "credits": None, "createdAt": None},
        {"key": "fixture/t1", "costRub": 5.0, "credits": 6.0,
         "createdAt": "2026-11-17T11:00:00Z"},
    ]
    joined_valuation = build_valuation(credit_rows(join_ledger, []), sample)
    joined_rows = attach_credit_estimates([dict(row) for row in join_ledger],
                                          joined_valuation)
    winner = {item["key"]: item for item in joined_valuation["rowEstimates"]}["fixture/t1"]
    estimate_keys = {"rub", "rateRef", "estimateConfidence", "reason"}
    report(len(joined_valuation["rowEstimates"]) == 2
           and all(set(row["creditsEstimate"]) == estimate_keys for row in joined_rows)
           and joined_rows[0]["creditsEstimate"]["rub"] == round2(6.0 * after_rate)
           and joined_rows[2]["creditsEstimate"] == joined_rows[0]["creditsEstimate"]
           and joined_rows[0]["creditsEstimate"] == {
               "rub": winner["rub"], "rateRef": winner["rateRef"],
               "estimateConfidence": "estimate", "reason": None}
           and joined_rows[1]["creditsEstimate"]["reason"] == "no-credits"
           and joined_rows[1]["creditsEstimate"]["rub"] is None
           and [row["costRub"] for row in joined_rows] == [5.0, 1.0, 5.0],
           "row-join", "ledger rows carry {rub, rateRef, estimateConfidence, reason}; "
           "duplicate key keeps the last row (%s RUB), creditless row -> no-credits, "
           "costRub untouched" % joined_rows[0]["creditsEstimate"]["rub"])

    # Property 5: the tooltip numbers come from the very entries the rubles were
    # computed from, never from the text of `rateRef`. Expected groups are rebuilt
    # from the selections, then compared field by field.
    expected_groups = {}
    for row in rows:
        if not row["date"]:
            continue
        tier, fx_entry = rate_selection(sample, row["date"])
        if tier is None:
            continue
        expected_groups.setdefault(rate_ref(tier, fx_entry), {
            "usdPerCredit": tier["usdPerCredit"], "rubPerUsd": fx_entry["rubPerUsd"],
            "tierValidFrom": tier["validFrom"], "fxValidFrom": fx_entry["validFrom"]})
    numbers_ok = bool(expected_groups) and \
        set(expected_groups) == {entry["rateRef"] for entry in valuation["rateRefs"]} and \
        all(entry[name] == expected_groups[entry["rateRef"]][name]
            for entry in valuation["rateRefs"]
            for name in ("usdPerCredit", "rubPerUsd", "tierValidFrom", "fxValidFrom"))
    report(numbers_ok, "rates", "%d rate group(s) carry the tier price and the FX rate "
           "they were priced with, not a reading of rateRef" % len(valuation["rateRefs"]))
    for entry in valuation["rateRefs"]:
        print("       %s: usdPerCredit=%g, rubPerUsd=%g, tierValidFrom=%s, "
              "fxValidFrom=%s -> %g RUB/credit" % (
                  entry["rateRef"], entry["usdPerCredit"], entry["rubPerUsd"],
                  entry["tierValidFrom"], entry["fxValidFrom"],
                  entry["usdPerCredit"] * entry["rubPerUsd"]))

    # Property 2, the other half: a later tier moves only rows at or after it.
    grown_raw = json.loads(json.dumps(cache.read_json(sample_path)))
    grown_raw["tiers"].append({"id": "sub-20000", "credits": 20000, "usd": 380,
                               "validFrom": "2026-11-01"})
    grown, grown_problems = _validate_pricing(grown_raw)
    if grown is None:
        report(False, "append", "the grown price file was refused: %s"
               % (grown_problems or ["?"])[0])
        grown = sample

    def per_row(pricing_file):
        out = {}
        for row in rows:
            if not row["date"]:
                continue
            row_rate, row_ref = rate_at(pricing_file, row["date"])
            out[row["source"]] = [row_ref, None if row_rate is None
                                  else round2(row_rate * row["credits"])]
        return out

    before, after = per_row(sample), per_row(grown)
    untouched = all(before[key] == after[key] for key in before
                    if key != "synthetic/november")
    moved = after["synthetic/november"] != before["synthetic/november"] and \
        after["synthetic/november"][0] == "tier:sub-20000@2026-11-01/fx@%s" % later_fx["validFrom"]
    grown_valuation = build_valuation(rows, grown)
    report(untouched and moved
           and grown_valuation["estimatedRub"] == round2(
               valuation["estimatedRub"] - before["synthetic/november"][1]
               + after["synthetic/november"][1]),
           "append", "tier 2026-11-01 appended: earlier rows unchanged (%s stays %s RUB), "
           "2026-11-05 %s %s RUB -> %s %s RUB, total %s -> %s RUB" % (
               before["synthetic/after-fx"][0], before["synthetic/after-fx"][1],
               before["synthetic/november"][0], before["synthetic/november"][1],
               after["synthetic/november"][0], after["synthetic/november"][1],
               valuation["estimatedRub"], grown_valuation["estimatedRub"]))

    broken_path = os.path.join(PRICING_FIXTURES, PRICING_BROKEN)
    broken, broken_problems = load_pricing(cache, broken_path)
    expected_code = PRICING_INVALID + PRICING_INVALID_FIELD
    report(broken is None and broken_problems == [expected_code], "invalid",
           "expected refusal: %s from %s" % (
               (broken_problems or ["no code"])[0], os.path.basename(broken_path)))

    # Property 1: the price file may not move a single measured ruble. It does
    # add fields of its own now (Requirement 9), so the comparison is over the
    # measured keys: everything else must be byte-identical.
    overhead_path = os.path.join(BASE_DIR, "tests", "fixtures", "overhead",
                                 "overhead.sample.jsonl")
    overhead_rows = []
    if os.path.exists(overhead_path):
        overhead_rows, _ = load_overhead(cache, overhead_path)
    overhead = build_overhead(overhead_rows, [], [])
    ledger = [
        {"key": "fixture/t1", "repo": "fixture", "task": "t1", "outcome": "merged",
         "costReported": 1, "costRub": 5.0, "costWorkRub": 3.0, "credits": 4.0,
         "costGateRoutineRub": 1.0, "costGateDeepRub": 1.0,
         "createdAt": "2026-11-17T10:00:00Z"},
        {"key": "fixture/t2", "repo": "fixture", "task": "t2", "outcome": "merged",
         "costReported": 1, "costRub": 2.5, "costWorkRub": 2.5, "credits": 1.5,
         "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0,
         "createdAt": "2026-11-17T12:00:00Z"},
    ]
    without = build_summary(ledger, [], [], [], overhead, [])
    priced = build_summary(ledger, [], [], [], overhead, [],
                           pricing=sample, overhead_rows=overhead_rows)
    measured_unchanged = all(
        without["cost"].get(name) == priced["cost"].get(name)
        for name in without["cost"]
        if name not in CREDIT_COST_FIELDS)
    report(measured_unchanged
           and without["overhead"]["totalRub"] == priced["overhead"]["totalRub"]
           and "estimatedRub" not in priced["cost"]
           and without["credits"]["valuationStatus"] == "missing"
           and priced["credits"]["valuationStatus"] == "ok"
           and priced["credits"]["valuation"] is not None
           and without["cost"]["creditsRub"] is None
           and without["cost"]["totalWithCreditsRub"] == without["cost"]["totalRub"]
           and priced["cost"]["creditsRub"] is not None
           and priced["cost"]["totalWithCreditsRub"] > priced["cost"]["totalRub"],
           "property-1", "cost %s RUB and overhead %s RUB identical with and without a price "
           "file; valuationStatus missing -> ok, estimatedRub stays outside cost; "
           "creditsRub %s -> %s RUB, totalWithCreditsRub %s -> %s RUB" % (
               priced["cost"]["totalRub"], priced["overhead"]["totalRub"],
               without["cost"]["creditsRub"], priced["cost"]["creditsRub"],
               without["cost"]["totalWithCreditsRub"], priced["cost"]["totalWithCreditsRub"]))

    # The aggregate is ledger + overhead, while `rowEstimates` is the ledger half
    # only: summing it lands on the ledger part, never on the total, so an
    # overhead session can never be counted twice nor lost.
    valuation_rows = priced["credits"]["valuation"]
    split = credit_rows(ledger, overhead_rows)
    ledger_part = round2(sum(row["credits"] * (rate_at(sample, row["date"])[0] or 0.0)
                             for row in split if row["ledger"] and row["date"]))
    row_sum = round2(sum(item["rub"] for item in valuation_rows["rowEstimates"]
                         if item["rub"] is not None))
    overhead_part = round2((valuation_rows["estimatedRub"] or 0.0) - ledger_part)
    report({item["key"] for item in valuation_rows["rowEstimates"]}
           == {row["key"] for row in ledger}
           and len(valuation_rows["rowEstimates"]) == len(ledger)
           and abs(row_sum - ledger_part) <= 0.005 * len(valuation_rows["rowEstimates"])
           and overhead_part > 0
           and round2(ledger_part + overhead_part) == valuation_rows["estimatedRub"],
           "overhead-split", "rowEstimates sums to %s RUB (ledger part), aggregate %s RUB "
           "adds %s RUB of kind=kiro overhead rows that are not duplicated" % (
               row_sum, valuation_rows["estimatedRub"], overhead_part))

    failures += credit_totals(sample)

    if failures:
        print("SELFTEST-CREDITS-PRICING failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures
