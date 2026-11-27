"""`collectors/sessions.py` - `sessions.summary`: who called the sessions.

`views/summary.py:build_summary` has always built a `summary.sessions` fragment
(`views/sessions.py:build_sessions_block`) out of two reads: the store's session
facts (`sources/sessions.read_session_facts`) and the journal's `sessions` rows
(`sources/journal.read_journal_sessions`). After the live-dashboard split no block
carried that path any more, so the section existed in the module and in no
document. This block owns it: `metrics-caller` 1+2 is the first consumer of the
caller attribution, `metrics-sections` renders the other sections beside it.

`needs=("sessionFacts", "journalSessions")` is the pair the block reads - the
store's facts and the rows a runtime outside the store (Kiro) left in the
journal. `clock="minute"`: a row's `liveness` is "now minus `last_event_at`", so a
session going stale changes this fragment with no write to any source.

Read-only by construction: both reads open their sources through `Reads`.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.views import sessions as sessions_view

ID = "sessions.summary"


def collect(ctx):
    """`summary.sessions`: the session count, origins, callers and their stats."""
    facts = ctx.reads.read("sessionFacts").data
    rows = ctx.reads.read("journalSessions").data
    return BlockResult(data={"summary": {"sessions": sessions_view.build_sessions_block(facts, rows)}},
                       warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.sessions",),
        needs=("sessionFacts", "journalSessions"),
        collector=collect,
        clock="minute",
    ),
)
