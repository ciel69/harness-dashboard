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
literally. `journal` is a mark alone - keyed by `MAX(events.id)` - so a row the
ingest writes over HTTP moves the block's fingerprint the same way a file write
does, and it is the wide read the registry already dispatches, so its key costs
no second query. `presence` is the second mark and the snapshot itself: its key
is `MAX(presence.received_at)` (`harness-in-vm` R4.9) and its value is
`journal_writer/terminals.rows(now)`, published under
`summary.presence.terminals`. The read is declared and read through the guard,
never reached around it.

`clock="minute"`: the age of a session is "now minus `last_event_at`", so the
threshold crosses a row with no write to any source. The three clock-derived
paths (`rows[].ageMinutes`, `rows[].active`, `matrix[].live`) are masked out of
the revision (`views/volatile.HASH_MASKS`), so those scalars alone do not move
it - but the row order is clock-derived too, so two rows whose ages cross can
swap places on a tick that changes no data, and that does move the revision.
The snapshot's own `terminals[].ageSeconds` is masked for the same reason;
`terminals[].confirmed` is not, because it flips once at the TTL and that flip
is what the page must hear about without waiting for the next push.

Read-only by construction: two guarded reads, no file of its own.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.views import presence as presence_view

ID = "agents.presence"

# One snapshot row as `design.md` («TTL и "не подтверждено"») names it, from the
# table's own column (`journal_writer/terminals.rows` answers snake_case). This is
# the one join where a name changes, so it is written out here: the page reads both
# spellings (`web/src/widgets/agents-presence/model/presence.ts`), and the block's
# contract stays the camelCase row the design table names.
_TERMINAL_NAMES = (
    ("handle", "handle"),
    ("title", "title"),
    ("status", "status"),
    ("lastOutputAt", "last_output_at"),
    ("dispatchId", "dispatch_id"),
    ("receivedAt", "received_at"),
    ("ageSeconds", "ageSeconds"),
    ("source", "source"),
    ("dispatchKnown", "dispatch_known"),
    ("confirmed", "confirmed"),
)


def collect(ctx):
    """`summary.presence`: the session rows, their ages, the map and the snapshot."""
    sessions_read = ctx.reads.read("journalSessions").data or {}
    section = presence_view.build_block(sessions_read.get("sessions") or [], ctx.now)
    section["terminals"] = _terminals(ctx.reads.read("presence").data)
    return BlockResult(
        data={"summary": {"presence": section}},
        warnings=ctx.reads.problems())


def _terminals(rows):
    """The presence snapshot as the block's rows: `None` stays `None`, never `[]`.

    `terminals.rows` answers `None` when the snapshot cannot be read (no journal,
    a version 1 file) and `[]` when the table was read and named nobody; merging
    the two would turn "not configured" into "no worker is alive" (R4.3).
    """
    if rows is None:
        return None
    return [{name: row.get(key) for name, key in _TERMINAL_NAMES} for row in rows]


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.presence",),
        needs=("journalSessions", "journal", "presence"),
        collector=collect,
        clock="minute",
    ),
)
