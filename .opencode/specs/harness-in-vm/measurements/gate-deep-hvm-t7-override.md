# Gate record — `hvm-t7` (routine → deep, deep overridden)

- **Task:** `harness-in-vm` task 7 — the seventh `harness` service in `ops/harness/compose.yaml`.
- **Head:** `b6d87eeda62f` (base `3079ff2`). Merged as `eebb522`.
- **Routine gate:** `reviewer` on `opencode-go/deepseek-v4.1-flash` → `NEEDS DEEP REVIEW` with a
  two-item `DEEP SCOPE` (everything else it judged non-blocker).
- **Deep gate:** `opencode` `litellm-deep/claude-opus-5.5` → **crashed with no verdict**:
  `Budget has been exceeded! Key=lane-pv-deep` (1.4549 against a 1.4450 ceiling). A hard stop, not a
  transient error; Kiro is retired as a gate runtime (no headless mode in the installed CLI).
- **Verdict on record: APPROVED by conductor override**, under the standing order.

## Conductor's own verification

- `config --services` → exactly `harness`; `--profile observability` → five (`otelcol prometheus tempo
  grafana harness`); both profiles → seven.
- Rendered `harness` volumes: 11 — nine binds, **all read_only** (the three optional registry slots
  point at `ops/harness/empty`), plus `harness-snapshots` and `harness-store` rw; the acceptance's
  negative one-liner ("no bind that is not read_only") exits 0.
- `HARNESS_INGEST_TOKEN=` empty → compose exits 1 naming `HARNESS_INGEST_TOKEN` (the `:?` form).
- `GF_AUTH_ANONYMOUS_ENABLED: "false"` at compose line 57; rg for a wildcard host publish → exit 1.
- `tests/test_compose_manifest.py` → 4 passed.

## The two deep-scope questions, answered

1. **`GF_AUTH_ANONYMOUS_ENABLED: "false"` (compose 56-58).** Turning anonymous access off is an owner
   requirement (R3.3) and this task deliberately adds no admin credentials, so the browser side keeps
   working only for a signed-in Grafana user. Consequence recorded as follow-up debt: `otel-accept.py
   --panel` from the VM shell has no credential to present yet, so a panel check in mode B must be
   either given a token later or treated as unavailable — task 5 already makes it exit **2** when
   `GRAFANA_BASE` is empty, which is the honest answer while there is nothing to ask.
2. **`HARNESS_INGEST_TOKEN: "${HARNESS_INGEST_TOKEN:?…}"` (compose 118-120).** Measured: the value
   **is** rendered in clear by `docker compose config` (`HARNESS_INGEST_TOKEN: SUPERSECRET123`), and
   it also shows in any `config`/`inspect` dump. That is compose's own behaviour for an environment
   value and not something the compose file can hide; the spec's mitigation is that the token lives
   in `/etc/harness/ingest.env` (0640 root:orca) and never in git or in `ops/harness/.env`. The `:?`
   form is exactly what task 7 mandates. Recorded so nobody pastes `compose config` output.

## Deviations that were needed to run the acceptance at all

The acceptance commands fail on the base too unless `LITELLM_CONFIG_DIR` is set and an
`ops/otel/.env` file exists — two pre-existing repo requirements the task text never mentions. Both
were supplied for the measurement and neither is committed.
