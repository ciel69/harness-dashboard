"""`views/proposals.py` - the `summary.proposals` block: the analyst's list, rejections shown.

Requirement 10.7-10.8 and `sources/proposals.py`: a proposal with no number is
**rejected at acceptance**, and the screen has to show that rejection, not hide
the row - so the block keeps every proposal, newest first, and says per row
whether it carries numbers (`hasNumbers`) and what became of it (`status`:
`proposed`, `active` or `rejected`). The counts per status are carried so the
screen can print "3 proposed, 1 rejected" without recounting in the browser.

The block opens no file; the rows arrive off the `Snapshot` as the source read them.
"""
from __future__ import annotations

STATUSES = ("proposed", "active", "rejected")


def build_proposals_block(proposals):
    """`{items, counts, numberless}` for the source's rows (`None` is an empty list)."""
    items = list(proposals or ())
    counts = {name: sum(1 for item in items if item.get("status") == name) for name in STATUSES}
    return {"items": items, "counts": counts,
            "numberless": sum(1 for item in items if not item.get("hasNumbers"))}
