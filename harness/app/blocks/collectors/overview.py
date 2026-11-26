"""`collectors/overview.py` - the six blocks the overview page is cut from.

Every collector here calls the same view builders `assemble` in
`app/payload.py` calls, with the same content: `views/*` is not changed, the
blocks only decide who pays for a read. The shared work is in
`app/blocks/derived.py` - `overview.money`, `overview.trend` and
`overview.activity` take one `spend`, and the frame (window, counts, both
bucket series) is built once and cut into `overview.kpi`, `overview.violations`
and `overview.trend`.

`summary.efficiency` is produced by nobody: the widget's empty state is defined
by the path's absence, and that stays true. `generatedAt` (root and
`summary.generatedAt`) is the client's stamp after the merge, never a block's.

Read-only by construction: every value comes from a guarded read.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.domain.violations import add_stale_claims
from harness.sources.specs_on_disk import apply_journal_markers
from harness.views import activity as activity_view, money as money_view, \
    projects as projects_view, reconcile as reconcile_view, specs as specs_view, \
    spend_days as spend_days_view

# The labels the three money blocks share: the day series, the overhead block,
# the dispatch rows, the price file and the account row.
MONEY_NEEDS = ("ledger", "journal", "rules", "overhead", "dispatches", "pricing",
               "account")

# What `overview.kpi` takes off the frame.
KPI_PATHS = ("window", "counts", "workP90", "fixShare", "limits")


def _dates(frame):
    """The frame's own day window: every money series counts the same days."""
    return [bucket["start"] for bucket in frame["days"]]


def collect_kpi(ctx):
    """`overview.kpi`: the window, the counts and the three KPI chips."""
    frame = ctx.reads.derived("frame")
    return BlockResult(data={"summary": {path: frame[path] for path in KPI_PATHS}},
                       warnings=ctx.reads.problems())


def collect_violations(ctx):
    """`overview.violations`: the frame's kinds plus the journal's stale claims."""
    frame = ctx.reads.derived("frame")
    rows = ctx.reads.derived("rows")
    return BlockResult(
        data={"summary": {"violations":
                          add_stale_claims(frame["violations"], rows)}},
        warnings=ctx.reads.problems())


def collect_money(ctx):
    """`overview.money`: confirmed, estimated, the bound, and the task bill."""
    snapshot = ctx.reads.snapshot()
    frame = ctx.reads.derived("frame")
    rows = ctx.reads.derived("rows")
    overhead_block = ctx.reads.derived("overhead_block")
    money = money_view.build_money_block(
        snapshot, snapshot.overhead or (), dates=_dates(frame),
        estimator=spend_days_view.estimate_window,
        rates=spend_days_view.derive_model_rates(rows),
        account=snapshot.account)
    cost = projects_view.build_cost_block(snapshot, overhead_block, rows=rows)
    # The reconciliation codes `assemble` appends to `money.warnings`; each one
    # reads two of the blocks below, and the payload's own order is kept.
    money["warnings"] = (money.get("warnings") or []) + reconcile_view.warnings(
        {"money": money, "days": frame["days"], "overhead": overhead_block,
         "cost": cost})
    return BlockResult(
        data={"summary": {"money": money, "credits": ctx.reads.derived("credits"),
                          "cost": cost, "overhead": overhead_block}},
        warnings=ctx.reads.problems())


def collect_specs(ctx):
    """`overview.specs`: the disk scan joined with the ledger's dispatches."""
    journal = ctx.reads.read("journal").data
    snapshot = ctx.reads.snapshot()
    items = apply_journal_markers(snapshot.spec_items, journal.get("specItems") or [])
    warnings = list(ctx.reads.read("repos").problems) \
        + list(ctx.reads.read("specs").problems)
    return BlockResult(
        data={"summary": {"specsOnDisk": specs_view.build_specs_on_disk_block(
            snapshot, items, warnings, ctx.now)}},
        warnings=ctx.reads.problems())


def collect_trend(ctx):
    """`overview.trend`: both bucket series and the spend over the same days."""
    frame = ctx.reads.derived("frame")
    return BlockResult(
        data={"summary": {"days": frame["days"], "weeks": frame["weeks"],
                          "spend": ctx.reads.derived("spend")}},
        warnings=ctx.reads.problems())


def collect_activity(ctx):
    """`overview.activity`: the window's activity and its calendar year."""
    snapshot = ctx.reads.snapshot()
    frame = ctx.reads.derived("frame")
    activity = activity_view.build_activity_block(
        snapshot, ctx.reads.derived("spend"), _dates(frame), ctx.now,
        rows=ctx.reads.derived("rows"))
    return BlockResult(data={"summary": {"activity": activity}},
                       warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id="overview.kpi",
        carries=("summary.window", "summary.counts", "summary.workP90",
                 "summary.fixShare", "summary.limits"),
        needs=("ledger", "journal", "rules"),
        collector=collect_kpi,
        clock="day",
        inline=True,
        warm=True,
    ),
    BlockDescriptor(
        id="overview.violations",
        carries=("summary.violations",),
        needs=("ledger", "journal", "rules"),
        collector=collect_violations,
        clock="day",
        inline=True,
        warm=True,
    ),
    BlockDescriptor(
        id="overview.money",
        carries=("summary.money", "summary.credits", "summary.cost", "summary.overhead"),
        needs=MONEY_NEEDS,
        collector=collect_money,
        clock="day",
        inline=True,
        warm=True,
    ),
    BlockDescriptor(
        id="overview.specs",
        carries=("summary.specsOnDisk",),
        needs=("repos", "specs", "journal", "ledger"),
        collector=collect_specs,
        clock="day",
        inline=True,
        warm=True,
    ),
    BlockDescriptor(
        id="overview.trend",
        carries=("summary.days", "summary.weeks", "summary.spend"),
        needs=MONEY_NEEDS,
        collector=collect_trend,
        clock="day",
        inline=True,
        warm=True,
    ),
    BlockDescriptor(
        id="overview.activity",
        carries=("summary.activity",),
        needs=MONEY_NEEDS,
        collector=collect_activity,
        clock="day",
        inline=True,
        warm=True,
    ),
)
