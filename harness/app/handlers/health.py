"""`GET /health` - is this process answering, and what is it reading?

The oldest route on the board and the one a watchdog can rely on: it answers
200 and JSON even when every source is broken, because "the server is up" and
"the data is good" are different facts. `rows` is the ledger row count and
`warnings` how many problems the read rendered, so a caller can tell a
healthy-but-empty board from a healthy populated one without fetching 2 MB.

The read goes through the same ledger source the payload uses, so the number
here and the number in `/api/state` come from one code path.

Read-only by construction: one `mode=ro` read through the context's cache.
"""
from __future__ import annotations

import datetime as dt

from harness.domain.violations import row_violations
from harness.sources.ledger import load_ledger


def handle(request, ctx):
    """Answer `GET /health` for one request."""
    result = load_ledger(ctx.cache, ctx.paths.get("ledger"),
                         violations_of=row_violations)
    started = ctx.started()
    if started.tzinfo is None:
        started = started.replace(tzinfo=dt.timezone.utc)
    request.send_json(200, {
        "ok": True,
        "rows": len(result.data),
        "warnings": len(result.problems),
        "uptimeSec": round((ctx.clock() - started).total_seconds(), 1),
    })
