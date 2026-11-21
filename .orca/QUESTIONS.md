# QUESTIONS - W3a (`Snapshot` / `SnapshotBuilder`), dispatch ctx_7c07efef3aea

## Q1 (blocking the 17th layering assertion): `views` needs `harness.sources`

**State on disk now: all other acceptance gates are green, this one is not.**

- `py -3 tests/test_state_parity.py` -> 4 OK, golden untouched.
- `py -3 tests/test_readonly.py` -> 10 OK.
- `py -3 tests/test_module_budget.py` -> 9 OK (`views/state.py` 258 lines).
- `py -3 tests/test_snapshot.py` -> 3 OK.
- `py -3 tests/test_layering.py` -> 16 OK, 1 FAIL:
  `views/state.py:27: views imports 'harness.sources' (allowed edges for views: domain, util, views)`.

**Why it cannot be satisfied as the table stands.** The dispatch says
`SnapshotBuilder.build` "takes over the reading half of today's `build_state`: it
calls the `sources/*` functions". The layer table in `tests/test_layering.py`
(`ALLOWED_EDGES`) predates that and gives `views` exactly `{util, domain, views}` -
no `sources`. Requirement 2.1 of `.opencode/specs/backend-structure/requirements.md`
states the same table verbatim: ``views -> util, domain, views``. A builder that
reads sources is therefore impossible under the current table, and the design.md
mapping ("`build_state` -> `views/state.py` (`SnapshotBuilder`)") contradicts it.

**Options, cheapest first:**

1. **Extend the row to `{"util", "domain", "sources", "views"}` in
   `tests/test_layering.py`** (and Requirement 2.1 in the spec). One line, matches
   design.md's W3 mapping; `views` still may not import `http.server`, `subprocess`
   or `_legacy`, so nothing that the test guards is lost. This is a spec change, so
   the conductor owns it - I did not touch the owner test.
2. Keep the table and make `SnapshotBuilder.build` take the already-read sources
   as arguments. That is not a reading half any more and needs a different
   signature from the one in the dispatch text - a design change, W3b scope.
3. A `views` module that imports `sources` transitively through an injected
   factory (`paths -> callables`) - costs an indirection for one assertion, and
   the test's plain-import detector would still be satisfied only if every
   `sources.*` import disappears, so the builder could not name a single source.

**Recommendation: option 1.** I have left the worktree in that state (the module
imports `harness.sources`, the 16 other layering assertions and all other gates are
green) so that flipping the one row is the whole remaining change. If the
conductor prefers option 2 or 3, say so and I will restructure instead.

## Note: two task-spec items I had to resolve - flagging, not asking

- `spec_items` comes back `[]` on the committed fixture: its `orca-orch.json`
  points at `<FIXTURE>/repos/demo-showcase`, which exists in no checkout. That is
  the state the golden records, so the Snapshot is correct; the test asserts the
  empty list and the `repo-missing:demo-showcase` problem rather than pretending
  the fixture ships spec items.
- An absent ledger yields `ledger == []` with no problem string of its own
  (`present=False` is an empty state, requirement 4.2); a *broken* ledger still
  raises `DataError` at the builder, exactly where the carrier raised it. The
  test pins both.
