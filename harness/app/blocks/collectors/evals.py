"""`collectors/evals.py` - the two blocks the evals page is cut from.

`evals.runs` carries the run rows themselves and the counters `views.summary`
builds over them; `evals.setup` carries the runner's task picker and the Orca
spaces of the fixture repo.

`summary.evals` comes from `views.summary.build_frame` over **empty** lifecycle
rows: the counters count eval rows (`runs`, `rows`, `tasks`, `lastRun`,
`lastRunPassRate`, `lastRunRows`) and never the ledger, so handing the frame no
rows at all keeps the block off every money and violation read. The frame is
built here, not copied: `build_frame` stays the one definition of the eval
counters, exactly as `assemble` calls it.

The task picker is the `eval-tasks` read (`sources/evals.load_eval_tasks` over
`tasks.json` beside `EVAL_SCRIPT`); the spaces are `sources/orca.load_orca_spaces`
over the Orca state file the block's own `paths` name, so the fixture's record
drives the fixture's block and the process's record drives the live one. Both
carried fields are listed in `views.volatile.VOLATILE` as machine-local values a
golden may not carry, so the block revision (which masks through that same
table) does not move when the picker's file changes; the read still re-runs, and
the next rebuild carries the new list.

Read-only by construction: every value comes from a guarded read or from a file
the path map names.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.sources.orca import load_orca_spaces
from harness.views.summary import build_frame

RUNS_ID = "evals.runs"
SETUP_ID = "evals.setup"


def collect_runs(ctx):
    """`evals.runs`: the run rows and the frame's counters over them."""
    evals = ctx.reads.read("evals").data
    frame = build_frame(ctx.reads.snapshot(), [], None, ctx.now)
    return BlockResult(
        data={"evals": evals, "summary": {"evals": frame["evals"]}},
        warnings=ctx.reads.problems())


def collect_setup(ctx):
    """`evals.setup`: the task picker and the fixture repo's Orca spaces."""
    tasks = ctx.reads.read("eval-tasks").data
    spaces = load_orca_spaces(ctx.paths.get("orca"))
    return BlockResult(
        data={"evalTasks": list(tasks or ()), "orcaSpaces": spaces},
        warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=RUNS_ID,
        carries=("evals", "summary.evals"),
        needs=("evals",),
        collector=collect_runs,
        clock="none",
    ),
    BlockDescriptor(
        id=SETUP_ID,
        carries=("evalTasks", "orcaSpaces"),
        needs=("repos", "eval-tasks"),
        collector=collect_setup,
        clock="none",
    ),
)
