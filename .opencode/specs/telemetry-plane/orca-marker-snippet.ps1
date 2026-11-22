# `orca-orch.ps1`: the dispatch marker (telemetry-plane task 2)

The launcher is a host script outside this repository, so the change it needs is recorded here as a
fragment. Three insertions, all in `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1`.

## 1. `New-Dispatch`: write the marker into the worktree

Right after the brief is written, so both launchers (terminal and Orca worker) get it:

```powershell
  # telemetry-plane T2: a marker the adapters read, so a session joins its dispatch by
  # `session-id` (confidence 1.0) instead of a directory window. Writing it must never fail
  # a dispatch: a read-only worktree is a warning, nothing more.
  try {
    $markerDir = Join-Path ([string]$Rec.path) '.harness'
    if (-not (Test-Path -LiteralPath $markerDir)) { New-Item -ItemType Directory -Path $markerDir -Force | Out-Null }
    $markerBody = @{ dispatchId = $id; taskKey = [string]$Rec.key; runtime = $RuntimeName;
      agent = $AgentName; startedAt = (Get-NowIso) } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText((Join-Path $markerDir 'dispatch.json'), $markerBody, $Utf8NoBom)
  } catch {
    Add-Warning ("dispatch marker not written for '{0}': {1}" -f $Rec.key, $_.Exception.Message)
  }
```

## 2. `New-Dispatch`: the runner's environment carries the id

One line in the generated runner script, so the agent process inherits it:

```powershell
    ('$env:HARNESS_DISPATCH_ID = ' + (Q $id)),
```

## 3. `Invoke-Close`: remove the marker

The marker belongs to the dispatch, so closing the task takes it away. The directory is left alone -
another dispatch may already be writing its own marker there:

```powershell
  try {
    $markerPath = Join-Path (Join-Path ([string]$rec.path) '.harness') 'dispatch.json'
    if (Test-Path -LiteralPath $markerPath) { Remove-Item -LiteralPath $markerPath -Force }
  } catch {
    Add-Warning ("dispatch marker not removed for '{0}': {1}" -f $rec.key, $_.Exception.Message)
  }
```

## Result shape

`<worktree>/.harness/dispatch.json`:

```json
{"dispatchId":"d-20261122035127867-1ced85","taskKey":"harness-dashboard/tp-1","runtime":"opencode","agent":"backend","startedAt":"2026-11-22T03:51:27.867Z"}
```

`.harness/` is added to `<git-common-dir>/info/exclude`, so the marker never enters a diff, a
worker's `git add -A`, or a gate's scope.
