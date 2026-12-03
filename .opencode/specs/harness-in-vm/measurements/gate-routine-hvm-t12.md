# Gate record - `hvm-t12` (routine, UI)

- **Task:** `harness-in-vm` task 12 - the agents page tells "unconfirmed" from "alive".
- **Head:** `e410ed1adbf8` (base `bf0a221`). Merged as `0b1b955`.
- **Kind:** routine (`reviewer`, `opencode-go/deepseek-v4.1-flash`), 03.12.2026. **Verdict: APPROVED.**

## Conductor's verification (and the mistake it corrected in itself)

- Detector: `node ~/.kiro/skills/impeccable/scripts/detect.mjs --json web/src/widgets/agents-presence`
  -> `[]`, 0 violations.
- Tests: `cd web && npx vitest run src/widgets/agents-presence` -> **27 passed / 1 file passed**. The
  first two attempts reported `1 failed, no tests` because they were run from the repository root,
  where the `@` alias is not configured - **the pre-existing `app.test.ts` fails identically from
  there**, which is how the mistake was spotted. The project root is `web/`.
- Screenshots (1440 and 390, plus the empty, many-row and snapshot-empty states) are in the worktree's
  `.playwright-mcp/` and are not committed.
- The test file covers the four required negatives (12 hits for «не подтверждено», «не настроено»,
  `dispatchKnown`, `3600`).

## Spec-text nit recorded

The acceptance command is written as `npx vitest run web/src/pages/agents` from the repository root;
in this repo that form cannot resolve the `@` alias, so the meaningful command runs from `web/`.
Recorded for the architect, not a code finding.
