"""`collectors/meta.py` - `meta.shell`: the shell every page is subscribed to.

One block carries the three things the page frame needs before any page content
exists: `allowRun` (the process's own decision), the whole `sources` object and
`summary.build` (is the bundle on disk built from these sources?).

`sources` has one owner on purpose. Every path the board prints and every
"present" flag is built here, from the `paths` read and the two reads that know
a file's state (`journal` for `dbPresent`, `account` for `accountPresent`), so a
page reading `sources.pricing` gets it from the block the shell always
subscribes to - never from a second block that could disagree.

Read-only by construction: the reads open files; this module only shapes them.
"""
from __future__ import annotations

import os

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult

ID = "meta.shell"


def collect(ctx):
    """The shell block: `allowRun`, `sources` and `summary.build`."""
    paths = ctx.reads.read("paths").data
    journal = ctx.reads.read("journal").data
    account = ctx.reads.read("account").data
    build = ctx.reads.read("build-root").data
    sources = {
        "ledger": paths["ledger"],
        "rules": paths["rules"],
        "reviews": paths["reviews_dir"],
        "evals": paths["evals"],
        "evalsPresent": os.path.exists(paths["evals"]),
        "overhead": paths["overhead"],
        "overheadPresent": os.path.exists(paths["overhead"]),
        "pricing": paths["pricing"],
        "pricingPresent": os.path.exists(paths["pricing"]),
        "db": paths["db"],
        "dbPresent": bool((journal.get("info") or {}).get("present")),
        "account": paths["account"],
        "accountPresent": account is not None,
    }
    return BlockResult(
        data={"allowRun": bool(ctx.allow_run), "sources": sources,
              "summary": {"build": build}},
        warnings=ctx.reads.problems())


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("allowRun", "sources", "summary.build"),
        needs=("paths", "build-root", "journal", "account"),
        collector=collect,
        clock="none",
        inline=True,
        warm=True,
    ),
)
