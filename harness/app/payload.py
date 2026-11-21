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

from harness.app.container import build_service
from harness.app.service import revision_of
from harness.config import ACCOUNT_FILE, BASE_DIR, EVAL_SCRIPT, PRICING_FILE
from harness.domain.credits import attach_credit_estimates
from harness.domain.violations import add_stale_claims
from harness.sources.evals import load_eval_tasks
from harness.sources.journal import DB_FILE
from harness.sources.journal_rows import empty_claim
from harness.sources.orca import load_orca_spaces
from harness.sources.sessions import read_sessions
from harness.sources.specs_on_disk import apply_journal_markers
from harness.views import volatile
from harness.views.overhead import build_overhead
from harness.views.sections import select_sections
from harness.views.summary import build_summary


def build_payload(ctx, sections=None):
    """The `/api/state` payload for one request, or one CLI dump.

    `ctx` is the `ServerContext` the process built: `paths` is the resolved path
    map, `allow_run` decides `allowRun`, `revision_roots` are folded out of the
    revision, `now` is the clock seam. `sections` cuts the document the same way
    `?sections=` does.
    """
    paths = ctx.paths
    state_dir = paths["state_dir"]
    pricing_path = paths.get("pricing") or os.path.join(state_dir, PRICING_FILE)
    account_path = paths.get("account") or os.path.join(state_dir, ACCOUNT_FILE)
    db_path = paths.get("db") or os.path.join(state_dir, DB_FILE)
    resolved = dict(paths, pricing=pricing_path, account=account_path, db=db_path)

    service = build_service(resolved, now=ctx.now, cache=ctx.cache)
    payload = assemble(service.snapshot(), resolved, ctx, state_dir)
    return select_sections(payload, sections)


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


def _sessions(paths):
    """The OpenCode store's session rows for `summary.spendByProject`.

    Read here, not in `views/summary.py`: the store is a source, and a view may
    not read one (requirement 2.7). It resolves like every other fixture path -
    a `state_dir/opencode.db` wins over the owner's own store - so a dump of a
    fixture is deterministic and a live run sees the real thing. The store is
    allowed to vanish: an absent one is no rows and one warning, never an error.
    """
    return read_sessions(state_dir=paths.get("state_dir"))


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
        source="db" if db_rows else "files", build_root=BASE_DIR,
        sessions=_sessions(paths))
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
    # mtime out of the number, the roots keep the checkout out of it.
    del payload["revision"]
    payload["revision"] = revision_of(_hashed(payload), ctx.revision_roots or (state_dir,))
    return payload


def _hashed(payload):
    """The payload as the revision sees it: volatile fields masked, nothing else.

    `views.volatile.normalize` is the mask the golden comparison uses, plus the
    fields the golden keeps and the hash cannot carry:

    * `summary.generatedAt` - the request's own clock on the summary's dict. The
      golden pins it (it is set from `--now`); the top-level twin is masked by
      the shared list already.
    * `summary.sync.lagSeconds` - "now minus the journal's last write". The golden
      holds it (`--now` is frozen, so the dump reproduces `0.0`), but over HTTP
      the clock is real and the same fixture disagrees with itself a tenth of a
      second later, so the hash - not the parity gate - is where it goes.
    * `ledger[].claim.minutesSinceStart` - "now minus the dispatch start", so two
      requests a breath apart disagree on it for every running task of the
      journal. A revision that carried it could never be compared again.

    Everything that *is* content keeps its exact value: a changed row, a new
    violation or a moved money figure still prints a new number.
    """
    masked = volatile.normalize(payload)
    summary = masked.get("summary")
    if isinstance(summary, dict) and "generatedAt" in summary:
        summary["generatedAt"] = volatile.PLACEHOLDER
    if isinstance(summary, dict):
        sync = summary.get("sync")
        if isinstance(sync, dict) and "lagSeconds" in sync:
            sync["lagSeconds"] = volatile.PLACEHOLDER
    for row in masked.get("ledger") or ():
        claim = row.get("claim") if isinstance(row, dict) else None
        if isinstance(claim, dict) and "minutesSinceStart" in claim:
            claim["minutesSinceStart"] = volatile.PLACEHOLDER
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
