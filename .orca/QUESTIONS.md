# Questions for the coordinator

Task: add a language switch and per-task money/token display to the harness dashboard, or simplify
the interface if that data is already there.

Delivered: RU/EN switch, money (₽) per task in the table, panel and KPI, a compact task table and a
readable detail panel. One item is blocked by a data gap, not by the UI.

---

## 1. Where do per-task tokens come from?

**Blocks:** the "show how many tokens a task ate" part of the request.

**Why it blocks.** There is no token data anywhere downstream of the ledger:

- `%USERPROFILE%\.config\opencode\state\harness-ledger.jsonl` — 161 rows, 35 keys, none of them
  token-shaped (checked for `token`, `cost`, `price`, `rub`, `usd`, `spend`); the only cost field is
  `credits` in rubles.
- `orca-orch.json` — task and dispatch records carry `credits`, `creditsSource`,
  `creditsConfidence`, `maxCredits`; no token counters. The only "token" strings in the file are
  Russian brief text mentioning tokens.
- Kiro and OpenCode report *different* currencies, so there is no single token number that could be
  summed across the current rows anyway. OpenCode sessions do hold per-session token usage, but the
  dashboard does not read OpenCode's store.

The dashboard's own rule is "null means unknown, never zero", so I did not print a synthetic token
column. Instead the detail panel states *tokens: not recorded — the ledger has no token field*, and
the cost KPI tooltip says the same. Nothing in the UI claims a token count.

**Recommendation.** Decide the source of truth in this order:

1. **Extend the ledger producer** (`~\.config\opencode\scripts\harness-ledger.ps1`) to write
   `inputTokens`, `outputTokens` and `cacheReadTokens` per task, filled from the OpenCode session
   store for OpenCode rows and left `null` for Kiro rows (Kiro bills in credits only). This keeps one
   read-only contract and needs no new source in the dashboard. The UI column then costs one line per
   field plus `LEDGER_NUMERIC` entries.
2. **Read OpenCode's session store at request time** in `serve.py`, keyed by worktree path, and expose
   `summary.tokens` without touching the ledger. More moving parts, and it can disagree with the
   ledger's own totals.

Recommendation: option 1, with an explicit note in the README that Kiro tasks will stay `null`.
Option 2 only if the ledger producer cannot be changed.

Interim behaviour shipped: an honest "not recorded" row, no column, no number.
