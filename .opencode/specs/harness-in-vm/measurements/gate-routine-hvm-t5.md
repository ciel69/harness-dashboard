# Gate record — `hvm-t5` (routine)

- **Task:** `harness-in-vm` task 5 — stack addresses in the scripts come from the configuration.
- **Head:** `6b13bd480fa1` (base `feature/harness-in-vm` `30423a5`).
- **Kind:** routine (`reviewer`, `opencode-go/deepseek-v4.1-flash`), 03.12.2026.
- **Verdict:** `APPROVED`. Merged into `feature/harness-in-vm` as `8fc128e`.

## Conductor's own checks

- `rg -n "127\.0\.0\.1:[0-9]{4}" harness scripts/otel-accept.py scripts/otel_gates.py
  ops/otel/install.ps1 ops/grafana/export.ps1` → **exit 1** (no literal left in scope).
- `py -3 scripts/otel-accept.py --print-matrix` → **exit 0**. It needs `PYTHONIOENCODING=utf-8`
  only because the CP1251 console cannot encode its check mark — the script is fine.
- `py -3 -m pytest tests/test_otel_accept.py tests/test_otel_gates.py -q` → **136 passed** (the two
  tests that enumerate this contract).
- **Negative, and a correction of my own first attempt:** `$env:HARNESS_GRAFANA_BASE=''` in PowerShell
  **deletes** the variable, so the first run exercised "unset" and failed for an unrelated panel
  reason. Re-run with a genuine empty string (`os.environ['HARNESS_GRAFANA_BASE']=''`): 
  `harness.config.GRAFANA_BASE is None` and `--panel otel-tokens` exits **2** with
  `UNAVAILABLE: Grafana is not shipped here (HARNESS_GRAFANA_BASE is empty)` — the contract, not 1.
- `otel-accept.py` imports `COLLECTOR_BASE, GRAFANA_BASE, ...` from `harness.config`; no new env
  variable was invented; the two out-of-scope scripts keep their literals (Non-Goals).
