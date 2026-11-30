"""`collectors/presence.py` - `agents.presence`: who works now, and where.

`agents-live` 1 adds the loupe `summary.agents` cannot give: the role section is
a thirty-day aggregate, while this block is one row per session with the age of
its last event (`views/presence.build_block`). The two are separate blocks and
separate document paths for that reason (design, D-1):
`summary.presence` independent of `summary.agents`, whose path `agents.summary`
owns - a nested path is a registry conflict and `build()` would refuse the whole
registry at import (`harness/app/blocks/registry.py:64-85`).

`needs=("journal",)` is the block's one read, and it is the wide one on purpose:
the `journal` read hands over the journal's `sessions` table as `SELECT *`
(`harness/sources/journal.py:268`, key `sessions` of the return at `:314-319`),
which is where `last_event_at`, `liveness`, `repo`, `spec`, `task_key` and
`parent_session_id` live. The narrow `journalSessions` label projects
`SESSION_COLUMNS` (`journal.py:57-61`: `id`, `runtime`, `session_id`,
`models_json`, `purpose`, `credits`, `credit_kind`, `started_at`, `ended_at`,
`dispatch_id`, `agent`, `role`, `origin`, `attrs_json`) and carries none of the
six, so a block declared on it would print every row without an age; reading
`journal` outside `needs` is `UndeclaredRead` (`guarded.py:73-75`).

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
    journal = ctx.reads.read("journal").data or {}
    return BlockResult(
        data={"summary": {"presence": presence_view.build_block(
            journal.get("sessions") or [], ctx.now)}},
        warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.presence",),
        needs=("journal",),
        collector=collect,
        clock="minute",
    ),
)
