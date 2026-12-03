# Gate record - `hvm-t9` (routine)

- **Task:** `harness-in-vm` task 9 - `--push` on the writers, reading by route.
- **Head:** `f7791a22a1f8` (base `6aa9eba`). Merged as `f329a09`.
- **Kind:** routine (`reviewer`, `opencode-go/deepseek-v4.1-flash`), 03.12.2026. **Verdict: APPROVED.**

## Conductor's own checks

- `py -3 tests/test_harness_db_push.py` -> `Ran 13 tests ... OK`.
- `py -3 scripts/harness-db.py --help` -> `--push` / `--direct` documented, push the default
  while `HARNESS_INGEST_TOKEN` is set, every other command exits 2 and needs `--direct`.
- `rg -n "harness\.db" scripts/harness-db.py` -> lines 63 and 117 only, both prose for `--direct`.
- Enumerating subset `-k "harness_db or ingest"` -> 126 passed / 3 subtests.
- Behaviour judged: no database open under `--push`; one append-only spool file per producer, named
  with its `-<source>` suffix; duplicate `--id` does not duplicate a line; `--direct` is the
  only path that opens the file; an unreachable route leaves exit 0 and grows the spool.
