# live-dashboard task 4 — blocking question

(The `ld-2` questions that arrived with `git merge ld-2` are resolved — `ld-1` is in master, `ld-2`
is merged into this worktree cleanly — so the file is reused for this task.)

1. **Requirement 9.4 / design property P11 say a day-bucket rebuild sends zero frames, but
   `overview.activity` sends exactly one — its payload carries today's date, unmasked.**
   Why it blocks: `tests/test_live_numbers.py` is the owner test of requirement 9 and the brief's
   "with the clock moved past a `minute`/`day` bucket, rebuilds are allowed and frames are still
   zero". Measured on this branch (real registry, real scheduler, one socket subscribed to all seven
   blocks, idle, clock moved +61 s and then +2 days): the only block that frames is
   `overview.activity`, and the only field that moves is `summary.activity.year.to` (the calendar's
   "today", from `views/activity.py::year_window(today, last_row_day)`, fed `ctx.now`).
   `views/volatile.HASH_MASKS` does not mask it, so the revision moves and the store rightly emits a
   frame. Nothing in this task's file list (`app/blocks/runtime.py`, `app/cli.py`, `app/server.py`,
   `tests/test_live_numbers.py`) can change that: the fix is either one mask entry in `views/`, or a
   spec amendment. I did not weaken the assertion to go green.
   Recommended answer (a): add a hash-only mask in `harness/views/volatile.py::HASH_MASKS` for the
   year window's clock-derived bounds — `summary.activity.year.to` (and `.from`, which is derived
   from `to`) — the same treatment `summary.sync.lagSeconds` already gets. It is a constant-table
   entry, not a signature change (requirement 10.5), the golden keeps the field (HASH_MASKS is
   hash-only), and 9.4/P11 then hold verbatim for every block. It costs one line in a file this task
   does not own, which is why I am asking rather than editing.
   Alternative (b): amend requirement 9.4 / P11 to "zero frames for blocks whose masked data is
   unchanged; a day-bucket rebuild may send at most one frame per block per day bucket", recording
   `summary.activity.year.to` as the one clock-derived path that is content rather than a liveness
   label. If (b) is chosen, the owner test will assert exactly that (≤1 frame per day bucket, and the
   moving block is `overview.activity`) instead of `0`.

## Not blocking, for the record

- `Reads.derived` keys a derived value by the fingerprints of its `needs` only, not by the clock
  bucket, so `frame`/`spend` keep the `now` they were first built with: on a long-running process the
  money window does not slide when the day changes until some source file moves. It does not break
  9.4 (it is *why* only `overview.activity` frames), but it is the mirror image of question 1 and
  probably wants the same decision in the task that owns `reads.py`.

## Measured on this branch (real registry, real socket, fixture copy)

- requirement 9.2, ledger write → block frame, 10 runs, worst of each run (ms):
  `70.3, 62.1, 60.0, 57.6, 62.8, 65.8, 45.1, 61.3, 71.5, 70.3` — worst 71.5 ms of the 100 ms budget
  (framed blocks: `overview.{kpi,money,trend,activity}`).
- requirement 9.4, 5 s idle, one socket, all seven blocks subscribed, clock frozen: CPU
  `0.078 s` of the 0.25 s budget, `891` scheduler probes over 5 s = `16.1` per label per second of
  the 25 allowed, `0` block frames, `0` rebuilds.
- 9.3: subscribing to `overview.*` calls `read_sessions`, `read_session_facts`, `ccusage` zero times.
- `GET /`: served from the store in under 100 ms with zero `Reads.read` calls.
- 9.5: one socket, one subscription per block for the six `overview.*` blocks; `job` frames reach a
  connection with no block subscriptions and the legacy bus through `hub.publish_job`.
