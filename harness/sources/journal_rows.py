"""Ledger-shaped rows from the journal, and the claim computed for each task.

Split out of `sources/journal.py` when that module grew past the 400-line
budget (requirement 5.1, the split the W2 table allows). The bodies are the
carrier's, verbatim; only the import of the spec join helpers moved.

`build_db_rows` (requirement 2.1) names its fields the ledger's way, because
the client and every summary read them: `key`, `repo`, `task`, `spec`,
`taskNum`, `outcome`, `costRub`, `credits`, `attempts`, `minutesTotal`,
`createdAt`, `finalVerdict`. A field the journal does not hold is `None`, never
a plausible zero: the UI prints a missing value as missing.

`build_claims` reads the journal's own columns and never shells out to git:
`last_commit_at` is written by the hook that takes or closes a task, so a page
request stays a read.
"""
import datetime as dt

from harness.sources.specs_on_disk import _spec_item_key
from harness.util.numbers import as_num, round2
from harness.util.timeutil import parse_ts

# Requirement 2.3/2.5: a claim is stuck only past this many minutes of `[~]`
# with no commit of its own. The journal being old is its own block (`sync`).
CLAIM_STALE_MINUTES = 40.0

# M17: the three price parts of a task, and the `costs` column each one lives in.
# The order is the one `summary.cost` prints them in.
PRICE_PARTS = (
    ("work", "cost_work_rub"),
    ("gate:routine", "cost_gate_routine_rub"),
    ("gate:deep", "cost_gate_deep_rub"),
)
MONEY_KIND_MEASURED = "measured"
MONEY_KIND_UNKNOWN = "unknown"


def cost_parts(costs_row, dispatches):
    """`[{role, kind, rub}]` for the price parts of one task (M17, requirement 3.5).

    Two sources, two questions. A `dispatches` row of a role answers **how many
    parts exist**: a role with no dispatch at all gives no part, not a zero. The
    money answers whether that part is measured, and it lives in the `costs`
    row (`cost_work_rub`, `cost_gate_routine_rub`, `cost_gate_deep_rub`).
    `cost_rub` on a dispatch is **not** evidence: measured 21.11.2026, every
    `work`, `gate:routine` and `gate:deep` dispatch row carries `NULL` there,
    and reading it as "unpriced" marked every task unmeasured (M17). A role with
    dispatches and no money in `costs` is `unknown` with `rub: null` - never
    `0 RUB`. The `ledger` role is skipped: it is the backfill's copy of the same
    cost row, not a part of the bill.
    """
    counts = {}
    for item in dispatches or ():
        role = str(item.get("role") or "").strip()
        if role:
            counts[role] = counts.get(role, 0) + 1
    row = costs_row if isinstance(costs_row, dict) else {}
    parts = []
    for role, field in PRICE_PARTS:
        count = counts.get(role) or 0
        if not count:
            continue
        amount = as_num(row.get(field))
        parts.append({"role": role, "dispatches": count,
                      "kind": MONEY_KIND_MEASURED if amount is not None
                      else MONEY_KIND_UNKNOWN,
                      "rub": amount})
    return parts



def db_outcome(task):
    """The ledger vocabulary for one `tasks` row.

    The hooks write the lifecycle into `status` (`merged`, `closed`, `active`),
    so that column is the primary source - a `merged` row with an empty
    `merged_at` is still merged, which is exactly how the hooks leave it.
    Timestamps are only the fallback for a row whose `status` is empty: there,
    `merged_at` wins over `closed_at`, because a folded branch is still a merge
    even though closing also stamped the close column.
    """
    status = str(task.get("status") or "").strip().lower()
    if status == "merged":
        return "merged"
    if status == "closed":
        return "closed"
    if status in ("active", "running"):
        return "active"
    if status:
        return "open"
    if task.get("merged_at"):
        return "merged"
    if task.get("closed_at"):
        return "closed"
    return "open"


def _minutes_between(start, end):
    """Whole minutes from `start` to `end`, or None when either is unknown."""
    if start is None or end is None:
        return None
    return round2((end - start).total_seconds() / 60.0)


def build_claims(tasks, spec_map, starts=None, now=None):
    """`key -> claim` for every task row, from the journal's columns only.

    No git call: `last_commit_at` is written by the hook that takes or closes a
    task (Requirement 1.1), so a page request never shells out. `stale` needs
    all three conditions - `[~]`, more than 40 minutes since the dispatch
    started, and no commit after it (an unknown commit is "no commit").
    `starts` is the latest dispatch start per task; a task without a dispatch
    has no started_at, so its minutes are `null` rather than 0. The marker is
    the task's own `spec_items` row, looked up by `(repo, spec, task_num)`; a
    task without a number or without a row has no marker at all.
    """
    starts = starts or {}
    now = now or dt.datetime.now(dt.timezone.utc)
    claims = {}
    for task in tasks:
        key = task.get("key")
        started = parse_ts(starts.get(key))
        last_commit = parse_ts(task.get("last_commit_at"))
        minutes = _minutes_between(started, now)
        if started is None or last_commit is None:
            has_commit = None
        else:
            has_commit = last_commit > started
        item_key = _spec_item_key(task.get("repo"), task.get("spec"),
                                  task.get("task_num"))
        marker = spec_map.get(item_key) if item_key else None
        stale = bool(marker == "~" and minutes is not None
                     and minutes > CLAIM_STALE_MINUTES and has_commit is not True)
        claims[key] = {
            "specMarker": marker,
            "startedAt": starts.get(key),
            "minutesSinceStart": minutes,
            "hasCommit": has_commit,
            "stale": stale,
            "orphan": False,
        }
    return claims


def build_db_rows(tasks, dispatches, gates, costs, spec_map, violations_of=None):
    """Ledger-shaped rows from the journal (Requirement 2.1).

    The field names are the ledger's, because the client and every summary
    function below read them: `key`, `repo`, `task`, `spec`, `taskNum`,
    `outcome`, `costRub`, `credits`, `attempts`, `minutesTotal`, `createdAt`,
    `finalVerdict`. Fields the journal does not hold stay `None`/empty rather
    than a plausible zero - the UI already prints a missing value as missing.

    `costParts` is the additive per-part answer of M17 (`cost_parts`): one entry
    per role that has a dispatch, `measured` when the `costs` row carries the
    money and `unknown` when it does not. It never changes `costRub` or the
    three part fields above, and its measured parts sum to the same `costRub`.
    """
    dispatches_of, gates_of = {}, {}
    for row in dispatches:
        dispatches_of.setdefault(row.get("task_key"), []).append(row)
    for row in gates:
        gates_of.setdefault(row.get("task_key"), []).append(row)
    costs_of = {}
    for row in costs:
        # The journal may keep a cost row per repo or per task; both are keyed
        # by the task key, and the last row wins as everywhere else.
        costs_of[row.get("key")] = row

    rows = []
    for task in tasks:
        key = task.get("key")
        outcome = db_outcome(task)
        mine = dispatches_of.get(key, [])
        my_gates = gates_of.get(key, [])
        cost = costs_of.get(key) or {}

        created = parse_ts(task.get("created_at"))
        finished = parse_ts(task.get("closed_at")) or parse_ts(task.get("merged_at"))
        work_minutes = [m for m in (
            _minutes_between(parse_ts(item.get("started_at")),
                             parse_ts(item.get("finished_at")))
            for item in mine) if m is not None]
        first_gate = [_minutes_between(created, parse_ts(item.get("started_at")))
                      for item in my_gates]
        first_gate = [value for value in first_gate if value is not None]
        verdicts = [str(item.get("verdict") or "").strip()
                    for item in my_gates if str(item.get("verdict") or "").strip()]

        row = {
            "key": key,
            "repo": task.get("repo") or "",
            "task": task.get("task") or "",
            "taskNum": str(task.get("task_num") or ""),
            "spec": task.get("spec") or "",
            "base": task.get("base") or "",
            "baseCommit": task.get("base_commit") or "",
            "mergeHead": task.get("merge_head") or "",
            "parent": task.get("parent") or "",
            # The journal's own "produced something" stamp, read by the stall
            # rule in `summary.sync`. Missing means no commit was ever taken.
            "lastCommitAt": task.get("last_commit_at"),
            "outcome": outcome,
            "attempts": len(mine) or None,
            "continuations": None,
            "workFailed": sum(1 for item in mine
                              if as_num(item.get("exit_code")) not in (None, 0)) or None,
            "workWithExit": sum(1 for item in mine
                                if as_num(item.get("exit_code")) is not None) or None,
            "gateRounds": len(my_gates) or None,
            "fixRounds": None,
            "deepGates": sum(1 for item in my_gates
                             if str(item.get("kind") or "").lower() == "deep") or None,
            "finalVerdict": verdicts[-1] if verdicts else None,
            "minutesToFirstGate": round2(min(first_gate)) if first_gate else None,
            "minutesTotal": _minutes_between(created, finished),
            "workMinutesSum": round2(sum(work_minutes)) if work_minutes else None,
            "workMinutesMax": round2(max(work_minutes)) if work_minutes else None,
            "tzUnknown": None,
            # Money and credits come from `costs` only. A task without that row
            # has no price - `null`, never a made-up zero.
            "costRub": as_num(cost.get("cost_rub")),
            "costReported": (1 if cost.get("cost_rub") is not None else None),
            "costWorkRub": as_num(cost.get("cost_work_rub")),
            "costGateRoutineRub": as_num(cost.get("cost_gate_routine_rub")),
            "costGateDeepRub": as_num(cost.get("cost_gate_deep_rub")),
            # M17: how many parts exist is the dispatches' answer, whether one is
            # measured is the `costs` row's. A `NULL` dispatch price is schema
            # normal and says nothing (see `cost_parts`).
            "costParts": cost_parts(cost, mine),
            "costPriced": (1 if cost.get("cost_rub") is not None else None),
            "costUnpriced": None,
            "costForeign": None,
            "costUnfiltered": None,
            "tokensIn": as_num(cost.get("tokens_in")),
            "tokensOut": as_num(cost.get("tokens_out")),
            "cacheRead": as_num(cost.get("cache_read")),
            "credits": as_num(cost.get("credits")),
            # Who worked and on what: the journal's `costs` table holds both for
            # every priced row, and the money path resolves the work currency
            # from `model` by role (`currency_for_work`). A row with no `costs`
            # entry keeps `None`, which stays unpriced - never a guessed unit.
            "model": cost.get("model"),
            "runtime": cost.get("runtime"),
            "creditsWork": None,
            "creditsGate": None,
            "creditCap": None,
            "overCap": None,
            "createdAt": task.get("created_at") or "",
            "source": "db",
        }
        # The raw ledger-only extras the client can render are absent here: the
        # journal has no run id or effort per task. A copy that carried them
        # would be a lie about where the number came from. `model` and `runtime`
        # are not such an extra: the journal itself has no model, but its
        # `costs` table does, and the money path needs it to resolve the work
        # currency by role instead of counting the whole cost as unexplained.
        normalized = dict(row)
        normalized["createdAtParsed"] = created.isoformat() if created else None
        normalized["violationKinds"] = violations_of(normalized) if violations_of else []
        rows.append(normalized)
    return rows


def empty_claim():
    """The claim of a row the journal does not know: every part is unknown."""
    return {"specMarker": None, "startedAt": None, "minutesSinceStart": None,
            "hasCommit": None, "stale": False, "orphan": False}
