"""`collectors/review.py` - `review.list`: the review files on their own block.

`assemble` in `app/payload.py` carried `snapshot.reviews` as one top-level path,
read from the `<state-dir>/harness-reviews/` directory; this block carries
exactly that path, from exactly that read (`Reads`' `reviews` label, the same
`load_reviews`), so the rules and review pages subscribe to it instead of a
snapshot.

The fingerprint of `reviews` is the **directory** (`directory_fingerprint`), not
one file: every `harness-review-*.json` and its markdown twin is part of the
value, so a new review changes this block's revision and nothing else's. That is
the behaviour the owner test pins against `rules.list`.

`clock="none"`: a review row carries no "now minus a stamp" figure, so no clock
bucket can change this block's data. A minute passing must not rebuild it.

Read-only by construction: the read opens the files through the source cache.
"""
from __future__ import annotations

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult

ID = "review.list"


def collect(ctx):
    """`review.list`: the review rows, plus the directory's own problems."""
    return BlockResult(data={"reviews": ctx.reads.read("reviews").data},
                       warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("reviews",),
        needs=("reviews",),
        collector=collect,
        clock="none",
    ),
)
