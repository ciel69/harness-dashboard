"""`app/blocks/reads.py` - the one read of every source, shared by the blocks.

The labels are the retired snapshot builder's, so a collector hands a view builder
the same `Snapshot`-shaped read it always built - `ledger`, `rules`, `journal`,
`sessions`, `sessionFacts` and the rest - plus the block world's own.

**A read is keyed by its fingerprint**: a file's `(mtime_ns, size)`, the journal's
`MAX(events.id)`, a listing and the clock bucket - only a moved key re-reads, and one
lock per label makes two blocks share one execution (single-flight). `journal` and
`account` are keyed by the minute, `ccusage` by 300 s: that read runs a subprocess.

**A derived value is keyed by its needs.** `derived(name)` is the same idea one
level up: the value `DERIVED[name]` builds is cached against the fingerprints of
the labels it declares, so `overview.money`, `overview.trend` and
`overview.activity` share one `spend` computation.

**A snapshot is a view of the reads, not a second read.** `snapshot(labels)` fills
a `Snapshot` from exactly those labels; a label nobody named is the empty value,
never a read, which is what keeps a collector inside its `needs`.

Read-only by construction: every source it calls opens a file `mode=ro` or not
at all.
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import threading
from typing import Any, NamedTuple

from harness.config import ACCOUNT_FILE, BASE_DIR, EVAL_SCRIPT, PRICING_FILE
from harness.domain.account import _account_currency, _account_deepseek, _account_plusvibe
from harness.domain.credits import pricing_day
from harness.domain.money import currency_for_provider
from harness.domain.violations import outcome_of, row_violations
from harness.journal_writer import terminals as terminals_source
from harness.sources import account as account_source, evals as evals_source, \
    journal as journal_source, ledger as ledger_source, orca as orca_source, \
    overhead as overhead_source, pricing as pricing_source, profiles as profiles_source, \
    role_calls as role_calls_source, reviews as reviews_source, rules as rules_source, \
    sessions as sessions_source, spec_runs as spec_runs_source, \
    specs_on_disk as specs_source
from harness.sources.base import file_fingerprint
from harness.sources.journal import DB_FILE
from harness.sources.external import ccusage as ccusage_source
from harness.views import status as status_view
from harness.views.state import Snapshot, _flatten

# The labels a collector may declare, in the one order a snapshot fills them:
# the retired builder's read order, so two problem lists never disagree about
# what came first. The two `metrics-sections` reads land last (not lifecycle reads);
# `presence` sits beside `journalSessions`, its sibling read on `agents.presence`
# (`harness-in-vm` R4.9).
LABELS = ("paths", "ledger", "rules", "reviews", "evals", "overhead",
          "dispatches", "repos", "specs", "pricing", "account", "orcaKeys",
          "journal", "sessions", "sessionFacts", "ccusage", "eval-tasks",
          "build-root", "profiles", "journalSessions", "presence",
          "specRuns", "roleCalls")

# A label's fingerprint includes the fingerprints of the labels it is computed
# from, so a block that needs `journal` also sees a ledger edit (`journal` is
# built over the ledger's rows) and `specs` sees the repositories move.
DEPENDS = {"journal": ("ledger", "orcaKeys"), "specs": ("repos",)}

# Reads whose data is "now minus a stamp", keyed by the minute they were read
# in; `ccusage` runs a subprocess, so it is keyed by its own five-minute bucket.
MINUTE_LABELS = ("journal", "account", "sessionFacts")
CCUSAGE_BUCKET_SECONDS = 300

# `presence` is not a clock read: its key is `MAX(presence.received_at)` - the
# `pushedAt` of the last snapshot the ingest accepted (`journal_writer/ingest_rows.py`,
# `last_presence_at`) - so a snapshot pushed over HTTP moves the block's revision
# the way an event moves `journal`'s key, without a file being polled for its
# contents (R4.9). The lookup is gated by the journal's own stamp for the reason
# `journal.fingerprint` is: the scheduler asks for a block's fingerprints twenty
# times a second, and a presence write always lands in the database or its `-wal`,
# so an unchanged stamp means an unchanged watermark and costs two stats, not an
# open. Path -> ((db stamp, wal stamp), watermark).
_PRESENCE_WATERMARK = {}


def presence_db(db):
    """The journal the `presence` table lives in: the mounted store, else `db`.

    In the container the journal belongs to the `harness-store` volume
    (`/var/lib/harness`, R6.1) - the same rule `journal_writer/terminals.py`
    applies - while a bare host and every test read the path map's own `db`.
    A block must use its path map here rather than that module's state-directory
    fallback, so a test's fixture journal is the one it reads.
    """
    store = terminals_source.STORE_DIR
    if os.path.isdir(store):
        return os.path.join(store, DB_FILE)
    return db


def _presence_key(db):
    """`MAX(presence.received_at)`, or `None` for no journal or no snapshot table."""
    if not db:
        return None
    stamp = journal_source._stamp(db)
    cached = _PRESENCE_WATERMARK.get(db)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    conn = journal_source.open_db(db)
    if conn is None:
        return None
    try:
        rows = journal_source.db_rows_if_present(
            conn, "presence", "SELECT MAX(received_at) AS last FROM presence")
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    value = rows[0]["last"] if rows else None
    _PRESENCE_WATERMARK[db] = (stamp, value)
    return value

# The files whose presence is what `paths` is about: a source appearing or
# disappearing changes what every block can say, without any content moving.
PRESENCE = ("state_dir", "ledger", "rules", "reviews_dir", "evals", "overhead",
            "pricing", "db", "account", "orca")

# `dist/` is what `summary.build` describes; a build writes these names.
DIST_FILES = ("app.js", "app.css", "build.json")

# A fingerprint that walks a directory tree costs milliseconds per call, and the loop
# asks again every POLL_SECONDS: twenty walks a second is a burnt core. These three are
# the labels whose `fingerprint` branch calls `directory_fingerprint` (specs_on_disk,
# reviews, profiles). Everything else is a handful of stats and stays on every pass,
# which is what keeps the frame budget of requirement 9.2 intact.
WALK_LABELS = frozenset({"specs", "reviews", "profiles"})
WALK_SECONDS = 2.0

# The empty journal a snapshot carries when no block read one.
EMPTY_JOURNAL = {"rows": [], "claims": {}, "specItems": [], "info": {}, "warning": None}
# The empty state of the two `metrics-sections` reads (an unread label), and where
# a Kiro agent profile lives - `~/.kiro/agents/*.json`, beside the checkout config.
EMPTY_PROFILES = {"profiles": [], "warnings": []}
EMPTY_JOURNAL_SESSIONS = {"sessions": [], "warnings": []}
KIRO_AGENTS_DIR = os.path.join(os.path.expanduser("~"), ".kiro", "agents")


class ReadResult(NamedTuple):
    """One read: its data, and the rendered problem strings it produced."""

    data: Any
    problems: tuple[str, ...]


def _rendered(result):
    """A `SourceResult`'s data and its problems rendered the payload's way."""
    data = getattr(result, "data", result)
    problems = tuple(problem.render()
                     for problem in getattr(result, "problems", None) or ())
    return ReadResult(data, problems)


class Reads:
    """Every source read once, keyed by its fingerprint; the derived table above it."""

    def __init__(self, paths, cache=None, clock=None, repo_root=None, kiro_dir=None):
        from harness.sources.cache import SourceCache

        self.paths = dict(paths or {})
        self.cache = cache or SourceCache()
        self._clock = clock
        # Where the two `metrics-sections` reads look: the checkout's config and
        # the `~/.kiro/agents` directory (a test names its own).
        self.repo_root = BASE_DIR if repo_root is None else repo_root
        self.kiro_dir = KIRO_AGENTS_DIR if kiro_dir is None else kiro_dir
        self._memo = {}
        self._derived = {}
        self._locks = {}
        self._lock = threading.Lock()

    # -- the clock ---------------------------------------------------------- #

    def now(self):
        """The request clock as an aware UTC datetime (the wall clock by default)."""
        moment = self._clock() if callable(self._clock) else self._clock
        if moment is None:
            return dt.datetime.now(dt.timezone.utc)
        if isinstance(moment, str):
            text = moment[:-1] + "+00:00" if moment.endswith("Z") else moment
            moment = dt.datetime.fromisoformat(text)
        if not isinstance(moment, dt.datetime):
            return dt.datetime(moment.year, moment.month, moment.day,
                               tzinfo=dt.timezone.utc)
        if moment.tzinfo is None:
            return moment.replace(tzinfo=dt.timezone.utc)
        return moment.astimezone(dt.timezone.utc)

    def clock_bucket(self, kind):
        """The bucket a descriptor's `clock` names: a date, a minute, or `None`."""
        moment = self.now()
        if kind == "day":
            return moment.date()
        if kind == "minute":
            return int(moment.timestamp() // 60)
        if isinstance(kind, (int, float)):
            return int(moment.timestamp() // kind)
        return None

    # -- paths -------------------------------------------------------------- #

    def resolved_paths(self):
        """The path map with the optional files filled in, as `assemble` does."""
        state_dir = self.paths.get("state_dir") or ""
        resolved = dict(self.paths)
        for key, name in (("pricing", PRICING_FILE), ("account", ACCOUNT_FILE),
                          ("db", DB_FILE), ("specRuns", spec_runs_source.SPEC_RUNS_FILE),
                          ("roleCalls", role_calls_source.ROLE_CALLS_FILE)):
            if not resolved.get(key):
                resolved[key] = os.path.join(state_dir, name)
        return resolved

    # -- fingerprints ------------------------------------------------------- #

    def fingerprint(self, label):
        """The hashable value that says whether `label`'s source moved."""
        paths = self.resolved_paths()
        if label == "paths":
            return tuple((name, os.path.exists(paths.get(name) or ""))
                         for name in PRESENCE)
        if label == "build-root":
            dist = os.path.join(BASE_DIR, "dist")
            return (os.path.isdir(dist),
                    tuple((name, file_fingerprint(os.path.join(dist, name)))
                          for name in DIST_FILES))
        if label == "journal":
            return (journal_source.fingerprint(paths["db"]),
                    file_fingerprint(paths["db"]),
                    self.fingerprint("ledger"), self.fingerprint("orcaKeys"))
        if label == "specs":
            return specs_source.fingerprint(self.read("repos").data)
        if label == "sessions":
            return file_fingerprint(sessions_source.resolve_store(
                state_dir=paths.get("state_dir")))
        if label == "eval-tasks":
            return file_fingerprint(os.path.join(os.path.dirname(EVAL_SCRIPT),
                                                 "tasks.json"))
        if label in ("repos", "dispatches", "orcaKeys"):
            return orca_source.fingerprint(paths["orca"])
        if label == "reviews":
            return reviews_source.fingerprint(paths["reviews_dir"])
        if label == "account":
            return account_source.fingerprint(paths["account"])
        if label == "pricing":
            return pricing_source.fingerprint(paths["pricing"])
        if label == "ccusage":
            return self.clock_bucket(CCUSAGE_BUCKET_SECONDS)
        if label == "sessionFacts":
            # Two files answer this read: the store the derivation falls back
            # to, and `harness.db`, whose `sessions` table is what the block is
            # actually served from (`session_rows.read_served`). A write by the
            # ingest moves the journal and nothing else, so a key on the store
            # alone would answer the table from before that write; both stamps
            # are here, and the journal's path is part of it because the read
            # opens the file `state_dir` names, not the store's own directory.
            # The journal is in WAL mode, and an append moves its `-wal` sibling
            # while leaving the main file alone, so the pair is the journal's own
            # (`journal._stamp`): a key on `harness.db` alone would stay stale in
            # exactly the case `sessionFacts` exists to serve.
            state_dir = paths.get("state_dir")
            db = os.path.join(state_dir, DB_FILE) if state_dir else None
            return (file_fingerprint(sessions_source.resolve_store(
                        store=paths.get("store"), state_dir=state_dir)),
                    (db, journal_source._stamp(db) if db else None))
        if label == "profiles":
            return profiles_source.fingerprint(self.repo_root, self.kiro_dir)
        if label == "journalSessions":
            # The journal's `MAX(events.id)` plus file fingerprint, as `journal` keys.
            return (journal_source.fingerprint(paths["db"]), file_fingerprint(paths["db"]))
        if label == "presence":
            return _presence_key(presence_db(paths["db"]))
        source = _FILE_SOURCES.get(label)
        if source is None:
            raise KeyError("unknown read label: %s" % label)
        return source[0](paths[label])

    def interval_of(self, label):
        """Seconds a fingerprint of `label` may be reused; 0.0 = re-read on every pass."""
        return WALK_SECONDS if label in WALK_LABELS else 0.0

    # -- reads -------------------------------------------------------------- #

    def read(self, label):
        """`ReadResult` for `label`: one execution per (fingerprint, bucket) key."""
        return self.stamped(label)[1]

    def stamped(self, label):
        """`(key, ReadResult)` for `label`, paying for one fingerprint.

        The key is what `derived` needs in order to say "this value is the one
        those labels make", and a caller that reads a label once and then asks
        for a derived value over it must not fingerprint the same source twice -
        `_compute("journal")` alone opens the journal database. One call, one
        key, one read: the value and the key it was stored under are the same
        fact, so they leave together.
        """
        key = (self.fingerprint(label), self._bucket_of(label))
        with self._label_lock(label):
            cached = self._memo.get(label)
            if cached is not None and cached[0] == key:
                return key, cached[1]
            result = self._compute(label)
            self._memo[label] = (key, result)
            return key, result

    def _bucket_of(self, label):
        """The clock bucket a read's key needs, or `None` for a clock-free read."""
        if label in MINUTE_LABELS:
            return self.clock_bucket("minute")
        if label == "ccusage":
            return self.clock_bucket(CCUSAGE_BUCKET_SECONDS)
        return None

    def _label_lock(self, label):
        """The one lock of `label`: two callers wait for one execution."""
        with self._lock:
            return self._locks.setdefault(label, threading.Lock())

    def _compute(self, label):
        """Run one source read and wrap it as a `ReadResult`."""
        if label == "paths":
            return ReadResult(self.resolved_paths(), ())
        if label == "build-root":
            return ReadResult(status_view.build_status_block(BASE_DIR), ())
        if label == "journal":
            return self._read_journal()
        if label == "specs":
            return _rendered(specs_source.scan_specs(self.read("repos").data,
                                                     cache=self.cache))
        if label == "sessions":
            return ReadResult(sessions_source.read_sessions(
                state_dir=self.paths.get("state_dir")), ())
        if label == "sessionFacts":
            # The store's second reader. A minute read: `liveness` is "now minus
            # `last_event_at`", so a stale session must not stay cached as live.
            # The one caller that asks for the block's window: the store is
            # fifteen gigabytes, so the block counts thirty days, not history.
            # `materialised=True` serves the facts the ingest already wrote into
            # `harness.db` (0.030-0.056 s for the whole history, against 4-5 s
            # for this window over the store); the store derivation stays the
            # fallback for a machine whose journal cannot serve. The read also
            # names its own lag (`journal-stale: <n> min`) in `warnings`, so the
            # block states a stopped ingest instead of printing an empty tab.
            return _rendered(sessions_source.read_session_facts(
                store=self.paths.get("store"), state_dir=self.paths.get("state_dir"),
                now=self.now(), window_days=sessions_source.WINDOW_DAYS,
                materialised=True))
        if label == "ccusage":
            return ReadResult(ccusage_source.read(), ())
        if label == "eval-tasks":
            return ReadResult(evals_source.load_eval_tasks(
                os.path.dirname(EVAL_SCRIPT)), ())
        if label == "account":
            paths = self.resolved_paths()
            return _rendered(account_source.load_account(
                self.cache, paths["account"], today=self.now().date(),
                plusvibe_of=_account_plusvibe, deepseek_of=_account_deepseek,
                currency_of=_account_currency))
        if label == "pricing":
            return _rendered(pricing_source.load_pricing(
                self.cache, self.resolved_paths()["pricing"], pricing_day=pricing_day))
        if label == "profiles":
            return ReadResult(profiles_source.load_profiles(
                self.repo_root, self.kiro_dir, cache=self.cache).data, ())
        if label == "journalSessions":
            return ReadResult(journal_source.read_journal_sessions(self.resolved_paths()["db"]), ())
        if label == "presence":
            # The snapshot's rows, read exactly as `journal_writer/terminals.rows`
            # answers them: `None` is "no readable snapshot" and `[]` is "read, no
            # terminal named" - two different answers the block must not merge.
            db = presence_db(self.resolved_paths()["db"])
            return ReadResult(terminals_source.rows(self.now(), db_path=db), ())
        return _rendered(_FILE_SOURCES[label][1](self))

    def _read_journal(self):
        """`load_db_state` over the ledger's rows and Orca's key set, as the builder did."""
        paths = self.resolved_paths()
        orca_keys = self.read("orcaKeys").data
        ledger = self.read("ledger").data
        return _rendered(journal_source.load_db_state(
            paths["db"], orca_keys,
            file_rows={row.get("key"): row for row in ledger},
            now=self.now(), violations_of=row_violations))

    # -- derived values ----------------------------------------------------- #

    def derived(self, name, view=None, key=None):
        """`DERIVED[name]`'s value, cached against the fingerprints of its `needs`.

        `key` is the caller's own key for the same fact - a `GuardedReads` that
        already holds each label's fingerprint hands it in, so a build
        fingerprints a source once instead of once per derived value. When it is
        `None` the key is taken here, with the same shape.

        The key is the labels' **own** fingerprints, never their clock bucket:
        the request clock is not a source. A minute or a day passing must reuse
        the value a source change produced (requirements 3.4/9.4: a clock tick
        rebuilds a block but frames nothing), and the first rebuild after a real
        change re-reads `now` and moves the window with the data.
        """
        entry = _derived_table()[name]
        if key is None:
            key = tuple(self.fingerprint(label) for label in entry["needs"])
        cached = self._derived.get(name)
        if cached is not None and cached[0] == key:
            return cached[1]
        value = entry["builder"](view if view is not None else self, entry["needs"])
        with self._lock:
            self._derived[name] = (key, value)
        return value

    # -- snapshots ---------------------------------------------------------- #

    def snapshot(self, labels, read=None):
        """A `Snapshot` filled from exactly `labels`; every other field is empty.

        `read` is the label reader to fill it from (a build's guarded view, so a
        snapshot and the collector body share one read of each label); the
        default is this object's own `read`.
        """
        read = read or self.read
        wanted = set(labels or ())
        data, problems = {}, []
        for label in LABELS:
            if label not in wanted:
                continue
            result = read(label)
            data[label] = result.data
            problems.append({"name": label, "data": result.data,
                             "problems": list(result.problems)})
        pricing_problems = next((entry["problems"] for entry in problems
                                 if entry["name"] == "pricing"), [])
        return Snapshot(
            generated_at=self.now().isoformat().replace("+00:00", "Z"),
            ledger=data.get("ledger") or [],
            rules=data.get("rules") or [],
            reviews=data.get("reviews") or [],
            evals=data.get("evals") or [],
            overhead=data.get("overhead") or [],
            dispatches=data.get("dispatches") or [],
            journal=data.get("journal") or dict(EMPTY_JOURNAL),
            pricing=data.get("pricing"),
            account=data.get("account"),
            spec_items=data.get("specs") or [],
            problems=_flatten(problems),
            problem_lists=problems,
            pricing_problems=list(pricing_problems),
            sessions=data.get("sessions"),
            session_facts=data.get("sessionFacts"),
            ccusage=data.get("ccusage"),
            agents=None,
            logs=None,
            proposals=None,
            profiles=data.get("profiles") or dict(EMPTY_PROFILES),
            journal_sessions=data.get("journalSessions") or dict(EMPTY_JOURNAL_SESSIONS),
            spec_runs=data.get("specRuns") or {"runs": [], "warnings": []},
            role_calls=data.get("roleCalls") or {"rows": [], "warnings": []},
        )


# -- the file-backed labels ----------------------------------------------- #
#
# One row per label whose read is "open this file through the cache and render
# its problems": `(fingerprint, loader)`. The loader takes the reader (for the
# cache and the paths); the fingerprint is the source's own.

_FILE_SOURCES = {
    "ledger": (ledger_source.fingerprint, lambda reads: ledger_source.load_ledger(
        reads.cache, reads.resolved_paths()["ledger"], violations_of=row_violations)),
    "rules": (rules_source.fingerprint, lambda reads: rules_source.load_rules(
        reads.cache, reads.resolved_paths()["rules"], outcome_of=outcome_of)),
    "reviews": (reviews_source.fingerprint, lambda reads: reviews_source.load_reviews(
        reads.cache, reads.resolved_paths()["reviews_dir"])),
    "evals": (evals_source.fingerprint, lambda reads: evals_source.load_evals(
        reads.cache, reads.resolved_paths()["evals"])),
    "overhead": (overhead_source.fingerprint, lambda reads: overhead_source.load_overhead(
        reads.cache, reads.resolved_paths()["overhead"])),
    "dispatches": (orca_source.fingerprint, lambda reads: orca_source.load_dispatches(
        reads.cache, reads.resolved_paths()["orca"])),
    "repos": (orca_source.fingerprint, lambda reads: orca_source.load_orca_repos(
        reads.cache, reads.resolved_paths()["orca"])),
    "orcaKeys": (orca_source.fingerprint, lambda reads: orca_source.load_orca_task_keys(
        reads.cache, reads.resolved_paths()["orca"])),
    "specRuns": (spec_runs_source.fingerprint, lambda reads: spec_runs_source.read_spec_runs(
        reads.cache, reads.resolved_paths()["specRuns"])),
    "roleCalls": (role_calls_source.fingerprint,
                  lambda reads: role_calls_source.read_role_calls(
                      reads.cache, reads.resolved_paths()["roleCalls"])),
}


def _derived_table():
    """`derived.DERIVED`, imported here so `derived.py` never imports this module."""
    from harness.app.blocks.derived import DERIVED

    return DERIVED
