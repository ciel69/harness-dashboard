"""`views/frame.py` - the payload's own frame: the limits and the week's start.

The frame is what every `summary` block is read against - the three policy
limits the KPI chips compare their numbers to, `limits` as the payload spells
them, and the Monday a weekly bucket is keyed by. None of it is a subject of
its own: `summary.build_frame` still assembles the frame (window, counts, both
bucket series, tokens, evals), and this module owns only the parts that are a
constant or a calendar rule, so `summary.py` stays inside the module budget
(`tests/test_module_budget.py`).

The numbers are the ones `domain/violations.py` also states; they are repeated
here rather than imported because `views/` reads a `Snapshot` and never a
machine input, and the values are the repo policy, not a source.

Read-only by construction: this module opens no file.
"""
from __future__ import annotations

from harness.util.timeutil import iso_week_start as _iso_week_start

# Limits are the ones the repo policy states, so the status chips and the
# violation counts cannot drift apart from the numbers the UI prints.
WORK_LIMIT_MINUTES = 30.0        # "no dispatch over 30 minutes"
FIX_SHARE_LIMIT_PCT = 10.0       # fix-round share ceiling
FIRST_GATE_LIMIT_MINUTES = 90.0  # time box to the first gate


def iso_week_start(moment):
    """The Monday of `moment`'s week - `util.timeutil`'s rule, not a second copy of it."""
    return _iso_week_start(moment)


def limits_block():
    """The `summary.limits` dict: the three policy numbers the chips compare to."""
    return {
        "workMinutes": WORK_LIMIT_MINUTES,
        "fixSharePct": FIX_SHARE_LIMIT_PCT,
        "firstGateMinutes": FIRST_GATE_LIMIT_MINUTES,
    }
