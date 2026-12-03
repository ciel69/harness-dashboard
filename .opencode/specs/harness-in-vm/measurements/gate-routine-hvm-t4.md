# Gate record — `hvm-t4` (routine)

- **Task:** `harness-in-vm` task 4 — project attribution from configured markers.
- **Head:** `363e3aa4e4e7` (range `fd6be91`…`67fa848` base → `363e3aa`).
- **Kind:** routine (`reviewer`, `opencode-go/deepseek-v4.1-flash`), 03.12.2026.
- **Verdict:** `APPROVED`.

## Conductor's own checks

- `py -3 tests/test_sessions_origin.py` → `Ran 55 tests ... OK`.
- `py -3 -m pytest tests/test_state_parity.py -q` → 7 passed / 8 subtests.
- Contract subset `-k "sessions or origin or state_parity or block or health or journal"` → 307
  passed, **1 failed**: `tests/test_live_numbers.py::IdleBudgetTests::test_idle_is_bounded_for_every_block`.
  That case passes alone (`1 passed, 5 deselected`, 8.2 s) — the known load-sensitive timing case, not
  this diff.
- The diff touches `PROJECT_MARKERS` only (+6/−4): comma split, elements stripped, empty or unset
  falls back to `("/my-projects/", "/orca/workspaces/")`; `project_of` is untouched, so a marker still
  names the directory immediately after it and everything else stays `(unattributed)`.
- New cases cover the five required situations including the negative one (`E:\my-projects\x` with the
  variable unset) and a block/`/health` over an `orca-orch.json` whose paths do not exist.
