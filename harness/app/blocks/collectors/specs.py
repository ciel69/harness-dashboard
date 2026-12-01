"""`collectors/specs.py` - `specs.in-flight`: what is running, by evidence.

One card per spec that still has work: the stage with the evidence for it, who
is moving it, what is stuck, and how long since its last event. The block only
reads.

Four reads, each declared because it is used (D-7): `specs` (the disk scan, whose
counters come back through `scan_spec_dir`/`build_specs_on_disk` - R4.1, D-5),
`journal` (tasks, dispatches, `spec_items`), `roleCalls` (the gate and converge
verdicts `sif-reader` reads; a label, and it brings no repository, hence `repos`
is named separately) and `repos` (the roots a verdict is attributed to, R2.6).

Two rules are **called**, never copied: `views.sync.running_dispatch_keys` says
what is live (D-1), `views.stall._stuck` says what is stuck (D-2); both are
asked row by row. The converge evidence (`views.specs._converge`, R2.5) is
called the same way: it is view shaped, so it sits beside the other spec views
and keeps this module inside its own line budget.

`clock="minute"`: the dispatch age, the idle age and the 24 h window move with
the clock alone. `lastEventAt`/`idle.*` are in `VOLATILE`, the counters over
`dispatches.started_at` in `HASH_MASKS` (D-6).
"""
from __future__ import annotations

import datetime as dt
import os

from harness.app.blocks.descriptor import BlockDescriptor, BlockResult
from harness.sources.orca import repo_root
from harness.sources.role_calls import _spec_name
from harness.sources.specs_on_disk import apply_journal_markers, spec_stamp
from harness.util.timeutil import parse_ts
from harness.views import stall as stall_view
from harness.views import specs as specs_view
from harness.views import sync as sync_view
from harness.views.state import _spec_key

ID = "specs.in-flight"
GATE_KIND = "spec"
CONVERGE_KIND = "converge"
APPROVED = "APPROVED"

# The membership window of `closedLast24h` (R1.4), and a stamp that sorts below
# every real one.
CLOSED_WINDOW = dt.timedelta(hours=24)
EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


def collect(ctx):
    """`summary.specsInFlight`: the cards with work, and the ones closed today."""
    journal = ctx.reads.read("journal").data or {}
    role_calls = ctx.reads.read("roleCalls").data or {}
    repos = ctx.reads.read("repos").data or ()
    snapshot = ctx.reads.snapshot()
    items = apply_journal_markers(snapshot.spec_items, journal.get("specItems") or [])
    # The scan's own problems (`repos`, `specs`) travel in the block's warnings
    # below: `ctx.reads.problems()` is the closure's full list. This block carries
    # no `specsOnDisk` payload, so the nested `warnings` key would be a second
    # copy nobody reads - the parameter gets the empty tuple (R2.6).
    on_disk = specs_view.build_specs_on_disk_block(snapshot, items, (), ctx.now)
    verdicts, attribution = _verdicts(role_calls.get("rows") or (), repos)
    gate_marks = specs_view.gate_verdicts(journal.get("gates") or ())
    cards, closed = _board(on_disk["items"], journal, verdicts, ctx.now,
                           scans=items, gates=gate_marks)
    warnings = list(dict.fromkeys(list(ctx.reads.problems()) + attribution))
    return BlockResult(
        data={"summary": {"specsInFlight": {"cards": cards,
                                            "closedLast24h": closed}}},
        warnings=tuple(warnings))


def _verdicts(rows, repos):
    """`{(repo, spec): {"gate": row, "converge": row}}` and the warnings.

    Attribution is the pair (repository, spec) and nothing else (R2.6, D-3): the
    name comes off `spec`, the repository off the witnesses through `_repository`.
    A row no witness covers is named in a warning and proves nothing - its stage
    reads `missing` - and a row without `spec` belongs to no spec at all.
    """
    found, warnings = {}, []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = _spec_name(row.get("spec"))
        if not name:
            continue
        repo = _repository(row, repos)
        if repo is None:
            detail = row.get("spec") or row.get("dir") or name
            warnings.append("spec-verdict-unattributed: %s (no repository witness "
                            "matches repos)" % detail)
            continue
        kind = str(row.get("kind") or "").strip().lower()
        if kind not in (GATE_KIND, CONVERGE_KIND):
            continue
        bucket = found.setdefault(_spec_key(repo, name), {})
        if bucket.get(kind) is None or _moment(row.get("at")) >= _moment(
                bucket[kind].get("at")):
            bucket[kind] = row
    return found, list(dict.fromkeys(warnings))


def _moment(value):
    """A stamp as an aware datetime, the epoch when it is missing or broken."""
    return parse_ts(value) or EPOCH


def _repository(row, repos):
    """The repository a role-call row belongs to, or None.

    Two witnesses (`dir`, and the worktree above `spec`), each in two passes: a
    cheap one reads a path inside a root known from `repos`; the disk one runs
    `repo_root`, whose `.git` (and whose surviving neighbours, after `worktree
    rm`) still names the repository (D-3). A found root must match `repos`; the
    directory above `.opencode` is never a name - in a worktree it is the worktree.
    """
    witnesses = _witnesses(row)
    for path in witnesses:
        repo = _known_repo(path, repos)
        if repo:
            return repo
    for path in witnesses:
        found = repo_root(path, os.path.basename(os.path.dirname(path)))
        if found:
            return _known_repo(found, repos)
    return None


def _witnesses(row):
    """The recorded paths (`dir` and the spec's worktree), normalised, unique."""
    out = []
    for value in (row.get("dir"), _worktree_of(row.get("spec"))):
        if not isinstance(value, str) or not value.strip():
            continue
        path = os.path.normpath(value.strip())
        if path not in out:
            out.append(path)
    return out


def _worktree_of(spec):
    """The checkout or worktree a spec path sits in (`<root>/.opencode/specs/...`)."""
    if not isinstance(spec, str) or not spec.strip():
        return None
    parts = os.path.normpath(spec.strip().replace("\\", os.sep)).split(os.sep)
    lowered = [part.lower() for part in parts]
    for marker in (".opencode", ".kiro"):
        if marker in lowered:
            index = lowered.index(marker)
            return os.sep.join(parts[:index]) if index else None
    return None


def _known_repo(path, repos):
    """The repository whose published root contains `path` (the cheap check)."""
    if not path:
        return None
    path = os.path.normcase(os.path.normpath(path))
    for repo, root in repos or ():
        if not root:
            continue
        root = os.path.normcase(os.path.normpath(root))
        if path == root or path.startswith(root + os.sep):
            return repo
    return None


def _board(items, journal, verdicts, now, scans=(), gates=None):
    """The cards with work (ordered) and the rows of `closedLast24h`.

    `scans` are the disk scan's entries, which carry the per-task rows the cards
    draw; `gates` is `gate_verdicts`' map. Both are optional because a card is
    still a card without them - the marks then answer "nothing recorded".
    """
    tasks_by_spec, dispatches_by_spec, marks_by_spec = _journal_index(journal)
    rows = journal.get("rows") or ()
    rows_by_spec = {_spec_key(entry.get("repo"), entry.get("spec")):
                    entry.get("tasks") or () for entry in scans}
    ordered, closed = [], []
    for item in items:
        key = _spec_key(item.get("repo"), item.get("spec"))
        spec_verdicts = verdicts.get(key) or {}
        dispatch_rows = dispatches_by_spec.get(key) or ()
        task_rows = tasks_by_spec.get(key) or ()
        mark_rows = marks_by_spec.get(key) or ()
        last = _last_event(dispatch_rows, task_rows, mark_rows, item.get("mtime"))
        # R1.1/R1.2: work is `openRequired > 0` or `inProgress > 0`.
        if (int(item.get("openRequired") or 0) > 0
                or int(item.get("inProgress") or 0) > 0):
            ordered.append(_card(item, spec_verdicts.get(GATE_KIND),
                                 spec_verdicts.get(CONVERGE_KIND), dispatch_rows,
                                 rows, task_rows, last, now,
                                 rows_by_spec.get(key) or (), gates or {}))
            continue
        row = _closed(item, task_rows, mark_rows,
                      spec_verdicts.get(CONVERGE_KIND), now)
        if row is not None:
            closed.append(row)
    ordered.sort(key=lambda pair: pair[0])
    closed.sort(key=lambda pair: pair[0])
    return [card for _, card in ordered], [row for _, row in closed]


def _journal_index(journal):
    """Tasks, dispatches and markers bucketed by the spec they belong to.

    The journal's own link: `task_key` -> task -> `spec`, and `spec_items` by
    `(repo, spec, num)`. Every value goes through `_spec_key`, so a task's path
    and the scan's bare name meet on one key.
    """
    tasks_by_spec, task_of_key, marks_by_spec = {}, {}, {}
    for row in journal.get("tasks") or ():
        key = _spec_key(row.get("repo"), row.get("spec"))
        if not key[1]:
            continue
        tasks_by_spec.setdefault(key, []).append(row)
        task_of_key[row.get("key")] = key
    dispatches_by_spec = {}
    for row in journal.get("dispatches") or ():
        key = task_of_key.get(row.get("task_key"))
        if key is not None:
            dispatches_by_spec.setdefault(key, []).append(row)
    for row in journal.get("specItems") or ():
        key = _spec_key(row.get("repo"), row.get("spec"))
        if key[1]:
            marks_by_spec.setdefault(key, []).append(row)
    return tasks_by_spec, dispatches_by_spec, marks_by_spec


def _card(item, gate_row, converge_row, dispatch_rows, journal_rows, task_rows,
          last, now, scan_tasks=(), gates=None):
    """One card, paired with the sort key that places it (R1.3, task step 7)."""
    stages, verdicts = _stages(item, gate_row, converge_row)
    live = [row for row in dispatch_rows
            if sync_view.running_dispatch_keys([row], journal_rows, now)]
    worker = _worker(live, task_rows, now)
    started = max((_moment(row.get("started_at")) for row in live), default=None)
    last_ts = last.timestamp() if last is not None else 0.0
    # "now minus the last event", floored to whole minutes (R3.4).
    minutes = None if last is None else int((now - last).total_seconds() // 60)
    card = {
        "repo": item.get("repo"),
        "spec": item.get("spec"),
        "mode": item.get("mode"),
        "done": item.get("done"),
        "total": item.get("total"),
        "open": item.get("open"),
        "optional": item.get("optional"),
        "openRequired": item.get("openRequired"),
        "openOptional": item.get("openOptional"),
        "inProgress": item.get("inProgress"),
        "wave": item.get("wave"),
        "stages": stages,
        "verdicts": verdicts,
        "worker": worker,
        "tasks": specs_view.task_marks(scan_tasks, dispatch_rows, journal_rows,
                                       task_rows, gates or {}, now),
        "stuck": _stuck_field(dispatch_rows, now),
        "idle": {"minutes": minutes,
                 "idle": bool(minutes is not None
                              and minutes > stall_view.GAP_MIN_HOURS * 60)},
        "lastEventAt": spec_stamp(last) if last is not None else None,
    }
    order = (0 if worker else 1, -started.timestamp() if started else 0.0,
             -last_ts, str(card["repo"] or "").lower(),
             str(card["spec"] or "").lower())
    return order, card


def _stages(item, gate_row, converge_row):
    """The four stages by their evidence, and the two verdict texts (R2.3, R2.5).

    `stages[].gaps` is a number only for `converge`; the other three always
    answer `null`, because their evidence has no count.
    """
    written = "proven" if all(item.get(field) for field in
                              ("hasRequirements", "hasDesign", "hasTasks")) else "missing"
    gate_state, gate_text = _gate(gate_row)
    waves = "proven" if item.get("wave") else "missing"
    converge_state, converge_gaps, converge_text = specs_view._converge(
        converge_row)
    return (
        {"id": "written", "state": written, "gaps": None},
        {"id": "gate", "state": gate_state, "gaps": None},
        {"id": "waves", "state": waves, "gaps": None},
        {"id": "converge", "state": converge_state, "gaps": converge_gaps},
    ), {"gate": gate_text, "converge": converge_text}


def _gate(row):
    """`(state, text)` of the gate stage from its newest role-call row (R2.3)."""
    if row is None:
        return "missing", None
    verdict = str(row.get("verdict") or "").strip() or None
    if str(row.get("status") or "").strip().lower() == "failed" or verdict is None:
        return "missing", verdict
    return ("proven" if verdict.upper() == APPROVED else "gaps"), verdict


def _worker(live, task_rows, now):
    """The newest live dispatch, or None when nothing is alive (R3.1, R3.2)."""
    if not live:
        return None
    newest = max(live, key=lambda row: _moment(row.get("started_at")))
    started = parse_ts(newest.get("started_at"))
    numbers = {row.get("key"): row.get("task_num") for row in task_rows}
    return {
        "agent": newest.get("agent"),
        "role": newest.get("role"),
        "runtime": newest.get("runtime"),
        "model": newest.get("model"),
        "taskNum": numbers.get(newest.get("task_key")),
        "minutes": None if started is None else int(
            (now - started).total_seconds() // 60),
        "others": len(live) - 1,
    }


def _stuck_field(dispatch_rows, now):
    """`{count, oldestMinutes}` for the rows `stall._stuck` counts, else None.

    Asked row by row, so `finished_at` is not a condition here either: the
    reconcile leaves `running` on a stamped row while its task stays open, and
    that is exactly the hang the card shows (D-2).
    """
    ages = []
    for row in dispatch_rows:
        if not stall_view._stuck([row], now)["count"]:
            continue
        started = parse_ts(row.get("started_at"))
        if started is not None:
            ages.append((now - started).total_seconds() / 60.0)
    if not ages:
        return None
    return {"count": len(ages), "oldestMinutes": int(max(ages))}


# -- the clock of a spec: last event and closing stamp ---------------------- #


def _task_stamps(task_rows):
    """Both close stamps of every task of the spec."""
    return [parse_ts(row.get(column)) for row in task_rows
            for column in ("closed_at", "merged_at")]


def _last_event(dispatch_rows, task_rows, mark_rows, mtime):
    """The newest stamp a spec has: its events, the journal's, or the file's."""
    stamps = [parse_ts(row.get("started_at")) for row in dispatch_rows]
    stamps += [parse_ts(row.get("updated_at")) for row in mark_rows]
    stamps += _task_stamps(task_rows)
    stamps.append(parse_ts(mtime))
    known = [stamp for stamp in stamps if stamp is not None]
    return max(known) if known else None


def _closed(item, task_rows, mark_rows, converge_row, now):
    """One `closedLast24h` row when the spec finished work inside the window.

    Membership is exactly the negation of "has work" plus the 24 h window: a
    fresh `spec_items.updated_at` alone never closes a spec, because the marker
    also moves on `[~]`. Only **journal** stamps count - `mtime` is not one (R1.4)
    - and no stamp at all means no row: a made-up date is worse than an absent one.
    """
    stamps = _task_stamps(task_rows)
    stamps += [parse_ts(row.get("updated_at")) for row in mark_rows]
    known = [stamp for stamp in stamps if stamp is not None]
    moment = max(known) if known else None
    if moment is None or now - moment > CLOSED_WINDOW:
        return None
    row = {
        "repo": item.get("repo"),
        "spec": item.get("spec"),
        "closedAt": spec_stamp(moment),
        "converged": bool(converge_row is not None
                          and str(converge_row.get("verdict") or "").strip().upper()
                          == specs_view.CONVERGED),
    }
    order = (-moment.timestamp(), str(row["repo"] or "").lower(),
             str(row["spec"] or "").lower())
    return order, row


BLOCKS = (
    BlockDescriptor(
        id=ID,
        carries=("summary.specsInFlight",),
        needs=("journal", "roleCalls", "repos", "specs"),
        collector=collect,
        clock="minute",
    ),
)
