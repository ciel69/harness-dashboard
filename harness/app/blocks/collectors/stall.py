"""`collectors/stall.py` - `stall.summary`: the idle-time section of the metrics.

`metrics-sections` task 3 publishes the section `views/stall.build_block`
builds, exactly as `sessions.summary` and `agents.summary` own `summary.sessions`
and `summary.agents` beside it.

One read answers it: `journal`, the journal's own rows. Two of its tables are
read - `dispatches`, the intervals each repository was busy in, and `tasks`, the
population a gap is counted against (`openTasks`). The `tasks` table arrives in
the same read and is not a second label: it is what the journal already opens.

`clock="minute"`: the window is "now minus seven days", so a tick alone moves
which dispatches are inside it - the same policy `agents.summary` carries. Not
`slow` and not `inline`: the idle-time section is read by the overview page and
is never part of the boot block.

Read-only by construction: every read goes through `Reads`.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.views import stall as stall_view

ID = "stall.summary"


def collect(ctx):
    """`summary.stall`: the busy/idle split and the largest gaps per repository."""
    snapshot = ctx.reads.snapshot()
    journal = ctx.reads.read("journal").data
    return BlockResult(
        data={"summary": {"stall": stall_view.build_block(snapshot, journal,
                                                          ctx.now)}},
        warnings=ctx.reads.problems(),
    )


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.stall",),
        needs=("journal",),
        collector=collect,
        clock="minute",
    ),
)
