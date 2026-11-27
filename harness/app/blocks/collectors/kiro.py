"""`collectors/kiro.py` - `kiro.summary`: the Kiro section of the metrics.

`metrics-sections` task 4 publishes `summary.kiro` (the `views/kiro.build_block`
section the design writes next to `summary.agents` and `summary.stall`), exactly
as `sessions.summary` owns `summary.sessions` beside it.

Three reads answer it and nothing else does:

* `journalSessions` - the journal's own `sessions` rows (`id`, `runtime`,
  `session_id`, `models_json`, `purpose`, `credits`, `credit_kind`,
  `started_at`, `ended_at`, `dispatch_id`, `agent`, `role`, `origin`,
  `attrs_json`), carried on the `Snapshot`; the section is cut from these;
* `journal` - the same journal's `dispatches` rows, which are the only verdict a
  session has (`exit_code`, `status`); a session without a dispatch is
  `ungraded`, never failed;
* the money half - `ledger`, `overhead`, `pricing` - because the rate the
  section prices credits with comes from the `credits` derived block's
  `valuation.rateRefs`, and that block is built from those three reads.

`clock="minute"`: the window is "now minus thirty days", so a tick alone moves
which sessions are inside it - the same policy `agents.summary` carries. Not
`slow` and not `inline`: the section is read by the agents page and the bot, and
its table is larger than `overhead`'s, so it is not part of the boot block.
`warm=False` by default: nothing builds it without a subscriber.

Read-only by construction: every read goes through `Reads`.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.views import kiro as kiro_view

ID = "kiro.summary"

# The reads the block declares: the sessions, the dispatches that judge them,
# and the money half the rate is taken from.
NEEDS = ("journalSessions", "journal", "ledger", "overhead", "pricing")


def collect(ctx):
    """`summary.kiro`: the window's Kiro sessions, their kinds and their credits."""
    snapshot = ctx.reads.snapshot(["journalSessions"])
    journal = ctx.reads.read("journal").data
    credits = ctx.reads.derived("credits") or {}
    return BlockResult(
        data={"summary": {"kiro": kiro_view.build_block(snapshot, journal,
                                                        credits, ctx.now)}},
        warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.kiro",),
        needs=NEEDS,
        collector=collect,
        clock="minute",
    ),
)
