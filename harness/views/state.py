"""`views/state.py` - the `Snapshot` every block is rendered from, and its tables.

A `Snapshot` is one read of the sources a block needs, and this module is where
its shape lives: the collector engine (`app/blocks/reads.py`) fills it from the
labels a block declares, and every renderer of `views/` takes it instead of
reading a source. The builder that used to fill it for `/api/state`
(`SnapshotBuilder`) is gone with that document (live-dashboard 18); the shipped
fills are `Reads.snapshot` and the selftest adapters.

What stays here besides the dataclass:

* `_flatten` and `PROBLEM_ORDER` - the one order a document's `warnings` have
  ever been flattened in, now read by `Reads.snapshot`;
* `stamp_text` - the ISO shape a source mtime is printed in;
* the vocabularies and shapes the block modules of `views/` read. Requirement
  2.7 keeps `harness.sources` out of every file here but this one, so a constant
  a block genuinely needs - an outcome name, a schema version, the stamp shape,
  the join key of a spec - is re-exported here by name rather than imported
  there. `DataError` and `SourceCache` come with them for `views/freshness.py`.

Read-only by construction: this module opens no file.
"""
from __future__ import annotations

from dataclasses import dataclass

from harness.sources.cache import DataError, SourceCache
from harness.sources.specs_on_disk import spec_stamp

# The vocabularies and shapes the block modules of `views/` read. Requirement
# 2.7 keeps `harness.sources` out of every file here but this one, so a constant a
# block genuinely needs - an outcome name, a schema version, the stamp shape, the
# join key of a spec - is re-exported here by name rather than imported there.
from harness.sources.journal import DB_SCHEMA_VERSION
from harness.sources.ledger import OUTCOMES
from harness.sources.logclass import ERROR_CLASSES, ERROR_CLASS_UNKNOWN, WITHOUT_SESSION
from harness.sources.overhead import OVERHEAD_BY_DESIGN, OVERHEAD_HOT_RUB
from harness.sources.pricing import PRICING_INVALID
from harness.sources.specs_on_disk import SPEC_STALE_DAYS, _spec_key


def stamp_text(moment):
    """UTC datetime -> the ISO stamp shape the payload carries.

    Re-exported for the block that prints a source mtime (`freshness`): its
    module may not import `harness.sources` (requirement 2.7), and the stamp
    shape is a payload detail that already lives behind this module.
    """
    return spec_stamp(moment)


# The one `warnings` order a document's strings were ever flattened in. The
# carrier built the list by hand - `ledger + rules + reviews + evals + overhead +
# dispatches + pricing + repos + specs + account + journal["warning"]` - and that
# order is a contract, not a by-product of the read order: the journal is read
# last, but its own strings sort before `pricing`, `repos` and `specs`. One pass
# over this sequence flattens the collected lists, so a read added elsewhere
# cannot move a string.
#
# `sessionFacts` and `agents` are telemetry-plane reads and render no problem
# today (an absent store or contract is a block's own warning), but they are
# named here so their strings, should they ever produce one, land in the
# snapshot's `problems` instead of disappearing.
PROBLEM_ORDER = ("ledger", "rules", "reviews", "evals", "overhead", "dispatches",
                 "pricing", "repos", "specs", "account", "journal",
                 "sessionFacts", "agents", "logs", "proposals",
                 "profiles", "journalSessions", "specRuns")


def _flatten(problem_lists):
    """The carrier's `warnings` order: `PROBLEM_ORDER`, one read at a time."""
    problems = []
    by_label = {entry["name"]: entry for entry in problem_lists}
    for label in PROBLEM_ORDER:
        problems.extend(by_label.get(label, {}).get("problems") or ())
    return problems


@dataclass(frozen=True)
class Snapshot:
    """One read of every source one block is built from.

    `problem_lists` is the reader's own bookkeeping, not a board field: one
    `{"name", "data", "problems"}` entry per read, in the order the reads
    happened (a scan may feed a later read, and the journal renders its own
    list), with the strings that read contributed and the value it returned.
    `problems` is those lists flattened in `PROBLEM_ORDER` - the order the
    document's `warnings` have always been flattened in, each string once.

    `journal` is `load_db_state`'s dict verbatim: `info`, `tasks`, `rows`,
    `claims`, `specItems` and the rest, so nothing has to reach through a second
    shape to get at what the journal knows.
    """

    generated_at: str
    ledger: list[dict]
    rules: list[dict]
    reviews: list[dict]
    evals: list[dict]
    overhead: list[dict]
    dispatches: list[dict]
    journal: dict | None
    pricing: dict | None
    account: dict | None
    spec_items: list[dict]
    problems: list[str]
    problem_lists: list[dict]
    # The price file's own problem strings, whichever way it failed: the
    # flattened `problems` keeps `credits-pricing-invalid` only when the
    # block that prints it runs - this is the read that produced the file.
    pricing_problems: list[str] = ()
    # The OpenCode store's `{"rows", "warnings"}`, read once under the `sessions`
    # label: `summary.spendByProject` consumes it off the snapshot instead of a
    # caller opening the store beside the read (money-truth 2.1).
    sessions: dict | None = None
    # The store's second reader: `{"sessions", "warnings"}` - one row per session
    # (`sources/sessions.read_session_facts`, telemetry-plane 1). A different
    # question from the money row, so a different read under its own label;
    # `summary.sessions` renders it (views/sessions.py).
    session_facts: dict | None = None
    # The `ccusage` weight answer `{"costs", "ids", "available"}`, read once under
    # its own label: the bill's weights are a read like every other, so the block
    # takes them off the snapshot and no renderer shells out (money-truth 2.3).
    ccusage: dict | None = None
    # The owner's agent contract (`harness-agents.jsonl`), one row per agent, read
    # under the `agents` label: `summary.agents` renders it (views/agents.py) and
    # takes it off the snapshot rather than opening the file itself
    # (telemetry-plane 5.3).
    agents: list[dict] | None = None
    # The runtime logs' merged report (`sources/logs.collect`: counts per
    # `error_class`, the per-address map) and the analyst's proposals
    # (`sources/proposals`), each under its own label (telemetry-plane 19).
    logs: dict | None = None
    proposals: list[dict] | None = None
    # The agent profiles (`sources/profiles.load_profiles`: one row per profile,
    # `{"source", "path", "model", "bytes", "skills", "description"}`), read under
    # the `profiles` label. `summary.agents` renders them; a renderer never reads
    # the config files itself (metrics-sections 1).
    profiles: dict | None = None
    # The journal's `sessions` rows (`sources/journal.read_journal_sessions`:
    # `{"sessions", "warnings"}`), read once under `journalSessions`. `summary.kiro`
    # and `summary.sessions` consume them off the snapshot, so the journal's session
    # table is read once and never imported into `views` (metrics-sections 1).
    journal_sessions: dict | None = None
    # The spec-run lifecycle markers (`sources/spec_runs.read_spec_runs`:
    # `{"runs", "warnings"}`), read once under `specRuns`. `summary.specBudget`
    # consumes them off the snapshot, so the producer's file is read once and
    # never imported into `views` (spec-budget 2).
    spec_runs: dict | None = None
    # The role invocation log (`sources/role_calls.read_role_calls`: `{"rows",
    # "warnings"}`), read once under `roleCalls`. The consumer is the collector
    # (`ctx.reads.read("roleCalls")`); this field exists so a label named in a
    # snapshot is not silently dropped, following the `specRuns` precedent.
    role_calls: dict | None = None
