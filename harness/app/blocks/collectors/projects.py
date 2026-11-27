"""`collectors/projects.py` - `projects.list`: the spec table and the per-repo bill.

`summary.specs` and `summary.projects` are one call of
`views.projects.build_projects_block`, exactly as `build_summary` makes it: the
same rows, the same priced overhead block and the same per-repo credit index.
The shared values come from `app/blocks/derived.py` (`rows`, `overhead_block`),
so this block never counts the lifecycle or the overhead a second time; only
the credit index, which no other block needs, is cut here - it is a pure
function of the rows, the overhead rows and the price file.

`clock="day"`: the credit index prices a row by the day of its `at` stamp, so a
day tick may change a figure and the block must be rebuilt then. It is not
inline (it is not on the first paint) and not warm (only the projects and money
pages subscribe).

Read-only by construction: every value comes from a guarded read.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.views import projects as projects_view, spend as spend_view

ID = "projects.list"


def collect(ctx):
    """`summary.specs` and `summary.projects` from the shared derived values."""
    rows = ctx.reads.derived("rows")
    snapshot = ctx.reads.snapshot()
    credits = spend_view.project_credit_index(
        spend_view.credit_rows(rows, snapshot.overhead,
                               spend_view.credit_repo_index(rows)),
        snapshot.pricing)
    specs, projects = projects_view.build_projects_block(
        snapshot, ctx.reads.derived("overhead_block"), credits, rows=rows)
    return BlockResult(
        data={"summary": {"specs": specs, "projects": projects}},
        warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.specs", "summary.projects"),
        needs=("ledger", "journal", "overhead", "dispatches", "pricing"),
        collector=collect,
        clock="day",
    ),
)
