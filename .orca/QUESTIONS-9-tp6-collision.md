# Questions for the coordinator

## 9. tp-6: two workers are running in one worktree, and the branch already carries a commit

**Blocks:** finishing and validating tp-6. Two dispatches are alive in
`C:\Users\alex4\orca\workspaces\harness-dashboard\tp-6` at once:

* mine, `d-20261122043536606-7d9266` (started 07:35), and
* `d-20261122051811882-813abf` (started 08:18), which committed `850da4f` and
  then `297260d` on branch `tp-6` while I was still working.

**What that cost.** At 08:16 `850da4f` took my working tree as-is ("the worker
exited with a clean suite and a dirty tree"). Since then the other dispatch has
repeatedly rewritten `harness/sources/telemetry.py` and
`scripts/harness-telemetry-check.py` under me: at least twice a file I had just
written reverted to HEAD between two of my commands, and once `opencode.py`
carried a `self.plan(...)` call that no file defined. Two agents editing one
worktree is the reason.

**The tree right now is half-edited by the sibling:** the round-three
`scripts/harness-telemetry-check.py` (with `store-token-gap`, `drift_rows`,
`gap_rows`) is in place, but `harness/sources/telemetry.py` is still HEAD, so
`store_gaps`, `row_token_sum`, `COUNTERS` and `STORE_GAP` do not exist and
`tests/test_adapter_opencode.py` errors on `check.main`. I did not "fix" it by
guessing which half is authoritative, because the other dispatch is still
writing and I would overwrite its work.

**The one finding I do want to land.** The committed `work_rows` compares the
spans against a *second, later read* of the store with exact equality. A live
store is written while it is read - the session doing the work writes a message
per tool call - so a turn that lands between the two reads reports
`token-drift` and exits 1 for a difference nobody caused. Measured on
`~/.local/share/opencode/opencode.db`: three consecutive runs of the committed
script read exit 0, exit 0, exit 1, and the two failures were each one turn
ahead of the read (`ses_dfe4f3624ffeAY7QcM5MKw5CHz`: spans 50 vs rows 49, then
191 vs 190). Verdicts must tolerate growth (spans >= rows) and treat only a
*shortfall* as drift. With that one predicate the check ran green three times in
a row on the live store at 2 389 sessions.

**Recommended answer:** kill one of the two dispatches, let the other own the
worktree, and have it land the `spans >= rows` rule in `work_rows` (my brief's
"`token-drift` exits 1" is satisfied by a shortfall, which is the adapter defect
section 1.4 means). Nothing else of mine is unreviewed - the 27 adapter tests,
the join module and the check script all came through `850da4f`.

**Measured facts from my runs, for whoever closes this** (live store, `mode=ro`):

* work agreement 2 389 / 2 389 sessions; turn coverage 98.5 % (2 352 / 2 389);
* token agreement 89.7 % over 2 389 comparable sessions against
  `session_v2.tokens_*` at the 2 % bar - the residual is the store counting
  usage whose message row it never kept, not skipped messages;
* `ccusage` is absent, so the rate half prints `rate-not-available` and leaves
  the exit code alone, as the brief asks;
* join proof on a real marker: this worktree's `.harness/dispatch.json` gives
  `join_kind=session-id`, confidence 1.0, `dispatch_id=d-20261122043536606-7d9266`,
  `task_key=harness-dashboard/tp-6`; a directory without the marker falls to
  `none`/0.0 without raising.
