# Gate record — `hvm-t3` (routine)

- **Task:** `harness-in-vm` task 3 — mounts registry, `env.example`, the empty slot.
- **Head:** `03c452d21f9d` (range `feature/harness-in-vm` `fd6be91` ... `03c452d`).
- **Kind:** routine (three new data files, no code, no tests — `_Tests: no`).
- **Gate:** `reviewer` on `opencode-go/deepseek-v4.1-flash`, `d-`… (routine gate), 03.12.2026.
- **Verdict:** `APPROVED`.
- **Conductor's own checks before the gate:**
  - `mounts.json`: 11 entries, every one with `id`/`target`/`kind: dir`; the nine readable slots
    `mode: ro`, `harness-snapshots`/`harness-store` `mode: rw`; the three optional slots
    (`codex-sessions`, `hermes-state`, `orca-workspaces`) point at `ops/harness/empty`;
    `opencode-data.secrets == "auth.json"`; field set `{id, sourceEnv, sourceDefault, target, mode,
    kind, writers, consumers, optional, secrets}`.
  - `env.example`: all eight required keys present; `HARNESS_INGEST_TOKEN` declared as living in
    `/etc/harness/ingest.env`, no value.
  - `rg -n -i "password|secret|token=|api[_-]?key" ops/harness/env.example` → exit 1.
  - `ops/harness/empty/.gitkeep` exists; `.gitignore` untouched.
- **Rubles:** on the subscription lane, no separate charge.
