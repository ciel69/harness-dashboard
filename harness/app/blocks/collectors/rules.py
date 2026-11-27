"""`collectors/rules.py` - `rules.list`: the rule registry on its own block.

`assemble` in `app/payload.py` carried `snapshot.rules` as one top-level path,
read once from `harness-rules.jsonl`; this block carries exactly that path, from
exactly that read (`Reads`' `rules` label, the same `load_rules` with
`outcome_of`), so the rules page reads it from the socket instead of a snapshot.

The path `rules` is also a *read label*: `needs=("rules",)` is the read,
`carries=("rules",)` is the document key, and one block owns both. No
`overview.*` block carries `rules` - they only read it - so the registry has
one owner for the path, which the owner test asserts.

`clock="none"`: a rule row holds no "now minus a stamp" figure, so no clock
bucket can change this block's data. A minute passing must not rebuild it.

Read-only by construction: the read opens the file through the source cache.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult

ID = "rules.list"


def collect(ctx):
    """`rules.list`: the normalised rule rows, plus the file's own problems."""
    return BlockResult(data={"rules": ctx.reads.read("rules").data},
                       warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("rules",),
        needs=("rules",),
        collector=collect,
        clock="none",
    ),
)
