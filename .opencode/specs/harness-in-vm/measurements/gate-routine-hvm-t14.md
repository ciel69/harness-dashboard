# Gate record - `hvm-t14` (routine)

- **Task:** `harness-in-vm` task 14 - `scripts/check-compose.py`.
- **Head:** `104a5f2f4952` (base `5f12ec3`). Merged into `feature/harness-in-vm`.
- **Kind:** routine (`reviewer`, `opencode-go/deepseek-v4.1-flash`). **Verdict: APPROVED.**

## Verification

- `py -3 tests/test_check_compose.py` -> `Ran 12 tests ... OK (skipped=1)` - the skipped case is the
  one that needs docker.
- `py -3 scripts/check-compose.py` against the **real** compose -> exit **0**:
  `OK 11 harness mounts vs ops/harness/mounts.json, 30 mounted names vs the ledger, orca-orch and
  account files, 6 stack ports vs STACK_PORTS and env.example, auth.json absent from 177 files under
  harness/`. To get there the conductor had to create the two **generated** env files the repo does not
  ship (`ops/harness/.env`, `ops/otel/.env`) and set `LITELLM_CONFIG_DIR`; without them the script
  correctly answers `2/UNAVAILABLE` naming the missing file - the documented code-2 path, not a defect.
  Both files were removed and the worktree is clean.
- `py -3 scripts/check-compose.py --compose-json ops/harness/does-not-exist.json` -> exit **2**.
