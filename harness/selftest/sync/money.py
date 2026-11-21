"""The money columns, the model currency and the spec markers (one line each).

A journal row's money comes from its `costs` row, which also carries the model
`work_breakdown` needs to resolve a work currency; a marker row is keyed by
(repo, spec name, number) while the task row carries a spec path and a sub-task
number. These are the cases that pin both hand-offs, in the order the pinned
output prints them.
"""
from harness.domain.money import work_breakdown
from harness.views.spend_days import build_spend

# The spec name the path-shaped cases meet: one bare name, three task shapes.
NAMED = "v3-strip-render-perf"


def check_money(journal, report):
    """Cases 5, 5b and 7: the money columns, the model currency, the marker num."""
    # 5. Money without a `costs` row is null, never 0.
    money_paths = journal.make_db(tasks=[journal.task("demo/m")],
                                  costs=[{"key": "demo/p", "cost_rub": 4.5, "credits": 2.0}])
    rows = {row["key"]: row for row in journal.read(money_paths)["rows"]}
    report(rows["demo/m"]["costRub"] is None and rows["demo/m"]["credits"] is None
           and rows["demo/m"]["costReported"] is None,
           "money-null", "no costs row -> costRub None, credits None (not 0)")
    report(rows["demo/m"]["model"] is None and rows["demo/m"]["runtime"] is None,
           "money-null-model", "no costs row -> model None, runtime None (stays unpriced)")

    # 5b. The money path needs the model: a `costs` row carries it, and without
    # it `work_breakdown` cannot resolve the work currency by role and swallows
    # the whole cost as unpriced. The regression pinned here is the live shape -
    # a PlusVibe work row of 8.16 RUB - which must land 8.16 in that day's `rub`
    # and add no unpriced row. The same row whose `costs` entry has no model
    # stays unpriced, because nothing else may guess the unit.
    model_day = "2026-11-18"
    model_dates = [model_day]
    model_pricing = {"tiers": [], "fx": [{"rubPerUsd": 82.2281, "validFrom": "2026-01-01"}],
                     "subscriptions": []}
    model_db = journal.make_db(
        tasks=[journal.task("demo/pv", created_at="2026-11-18T10:00:00Z"),
               journal.task("demo/nomodel", created_at="2026-11-18T10:00:00Z")],
        costs=[{"key": "demo/pv", "model": "plusvibe/deepseek-v4.1-flash-1017",
                "runtime": "opencode", "cost_rub": 8.16, "cost_work_rub": 8.16,
                "cost_gate_routine_rub": 0.0, "cost_gate_deep_rub": 0.0},
               {"key": "demo/nomodel", "model": None, "cost_rub": 5.0,
                "cost_work_rub": 5.0, "cost_gate_routine_rub": 0.0,
                "cost_gate_deep_rub": 0.0}])
    model_rows = journal.read(model_db)["rows"]
    by_model = {row["key"]: row for row in model_rows}
    model_spend = build_spend(model_rows, [], model_pricing, True, model_dates)
    model_day_row = model_spend["days"][0]
    pv_breakdown = work_breakdown(by_model["demo/pv"])
    no_breakdown = work_breakdown(by_model["demo/nomodel"])
    report(by_model["demo/pv"]["model"] == "plusvibe/deepseek-v4.1-flash-1017"
           and by_model["demo/pv"]["runtime"] == "opencode"
           and model_day_row["rub"] is not None
           and abs(model_day_row["rub"] - 8.16) <= 0.001
           and pv_breakdown[0] == 8.16 and pv_breakdown[3] == 0
           and model_spend["unpricedCurrency"]["rows"] == 1
           and no_breakdown[0] == 0.0 and no_breakdown[3] == 1
           and by_model["demo/nomodel"]["model"] is None,
           "model-currency", "costs.model -> row.model; work 8.16 RUB -> day rub %.2f, "
           "%d unpriced row (the model-less one); breakdown %s" % (
               model_day_row["rub"] or 0.0, model_spend["unpricedCurrency"]["rows"],
               pv_breakdown))

    # 7. Two tasks of one spec each read their OWN `spec_items` row, not the
    # last marker written for the spec; a task without a number gets None.
    split_db = journal.make_db(
        tasks=[journal.task("demo/3"), journal.task("demo/4"),
               journal.task("demo/x", task_num=None)],
        spec_items=[journal.marker("3", mark="x"), journal.marker("4", mark="~")])
    split = journal.read(split_db)["claims"]
    report((split.get("demo/3") or {}).get("specMarker") == "x"
           and (split.get("demo/4") or {}).get("specMarker") == "~"
           and (split.get("demo/x") or {}).get("specMarker") is None,
           "marker-per-num", "num 3 -> x, num 4 -> ~, no num -> None")
