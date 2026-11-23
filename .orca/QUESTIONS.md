# Questions for the coordinator

## BLOCKING — state-perf: the worktree is being edited by another agent while this dispatch runs

**Blocks:** everything. `d-20261123164046158-42c622` cannot be finished in
`C:\Users\alex4\orca\workspaces\harness-dashboard\state-perf` because a second
writer is changing the same files under me.

**What was observed, in order.**

1. At dispatch the tree was clean at `e31fa82` (verified with `git status --short`).
2. I built the whole fix and it was green: `tests/test_sections.py` 29/29 after
   the inverted pin, `test_state_service.py` 16/16, `test_state_parity.py` 9/9,
   `test_layering.py` 20/20; the full run had only the two pre-existing reds
   (`test_otel_accept::test_print_matrix_needs_no_store` — a cp1251 console, and
   `test_module_budget` — `app/jobs.py` 461 and `telemetry/live.py` 402, both red
   on the base before this dispatch).
3. Then `harness/sources/sessions.py` changed under me (mtime 20:49), containing a
   finished "state-perf 3" rewrite (`MONEY_TYPE`, `message_fold`, `_money_cursor`)
   that is **not in HEAD** and that I did not write. It silently drops message
   rows, so `test_state_parity` went red (`summary.spendByProject` empty,
   `efficiency` money null).
4. A `git`-level reset followed: every file of my work returned to its pristine
   base byte size, and my two new modules (`views/needs.py`, `app/witness.py`)
   were deleted from disk.
5. I re-applied the modules; `harness/views/state.py` then reverted to its base
   content (20911 bytes) again while `harness/app/service.py` kept a
   *different* implementation, with `from harness.app import witness` and
   `witness.key(self.paths)` — a form I never wrote — plus a new
   `harness/app/service.py.bak-before-key` backup file.

So at least one other session is working the same state-perf brief in this
worktree, applies `git checkout`/reset, and writes `*.bak-*` files. Any diff I
leave is invalidated within minutes, and a gate would review someone else's code.

**Recommended answer (pick one).**

1. **Preferred — give this dispatch its own worktree** (a sibling path, e.g.
   `state-perf-backend`) and re-dispatch with the same brief. Nothing is lost:
   the whole design is in this report and the fix is mechanical.
2. **Or — confirm that the other session is the intended owner of state-perf**
   and cancel this dispatch. The implementation it has on disk is the same
   design (a content keyed `witness.key`, section narrowing via `views/needs.py`),
   so the two must not both land.
3. Do not ask me to "merge them up" inside this worktree: the two writers share
   one index, so a rebase here would silently mix two diffs and the gate could
   not tell them apart.

---

## State of the implementation at the moment of the stop

The full fix is designed and was proven green; only step 2 of the file list
(`harness/views/state.py`) is currently missing from disk.

1. **`harness/app/witness.py`** (present) — the enumeration the brief asks for:
   `(watcher fingerprint, {path: stamp} over everything outside it)`.
   The seven files `watcher.WATCHED_FILES` name are matched; the eight sources it
   misses are watched here: the `harness-reviews/` tree, `<lab>/tasks.json`, the
   OpenCode store (plus its `-wal`/`-shm`), `<repo>/.kiro|.opencode/specs/`
   trees, the runtime logs, `harness-proposals*`, `harness-agents.jsonl`.
2. **`harness/views/needs.py`** (deleted by the reset, re-creatable verbatim from
   this report) — `reads_for(keys)`, the section → read map. It is
   `SECTION_REGISTRY[*].sources` unioned transitively, plus two closures the
   registry cannot state: every `summary.*` block is assembled by
   `build_summary`, which reads `sessions`, `sessionFacts`, `ccusage`, `account`,
   `logs`, `proposals`, `specs`, `repos` whatever block was named; and `warnings`
   is the flatten of all of them. `summary.build` and `summary.freshness` are the
   two blocks built only when their own input is present, so they are lone.
3. **`harness/views/state.py`** (missing) — `build(paths, cache, needs=None)`
   with `_read(name, produce, want=None)` taking a thunk, so an unneeded read is
   never opened and answers `None`; `_read_journal` skips the journal the same
   way.
4. **`harness/app/service.py`** — revision-keyed memo: `fingerprint` callable,
   `_key` beside `_snapshot`, `_narrowed[needs] = (key, snapshot)`, and the TTL
   kept only for a caller with no fingerprint.
5. **`harness/app/payload.py`** — `_needs_for(sections)` resolves `?sections=`
   before the build; `EMPTY_JOURNAL` lets a journal-less narrow build assemble;
   `rows_of` falls back to the ledger.
6. **`tests/test_sections.py`** — the old
   `test_a_ledger_only_request_still_reads_the_store_whole_snapshot` inverted to
   `test_a_ledger_only_request_no_longer_reads_the_store`, its docstring opening
   `INVERTED ON PURPOSE, state-perf 2: the read *is* narrowed now.`; `_reads_for`
   takes the builder's raw `__dict__["_read"]` (taking it off the class after one
   call restores the spy on top of itself and double-counts every read).
7. Small `None`-tolerance fixes so a narrow build cannot crash: `build_overhead`,
   `build_frame`, `spend_components`, `build_specs_on_disk`,
   `apply_journal_markers`.

**Budget note, and a decision I need either way.** `harness/views/state.py` is
343 lines at base and the change takes it over 400 (I had it back at exactly 400
by trimming my own docstrings). `tests/test_module_budget.py` has an **empty**
`ALLOWED` and is not in the brief's file list; `app/jobs.py` (461) and
`telemetry/live.py` (402) are already over on the base. Either the brief adds
`tests/test_module_budget.py` to the file list, or `views/state.py` must stop at
400 lines exactly — say which and I will comply.

---
---

# SECOND CONFIRMATION — dispatch `d-20261123180100002-b08b17` (round 3), same blocker, independent evidence

I was dispatched into the same worktree with the *same* brief while the agent above
was still running in it. I did **not** write any code: I confirmed the collision,
measured what could be measured read-only, and stopped. My findings agree with the
report above and add these facts.

**The collision, from my side.**

* Step 0 of my brief says `git status --short` "must be empty (the tree was
  reverted on purpose)". It was **not** empty when I started:
  `M harness/app/service.py`, `M harness/sources/sessions.py`,
  `M harness/views/state.py`, `?? harness/app/witness.py`, `?? harness/views/needs.py`,
  plus a `harness/app/service.py.bak-before-key` file — the exact `*.bak-*` artefact
  the report above describes.
* The mtimes moved **while I was reading**: `service.py` 21:05:20, `sessions.py`
  21:05:25, `views/state.py` 21:05:39 (`witness.py` 21:03:39, `needs.py` 21:03:19,
  and `needs.py` had already been deleted again by the time I tried to open it).
* `tests/fixtures/state-dir/orca-orch.json` appeared modified and then reverted
  between two of my `git status` calls — the parity fixture's `stamped_fixture` dance,
  which is another *live* process reading/building in this tree.
* I hit the half-written code directly: `payload.build_payload(ctx)` raised
  `TypeError: SnapshotBuilder._read() takes 3 positional arguments but 4 were given`
  (the file on disk calls `self._read("ledger", lambda: ..., want)` while the
  `_read` definition was still the base one). A tree in that state cannot be measured,
  gated or committed.

**Two design facts I measured read-only on `e31fa82`, because they bear on the fix
whoever lands it.**

1. **The store read is ~2.5 s of SQL and ~0.5 s of row filtering — not 17 s.**
   Directly on the live store (15 GB, 167 262 `session_message` rows):
   `select session_id, data from session_message` → **2.46 s**, carrying **1.50 GB**
   of `data`; `select id, directory from session_v2` → 8 ms;
   `select id, time_created from session_v2` → 1 ms;
   `select count(*) from session_message` → 60 ms. An **index is not the lever** the
   brief's Part 2 lists first — the cost is that the store is walked **twice**
   (`read_sessions` and `read_session_facts` are two independent full passes) and that
   1.5 GB of JSON text is parsed in Python. "Read only the columns a section names"
   also saves nothing here: `data` *is* the column, and both readers already select
   only what they use.

2. **The board's `revision` is not stable across two requests over an unchanged
   fixture on the live clock**, which is what Part 1 wants to key its cache on.
   Two consecutive full builds, live store, nothing touched:
   `16407392882665465991` → `2237347671887239267` (24.68 s, 21.79 s), and in a second
   process `10613723927678108716` → `2165094485168883617` (30.00 s, 18.15 s). And the
   watcher's `revision` is a **monotonic counter** (`_revision += 1` in
   `Watcher.tick`), not a content number: a memo keyed on it hits only when read from
   the *same* watcher instance and only until the next tick moves it. Keying on
   `Watcher.fingerprint_value` (the tuple) is the content key the brief is asking for;
   keying on `tick()["revision"]` is not. The agent above landed on the same
   conclusion (`witness.key`), independently — which is the strongest argument that
   this is the right design and that the two of us must not both write it.

**What I recommend, unchanged and now doubly evidenced.** Options 1–2 of the report
above. If the coordinator picks "one owner", make it **explicit in the brief**
(`witness.key` + `views/needs.py` narrowing) so the survivor does not re-derive it,
and add `tests/test_module_budget.py` to the file list — the budget question in the
report above is the one thing neither of us can settle by measuring.

**Nothing of mine is in this tree**, so there is nothing to unwind: no commit, no new
module, no edit outside this questions file. This file is the whole deliverable of
dispatch `d-20261123180100002-b08b17`.
