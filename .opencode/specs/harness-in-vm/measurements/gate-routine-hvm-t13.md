# Gate record - `hvm-t13` (routine, overridden)

- **Task:** `harness-in-vm` task 13 - the sender: presence by push, spool, budget over HTTP.
- **Head:** `85f894bf7db0` (base `366e0bd`). Merged into `feature/harness-in-vm`.
- **Routine gate:** `NEEDS DEEP REVIEW` (token, secret handling, a live script), twice.
- **Deep:** no verdict obtainable - `litellm-deep` is over its daily budget; Kiro is retired.
- **Verdict on record: APPROVED by conductor override**, under the standing order.

## The regression the conductor caught before it shipped

The live `C:\Users\alex4\.config\opencode\scripts\harness-watchdog.ps1` was **ahead** of the review
copy: it carried the pause-file brake (`state/harness-pause.json`, "a deliberate stop outranks every
nudge"), which the review copy never had. Copying the review copy over the live file - which both the
task text and its `Compare-Object` acceptance invite - would have deleted that brake and let the
watchdog nudge through a human pause, the exact regression the rule exists to prevent. The fix round
merged the live-only block into the review copy first.

## Verification

- `Compare-Object` live vs review copy -> **0 differences**, both 1032 lines; `harness-pause.json`
  appears twice in each.
- Dry run `powershell -NoProfile -File <review copy> -DryRun -Now 2026-12-02T09:15:00Z` -> exit 0:
  `ingest: no token, skipped`, `spool: would send 0 event(s)`, `presence: would post 24 terminal(s)`,
  `budget: would query sessions over HTTP`, final `presence: 24 terminals, events: 0/0` - no token.
- `E:\my-projects` -> exit 1; an unsuffixed spool file -> exit 1; a token value -> exit 1.
- **Host limitation:** `pwsh` is not installed here; the acceptance ran on Windows PowerShell 5.1,
  which the script supports. The VM units invoke `pwsh`.
