"""`views/efficiency.py` - one row per agent (pooled) and per project: score and shares.

`.opencode/specs/telemetry-plane` task 11. The day buckets already score a
day's efficiency in `views/activity_buckets.py`; this block asks the same
question with a different group key - `(project, agent)` instead of a day. It
**reuses** `bucket_efficiency` rather than restating the five frictions: a
second implementation would drift from the first within a month and the board
would then print two different definitions of "efficiency".

The seam that makes the reuse honest is `_fresh_bucket` below. `bucket_efficiency`
reads named counters off a bucket dict, so each row is scored on a bucket filled
by the very same helpers the day series uses (`add_bucket_cost`,
`add_bucket_tokens`, and the friction counters `summary.build_frame` increments
inline). A row and a day therefore count a rework, or a slow gate, by one rule.

The second seam is the money shape. `add_bucket_cost` and `groups_view.rub` read
`costRub` + `costReported`, which is what a ledger row and a token row carry; a
session fact carries `cost_rub` + `cost_kind` instead. `_pricing_row` is the one
place that mapping lives: it normalises a fact into the pricing shape before
anything reads it (`_fill` for the bucket, `groups_view.total` for the group's
rubles), so one row is priced one way. A fact whose `cost_kind` is not priced
(`covered-by-residual`, `unknown`, or absent with no amount) maps to
`costReported: 0`, which keeps it out of the bucket without losing the row: the
sort is preserved, never guessed as measured.

`agents` is the **pooled** axis: one row per agent across every project it
worked in (`Requirements 9.4`). Pooling is not an average of the per-project
rates - a mean of rates lets a small project with one bad week outweigh a big
healthy one - so the group's rows are concatenated and the pool is scored by the
very same `_score` / `groups_view.total` a `(project, agent)` group uses. The
`(project, agent)` split lives in `projects[].agents`, where it belongs.

Three decisions are visible here rather than hidden in the arithmetic:

* **The score needs `MIN_WORK_SAMPLE` tasks.** A group of four is `effScore:
  null` with its own `tasks` count and the sample it needed - a number computed
  off four rows would be noise with a decimal point (`P1`: no source, no number).
  The floor is read off the pool, so an agent whose single project would have
  qualified still gets `null` when its pooled work is thin. `effV2` and `trend`
  are v2 beside v1 (`efficiency_versions`), never in place of it.
* **The owner is not an agent.** Only `origin = dispatch` sessions with a
  dispatch id and a strong join form the agent rows (task 10's rule, and
  `views/efficiency_groups` owns it); the owner's interactive work and every
  other ungrouped row sit in one `other` row, so the sums still close.
* **Shares are beside the score, never inside it.** `mergeShare` and
  `spendShare` describe the group's slice of the whole; `efficiencyRatio` is
  their quotient. Folding a ratio of shares into a friction score would answer
  two different questions with one number. A zero denominator gives `null`,
  never infinity.

Money kinds obey `docs/money-rules.md` M7/M11: a share is printed only when the
group and the total are the same sort, so a `measured` figure is never divided
into an `estimate` one; `rubPerMerge` keeps three labels, `measured`,
`estimate`, `unpriced`, and is `null` when the group merged nothing.

Invariants this block is built to satisfy, and `tests/test_efficiency_group.py`
holds:

    sum(projects[].spendRub) + residual == total.spendRub
    sum(agents[].spendRub) ++ other.spendRub == total.spendRub
    sum(projects[].agents[].spendRub) ++ other.spendRub == total.spendRub

Rounding is `round4`, the one the money code uses; a penny that cannot be
placed under 4 decimals goes into `residual` instead of letting two sums differ.
"""
from __future__ import annotations
from harness.util.numbers import round4
from harness.views import efficiency_groups as groups_view
from harness.views import efficiency_versions as versions
from harness.views.activity_buckets import MIN_WORK_SAMPLE, add_bucket_cost, \
    add_bucket_tokens, bucket_efficiency
from harness.views.agents import COST_KEYS
from harness.views.agents_vocab import OWNER

# The version of this block's shape. A reader that caches a payload refuses a
# block whose version it does not know, so a field change is never silent.
VERSION = "v1"

# A session fact's `cost_kind` (`docs/telemetry-plane.md` 3.1) says whether its
# `cost_rub` is money the provider billed. Only these two sorts are priced: a
# `covered-by-residual` figure is already inside the provider invoice, and an
# `unknown` one was never converted, so neither may enter a bucket as a price.
PRICED_COST_KINDS = ("measured", "estimate")

# The row's own group kind: a declared agent, or the remainder row.
KIND_AGENT = "agent"
KIND_OTHER = "other"

# The three labels a group's money may carry, re-exported so the block and the
# grouping module never spell them twice.
MEASURED = groups_view.MEASURED
ESTIMATE = groups_view.ESTIMATE
UNPRICED = groups_view.UNPRICED


def _fresh_bucket():
    """An empty bucket with every counter `bucket_efficiency` reads.

    The names `summary.build_frame` fills for a day: `add_bucket_cost` the money
    counters, `add_bucket_tokens` the two token ones.
    """
    return {"total": 0, "merged": 0, "fix": 0, "over30": 0, "contTasks": 0,
            "violationRows": 0, "workSum": 0.0, "workCount": 0, "slowGate": 0,
            "priced": 0, "pricedMerged": 0, "cost": 0.0, "costWork": 0.0,
            "costGate": 0.0, "tokens": 0, "tokensMerged": 0}


def _pricing_row(row):
    """`row` in the shape `add_bucket_cost` and `groups_view.rub` already read.

    The producer's facts (`sources/sessions.py`) carry `cost_rub` + `cost_kind`;
    the ledger rows and the token rows carry `costRub` + `costReported`. Without
    this one mapping the two halves of the block would price the same row from
    two different key sets - the bucket counters stuck at zero while the group
    total printed rubles - which is the drift this module exists to prevent.

    The mapping is a copy, never a mutation: `row` may be a journal row another
    block also reads. A row that already speaks the pricing keys is returned as
    is, so a ledger row is never rewritten from a session fact's spelling.
    """
    if "costReported" in row:
        return row
    if not any(key in row for key in COST_KEYS):
        return row
    pictured = dict(row)
    amount = groups_view.cost(row)
    kind = row.get("cost_kind")
    pictured["costRub"] = amount
    priced = amount is not None and (kind in PRICED_COST_KINDS
                                     if kind is not None else True)
    pictured["costReported"] = 1 if priced else 0
    return pictured


def _fill(bucket, row):
    """One more row in `bucket`, counted by the rules the day series uses."""
    row = _pricing_row(row)
    bucket["total"] += 1
    if row.get("outcome") == "merged":
        bucket["merged"] += 1
    if (row.get("fixRounds") or 0) > 0:
        bucket["fix"] += 1
    if (row.get("workMinutesMax") or 0) > 30.0:
        bucket["over30"] += 1
    if (row.get("continuations") or 0) > 0:
        bucket["contTasks"] += 1
    if row.get("violationKinds"):
        bucket["violationRows"] += 1
    if row.get("workMinutesMax") is not None:
        bucket["workSum"] += row["workMinutesMax"]
        bucket["workCount"] += 1
    if (row.get("minutesToFirstGate") or 0) > 90.0:
        bucket["slowGate"] += 1
    add_bucket_cost(bucket, row)
    add_bucket_tokens(bucket, row)


def _score(rows):
    """`(effScore, effFactors, tasks)` of one group, by `bucket_efficiency`."""
    bucket = _fresh_bucket()
    for row in rows:
        _fill(bucket, row)
    score, factors = bucket_efficiency(bucket)
    if bucket["total"] < MIN_WORK_SAMPLE:
        return None, {}, bucket["total"]
    return score, factors, bucket["total"]


def _per_merge(rows, spent):
    """`(rubPerMerge, kind)`: `(None, None)` when the group merged nothing."""
    merged = [row for row in rows if row.get("outcome") == "merged"]
    total, kind = spent
    if not merged:
        return None, None
    if total is None:
        return None, UNPRICED
    return round4(total / len(merged)), kind


def _ratio(part, whole):
    """`part / whole`, or None when the denominator is zero (never infinity)."""
    if not whole or part is None:
        return None
    return round4(part / whole)


def _total(totals, other):
    """`(rubles, kind)` of the harness: the agent groups plus the `other` rows."""
    kinds, amount = [], 0.0
    for _name, (spent, kind) in totals:
        kinds.append(kind)
        amount += spent or 0.0
    if list(other):
        other_spent, other_kind = groups_view.total(other)
        kinds.append(other_kind)
        amount += other_spent or 0.0
    if not kinds:
        return None, UNPRICED
    if UNPRICED in kinds:
        return None, UNPRICED
    if ESTIMATE in kinds:
        return round4(amount), ESTIMATE
    return round4(amount), MEASURED


def _other_row(other, grand, merged_all):
    """The remainder row: the owner's interactive work and the unattributed."""
    spent = groups_view.total(other)
    score, _factors, tasks = _score(other)
    merged = sum(1 for row in other if row.get("outcome") == "merged")
    return {
        "agent": OWNER,
        "project": None,
        "kind": KIND_OTHER,
        "tasks": tasks,
        "merged": merged,
        "effScore": score,
        "effFactors": {},
        "effSample": {"tasks": tasks, "needed": MIN_WORK_SAMPLE},
        # An empty `other` group spent nothing it names: `null`, not 0.0.
        "spendRub": None if not other else spent[0],
        "rubKind": UNPRICED if not other else spent[1],
        "rubPerMerge": None,
        "rubPerMergeKind": None,
        "mergeShare": _ratio(merged, merged_all),
        "spendShare": (_ratio(spent[0], grand[0])
                       if other and spent[1] == grand[1] else None),
        "efficiencyRatio": None,
    }


def _agent_row(agent, members, grand, merged_all):
    """The pooled row of one agent: same fields as a `(project, agent)` row.

    `members` are the agent's groups of every project concatenated, so the pool
    is scored and priced by the same `_score` / `groups_view.total` a single
    group uses: `rubPerMerge` is `sum(rub) / count(merged)` over the pool (9.4).
    """
    spent = groups_view.total(members)
    score, factors, tasks = _score(members)
    per_merge, per_merge_kind = _per_merge(members, spent)
    merged = sum(1 for row in members if row.get("outcome") == "merged")
    merge_share = _ratio(merged, merged_all)
    spend_share = (_ratio(spent[0], grand[0])
                   if spent[1] == grand[1] else None)
    return {
        "project": None, "agent": agent, "kind": KIND_AGENT,
        "tasks": tasks,
        "merged": merged,
        "effScore": score,
        "effFactors": factors,
        "effSample": {"tasks": tasks, "needed": MIN_WORK_SAMPLE},
        "spendRub": spent[0],
        "rubKind": spent[1],
        "rubPerMerge": per_merge,
        "rubPerMergeKind": per_merge_kind,
        "mergeShare": merge_share,
        "spendShare": spend_share,
        "efficiencyRatio": versions.efficiency_ratio(merge_share, spend_share),
    }


def _agents(grouped, grand, merged_all):
    """One row per agent, pooled across its projects (`Requirements 9.4`)."""
    by_agent = {}
    for (_project, agent), members in grouped.items():
        by_agent.setdefault(agent, []).extend(members)
    return [_agent_row(agent, by_agent[agent], grand, merged_all)
            for agent in sorted(by_agent)]


def _projects(grouped, other, grand, merged_all):
    """One row per project: its agents' rows and merges, `other` attributed.

    `agents` is the project's own `(project, agent)` split - the one detail the
    pooled `agents` axis cannot carry - and it sums to the project row. The
    remainder sessions carry a `repo` of their own, so they are placed in the
    project they belong to - the `other` row is the *agent* axis's remainder,
    not the project axis's, which is what lets `sum(projects) == the harness
    total`.
    """
    by_project = {}
    for (project, _agent), members in grouped.items():
        by_project.setdefault(project, []).extend(members)
    for row in other:
        by_project.setdefault(row.get("repo") or groups_view.UNKNOWN_REPO,
                              []).append(row)
    out = []
    for project in sorted(by_project):
        members = by_project[project]
        spent = groups_view.total(members)
        merged = sum(1 for row in members if row.get("outcome") == "merged")
        out.append({
            "project": project,
            "spendRub": spent[0],
            "rubKind": spent[1],
            "merged": merged,
            "mergeShare": _ratio(merged, merged_all),
            "spendShare": (_ratio(spent[0], grand[0])
                           if spent[1] == grand[1] else None),
            "agents": _project_agents(grouped, project),
        })
    return out


def _project_agents(grouped, project):
    """The project's `(project, agent)` groups, one entry each, summing to it."""
    out = []
    for (member_project, agent) in sorted(grouped):
        if member_project != project:
            continue
        members = grouped[(project, agent)]
        spent = groups_view.total(members)
        out.append({
            "agent": agent,
            "spendRub": spent[0],
            "rubKind": spent[1],
            "tasks": len(members),
            "merged": sum(1 for row in members if row.get("outcome") == "merged"),
        })
    return out


def _residual(projects, grand):
    """The penny the project rows cannot place: `0.0` when they close.

    Each project row is rounded to `round4`; the residual is what is left of the
    grand total after those rounded rows are summed. It is printed rather than
    silently folded into one row, so a sum that does not close is visible and
    named with its amount.
    """
    if grand is None:
        return 0.0
    placed = sum(entry["spendRub"] or 0.0 for entry in projects)
    return round4(grand - placed)


def build_efficiency_block(session_facts, rows=(), window=None, spans=None,
                           log_report=None):
    """The `summary.efficiency` block: `{version, agents, projects, other, ...}`.

    `session_facts` is the snapshot's `{"sessions", "warnings"}` read; `rows`
    are the journal's own rows (`Snapshot.journal["rows"]` on the db path), which
    carry the frictions per task; `window` is `{"from", "to"}` of `YYYY-MM-DD`
    days, or `(from, to)` of the same. An empty read is an empty block, never an
    error. Task 12 wires it into `summary`; this module changes nothing there.

    `spans` and `log_report` are the telemetry reads the v2 half needs
    (`Snapshot.journal["spans"]`, `sources/logs.collect`); both default to
    absent, and then `effV2` is `null` with its reason - a block asked for
    without the plane still answers, and says which half it could not compute.
    v1 keeps its `version` and every one of its rows unchanged: `effV2` and
    `trend` are **beside** it, never in place of it (`telemetry-plane` 5.6.1
    rule 5 - the past is never rescored).
    """
    if isinstance(window, dict):
        window = ((window or {}).get("from"), (window or {}).get("to"))
    facts = (session_facts or {}).get("sessions") or []
    grouped, other = groups_view.group(facts, list(rows or ()), window or (None, None))

    # The harness total is the sum of every group, `other` included, so the two
    # halves of the invariant are the same number read twice.
    spent_totals = [(name, groups_view.total(members))
                    for name, members in grouped.items()]
    grand = _total(spent_totals, other)
    merged_all = (sum(1 for members in grouped.values() for row in members
                      if row.get("outcome") == "merged")
                  + sum(1 for row in other if row.get("outcome") == "merged"))

    rows_out = _agents(grouped, grand, merged_all)
    other_row = _other_row(other, grand, merged_all)

    projects = _projects(grouped, other, grand, merged_all)
    tasks = sum(row["tasks"] for row in rows_out) + len(other)
    spans = list(spans or ())
    pool = [row for members in grouped.values() for row in members] + list(other)
    score, sampled = _score(pool)[0], len(pool)
    v1_row = versions.v1_row(score, sampled, window)
    v1_row["days"] = versions.days_out(rows, window, _score)
    return {
        "version": VERSION,
        "effV2": versions.v2_row(facts, rows, spans, log_report, window,
                                 v1_row["value"], _fill),
        "v1": v1_row,
        "trend": versions.trend_row(v1_row["days"], facts, rows, spans,
                                    log_report, _fill),
        "agents": rows_out,
        "projects": projects,
        "other": other_row,
        "total": {"spendRub": grand[0], "rubKind": grand[1],
                  "tasks": tasks, "merged": merged_all},
        "sharesKind": grand[1],
        "shares": {"spendRub": grand[0],
                   "sumRub": round4(sum(entry["spendRub"] or 0.0
                                        for entry in projects))},
        "residual": _residual(projects, grand[0]),
        "samples": {"tasks": tasks, "minSample": MIN_WORK_SAMPLE,
                    "version": VERSION},
        "warnings": list((session_facts or {}).get("warnings") or []),
    }
