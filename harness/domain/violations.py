"""The registry of ledger violations and the two readers of one row.

`.opencode/specs/backend-structure/design.md`: `domain/violations.py` - "pure
rule logic". A new rule is one entry in the registry; `harness-rules.jsonl` is
what turns a kind into a row a person reads.

The three minutes thresholds move with the registry because every entry reads
one, and leaving a copy behind would let the two disagree. The carrier's other
copies of these three numbers (`WORK_LIMIT_MINUTES`, `FIX_SHARE_LIMIT_PCT`,
`FIRST_GATE_LIMIT_MINUTES`) stay where they are: `work-breakdown` and the
overhead block still read them, and a constant moves only with its reader.

W5a added `add_stale_claims`: requirement 2.4's `stale-claim` entry, which turns
the journal's stuck claims into a violation of the same shape as the registry's
own kinds. It reads the registry and the journal's stale-claim window, so it
lives here rather than beside the payload that calls it; the window is spelled
in this module because `domain` may not read `sources` (requirement 2.1).
"""
# Requirement 2.3/2.5: a claim is stuck only past this many minutes of `[~]`
# with no commit. The journal source owns the same number for the claims it
# builds - the two are the two halves of one rule, and they move together.
CLAIM_STALE_MINUTES = 40.0

# The four thresholds of AGENTS.md section 0, as the violation registry sees them.
WORK_LIMIT_MINUTES = 30.0        # "no dispatch over 30 minutes"
FIX_SHARE_LIMIT_PCT = 10.0       # fix-round share ceiling
FIRST_GATE_LIMIT_MINUTES = 90.0  # time box to the first gate

# Each registry rule names a metric "violations:<kind>". A kind is computable
# only when the ledger actually carries the field the policy talks about.
VIOLATION_KINDS = {
    "task-over-30min": {
        "label": "work minutes > 30",
        "field": "workMinutesMax",
        "limit": WORK_LIMIT_MINUTES,
        "test": lambda v: v > WORK_LIMIT_MINUTES,
    },
    "continue-after-gate": {
        "label": "continuations > 0",
        "field": "continuations",
        "limit": 0.0,
        "test": lambda v: v > 0,
    },
    "over-90min-to-gate": {
        "label": "minutes to first gate > 90",
        "field": "minutesToFirstGate",
        "limit": FIRST_GATE_LIMIT_MINUTES,
        "test": lambda v: v > FIRST_GATE_LIMIT_MINUTES,
    },
    # The ledger currently records no test activity, so this kind counts as
    # uncomputable instead of silently reporting a healthy zero.
    "experiment-no-tests": {
        "label": "tests written in an experiment spec",
        "field": None,
        "limit": None,
        "test": None,
    },
}


def row_violations(row):
    kinds = []
    for kind, spec in VIOLATION_KINDS.items():
        test = spec["test"]
        if test is None:
            continue
        value = row.get(spec["field"])
        if value is not None and test(value):
            kinds.append(kind)
    return kinds


def outcome_of(metric):
    if not isinstance(metric, str):
        return None
    if metric.startswith("violations:"):
        return metric.split(":", 1)[1].strip()
    return None


def add_stale_claims(violations, rows):
    """Requirement 2.4: one `stale-claim` entry per stuck row, in the summary.

    The shape is the one every other kind uses, so the KPI counts it without a
    second code path. A `[~]` marker alone is not a violation: it becomes one
    only with the 40 minutes and the missing commit `claim.stale` already
    decided. A row the journal does not know contributes nothing.
    """
    violations = dict(violations or {})
    stale = [row for row in rows if (row.get("claim") or {}).get("stale")]
    existing = list(violations.get("byKind") or [])
    kinds = {entry.get("kind"): dict(entry) for entry in existing}
    kinds["stale-claim"] = {
        "kind": "stale-claim",
        "label": "[~] over %d min without a commit" % int(CLAIM_STALE_MINUTES),
        "count": len(stale),
        "computable": True,
        "limit": 0,
        "ruleIds": [],
        "registered": False,
        "tasks": [row.get("key") for row in stale],
    }
    # Keep the registry's order and put the journal-only kind after it, so the
    # bar list stays stable between a files request and a db request.
    order = list(VIOLATION_KINDS) + ["stale-claim"]
    by_kind = [kinds[name] for name in order if name in kinds]
    total = sum(entry["count"] for entry in by_kind if entry.get("computable"))
    violations["byKind"] = by_kind
    violations["total"] = total
    violations["status"] = "green" if total == 0 else "red"
    return violations
