"""`collectors/tasks.py` - `tasks.rows`: the lifecycle rows with their claims.

The page's task table is the document's top-level `ledger`: one row per task -
the journal's own row when it has one, the ledger's file row otherwise - each
carrying its claim and its `source`, and the credit estimate the money blocks
already priced. This is `assemble`'s `rows` plus `attach_credit_estimates`,
with the same content (`views/*` is not changed), so the block and the old
document cannot drift apart.

`needs` names `overhead` and `pricing` for one reason: the credit estimate is
joined from the shared `credits` derived value, which is priced from those two
files. `overview.money` and `overview.trend` take the same `credits`, so the
price is computed once per fingerprint, not once per block.

`clock="minute"`: a row's `claim.minutesSinceStart` is "now minus the dispatch
start", and a claim's flags are read against the same "now". The block is
therefore rebuilt on the minute bucket - but the counter is masked out of the
revision (`views.volatile.HASH_MASKS`), so a rebuild that changes nothing but
the minute frames nothing, and the fresh counter rides along with the next real
frame instead of arriving as a frame of its own (requirements 3.4, 9.4).

Read-only by construction: every value comes from a guarded read.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.domain.credits import attach_credit_estimates

ID = "tasks.rows"


def collect(ctx):
    """The task table: the shared lifecycle rows and their credit estimates."""
    credits = ctx.reads.derived("credits") or {}
    # A copy, because the estimate is joined onto the rows the shared derived
    # value built: the store keeps that value for every block that asks, and
    # this block is the only one that decorates it.
    rows = [dict(row) for row in ctx.reads.derived("rows")]
    attach_credit_estimates(rows, credits.get("valuation"))
    return BlockResult(data={"ledger": rows}, warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("ledger",),
        needs=("ledger", "journal", "overhead", "pricing"),
        collector=collect,
        clock="minute",
    ),
)
