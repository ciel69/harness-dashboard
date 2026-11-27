"""`collectors/money.py` - `money.by-project`, the slow lane's one block.

`summary.spendByProject` answers a different question from `summary.money`: the
money block says what the owner was billed, this one says which project the
store saw that money through. It is the expensive block of the registry - the
session store is a multi-gigabyte SQLite file, and the read is one pass over it -
so the descriptor is `slow=True` and the scheduler keeps it off the fast lane
(requirement 3.3). `overview.money` frames are never behind it.

**One assembly, one confirmation.** `confirmedRub` is the money block's own
figure, taken from the `money` this collector builds over the same reads, dates
and model rates `overview.money` builds - the residual's definition is
`confirmedRub - storeRub`, so the two must be the same build's numbers and never
two clock readings apart. The dates are the frame's own day window (`frame`),
and the rates come off the shared `rows`, so the project split cannot price a
session twice or name a second window.

**The reads are the source's.** The session rows and their own warnings come off
the `sessions` read, the allocation weights off `ccusage`, the bill off
`account`; `read_session_facts` - the 11.8 s read nothing carries - is never
called (design, "Не несёт ни один блок"). `views/*` is not changed: the page's
numbers are `assemble`'s, cut by owner.

Read-only by construction: every value comes from a guarded read.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.views import money as money_view, project_spend as spend_project_view, \
    spend_days as spend_days_view

# The block's read labels: the store, the bill, the weights and the shared money
# the residual is measured against. `journal` brings `ledger` with it, so the
# frame and the rows are reachable under the same closure.
NEEDS = ("sessions", "pricing", "account", "ccusage", "ledger", "journal",
         "rules", "overhead", "dispatches")


def collect_by_project(ctx):
    """`summary.spendByProject`: the store's per-project money and its residual."""
    snapshot = ctx.reads.snapshot()
    frame = ctx.reads.derived("frame")
    rows = ctx.reads.derived("rows")
    money = money_view.build_money_block(
        snapshot, snapshot.overhead or (),
        dates=[bucket["start"] for bucket in frame["days"]],
        estimator=spend_days_view.estimate_window,
        rates=spend_days_view.derive_model_rates(rows),
        account=snapshot.account)
    sessions = snapshot.sessions or {}
    block = spend_project_view.build_block(
        sessions.get("rows") or [], money.get("confirmedRub"),
        day=ctx.now.date().isoformat(), pricing=snapshot.pricing,
        warnings=sessions.get("warnings") or [], account=snapshot.account,
        external=snapshot.ccusage)
    return BlockResult(data={"summary": {"spendByProject": block}},
                       warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id="money.by-project",
        carries=("summary.spendByProject",),
        needs=NEEDS,
        collector=collect_by_project,
        clock="day",
        slow=True,
    ),
)
