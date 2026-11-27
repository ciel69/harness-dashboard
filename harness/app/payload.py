"""`app/payload.py` - the `/api/state` document, assembled from one `Snapshot`.

This is the writing half of the carrier's `build_state`, moved as-is: the same
blocks in the same order, the same `revision` taken last over the normalised
payload, the same `allowRun` / `evalTasks` / `orcaSpaces` / `sources` block. What
changed is who calls it and what it takes:

* the *reading* half is `harness.app.container.build_service(paths).snapshot()`,
  which owns the memo and the mutex (`app/service.py`), so two concurrent
  requests share one build instead of paying for two;
* `allowRun` comes from the `ServerContext` the request carries, never from a
  class attribute - a CLI dump and a server started with `--no-run` say what
  they actually mean without anyone setting a global first;
* the candidate paths (`pricing`, `account`, `db`) are resolved in the caller
  and handed to the builder, so the `sources` block prints exactly the files
  that were read;
* `?sections=` is applied by the caller (`app/handlers/state.py` and
  `app/cli.py` both go through `select_sections`), so this function always
  returns the whole document and a selection can never be mistaken for a
  smaller build.

The revision is a content hash of the payload the client receives, with the
volatile fields masked (`views.volatile.normalize`) and the checkout's roots
folded out (`service.revision_of`): a fresh clone of the same content prints the
same number, a changed field prints a different one. That is what makes it a
legal `ETag`.

Read-only by construction: every value comes from the `Snapshot` or from a path
that was already resolved; nothing here opens a file.

W5a closed the last of the carrier's reach into this block: the summary, the
overhead, the journal markers, the eval picker, the Orca spaces, the stale
claims, the credit estimates and the base directory all come from `harness/`
now, and `_revision_roots` moved in from the carrier. The two readers the
summary's `spec_problems` needs (`_problems_about`, `_read_data`) are this
module's own - they read the `Snapshot` and nothing else.
"""
from __future__ import annotations

import os
import threading
from collections import OrderedDict

from harness.app.container import build_service
from harness.app.service import revision_of
from harness.config import ACCOUNT_FILE, BASE_DIR, EVAL_SCRIPT, PRICING_FILE
from harness.domain.credits import attach_credit_estimates
from harness.domain.violations import add_stale_claims
from harness.sources import session_cache
from harness.sources import sessions as sessions_source
from harness.sources.evals import load_eval_tasks
from harness.sources.journal import DB_FILE
from harness.sources.journal_rows import empty_claim
from harness.sources.orca import load_orca_spaces
from harness.sources.specs_on_disk import apply_journal_markers
from harness.views import volatile
from harness.views.overhead import build_overhead
from harness.views.sections import select_sections
from harness.views.summary import build_summary


def build_payload(ctx, sections=None, refresh=False):
    """The `/api/state` payload for one request, or one CLI dump.

    `ctx` is the `ServerContext` the process built: `paths` is the resolved path
    map, `allow_run` decides `allowRun`, `revision_roots` are folded out of the
    revision, `now` is the clock seam. `sections` cuts the document the same way
    `?sections=` does. `refresh` skips the memo and builds once regardless of the
    fingerprint - the bypass `?refresh=1` and a test that wants an uncached
    answer ask for.
    """
    paths = ctx.paths
    state_dir = paths["state_dir"]
    pricing_path = paths.get("pricing") or os.path.join(state_dir, PRICING_FILE)
    account_path = paths.get("account") or os.path.join(state_dir, ACCOUNT_FILE)
    db_path = paths.get("db") or os.path.join(state_dir, DB_FILE)
    resolved = dict(paths, pricing=pricing_path, account=account_path, db=db_path)

    # `build_service` builds a service for this request alone, so a memo inside it can
    # never be reused: the object dies with the response. That is why the old 2-second
    # TTL never helped - and why one build costs ~19 s on every single request (measured
    # 2026-11-23: 20.8 s, then 19.5 s on the unchanged state). The memo therefore lives
    # here, keyed by the stamps of the files a build actually reads - the state
    # directory, the OpenCode store and its dispatch markers, the eval file - plus the
    # clock, so a store that moved invalidates exactly like a ledger that moved.
    stamps = _input_stamps(resolved, state_dir, ctx.now)
    if stamps is not None and not refresh:
        with _MEMO_LOCK:
            cached = _MEMO.get(stamps)
            if cached is not None:
                _MEMO.move_to_end(stamps)
                return select_sections(cached, sections)
    service = build_service(resolved, now=ctx.now, cache=ctx.cache)
    payload = assemble(service.snapshot(), resolved, ctx, state_dir)
    # The session read records the markers it opened while the build runs, so the
    # pre-build fingerprint of a cold process does not know them yet. Storing under
    # a fingerprint taken *after* the build is what makes the next request a hit;
    # the entry is still only used while every stamp in it holds.
    stored = _input_stamps(resolved, state_dir, ctx.now)
    if stored is not None:
        with _MEMO_LOCK:
            _MEMO[stored] = payload
            _MEMO.move_to_end(stored)
            while len(_MEMO) > _MEMO_MAX:
                _MEMO.popitem(last=False)
    return select_sections(payload, sections)


# A handful of payloads behind one lock, reused while their input stamps hold. A
# `None` key means "cannot tell" and is never stored, so an unreadable state dir
# costs a rebuild rather than a 500 - a cache must not be able to break the endpoint.
_MEMO = OrderedDict()
_MEMO_MAX = 4
_MEMO_LOCK = threading.Lock()


def _input_stamps(paths, state_dir, now):
    """The store's generation, the files a build reads, and the clock.

    The state directory holds the ledger, the account, the Orca record, the
    journal database and the files beside them; the OpenCode store lives outside
    it (`sessions.read_sessions`/`read_session_facts` resolve it themselves) and
    is keyed by its own content generation with the dispatch markers those reads
    open, so a session that moved invalidates the memo exactly like a ledger that
    moved. The eval file is outside the state dir too and is part of the
    document. One `stat` per file plus two small SQL aggregates - two orders of
    magnitude cheaper than the build they guard.

    `None` means "cannot tell": a directory that vanishes mid-walk gives one
    rebuild where raising would give a 500 on every request.
    """
    try:
        if not state_dir or not os.path.isdir(state_dir):
            return None
        stamps = []
        for name in sorted(os.listdir(state_dir)):
            # A SQLite WAL and its shm file change on *every* read, so stamping them
            # would defeat the cache exactly when it should hit: measured 2026-11-23,
            # three requests over unchanged content took 17.7 / 17.5 / 17.7 s with the
            # wal in the key. Offsets and locks are the same kind of noise.
            if name.endswith(("-wal", "-shm", ".offset", ".lock")):
                continue
            # The spool is appended to *by the build itself* (`telemetry/live.py` reads
            # it as the pass runs), so stamping it would defeat the cache by
            # construction: measured 2026-11-23, this single file moved on every
            # request and kept the memo from ever hitting. Its content still reaches
            # the payload through the journal database, which IS in the key.
            if name == "harness-spans.jsonl":
                continue
            full = os.path.join(state_dir, name)
            if not os.path.isfile(full):
                continue
            stamps.append(session_cache.file_stamp(full))
    except Exception:
        return None
    stamps.extend(session_cache.input_stamps(
        sessions_source.resolve_store(None, state_dir)))
    evals = paths.get("evals")
    if evals:
        stamps.append(session_cache.file_stamp(evals))
    # Ordered by their own spelling, not by the values: a stamp may hold `None`
    # (a file that is absent) beside an int, and the order must not depend on
    # the set's hash seed.
    unique = dict.fromkeys(stamps)
    return (session_cache.now_bucket(now), tuple(sorted(unique, key=repr)))


def rows_of(snapshot):
    """The lifecycle rows with their claims: the journal's when it has any.

    Every row carries a claim - the journal's for a task it knows, the empty one
    otherwise - and `source` says where the lifecycle came from, so the page can
    never present a snapshot row as a live one by accident.
    """
    journal = snapshot.journal
    db_rows = journal["rows"]
    rows = db_rows if db_rows else [dict(row) for row in snapshot.ledger]
    for row in rows:
        row["claim"] = journal["claims"].get(row.get("key")) or empty_claim()
        row.setdefault("source", "db" if db_rows else "files")
    return rows


def _problems_about(snapshot, value):
    """The problems of the one read that produced `value`, found by identity.

    The `Snapshot` keeps its reads in order, and the sources' own lists are
    handed to the summary, so the strings it appends are the very ones the
    summary has always appended.
    """
    for entry in snapshot.problem_lists:
        if entry["data"] is value:
            return entry["problems"]
    return []


def _read_data(snapshot, name):
    """The value the read the builder labelled `name` returned.

    The builder's own labels (`ledger`, `repos`, `specs`, `journal`, ...) are
    module-private bookkeeping, so a caller must not depend on them - this is the
    one place a label is read, and it is here only because the spec scan's data
    is not a `Snapshot` field of its own: `snapshot.spec_items` holds exactly the
    value of the `specs` read.
    """
    if name == "specs":
        return snapshot.spec_items
    for entry in snapshot.problem_lists:
        if entry["name"] == name:
            return entry["data"]
    return None


def assemble(snapshot, paths, ctx, state_dir):
    """The container out of one `Snapshot`, exactly as `build_state` built it."""
    journal = snapshot.journal
    account = snapshot.account
    rows = rows_of(snapshot)
    db_rows = journal["rows"]

    summary = build_summary(
        snapshot, build_overhead(snapshot.overhead, snapshot.ledger,
                                 snapshot.dispatches, snapshot.pricing),
        apply_journal_markers(snapshot.spec_items, journal["specItems"]),
        spec_problems=_problems_about(snapshot, _read_data(snapshot, "repos"))
        + _problems_about(snapshot, _read_data(snapshot, "specs")),
        now=ctx.now, account=account, rows=rows, db_rows=db_rows,
        cache=ctx.cache, paths=paths,
        source="db" if db_rows else "files", build_root=BASE_DIR)
    # Sits next to the numbers it qualifies: every figure above was computed
    # from the snapshot, and this block says whether it is still current.
    summary["violations"] = add_stale_claims(summary["violations"], rows)
    # The row keeps its measured rubles; the estimate arrives as a labelled
    # sibling joined by `key`, never folded into `costRub`.
    attach_credit_estimates(rows, (summary.get("credits") or {}).get("valuation"))

    payload = {
        # The placeholder `revision` is dropped and recomputed at the bottom, so
        # the number never takes part in the hash that produced it.
        "revision": 0,
        "generatedAt": summary["generatedAt"],
        # The page offers a run button only when the process was started with
        # runs enabled; the default stays read-only.
        "allowRun": bool(ctx.allow_run),
        "evalTasks": load_eval_tasks(os.path.dirname(EVAL_SCRIPT)),
        "orcaSpaces": load_orca_spaces(),
        "sources": {
            "ledger": paths["ledger"],
            "rules": paths["rules"],
            "reviews": paths["reviews_dir"],
            "evals": paths["evals"],
            "evalsPresent": os.path.exists(paths["evals"]),
            "overhead": paths["overhead"],
            "overheadPresent": os.path.exists(paths["overhead"]),
            "pricing": paths["pricing"],
            "pricingPresent": os.path.exists(paths["pricing"]),
            "db": paths["db"],
            "dbPresent": bool(journal["info"].get("present")),
            "account": paths["account"],
            "accountPresent": account is not None,
        },
        "ledger": rows,
        "rules": snapshot.rules,
        "reviews": snapshot.reviews,
        "evals": snapshot.evals,
        "overhead": snapshot.overhead,
        "summary": summary,
        "warnings": snapshot.problems,
    }
    # Taken last, over the payload as the client receives it: the mask keeps a
    # mtime out of the number, the roots keep the checkout out of it. The
    # placeholder is in the dict the hash reads and is stripped by `_hashed` -
    # the number never takes part in the hash that produced it.
    payload["revision"] = revision_of(_hashed(payload), ctx.revision_roots or (state_dir,))
    return payload


def _hashed(payload):
    """The payload as the revision sees it: volatile fields masked, nothing else.

    `views.volatile.normalize` is the mask the golden comparison uses, plus the
    fields the golden keeps and the hash cannot carry:

    * `summary.generatedAt` - the request's own clock on the summary's dict. The
      golden pins it (it is set from `--now`); the top-level twin is masked by
      the shared list already.
    * every hash-only clock field `views.volatile.HASH_MASKS` names - the journal
      lag and stall state, the session drill-down's liveness age and the claim's
      `minutesSinceStart`. Each is "now minus a stamp in the payload" or a state
      the clock flips, so two requests over unchanged files a minute apart would
      print two revisions and no client could ever be answered 304
      (realtime-4). The golden keeps these values (`--now` is frozen), which is
      why they live beside `VOLATILE` and not in it.
    * `revision` itself - the number this function's caller is about to compute.
      It is not content: leaving it in would make the hash depend on its own
      previous value, so two builds of one unchanged fixture would print two
      numbers forever and no client could ever be answered 304. The field is
      dropped, not masked, because a masked `"<volatile>"` would still be a key
      the hash reads; there is nothing to preserve about it.

    Everything that *is* content keeps its exact value: a changed row, a new
    violation or a moved money figure still prints a new number.
    """
    masked = volatile.mask_for_hash(payload)
    masked.pop("revision", None)
    # `summary.generatedAt` is the request clock on the summary's dict. The
    # golden pins it (it is set from `--now`), so it stays out of `VOLATILE` and
    # is masked here, beside the hash-only fields `mask_for_hash` already took.
    summary = masked.get("summary")
    if isinstance(summary, dict):
        summary["generatedAt"] = volatile.PLACEHOLDER
    return masked


def _revision_roots(state_dir):
    """The roots a revision folds out: the state dir, and the fixtures tree.

    One root is enough when every path is under the state dir, which the
    container guarantees for the files it reads. A copy of the whole fixture is
    the case the portability test needs: its repository sits beside its state
    dir, not under it, so without the wider root the revision of two equal
    payloads would differ by the directory in a spec's `path` and in the
    `spec-unreadable` line. The fixtures root is only folded when the state dir
    genuinely lives inside a `tests/fixtures` tree - never for a user's own
    state dir, whose sibling directories are none of the hash's business.

    The list never repeats a path, and `revision_of` folds each root in every
    spelling it can appear as, so a source that recorded the forward-slash form
    of a directory is folded by the same rule as the native one.
    """
    roots = [os.path.abspath(state_dir)]
    fixtures = os.path.abspath(os.path.join(roots[0], os.pardir, os.pardir))
    if (os.path.basename(fixtures) == "fixtures"
            and os.path.basename(os.path.dirname(fixtures)) == "tests"):
        roots.append(fixtures)
    return roots
