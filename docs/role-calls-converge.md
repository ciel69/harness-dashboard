# The `converge` verdict outlives the call

`converge` printed its verdict to stdout and kept nothing, so "the conformance pass ran and answered"
could be neither shown nor checked afterwards. The gate already writes its calls to
`harness-role-calls.jsonl`; `converge` now writes there too, through the same writer
(`Write-RoleCall`), one row per run.

The change lives in `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1`, which is **outside every
repository**: no `git diff` can show it. This note is the evidence that replaces the diff — what was
changed, what proved the file still loads, and the row one real run produced.

## What was written

| | |
|---|---|
| File | `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (outside git) |
| SHA-256 before | `8414F834D044F1749548C872FCC34888904F8D33C02EEA79166498E4FB44748F` |
| SHA-256 after | `A0D672B34D36CC18188D3B67BE9BE2CDA5326C1D62D4A16DF86E1659C4B14B83` |
| Lines before → after | 4400 → 4427 (+27) |
| Bytes before → after | 236 733 → 238 672 |
| Backup (the only rollback path) | `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1.20261130-155117.bak`, 236 733 bytes, SHA-256 equal to the "before" hash |
| Rollback | `Move-Item -LiteralPath <backup> -Destination <live file> -Force` |

The edit is one function, `Invoke-Converge`, and it adds no field outside the canon:

- the `caller` block at the top of the function — the gate's own vocabulary and rule, copied verbatim
  (`^(owner|conductor|unknown|agent:[A-Za-z0-9._-]+)$`): a bad `-Caller` fails the call with `bad-args`,
  a bad `ORCA_ORCH_CALLER` is a warning and records `unknown`, neither set records `unknown` silently;
- one `Write-RoleCall` call before the result is printed, **after** the `if ($DryRun) { … return }`
  branch, so a dry run — which never reached the model and has no verdict — leaves no false
  `status: "failed"` row behind;
- the record itself: `at`, `kind = "converge"`, `role = "spec-converge"`, `caller`, `spec`
  (the absolute `tasks.md` path), `verdict`, `gaps`, `status` (`ok` with a verdict, `failed` without
  one), `exit`, `runtime = "opencode"`, `model`, `durationSec` (integer seconds from `$started` and
  `$finished`, the two `Get-NowIso` strings the function already holds — there is no `$sw` stopwatch in
  this function) and `dir`;
- `$wf = -not (Write-RoleCall $rec)` exactly as in `Invoke-Spec`: a failed append is a warning on stderr
  and in the output's `warnings`, never a failed call, because the verdict was already obtained.

The row is written on **both** paths — with a verdict and on the `converge-no-verdict` path — because the
write sits before the `if (-not $verdictText)` branch.

## Parse before the swap

The live file was never opened for writing. A backup was taken first, the edit was made in
`orca-orch.ps1.new` (a copy), and the working copy was parsed:

```
$raw = [IO.File]::ReadAllText('C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1.new')
$null = [scriptblock]::Create($raw)                                  # no exception thrown
[void][System.Management.Automation.Language.Parser]::ParseInput($raw, [ref]$tokens, [ref]$perrors)
```

Output:

```
PARSE OK: 0 errors
Parser errors: 0
Lines: 4427
Bytes: 238672
```

`Compare-Object` between the live file and the working copy reported **27 added lines and no changed or
deleted line**, so nothing but the edit moved. The swap
(`Move-Item -LiteralPath …\orca-orch.ps1.new -Destination …\orca-orch.ps1 -Force`, the script's own
precedent) happened only after that parse. Had the parse failed, the live file would have stayed as it
was and the `.new` path would be quoted here instead.

Rollback is tied to the edit, not to the smoke test: the `.bak` is restored only if the parse failed or
the `Move-Item` failed. A non-zero exit from a check caused by the range state is reported, not undone.

## The live file after the swap

Run from the main checkout `E:\my-projects\harness-dashboard`, with an absolute `-Spec`, an explicit
`-Base` and an explicit `-Since` (range resolution runs before the dry-run branch and drops task records
whose `repo` does not match the directory above `specs`, which inside a worktree is the worktree name):

```
git merge-base HEAD master      →  33662dc7a0924602f31383b3420c24f1d7b0f626

powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1 converge -DryRun `
  -Spec E:\my-projects\harness-dashboard\.opencode\specs\sif-writer\tasks.md `
  -Base master -Since 33662dc7a0924602f31383b3420c24f1d7b0f626
```

exit `0`; `"dryRun": true`, `"range": "33662dc7…26..master"`, `"commits": 0`, `"critical": 0`.
`powershell -NoProfile -File … tasks -Spec E:\…\sif-writer\tasks.md` also exited `0` and listed task 1.

Neither command touched the journal: `harness-role-calls.jsonl` stayed at 62 537 bytes / 154 lines,
SHA-256 `DE3BD5BE1D3716022E75DF083C658099A30C668A8A2D7B584CBFEC771E36A083` before and after the dry run.

## The row: one real run

Exactly one model call was made, from the main checkout (not from the worktree):

```
powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1 converge `
  -Spec E:\my-projects\harness-dashboard\.opencode\specs\sif-writer\tasks.md `
  -Base master -Since 33662dc7a0924602f31383b3420c24f1d7b0f626 `
  -Caller agent:backend
```

exit `0`, `"verdict": "CONVERGED"`, `"gaps": 0`, started `2026-11-30T12:53:30Z`, finished
`2026-11-30T12:54:30Z`. `-Caller agent:backend` is the worker that ran the pass, and it exercises the
`agent:<name>` branch of the vocabulary end to end.

The line this run appended to `C:\Users\alex4\.config\opencode\state\harness-role-calls.jsonl` (the
**last** line of the file, verbatim, from the real run — not a dry run):

```json
{"at":"2026-11-30T12:54:30.7592623Z","kind":"converge","role":"spec-converge","caller":"agent:backend","spec":"E:\\my-projects\\harness-dashboard\\.opencode\\specs\\sif-writer\\tasks.md","verdict":"CONVERGED","gaps":0,"status":"ok","exit":0,"runtime":"opencode","model":"plusvibe/deepseek-v4.1-flash-1017","durationSec":60,"dir":"E:\\my-projects\\harness-dashboard"}
```

Every field is the canon and nothing else is in the row:

| Field | Value | Type |
|---|---|---|
| `at` | `2026-11-30T12:54:30.7592623Z` | ISO-8601 UTC string |
| `kind` | `converge` | string |
| `role` | `spec-converge` | string |
| `caller` | `agent:backend` | string from the one vocabulary, never `null` |
| `spec` | `E:\my-projects\harness-dashboard\.opencode\specs\sif-writer\tasks.md` | absolute path |
| `verdict` | `CONVERGED` | `CONVERGED` / `GAPS` / `null` |
| `gaps` | `0` | integer (`0` at `CONVERGED`, N at `GAPS`, `null` without a verdict) |
| `status` | `ok` | `ok` with a verdict, `failed` without one |
| `exit` | `0` | integer |
| `runtime` | `opencode` | string |
| `model` | `plusvibe/deepseek-v4.1-flash-1017` | the script's pre-existing default for this pass, unchanged by this edit |
| `durationSec` | `60` | integer seconds (`12:54:30Z − 12:53:30Z`) |
| `dir` | `E:\my-projects\harness-dashboard` | string |

`commits: 0` in that range is a fact about the range, not about the verdict: `master` does not contain
`work/specs` or the task branches, so the pass compared an empty range and answered `CONVERGED`. The
verdict is not what this note asserts — the **row** is.

## The journal stayed append-only

- 154 lines / 62 537 bytes before the run, 156 lines / 63 321 bytes after.
- SHA-256 of the **first 62 537 bytes** after the run equals the whole-file hash taken before it
  (`DE3BD5BE…1E36A083`): not one earlier byte was rewritten.
- The 784-byte difference is two appended lines: a `kind: "spec"` row of 417 bytes written at
  `12:53:12Z` by **another dispatch's gate** on this machine (shared journal), and this task's
  `kind: "converge"` row of 367 bytes, last in the file.
- The file holds **exactly one** `kind: "converge"` row.

## `caller` rule, checked without a model call

Both probes were dry runs, so neither cost a call nor wrote a row:

- `-Caller nobody` → exit `1`, `{"ok": false, "error": "-Caller 'nobody' is not allowed", "code": "bad-args", "hint": "use owner | conductor | unknown | agent:<name>"}`.
- `ORCA_ORCH_CALLER='conductor!'` → exit `0`, stderr `warning: ORCA_ORCH_CALLER is not a valid caller
  value: 'conductor!'; recording unknown`, and the payload carried the warning in `warnings`.

Note on the spec text, for the record: `requirements.md:22` says the pattern "rejects" `agent:x`. The
gate's own regex (`orca-orch.ps1:3782`) **accepts** it — `x` is inside `[A-Za-z0-9._-]`, verified with
`'agent:x' -match '^(owner|conductor|unknown|agent:[A-Za-z0-9._-]+)$' → True`. What this edit
implements is the regex, verbatim, as both the requirement and the design instruct; the parenthetical
about `agent:x` in the spec is inaccurate and does not change the vocabulary.

## What a run does not prove

- **The no-verdict row** (`converge-no-verdict`, `verdict: null`, `gaps: null`, `status: "failed"`):
  the spec allows exactly one real model call, and a run without a model call has no verdict to miss.
  The evidence is the code: `Write-RoleCall` is called once, before the `if (-not $verdictText)` branch,
  so both exits write.
- **A failed append not failing the call**: `$wf = -not (Write-RoleCall $rec)` is followed by
  `Add-Warning` and never by `Fail`, and `$out` is printed afterwards on both paths.

## Acceptance run by this task

- `py -3 -m harness --selftest` → `SELFTEST ok`, exit `0`.
- `converge -DryRun` and `tasks -Spec` on the swapped live file → exit `0`, no journal row.
- One real `converge` → the row above.
- The script change appears in **no** `git diff`, because `orca-orch.ps1` lives outside git; this note
  and the row are the only evidence a reviewer can read.
