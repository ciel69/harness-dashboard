"""`views/specs.py` - `summary.specsOnDisk`: the disk scan joined with the ledger.

The scan keeps a spec as a directory and a row keeps it as a path, so the join
normalises both through `_spec_key`, the same key the claim join uses. W3b1
moves `build_specs_on_disk` verbatim and adds `build_specs_on_disk_block`:
the scanned items, the ledger rows and the join key all come off the
`Snapshot`, and only the clock and the problem strings stay explicit because
they describe the request rather than the read.

The converge evidence (`_converge`, `_gap_count`) lives here too: it is view
shaped - one role-call row in, `(state, gaps, text)` out - and the collector
that asks it carries the 400-line budget of `tests/test_module_budget.py`, so
the helper belongs beside the other spec views instead of inside the block.
"""
from __future__ import annotations

import datetime as dt

from harness.views import stall as stall_view, sync as sync_view
from harness.views.state import SPEC_STALE_DAYS, _spec_key
from harness.util.timeutil import parse_ts


# `SPEC_STALE_DAYS` is the scan's own cut - the two modules share it so a plan
# can never be stale on the page and fresh in the scan.


def build_specs_on_disk(items, rows, warnings=None, now=None):
    """`summary.specsOnDisk`: the disk scan joined with the ledger by repository.

    The ledger keeps a spec as a path and a disk entry is a directory name, so
    the name goes through `spec_join_name`: the parent directory of
    `.../<name>/tasks.md`, a bare name as is. The join key is `(repo, name)`,
    the very normalisation `_spec_key` uses for the claim join, both parts
    lowercased and trimmed: a name may repeat across repositories, and a ledger
    row of one repository must never label the same-named spec of another.
    `dispatched` is "the ledger knows this spec in this repository"; a plan
    untouched for 30 days without a dispatch is marked stale.

    The `sif-block` fields (`hasRequirements`, `hasDesign`, `hasTasks`, `wave`,
    `openOptional`, `openRequired`) are proxied as the scan answered them and
    never recounted: the counts have one owner, `scan_spec_dir` (R4.1, R4.2). An
    item that does not carry one (a caller's hand-built entry) answers `None`,
    which is what "the scan did not say" means - never a second sum.
    """
    counts = {}
    for row in rows:
        key = _spec_key(row.get("repo"), row.get("spec"))
        if key[1]:
            counts[key] = counts.get(key, 0) + 1
    now = now or dt.datetime.now(dt.timezone.utc)
    out = []
    for item in items:
        key = _spec_key(item.get("repo"), item.get("spec") or item.get("path"))
        ledger_rows = counts.get(key, 0)
        dispatched = ledger_rows > 0
        moment = parse_ts(item["mtime"])
        stale = bool(moment and not dispatched
                     and now - moment > dt.timedelta(days=SPEC_STALE_DAYS))
        out.append({
            "repo": item["repo"],
            "spec": item["spec"],
            "path": item["path"],
            "mtime": item["mtime"],
            "mode": item["mode"],
            "total": item["total"],
            "open": item["open"],
            "inProgress": item["inProgress"],
            "done": item["done"],
            "optional": item["optional"],
            "openOptional": item.get("openOptional"),
            "openRequired": item.get("openRequired"),
            "hasRequirements": item.get("hasRequirements"),
            "hasDesign": item.get("hasDesign"),
            "hasTasks": item.get("hasTasks"),
            "wave": item.get("wave"),
            "ledgerRows": ledger_rows,
            "dispatched": dispatched,
            "stale": stale,
        })
    return {
        "items": out,
        "count": len(out),
        "undispatched": sum(1 for item in out if not item["dispatched"]),
        "stale": sum(1 for item in out if item["stale"]),
        "warnings": list(warnings or []),
    }


def build_specs_on_disk_block(snapshot, items, warnings, now):
    """`summary.specsOnDisk` for a `Snapshot`.

    `items` are the scanned specs already re-marked from the journal
    (`apply_journal_markers`), `warnings` the repo and spec scan problems and
    `now` the request clock - the three values the caller owns, because they
    describe this request and not the read. The ledger rows are the snapshot's.
    """
    return build_specs_on_disk(items or [], snapshot.ledger, warnings, now=now)


# -- the converge evidence: one verdict row as the stage it proves ---------- #

# `CONVERGED` proves the stage and `GAPS` carries its count; the writer records
# both beside the text (`harness/sources/role_calls.py` normalises the row).
CONVERGED = "CONVERGED"


def _converge(row):
    """`(state, gaps, text)` of the converge stage from its newest row (R2.5).

    The evidence is the pair the writer records, `verdict` beside `gaps`
    (`harness/sources/role_calls.py` normalises both): `verdict: "GAPS"` and
    `gaps: 2` answer two, `verdict: "CONVERGED"` and `gaps: 0` answer zero. The
    count is read off the `gaps` field, never out of the verdict text; only a
    pre-canon line, which carries the count inside the text (`"GAPS 2"`) and no
    `gaps` at all, is read as that text - the same fact in one shape older, and
    never a reason to answer "unknown".
    """
    if row is None:
        return "missing", None, None
    verdict = str(row.get("verdict") or "").strip() or None
    if str(row.get("status") or "").strip().lower() == "failed" or verdict is None:
        return "missing", None, verdict
    upper = verdict.upper()
    if upper == CONVERGED:
        return "proven", 0, verdict
    if upper.startswith("GAPS"):
        return "gaps", _gap_count(row, verdict), verdict
    return "gaps", None, verdict


def _gap_count(row, verdict):
    """`GAPS`'s `n`: the structured `gaps` field first, the verdict text after.

    `bool` first, because `True` is an `int` in Python and a stray flag must not
    turn into a count of one.
    """
    gaps = row.get("gaps")
    if isinstance(gaps, bool):
        gaps = None
    elif isinstance(gaps, float) and gaps.is_integer():
        gaps = int(gaps)
    if isinstance(gaps, int):
        return gaps
    parts = verdict.split()
    if len(parts) > 1:
        try:
            return int(parts[1])
        except ValueError:
            return None
    return None


# -- the marks of a card: one per task, joined to its own dispatch ----------- #

# The four states a mark can be. `blocked` wins over any marker: a stuck
# dispatch is the one fact a reader has to act on, and a task can be both
# `progress` and stuck.
MARK_DONE = "done"
MARK_PROGRESS = "progress"
MARK_BLOCKED = "blocked"
MARK_OPEN = "open"
MARKERS = {"x": MARK_DONE, "~": MARK_PROGRESS}

# A stamp that sorts below every real one, for a gate row that carries none.
EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)

# How much of a task title a mark carries: one line, cut on a word boundary. A
# mark is hovered for its detail, not read as a paragraph.
MARK_TITLE_LIMIT = 160


def mark_title(text):
    """One task title as a mark prints it: truncated, never a second line."""
    title = " ".join(str(text or "").split())
    if len(title) <= MARK_TITLE_LIMIT:
        return title
    cut = title[:MARK_TITLE_LIMIT]
    space = cut.rfind(" ")
    return (cut[:space] if space > 0 else cut).rstrip(" ,;:") + "…"


def gate_verdicts(rows):
    """`task_key -> the last gate verdict recorded for that task`.

    One row per diff-gate run of a dispatch (`gates`), and the verdict is the
    row's own `verdict`: a row without one (a failed or unread run) records no
    verdict, so the newest row that carries one is the answer. Rows that share
    a moment - or none at all - are ordered by their own `id` (a string is a
    stable tie-break, so the result never depends on input order). Nothing is
    read off the spec-level role call - that verdict belongs to the spec, and
    copying it here would claim an approval for a task nobody approved (R2.3,
    D-6).
    """
    found, newest = {}, {}
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        verdict = str(row.get("verdict") or "").strip()
        if not verdict:
            continue
        moment = parse_ts(row.get("started_at")) or parse_ts(row.get("updated_at"))
        key = row.get("task_key")
        sort = (moment or EPOCH, str(row.get("id") or ""))
        if key not in newest or sort >= newest[key]:
            newest[key] = sort
            found[key] = verdict
    return found


def task_marks(rows, dispatches, journal_rows, tasks, verdicts, now):
    """`cards[].tasks[]`: one mark per task of `tasks.md`, in its own order.

    `rows` are the scan's own `{num, title, marker}` rows, `tasks` the journal's
    task rows of this spec (the join from a number to its `key`), `dispatches`
    the spec's dispatch rows and `verdicts` the map `gate_verdicts` built. The
    two rules are **called**, never copied: `sync.running_dispatch_keys` says
    what is live on that task (D-1) and `stall._stuck` says what is stuck (D-2),
    each asked row by row. The marker alone decides `done`/`progress`/`open`;
    only `blocked` overrides it. A task the journal never dispatched keeps
    `worker: null` and its own verdict (or none) - a `null` is a fact here, never
    a zero.
    `blocked` over-`done` is deliberate: a task marked `[x]` whose dispatch is
    hung still renders `blocked`, because a stuck dispatch is the one fact a
    reader must act on.
    """
    key_of_num = {}
    for row in tasks or ():
        num = row.get("task_num")
        if num is not None and str(num).strip():
            key_of_num.setdefault(str(num).strip(), row.get("key"))
    by_key = {}
    for row in dispatches or ():
        by_key.setdefault(row.get("task_key"), []).append(row)
    out = []
    for row in rows or ():
        num = row.get("num")
        key = key_of_num.get(num) if num is not None else None
        mine = by_key.get(key) or []
        if any(stall_view._stuck([one], now)["count"] for one in mine):
            state = MARK_BLOCKED
        else:
            state = MARKERS.get(row.get("marker"), MARK_OPEN)
        out.append({
            "num": num,
            "title": mark_title(row.get("title")),
            "state": state,
            "worker": _mark_worker(mine, journal_rows, now),
            "gateVerdict": verdicts.get(key) if key is not None else None,
            "key": key,
        })
    return out


def _mark_worker(rows, journal_rows, now):
    """One task's newest live dispatch as `{role, model, minutes}`, or None."""
    live = [row for row in rows
            if sync_view.running_dispatch_keys([row], journal_rows, now)]
    if not live:
        return None
    newest = max(live, key=lambda row: (parse_ts(row.get("started_at")) or EPOCH))
    started = parse_ts(newest.get("started_at"))
    return {
        "role": newest.get("role"),
        "model": newest.get("model"),
        "minutes": None if started is None else int(
            (now - started).total_seconds() // 60),
    }
