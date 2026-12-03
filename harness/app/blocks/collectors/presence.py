"""`collectors/presence.py` - `agents.presence`: who works now, and where.

`agents-live` 1 adds the loupe `summary.agents` cannot give: the role section is
a thirty-day aggregate, while this block is one row per session with the age of
its last event (`views/presence.build_block`). The two are separate blocks and
separate document paths for that reason (design, D-1):
`summary.presence` independent of `summary.agents`, whose path `agents.summary`
owns - a nested path is a registry conflict and `build()` would refuse the whole
registry at import (`harness/app/blocks/registry.py:64-85`).

`needs=("journalSessions", "journal", "presence")`: `journalSessions` is the
block's one read of the journal's `sessions` table, the label the published
table names for this row (`live-dashboard/design.md:148`), which
`tests/test_blocks_complete.py` compares with `list(descriptor.needs)`
literally. The other two are marks, not reads this collector spells: `journal`
is keyed by `MAX(events.id)` and `presence` by `MAX(presence.received_at)`
(`harness-in-vm` R4.9), so a row the ingest writes over HTTP moves the block's
fingerprint the same way a file write does - and `journal` is the wide read the
registry already dispatches, so its key costs no second query.

`clock="minute"`: the age of a session is "now minus `last_event_at`", so the
threshold crosses a row with no write to any source. The three clock-derived
paths (`rows[].ageMinutes`, `rows[].active`, `matrix[].live`) are masked out of
the revision (`views/volatile.HASH_MASKS`), so those scalars alone do not move
it - but the row order is clock-derived too, so two rows whose ages cross can
swap places on a tick that changes no data, and that does move the revision.

Read-only by construction: one guarded read, no file of its own.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.views import presence as presence_view

ID = "agents.presence"


def collect(ctx):
    """`summary.presence`: the session rows, their ages and the agent x project map."""
    sessions_read = ctx.reads.read("journalSessions").data or {}
    return BlockResult(
        data={"summary": {"presence": presence_view.build_block(
            sessions_read.get("sessions") or [], ctx.now)}},
        warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.presence",),
        needs=("journalSessions", "journal", "presence"),
        collector=collect,
        clock="minute",
    ),
)
