# Gate record - `hvm-t16` (routine)

- **Task:** `harness-in-vm` task 16 - `docs/harness-in-vm.md`.
- **Head:** `cc91e493805d` (base `93d67c1`). **Verdict: APPROVED** (routine, `reviewer` on
  `opencode-go/deepseek-v4.1-flash`).

## Verification

- `ops/harness/compose.yaml` referenced 3 times; `ingest` 24; `harness-store` 4; Q1..Q6 all named.
- `ops/otel/compose.yaml` appears only in the line saying it was removed by `harness-compose`.
- No token value (`HARNESS_INGEST_TOKEN=` -> exit 1), no `unless-stopped` in either document
  (exit 1), and the H1 measurement section reads «не измерено» - the honest state, since the egress
  probe ran on the host and not in the VM.
- `docs/otel-stack.md` now names the VM unit as the recovery path and the container policy as `no`.
