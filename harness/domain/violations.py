"""The registry of ledger violations and the two readers of one row.

`.opencode/specs/backend-structure/design.md`: `domain/violations.py` - "pure
rule logic". A new rule is one entry in the registry; `harness-rules.jsonl` is
what turns a kind into a row a person reads.

The three minutes thresholds move with the registry because every entry reads
one, and leaving a copy behind would let the two disagree. The carrier's other
copies of these three numbers (`WORK_LIMIT_MINUTES`, `FIX_SHARE_LIMIT_PCT`,
`FIRST_GATE_LIMIT_MINUTES`) stay where they are: `work-breakdown` and the
overhead block still read them, and a constant moves only with its reader.
"""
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
