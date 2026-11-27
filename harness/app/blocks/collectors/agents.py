"""`collectors/agents.py` - `agents.summary`: the role section of the metrics.

`views/summary.py:build_summary` used to render a `summary.agents` fragment
(`views/agents.py`), and after the live-dashboard split no block carried that
path any more. This block owns it: `metrics-sections` task 2 publishes the
section `views/agents.build_block` builds, exactly as `sessions.summary` owns
`summary.sessions` beside it.

Three reads answer it and nothing else does:

* `profiles` - the agent profiles of the checkout's config, the `agents/*.md`
  files and `~/.kiro/agents/*.json`, read once per build by `sources/profiles`
  and carried on the `Snapshot` (a renderer never opens a config file);
* `journal` - the journal's own rows, of which this section reads two tables:
  `dispatches`, the role's work (how many, how many failed, the percentiles of
  a real finish, the tasks they moved, the money they recorded), and `gates`,
  the verdicts that judged it;
* `sessionFacts` + `journalSessions` - the store's facts and the journal's
  `sessions` rows, which the caller resolver joins a session's parent through,
  and which name the role a session ran as.

`clock="minute"`: the window is "now minus thirty days", and the session facts
carry a `liveness`/`last_event_at` that moves with the clock; the counter is
masked out of the revision (`views.volatile.HASH_MASKS`), so a tick alone frames
nothing. Not `slow` and not `inline`: the section is read by the agents page and
the bot, never inside the boot block.

Read-only by construction: every read goes through `Reads`; the profiles reader
opens each file `"r"` through `SourceCache` and never writes.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.views import agents as agents_view

ID = "agents.summary"


def collect(ctx):
    """`summary.agents`: one row per role with its profile, use and flags."""
    snapshot = ctx.reads.snapshot()
    journal = ctx.reads.read("journal").data
    return BlockResult(
        data={"summary": {"agents": agents_view.build_block(snapshot, journal,
                                                            ctx.now)}},
        warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.agents",),
        needs=("profiles", "journal", "sessionFacts", "journalSessions"),
        collector=collect,
        clock="minute",
    ),
)
