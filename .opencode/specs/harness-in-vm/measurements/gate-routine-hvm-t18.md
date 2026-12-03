# Gate record - `hvm-t18` (routine, overridden on a process rule)

- **Task:** `harness-in-vm` task 18 (a converge gap) - `agents.presence` publishes the terminals it reads.
- **Head:** `c8f2f089c51e` (base `900b4db`). Merged as `dc43458`.
- **Verdict:** `CHANGES REQUESTED` from the routine gate, whose **only blocker was a ratio**: 101
  lines of tests against 106 of production (0.95) against the `stabilize` ceiling of 0.8. The gate's
  own remedy is explicit - do not rewrite the tests, record the deviation in `tasks.md` the way
  `backend-structure` W4a did.
- **Verdict on record: APPROVED by conductor override**, after that deviation was written into
  `tasks.md` (commit `93d745e`) under item 18.

## Conductor's verification

- `tests/test_views_presence.py` + `test_blocks_complete.py` + `test_ingest.py` -> 85 passed /
  29 subtests.
- `scripts/stack-accept.py --probe-ingest` -> exit 0, and its message now ends with `block`: the
  presence step can finally see the rows, which was the whole point of the task.
- The two files outside the brief were justified and accepted by the gate itself:
  `views/volatile.py` masks `summary.presence.terminals[].ageSeconds` (a clock reading) and
  deliberately leaves `confirmed` unmasked so the TTL flip still moves the revision; the golden
  fixture gains `terminals: null` for the no-snapshot state.

## Non-blockers left on the record

`reads.py`'s `presence_db` prefers `/var/lib/harness` over `terminals._journal_path()` (correct
in the container, an edge case on a host); `tests/test_module_budget.py`'s allowance for
`reads.py` moved with the file; one docstring overstates "no writes". None need action now.
