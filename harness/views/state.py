"""`views/state.py` - `Snapshot` and `SnapshotBuilder`.

The reading half of the carrier's `build_state`, moved as is: the builder calls
the `sources/*` functions in the order the carrier always called them, renders
every `Problem` through `Problem.render()` the moment it is collected, and
flattens the reads in the carrier's own `warnings` order (`PROBLEM_ORDER`), so
the `warnings` list is the exact string list `/api/state` has always printed,
one string per finding, and returns the whole read as one frozen `Snapshot`.

The writing half - the final dict with `allowRun`, `evalTasks`, `orcaSpaces`,
`sources` and `summary` - stays in the carrier for this dispatch (W3b re-points
it at the `Snapshot`). Nothing here assembles a container: a field either comes
straight off a source or is the journal's own return value, unchanged.

What this module may import is the carrier's own reading set: `harness.util`,
`harness.domain` and `harness.sources` - the modules that read the state files
and the journal, plus the two file-name constants their sources publish.
Requirement 2.7 names this file as the one exception in the layer table: `views`
may import `sources`, and this is the only module of `views/` that may. Every
other module here renders and takes a `Snapshot` instead of reading a source.

Read-only by construction: every source it calls opens a file with `mode=ro`
or not at all.
"""
from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass

from harness.domain.account import _account_currency, _account_deepseek, _account_plusvibe
from harness.domain.credits import pricing_day
from harness.domain.money import currency_for_provider as _currency_for_provider
from harness.domain.violations import outcome_of, row_violations
from harness.sources import account as account_source, agents_contract as agents_source, \
    evals as evals_source, ledger as ledger_source, logs as logs_source, orca as orca_source, \
    overhead as overhead_source, pricing as pricing_source, proposals as proposals_source, \
    reviews as reviews_source, rules as rules_source, sessions as sessions_source, \
    specs_on_disk as specs_source
from harness.sources.account import ACCOUNT_FILE
from harness.sources.base import SourceResult
from harness.sources.cache import DataError, SourceCache
from harness.sources.external import ccusage as ccusage_source
from harness.sources.journal import DB_FILE, load_db_state
from harness.sources.pricing import PRICING_FILE
from harness.sources.specs_on_disk import spec_stamp
from harness.views.outcomes import with_outcomes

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


# The one `warnings` order `/api/state` has always printed. The carrier built
# the list by hand - `ledger + rules + reviews + evals + overhead + dispatches +
# pricing + repos + specs + account + journal["warning"]` - and that order is a
# contract, not a by-product of the read order: the journal is read last, but its
# own strings sort before `pricing`, `repos` and `specs`. One pass over this
# sequence flattens the collected lists, so a read added elsewhere cannot move a
# string `/api/state` already carried.
#
# `sessionFacts` and `agents` are telemetry-plane reads and render no problem
# today (an absent store or contract is a block's own warning), but they are
# named here so their strings, should they ever produce one, land in the
# payload's `warnings` instead of disappearing.
PROBLEM_ORDER = ("ledger", "rules", "reviews", "evals", "overhead", "dispatches",
                 "pricing", "repos", "specs", "account", "journal",
                 "sessionFacts", "agents", "logs", "proposals")


def _flatten(problem_lists):
    """The carrier's `warnings` order: `PROBLEM_ORDER`, one read at a time."""
    problems = []
    by_label = {entry["name"]: entry for entry in problem_lists}
    for label in PROBLEM_ORDER:
        problems.extend(by_label.get(label, {}).get("problems") or ())
    return problems


@dataclass(frozen=True)
class Snapshot:
    """One read of every source the board is built from.

    `problem_lists` is the builder's own bookkeeping, not a board field: one
    `{"name", "data", "problems"}` entry per read, in the order the reads
    happened (a scan may feed a later read, and the journal renders its own
    list), with the strings that read contributed and the value it returned.
    `problems` is those lists flattened in `PROBLEM_ORDER` - exactly the
    `warnings` list `/api/state` carries today, each string once, in the
    carrier's order rather than the read order.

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


class SnapshotBuilder:
    """Read every source once and hand back a `Snapshot`.

    `now` is the clock the journal and the account read: `None` means "the wall
    clock at build time", exactly as the carrier's `build_state(paths, cache)`
    behaved. One builder may be reused; each `build` is a fresh read.
    """

    def __init__(self, now=None):
        self.now = now
        self.generated_at = ""
        self.problems = []
        self.problem_lists = []

    def build(self, paths, cache=None):
        """Read every source once and flatten the problems in `PROBLEM_ORDER`."""
        cache = cache or SourceCache()
        self.generated_at = self._generated_at()
        self.problem_lists = []
        ledger = self._read("ledger", ledger_source.load_ledger(
            cache, paths["ledger"], violations_of=row_violations))
        rules = self._read("rules", rules_source.load_rules(
            cache, paths["rules"], outcome_of=outcome_of))
        reviews = self._read("reviews",
                             reviews_source.load_reviews(cache, paths["reviews_dir"]))
        evals = self._read("evals", evals_source.load_evals(cache, paths["evals"]))
        overhead = self._read("overhead",
                              overhead_source.load_overhead(cache, paths["overhead"]))
        dispatches = self._read("dispatches",
                                orca_source.load_dispatches(cache, paths["orca"]))
        repos = self._read("repos", orca_source.load_orca_repos(cache, paths["orca"]))
        # The spec scan walks the roots that were just resolved, and it is the
        # one source a caller could point at another directory list; the carrier
        # always took the default, so the default is what is asked for here.
        spec_items = self._read("specs", specs_source.scan_specs(repos, cache=cache))
        state_dir = paths.get("state_dir") or ""
        # The price file is owner-authored and optional: the path may be given
        # directly, and otherwise it sits in the state directory.
        pricing_path = paths.get("pricing") or os.path.join(state_dir, PRICING_FILE)
        pricing = self._read("pricing", pricing_source.load_pricing(
            cache, pricing_path, pricing_day=pricing_day))
        # The provider's own spend, written by the sync wrapper every 15 minutes.
        # Read here so the warning lands on the board exactly once, next to the
        # file it is about, whether the block is built from the journal or the files.
        account_path = paths.get("account") or os.path.join(state_dir, ACCOUNT_FILE)
        account = self._read("account", account_source.load_account(
            cache, account_path,
            today=self._today(),
            plusvibe_of=_account_plusvibe,
            deepseek_of=_account_deepseek,
            currency_of=_account_currency))
        journal = self._read_journal(cache, paths, ledger)
        # The OpenCode store is read once, here, under the `sessions` label:
        # `summary.spendByProject` consumes it off the snapshot instead of a
        # caller opening the store beside the read (money-truth 2.1). The
        # request path builds the whole snapshot before `select_sections` cuts
        # the response, so this read is not skipped for a narrow request; see
        # `.orca/QUESTIONS.md` #6 for the `StateService` work that would.
        # The source answers a plain dict rather than a `SourceResult`: a store
        # that is missing or unreadable is `([], ["sessions-unavailable"])`,
        # which is a state of its own, and the block names that warning.
        sessions = self._read("sessions", sessions_source.read_sessions(
            state_dir=paths.get("state_dir")))
        # The store's second reader, beside the money row: a session fact per
        # session (telemetry-plane 1), under its own `sessionFacts` label so the
        # money read stays the one `sessions` read (money-truth 2.1). The request
        # clock is the session's own `now`, so liveness is measured against the
        # same instant the rest of the build was - never a private clock. The
        # money rows just read price a dispatch fact (tp-10a): one price path, so
        # `cost_rub` on a fact is the sum of the same rows `sessions` returned.
        session_facts = self._read("sessionFacts", sessions_source.read_session_facts(
            state_dir=paths.get("state_dir"), now=self.now, costs=sessions,
            currency_of=_currency_for_provider))
        # The fact's `outcome` is the journal's own answer for its task: the KPI
        # `cost_per_dispatch` counts merged dispatches only, and a fact that
        # cannot say "merged" makes that cell empty over every live session. The
        # join itself is `views/outcomes.py` - the journal first, the ledger it
        # falls back to second, both keys compared on their own terms.
        session_facts = with_outcomes(session_facts, journal, ledger)
        # The weight the plusvibe bill is spread by is a read as well (money-truth
        # 2.3): `ccusage` answers a plain dict and never raises - a CLI that is
        # absent gives one empty answer, a state of its own that adds no warning.
        weights = self._read("ccusage", ccusage_source.read())
        # The owner's agent contract, under its own `agents` label. Optional by
        # design: an absent file is an empty block plus the one warning that
        # names it, never an error (telemetry-plane 5.3).
        agents = self._read("agents", agents_source.load_agents(
            cache, os.path.join(state_dir, agents_source.AGENTS_FILE)))
        # The runtime logs and the analyst's proposals: both optional, both an
        # empty state when absent. The log parse is kept in the cache under the
        # files' fingerprints, so a request over unchanged logs does not re-read 34 MB.
        # The call is guarded at this seam, the way every other read here degrades:
        # the collector's result is handed to `_read`, which guards nothing of its own,
        # so a raising collector would escape the build instead of naming a problem.
        logs = self._read("logs", self._collect_logs(state_dir, cache))
        proposals = self._read("proposals", proposals_source.load_proposals(cache, state_dir))
        # Flattened once, at the end, in `PROBLEM_ORDER`: the read order decides
        # when a string is rendered, never where it lands in `warnings`.
        self.problems = _flatten(self.problem_lists)
        return Snapshot(
            generated_at=self.generated_at,
            ledger=ledger,
            rules=rules,
            reviews=reviews,
            evals=evals,
            overhead=overhead,
            dispatches=dispatches,
            journal=journal,
            pricing=pricing,
            account=account,
            spec_items=spec_items,
            problems=list(self.problems),
            problem_lists=list(self.problem_lists),
            pricing_problems=list(self._pricing_problems()),
            sessions=sessions,
            session_facts=session_facts,
            ccusage=weights,
            agents=agents,
            logs=logs,
            proposals=proposals,
        )

    def _pricing_problems(self):
        """The strings the `pricing` read rendered, in that read's order."""
        for entry in self.problem_lists:
            if entry["name"] == "pricing":
                return entry["problems"]
        return []

    def _collect_logs(self, state_dir, cache):
        """`logs_source.collect(...)`, degraded to an empty report when it raises.

        Every other read in `build` degrades to an empty state plus a problem;
        this seam is the one whose call sat outside `_read`, so a collector that
        raised escaped the snapshot instead of naming itself. A failure answers
        the empty report with one problem naming the exception, and the build
        carries on - the same degradation the other sources get.
        """
        try:
            return logs_source.collect(*logs_source.resolve_logs(state_dir), cache=cache)
        except Exception as error:  # a broken read is a problem, never a crash
            return SourceResult(data=logs_source._empty_report(present=False),
                                problems=[logs_source.logs_problem(
                                    "logs unreadable: %s" % error)],
                                present=False)

    # -- the clock ---------------------------------------------------------- #

    def _generated_at(self):
        """The build clock in the carrier's own spelling: UTC ISO, `Z`, no `.000`.

        `datetime.isoformat()` writes microseconds only when they are non-zero and
        the timezone as `+00:00`; the board has always printed the `Z` form of
        exactly that string, so this is `isoformat()` and one substitution.
        """
        return self._moment().isoformat().replace("+00:00", "Z")

    def _moment(self):
        """`now` as an aware UTC datetime; the wall clock when it is None.

        A naive datetime is read as UTC - the board has no local clock in it. A
        plain `date` is that day's midnight UTC, exactly as the carrier's
        `build_summary` read it; it is never promoted to the real wall clock.
        """
        if self.now is None:
            return dt.datetime.now(dt.timezone.utc)
        moment = self.now
        if isinstance(moment, str):
            text = moment[:-1] + "+00:00" if moment.endswith("Z") else moment
            moment = dt.datetime.fromisoformat(text)
        if not isinstance(moment, dt.datetime):
            return dt.datetime(moment.year, moment.month, moment.day,
                               tzinfo=dt.timezone.utc)
        if moment.tzinfo is None:
            return moment.replace(tzinfo=dt.timezone.utc)
        return moment.astimezone(dt.timezone.utc)

    def _today(self):
        """The account source reads a date, never a stamp."""
        return self._moment().date()

    # -- the journal -------------------------------------------------------- #

    def _read_journal(self, cache, paths, ledger):
        """`load_db_state` verbatim: what it returns today, key for key.

        Requirement 2.1/2.2: the journal is the source of "what is happening
        now"; the ledger file stays the money and history source and the fallback
        when the journal is missing or empty. One read, `mode=ro`, never a write.
        """
        state_dir = paths.get("state_dir") or ""
        db_path = paths.get("db") or os.path.join(state_dir, DB_FILE)
        # `load_orca_task_keys` is a source too; its read is kept in its own
        # `orcaKeys` list and contributes nothing to `warnings`, exactly as the
        # carrier's adapter did (it returned the key set, never its problems).
        orca_keys = self._read("orcaKeys",
                               orca_source.load_orca_task_keys(cache, paths["orca"]))
        result = load_db_state(db_path, orca_keys,
                               file_rows={row.get("key"): row for row in ledger},
                               now=self.now,
                               violations_of=row_violations)
        journal = self._read("journal", result)
        # The carrier appended `journal["warning"]` here and dropped the read's
        # own problems, which carry the same text: on an unreadable journal the
        # payload must name it once, not twice. The journal's strings are kept,
        # so its one rendered problem is the one entry `PROBLEM_ORDER` flattens.
        return journal

    # -- problems ----------------------------------------------------------- #

    def _read(self, name, result):
        """Render and keep one source's problems; return its data, the carrier's way.

        The render happens at collection time, not at the end, so the pairing of
        a string with the read that produced it cannot be undone later. `name` is
        this module's own label for the read and never a board field; `data` is
        kept beside its problems so a consumer can find one read's strings by the
        value it returned. `problems` is only flattened by `_flatten`, in
        `PROBLEM_ORDER`, so this list is not itself the board's order. A source
        that hands back no `SourceResult` - the OpenCode store answers a plain
        `{"rows", "warnings"}` dict - is kept and returned as it is.
        """
        data = getattr(result, "data", result)
        rendered = [problem.render() for problem in getattr(result, "problems", None) or ()]
        self.problem_lists.append({"name": name, "data": data,
                                   "problems": rendered})
        return data
