# Gate record - `hvm-t19` (routine, overridden on the ratio rule)

- **Task:** `harness-in-vm` task 19 (a converge gap) - the fourth read path goes through `open_readonly`.
- **Head:** `87ab4146f7db` (base `dda1b8e`). Merged as `95d7607`.
- **Verdict:** `CHANGES REQUESTED`, whose only blocker was the test ratio **41/9 = 4.56** against the
  `stabilize` ceiling of 0.8. The gate's own remedy: do not shorten the tests, record the deviation in
  `tasks.md` as task 18 (0.95) and `realtime/tasks.md:138-143` (1.16) already did.
- **Verdict on record: APPROVED by conductor override** after that deviation was written into
  `tasks.md` (commit `cd6c308`) under item 19.

## Conductor's verification (the gate could not run the suite - a py permission slip)

- `rg 'sqlite3\.connect' harness/sources/session_rows.py` -> exit 1: the fourth read path is gone.
- `py -3 tests/test_sqlite_snapshot.py` -> OK (the new case proves a snapshot lands under
  `HARNESS_SNAPSHOT_DIR` and returns the same rows a direct read does).
- `test_readonly` + `test_layering` + `test_state_parity` -> 38 passed / 8 subtests.
- Behaviour kept: an unavailable file or an unreadable store still answers `{}` and never raises.

## Non-blocker worth remembering

`session_rows._headers` now copies the whole `opencode.db` (about 785 MB) rather than only
`session_v2`. The snapshot is reused while the `(mtime_ns, size, inode, ctime_ns)` stamp holds, so
the cost is one copy per change of the store, not one per read - acceptable, but it is why the ratio is
so lopsided: the production change is one call, the proof is the copy and the comparison.
