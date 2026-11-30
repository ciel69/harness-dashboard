"""`collectors/presence.py` - `agents.presence`: who works now, and where.

`agents-live` 1 adds the loupe `summary.agents` cannot give: the role section is
a thirty-day aggregate, while this block is one row per session with the age of
its last event (`views/presence.build_block`). The two are separate blocks and
separate document paths for that reason (design, D-1):
`summary.presence` independent of `summary.agents`, whose path `agents.summary`
owns - a nested path is a registry conflict and `build()` would refuse the whole
registry at import (`harness/app/blocks/registry.py:64-85`).

`needs=("journalSessions",)` is the block's one read, and it is the label the
published table names for this row (`live-dashboard/design.md:148`), which
`tests/test_blocks_complete.py` compares with `list(descriptor.needs)` literally.
That label reads the journal's `sessions` table once
(`harness/sources/journal.py:read_journal_sessions`) and returns its rows under
`sessions`; `SESSION_COLUMNS` (`journal.py:57-69`) selects the facts this block
prints - `last_event_at` for the age, and `liveness`, `repo`, `spec`,
`task_key` and `parent_session_id` for the row and the matrix. The wide
`journal` read returns the same table as `SELECT *`, but it is the registry's
dispatch, gate and task read: one table does not need a second, heavier reader
for a block the design already places on `journalSessions`, and a label outside
`needs` is `UndeclaredRead` (`guarded.py:73-75`).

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
        needs=("journalSessions",),
        collector=collect,
        clock="minute",
    ),
)
