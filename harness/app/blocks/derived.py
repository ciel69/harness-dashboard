"""`app/blocks/derived.py` - the values more than one block is cut from.

`overview.money`, `overview.trend` and `overview.activity` all need the same
spend figure; `overview.kpi`, `overview.violations` and `overview.trend` all need
the same frame (the window, the counts, the daily and weekly buckets). Computing
those once per read fingerprint is the whole point of this module: the money is
never counted twice and the frame is never built twice from two readings that
could differ by a file edit between them.

`DERIVED` is the one table: a name, the read labels it needs, and the builder.
The labels are what `GuardedReads.derived` checks against the block's closure -
a block that did not declare, say, `rules` may not take `frame`, because the
frame's buckets are built from the rules' violation kinds.

`rows_of` moves here from `app/payload.py` with this task (design: task 18
deletes the payload's copy): the lifecycle rows are the journal's when it has
any, the ledger's otherwise, each carrying its claim and its `source`.

Read-only by construction: every value comes from the reads a viewer hands in;
nothing here opens a file.
"""
from __future__ import annotations

from harness.sources.journal_rows import empty_claim
from harness.views import spend as spend_view, spend_days as spend_days_view
from harness.views.overhead import build_overhead
from harness.views.summary import build_frame


def rows_of(snapshot):
    """The lifecycle rows with their claims: the journal's when it has any.

    Every row carries a claim - the journal's for a task it knows, the empty one
    otherwise - and `source` says where the lifecycle came from, so the page can
    never present a snapshot row as a live one by accident.
    """
    journal = snapshot.journal
    db_rows = journal["rows"]
    rows = db_rows if db_rows else [dict(row) for row in snapshot.ledger]
    for row in rows:
        row["claim"] = journal["claims"].get(row.get("key")) or empty_claim()
        row.setdefault("source", "db" if db_rows else "files")
    return rows


def _rows(view, needs):
    """The shared lifecycle rows: `rows_of` over the block's own closure."""
    return rows_of(view.snapshot(needs))


def _overhead_block(view, needs):
    """`build_overhead` plus the Kiro pricing, exactly as `assemble` builds it."""
    snapshot = view.snapshot(needs)
    return spend_view.priced_kiro_repo_credits(
        build_overhead(snapshot.overhead, snapshot.ledger,
                       snapshot.dispatches, snapshot.pricing),
        snapshot.pricing)


def _frame(view, needs):
    """The payload's own frame over the rows and the request clock."""
    snapshot = view.snapshot(needs)
    return build_frame(snapshot, view.derived("rows"), (), view.now())


def _spend(view, needs):
    """`summary.spend` over the frame's own dates: one window, one estimate."""
    snapshot = view.snapshot(needs)
    dates = [bucket["start"] for bucket in view.derived("frame")["days"]]
    return spend_days_view.build_spend_block(
        snapshot, view.derived("overhead_block"), dates,
        account=snapshot.account, now=view.now())


def _credits(view, needs):
    """`summary.credits` over the lifecycle rows, as `build_summary` cuts it."""
    snapshot = view.snapshot(needs)
    return spend_view.build_credits_block(snapshot, view.derived("rows"))


# Name -> the labels it needs and the builder. A viewer is anything with
# `snapshot(labels)`, `derived(name)` and `now()`: `Reads` itself, or a block's
# `GuardedReads`. The builders never read outside the labels named here, and
# they ask their snapshot for exactly them - never the whole read set.
DERIVED = {
    "rows": {"needs": ("ledger", "journal"), "builder": _rows},
    "overhead_block": {"needs": ("ledger", "journal", "overhead", "dispatches",
                                 "pricing"), "builder": _overhead_block},
    "frame": {"needs": ("ledger", "journal", "rules"), "builder": _frame},
    "spend": {"needs": ("ledger", "journal", "rules", "overhead", "dispatches",
                        "pricing", "account"), "builder": _spend},
    "credits": {"needs": ("ledger", "journal", "overhead", "pricing"),
                "builder": _credits},
}
