"""`collectors/spec_budget.py` - `spec-budget.summary`: the full price of a spec.

`.opencode/specs/spec-budget/tasks.md` task 2 publishes the section
`views/spec_budget.build_spec_budget` builds, exactly as `sessions.summary`,
`agents.summary`, `stall.summary` and `kiro.summary` own their sections beside
it.

Two reads answer it and nothing else does:

* `ledger` - the ledger's priced rows, whose `costRub` is the task half and whose
  `creditsEstimate.rub` is the parallel Kiro estimate (`tasksRub`,
  `tasksCreditsRub`, `merged`);
* `specRuns` - the producer's lifecycle markers
  (`sources/spec_runs.read_spec_runs`: `{"runs", "warnings"}`), which carry the
  conductor's rubles, its status and the gate count inside the run window.

The three parts are disjoint session sets by construction: the producer's
window search is bounded by the repository root and excludes the task worktree
paths, so the conductor's sessions and the task sessions never meet. The view
keeps the estimate apart from the bill; this collector only hands it the two
reads.

`clock="minute"`: an open marker reads "running since <start>", so a tick alone
does not change the answer, but the window and `now` an open marker is printed
against do - the same policy the other `minute` sections carry. Not `slow` and
not `inline`: the section is read by the projects page and is never part of the
boot block.

Read-only by construction: every read goes through `Reads`.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.views import spec_budget as spec_budget_view

ID = "spec-budget.summary"

# The reads the block declares: the ledger's task rows and the spec-run markers.
NEEDS = ("ledger", "specRuns")


def collect(ctx):
    """`summary.specBudget`: the ledger's specs priced as tasks + credits + conductor."""
    snapshot = ctx.reads.snapshot(["ledger", "specRuns"])
    return BlockResult(
        data={"summary": {"specBudget": spec_budget_view.build_spec_budget(
            snapshot.ledger, snapshot.spec_runs)}},
        warnings=ctx.reads.problems(),
    )


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.specBudget",),
        needs=NEEDS,
        collector=collect,
        clock="minute",
    ),
)
