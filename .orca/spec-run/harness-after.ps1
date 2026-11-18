<#
  orca-orch.ps1 (v2) - automation layer between the Orca CLI and an LLM conductor.

  Wraps: `orca` (worktrees, terminals, orchestration), `opencode run` (headless workers),
  `kiro-cli chat --no-interactive` (headless Kiro workers), the OpenCode session API (cost) and
  ~/.kiro/sessions (Kiro credits).

  OUTPUT CONTRACT
    stdout = one JSON document, ASCII only (non-ASCII is \u-escaped). stderr = diagnostics.
    Failure = exit code 1 + {"ok":false,"error":"<message>","code":"<machine code>","hint":"..."}.
    The script never prompts. Warnings are returned in a "warnings" array when there are any.

  COMMANDS
    status    [-Repo r] [-Orphans]           worktrees with terminals/cost; -Orphans = consistency report
    list                                     raw state (tasks keyed by "<repo>/<task>")
    tree      [-Repo r] [-All]               task graph: parent, children, runtime, agent, dispatch, gate
    new-task  -Repo r -Task t [-Parent p] [-Base b] [-Spec f -TaskNum n] [-Deps a,b]
    start     -Task t -Agent a -Brief <text|@file> [-Model m] [-Runtime opencode|kiro] [-Continue] [-Effort lvl] [-MaxCredits n]
              [-Spec f -TaskNum n]           (-Spec/-TaskNum are remembered in the record)
    wait      -Task t [-Dispatch id] [-For exit|tui-idle] [-Until marker] [-TimeoutMs n] [-StableSeconds 90]
              status = running | exited | crashed | timeout (see "wait semantics")
    read      -Task t [-Dispatch id] [-Limit n]
    budget    -Task t                        OpenCode sessions cost for the task worktree
    reprice   [-Task t] [-Reset]             recover a dispatch model from its OpenCode session and price it once
                                             (all tasks when -Task is omitted; priced dispatches are never touched,
                                             and a window that overlaps an already priced one is left unpriced;
                                             -Reset clears this task's money first and requires -Task)
    gate      -Task t -Kind routine|deep [-Scope <text|@file>] [-Runtime r] [-Agent a] [-Model m] [-Effort lvl]
              exit 0 only when a verdict was parsed; otherwise exit 1 with status timeout|crashed|no-verdict
    close     -Task t [-Merge] [-Base b] [-Verdict APPROVED] [-Force] [-Spec f -TaskNum n]
    evict     -Task t | -Scope <dir>         drop OpenCode's cached location
    tasks     -Spec <tasks.md>               parse checkbox tasks
    mark      -Spec <tasks.md> -Task <n> -Status started|done|todo
    rollup    -Spec <tasks.md>            recompute parent checkboxes from their children
    spec      -Brief <text|@file> [-Scope dir] [-Model m] [-Agent a] [-Effort lvl]   one-shot Kiro session
    spec-run  -Spec <tasks.md> (-Start|-Done) [-Session id]   lifecycle marker of a spec + the
              conductor's cost for that window (harness-spec-runs.jsonl, next to the ledger)

  Every command that takes -Task also takes -Repo to disambiguate when two repos use the same task name.

  STATE   ~/.config/opencode/state/orca-orch.json (override: $env:ORCA_ORCH_STATE), version 2,
          tasks keyed by "<repo>/<task>". A v1 file is migrated in memory and rewritten on the first
          mutating command. Closed tasks stay in the file (status "closed") as history.
          ~/.config/opencode/state/harness-spec-runs.jsonl holds the spec lifecycle markers that
          `spec-run` writes (override: $env:ORCA_ORCH_SPEC_RUNS).

  WAIT SEMANTICS  Each dispatch runs through a runner that writes an exit marker file when the worker
          process ends. wait/gate use that marker: exited (code 0), crashed (code != 0 or the terminal
          vanished without a marker), running, timeout. "Output stopped changing" is NOT an exit signal;
          it is used only for legacy dispatches that have no marker, after -StableSeconds (min 90).

  ORCHESTRATION  new-task registers an Orca orchestration task; start binds the terminal with
          `orchestration dispatch` WITHOUT --inject (nothing is typed). `worker-start --terminal` is not
          used: see the report - it is refused for plain shells but cannot be proven safe for a running worker.
          Needs a sender terminal: $env:ORCA_TERMINAL_HANDLE or the task's first terminal. Best effort.

  ENV     ORCA_ORCH_STATE  alternate state file (dispatch files then live next to it, in .\dispatch).
#>

[CmdletBinding()]
param(
  [Parameter(Position = 0)][string]$Command,
  [string]$Repo,
  [string]$Task,
  [string]$Agent,
  [string]$Brief,
  [string]$Model,
  [string]$Base = 'main',
  [string]$Kind,
  [string]$Scope,
  [string]$Spec,
  [string]$Status,
  [string]$TaskNum,
  [string]$Until,
  [string]$For = 'tui-idle',
  [int]$TimeoutMs = 1800000,
  [int]$Limit = 200,
  [switch]$Merge,
  [switch]$Continue,
  [string]$Runtime = 'opencode',
  [string]$Parent,
  [string]$Verdict,
  [string]$Dispatch,
  [string]$Deps,
  [string]$Effort,
  # Persist the session budget into the task record (`budget -Task t -Store`).
  [switch]$Store,
  # Spec-level test policy: experiment | stabilize. Resolved from -Mode, the spec's
  # `Mode:` line, or <project>/.orca/mode. Injected into the brief so the worker
  # cannot interpret it away.
  [string]$Mode = '',
  # spec-run: open the lifecycle marker (-Start) or close it and price the conductor (-Done).
  [switch]$Start,
  [switch]$Done,
  # spec-run: one conductor session added explicitly on top of what the window found.
  [string]$Session,
  # reprice: clear this task's money fields before pricing it again. Requires -Task.
  [switch]$Reset,
  # terminal (default): a command in a managed terminal, our own exit marker.
  # worker: Orca's supervised launcher, used for OpenCode 2 because it reports
  # worker_done by itself and removes the false "stopped without reporting" alarms.
  [string]$Launcher = 'auto',
  [switch]$DryRun,
  [int]$MaxCredits = 0,
  [int]$StableSeconds = 90,
  [switch]$Force,
  [switch]$Orphans,
  [switch]$All
)

$ErrorActionPreference = 'Stop'
# Orca answers in UTF-8. Without this, PowerShell decodes child stdout with the console
# code page, and Cyrillic in gate blockers and worker reports is stored as mojibake.
try {
  [Console]::OutputEncoding = [Text.Encoding]::UTF8
  $OutputEncoding = [Text.Encoding]::UTF8
} catch { }

if ($env:ORCA_ORCH_STATE) { $StatePath = $env:ORCA_ORCH_STATE }
else { $StatePath = Join-Path $env:USERPROFILE '.config\opencode\state\orca-orch.json' }
$StateDir = Split-Path $StatePath -Parent
$DispatchRoot = Join-Path $StateDir 'dispatch'
$LockPath = $StatePath + '.lock'
$KiroDefaultExe = 'C:\Users\alex4\AppData\Local\Kiro-Cli\kiro-cli.exe'
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$Utf8Bom = New-Object System.Text.UTF8Encoding($true)
$script:Warnings = New-Object System.Collections.ArrayList
# $PSBoundParameters is empty inside functions, so remember here whether -Base was passed.
$script:BaseGiven = $PSBoundParameters.ContainsKey('Base')
$script:StateMigrated = $false

# ---------------------------------------------------------------- errors and output

function Add-Warning([string]$Text) {
  [void]$script:Warnings.Add($Text)
  [Console]::Error.WriteLine("warning: $Text")
}

function Fail {
  param([string]$Code, [string]$Message, [string]$Hint = '', $Extra = $null)
  $ex = New-Object System.Exception($Message)
  $ex.Data['code'] = $Code
  $ex.Data['hint'] = $Hint
  if ($null -ne $Extra) { $ex.Data['extra'] = (ConvertTo-Json -InputObject $Extra -Depth 6 -Compress) }
  throw $ex
}

function ConvertTo-AsciiJson($Obj, [int]$Depth = 8) {
  $json = ConvertTo-Json -InputObject $Obj -Depth $Depth
  return [regex]::Replace($json, '[^\x00-\x7F]', { param($m) ('\u{0:x4}' -f [int][char]$m.Value) })
}

function Write-Json($Obj, [int]$Depth = 8) {
  if ($script:Warnings.Count -gt 0) {
    if ($Obj -is [System.Collections.IDictionary]) {
      if (-not $Obj.Contains('warnings')) { $Obj['warnings'] = @($script:Warnings) }
    } elseif ($Obj -is [System.Management.Automation.PSCustomObject]) {
      if (-not ($Obj.PSObject.Properties.Name -contains 'warnings')) { $Obj | Add-Member -NotePropertyName warnings -NotePropertyValue @($script:Warnings) }
    }
  }
  Write-Output (ConvertTo-AsciiJson $Obj $Depth)
}

function Write-Failure($Err) {
  $ex = $Err.Exception
  $payload = [ordered]@{ ok = $false; error = $ex.Message; code = 'error'; hint = '' }
  if ($ex.Data.Contains('code')) { $payload.code = [string]$ex.Data['code'] }
  if ($ex.Data.Contains('hint')) { $payload.hint = [string]$ex.Data['hint'] }
  if ($ex.Data.Contains('extra')) {
    try {
      $extra = ConvertFrom-Json ([string]$ex.Data['extra'])
      foreach ($p in $extra.PSObject.Properties) { if (-not $payload.Contains($p.Name)) { $payload[$p.Name] = $p.Value } }
    } catch { }
  }
  if ($payload.hint -eq '') { $payload.hint = 'see stderr; fix the arguments or the environment and retry' }
  if ($script:Warnings.Count -gt 0) { $payload['warnings'] = @($script:Warnings) }
  Write-Output (ConvertTo-AsciiJson $payload)
}

# ---------------------------------------------------------------- native commands

function Invoke-Native {
  # Runs a native command. Native stderr never becomes a terminating error (PS 5.1 + Stop).
  param([string]$Exe, [string[]]$NativeArgs, [string]$WorkDir)
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $pushed = $false
  $outL = New-Object System.Collections.ArrayList
  $errL = New-Object System.Collections.ArrayList
  $code = 0
  try {
    if ($WorkDir) { Push-Location -LiteralPath $WorkDir; $pushed = $true }
    $items = @(& $Exe @NativeArgs 2>&1)
    $code = $LASTEXITCODE
    foreach ($i in $items) {
      if ($i -is [System.Management.Automation.ErrorRecord]) { [void]$errL.Add([string]$i.ToString()) }
      else { [void]$outL.Add([string]$i) }
    }
  } finally {
    if ($pushed) { Pop-Location }
    $ErrorActionPreference = $prev
  }
  return [pscustomobject]@{ code = $code; out = ($outL -join "`n"); err = ($errL -join "`n"); lines = @($outL + $errL) }
}

function Get-OrcaExe {
  $c = Get-Command orca -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  Fail 'orca-missing' 'orca CLI not found in PATH' 'install Orca or add its bin directory to PATH'
}

function Get-OpencodeExe {
  $c = Get-Command opencode -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  foreach ($p in @('C:\nvm4w\nodejs\opencode.cmd', 'C:\Users\alex4\AppData\Local\nvm\v22.14.0\node_modules\@opencode\cli\bin\opencode.exe')) {
    if (Test-Path $p) { return $p }
  }
  Fail 'opencode-missing' 'opencode CLI not found' 'install opencode or add it to PATH (needed only for -Runtime opencode and cost queries)'
}

function Get-KiroExe {
  $c = Get-Command kiro-cli -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  if (Test-Path $KiroDefaultExe) { return $KiroDefaultExe }
  Fail 'kiro-missing' "kiro-cli not found (looked in PATH and $KiroDefaultExe)" 'install kiro-cli or use -Runtime opencode'
}

function Invoke-Orca {
  param([string[]]$OArgs)
  $r = Invoke-Native (Get-OrcaExe) $OArgs
  $text = $r.out
  $obj = $null
  try { $obj = $text | ConvertFrom-Json } catch { }
  if ($null -eq $obj) {
    Fail 'orca-nonjson' ("orca returned non-JSON (exit $($r.code)): " + (($text + ' ' + $r.err).Trim())) 'check `orca` is running and the arguments are valid'
  }
  if ($obj.PSObject.Properties.Name -contains 'ok' -and -not $obj.ok) {
    $m = ''
    $oc = ''
    if ($obj.error) {
      if ($obj.error.PSObject.Properties.Name -contains 'message') { $m = [string]$obj.error.message }
      if ($obj.error.PSObject.Properties.Name -contains 'code') { $oc = [string]$obj.error.code }
    }
    if (-not $m) { $m = ($obj.error | ConvertTo-Json -Compress -Depth 4) }
    Fail 'orca-error' ("orca error: $m") 'inspect the orca message; the selector or handle may be stale' @{ orcaCode = $oc }
  }
  return $obj
}

function Invoke-Git {
  param([string]$WorkDir, [string[]]$GitArgs)
  $r = Invoke-Native 'git' (@('-C', $WorkDir) + $GitArgs)
  return [pscustomobject]@{ code = $r.code; lines = @($r.lines) }
}

function Get-GitLine([string]$WorkDir, [string[]]$GitArgs) {
  $g = Invoke-Git $WorkDir $GitArgs
  if ($g.code -ne 0) { return $null }
  return ([string]($g.lines | Select-Object -First 1)).Trim()
}

function Invoke-OpenCodeApi {
  param([string]$Path)
  $r = Invoke-Native (Get-OpencodeExe) @('api', 'get', $Path)
  $obj = $null
  try { $obj = $r.out | ConvertFrom-Json } catch { }
  if ($null -eq $obj) { Fail 'opencode-api' ("opencode api returned non-JSON: " + $r.out + ' ' + $r.err) 'is the opencode background service running?' }
  if ($obj.PSObject.Properties.Name -contains 'data') { return $obj.data }
  return $obj
}

function Invoke-OpenCodeDelete($Path) {
  $r = Invoke-Native (Get-OpencodeExe) @('api', 'delete', $Path)
  return $r.out
}

# ---------------------------------------------------------------- small helpers

function Normalize-Path([string]$P) {
  if (-not $P) { return '' }
  return (($P -replace '/', '\').TrimEnd('\')).ToLowerInvariant()
}

function Short-Branch([string]$B) { return ([string]$B -replace '^refs/heads/', '') }

function Set-Field($Obj, [string]$Name, $Value) {
  if ($Obj.PSObject.Properties.Name -contains $Name) { $Obj.$Name = $Value }
  else { $Obj | Add-Member -NotePropertyName $Name -NotePropertyValue $Value }
}

function Get-Field($Obj, [string]$Name, $Default = $null) {
  if ($null -ne $Obj -and $Obj.PSObject.Properties.Name -contains $Name) {
    $v = $Obj.$Name
    if ($null -ne $v) { return $v }
  }
  return $Default
}

function Get-List($Value) {
  # Array without $null elements (ConvertFrom-Json gives $null for a missing list, @($null) is a 1-element array).
  $out = @()
  foreach ($v in @($Value)) { if ($null -ne $v) { $out += $v } }
  return $out
}

function Get-Dispatches($Rec) { return (Get-List (Get-Field $Rec 'dispatches' @())) }

function Get-NowIso { return [DateTime]::UtcNow.ToString('o') }

function ConvertTo-UtcDate($Value) {
  if ($null -eq $Value -or "$Value" -eq '') { return $null }
  if ($Value -is [datetime]) { return $Value.ToUniversalTime() }
  $s = [string]$Value
  $style = [System.Globalization.DateTimeStyles]::AssumeLocal
  if ($s -match 'Z$' -or $s -match '[+-]\d\d:\d\d$') { $style = [System.Globalization.DateTimeStyles]::AdjustToUniversal }
  try { return ([DateTime]::Parse($s, [System.Globalization.CultureInfo]::InvariantCulture, $style)).ToUniversalTime() } catch { return $null }
}

function ConvertFrom-EpochMs($Value) {
  # OpenCode sessions carry time.created as Unix milliseconds. ConvertTo-UtcDate cannot read a
  # bare epoch, and a window that silently fails to parse loses the model, so this is separate.
  if ($null -eq $Value -or "$Value" -eq '') { return $null }
  $ms = 0
  try { $ms = [int64]$Value } catch { return (ConvertTo-UtcDate $Value) }
  if ($ms -le 0) { return $null }
  if ($ms -lt 100000000000) { $ms = $ms * 1000 }   # seconds, just in case
  return ([DateTimeOffset]::FromUnixTimeMilliseconds($ms)).UtcDateTime
}

function Remove-Ansi([string]$Text) {
  if (-not $Text) { return '' }
  $e = [string][char]27
  $t = [regex]::Replace($Text, ($e + '\][^\x07' + $e + ']*(\x07|' + $e + '\\)'), '')
  $t = [regex]::Replace($t, ($e + '\[[0-9;?]*[ -/]*[@-~]'), '')
  $t = [regex]::Replace($t, ($e + '[()][0-9A-Za-z]'), '')
  $t = [regex]::Replace($t, ($e + '.'), '')
  return $t
}

function Get-TailText([string]$Text, [int]$N) {
  $plain = Remove-Ansi $Text
  return ((($plain -split "`r?`n") | Where-Object { $_.Trim() -ne '' } | Select-Object -Last $N) -join "`n")
}

function Assert-Name([string]$Name, [string]$What) {
  if ($Name -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$') {
    Fail 'bad-name' "$What '$Name' is not allowed" "use letters, digits, '.', '_' and '-' only (it becomes a folder, a branch and a file name)"
  }
}

function Resolve-Text($Value) {
  if ([string]::IsNullOrWhiteSpace($Value)) { return '' }
  if ($Value.StartsWith('@')) {
    $path = $Value.Substring(1)
    if (-not (Test-Path -LiteralPath $path)) { Fail 'file-not-found' "brief file not found: $path" 'pass an existing file after @' }
    return [IO.File]::ReadAllText($path, [Text.Encoding]::UTF8)
  }
  return $Value
}

function ConvertTo-NativeJsonArg([string]$Json) { return ($Json -replace '"', '\"') }

# ---------------------------------------------------------------- state

function New-EmptyState {
  return [pscustomobject]@{ version = 2; tasks = [pscustomobject]@{}; runs = [pscustomobject]@{}; archive = @() }
}

function Convert-LegacyState($Old) {
  # v1: { tasks: { "<task>": { task, repo, ... terminal, dispatch } } } keyed by task name only.
  $new = New-EmptyState
  if ($null -eq $Old -or -not ($Old.PSObject.Properties.Name -contains 'tasks')) { return $new }
  $n = 0
  foreach ($p in @($Old.tasks.PSObject.Properties)) {
    $rec = $p.Value
    $n++
    $taskName = [string](Get-Field $rec 'task' $p.Name)
    $repoName = [string](Get-Field $rec 'repo' 'unknown')
    $key = "$repoName/$taskName"
    Set-Field $rec 'task' $taskName
    Set-Field $rec 'key' $key
    $repoId = ''
    $wid = [string](Get-Field $rec 'worktreeId' '')
    if ($wid -match '^(.+?)::') { $repoId = $Matches[1] }
    Set-Field $rec 'repoId' $repoId
    Set-Field $rec 'parent' $null
    Set-Field $rec 'children' @()
    Set-Field $rec 'deps' @()
    Set-Field $rec 'baseCommit' $null
    Set-Field $rec 'taskId' $null
    Set-Field $rec 'runId' $null
    Set-Field $rec 'spec' $null
    Set-Field $rec 'taskNum' $null
    Set-Field $rec 'initialTerminals' @()
    Set-Field $rec 'lastGate' $null
    Set-Field $rec 'approvedAt' $null
    Set-Field $rec 'merged' $false
    Set-Field $rec 'migratedFrom' 1
    $disp = @()
    $term = Get-Field $rec 'terminal' $null
    if ($term) {
      $disp += [pscustomobject]@{
        id = "legacy-$n"; role = 'work'; agent = (Get-Field $rec 'agent' $null); runtime = (Get-Field $rec 'runtime' $null)
        model = $null; terminal = $term; briefPath = $null; runnerPath = $null; exitFile = $null
        startedAt = (Get-Field $rec 'startedAt' $null); finishedAt = $null; status = 'unknown'; exitCode = $null
        credits = $null; creditsConfidence = 'unknown'; continuationOf = $null; orcaDispatchId = $null
        terminalClosed = $false; legacy = $true
      }
    }
    Set-Field $rec 'dispatches' $disp
    if ($disp.Count -gt 0) { Set-Field $rec 'status' 'active' } else { Set-Field $rec 'status' 'created' }
    $new.tasks | Add-Member -NotePropertyName $key -NotePropertyValue $rec
  }
  return $new
}

function Read-StateFile {
  if (-not (Test-Path -LiteralPath $StatePath)) { return (New-EmptyState) }
  $raw = [IO.File]::ReadAllText($StatePath, [Text.Encoding]::UTF8)
  if ([string]::IsNullOrWhiteSpace($raw)) { return (New-EmptyState) }
  $obj = $null
  try { $obj = $raw | ConvertFrom-Json } catch { Fail 'state-corrupt' "state file is not valid JSON: $StatePath" 'restore it from a backup; the script will not overwrite a corrupt state file' }
  $ver = 0
  if ($obj.PSObject.Properties.Name -contains 'version') { $ver = [int]$obj.version }
  if ($ver -lt 2) {
    $script:StateMigrated = $true
    return (Convert-LegacyState $obj)
  }
  foreach ($f in @('runs', 'archive')) {
    if (-not ($obj.PSObject.Properties.Name -contains $f)) {
      if ($f -eq 'runs') { $obj | Add-Member -NotePropertyName runs -NotePropertyValue ([pscustomobject]@{}) }
      else { $obj | Add-Member -NotePropertyName archive -NotePropertyValue @() }
    }
  }
  return $obj
}

function Get-State { return (Read-StateFile) }

function Save-State($State) {
  if (-not (Test-Path -LiteralPath $StateDir)) { New-Item -ItemType Directory -Force -Path $StateDir | Out-Null }
  Set-Field $State 'version' 2
  $tmp = $StatePath + '.tmp'
  [IO.File]::WriteAllText($tmp, (ConvertTo-Json -InputObject $State -Depth 10), $Utf8NoBom)
  if (Test-Path -LiteralPath $StatePath) {
    if ($script:StateMigrated) {
      $bak = $StatePath + '.v1.bak'
      if (-not (Test-Path -LiteralPath $bak)) { Copy-Item -LiteralPath $StatePath -Destination $bak }
    }
    Move-Item -LiteralPath $tmp -Destination $StatePath -Force
  } else {
    Move-Item -LiteralPath $tmp -Destination $StatePath -Force
  }
  $script:StateMigrated = $false
}

function Enter-StateLock {
  if (-not (Test-Path -LiteralPath $StateDir)) { New-Item -ItemType Directory -Force -Path $StateDir | Out-Null }
  $deadline = (Get-Date).AddSeconds(30)
  while ((Get-Date) -lt $deadline) {
    try {
      return [IO.File]::Open($LockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    } catch { Start-Sleep -Milliseconds 200 }
  }
  Fail 'state-locked' "could not lock $LockPath within 30 s" 'another orca-orch.ps1 call is stuck; wait or delete the .lock file if no script is running'
}

function Update-State {
  # Read-modify-write under an exclusive file lock. $Mutator receives the fresh state.
  param([scriptblock]$Mutator)
  $lock = Enter-StateLock
  try {
    $st = Read-StateFile
    & $Mutator $st | Out-Null
    Save-State $st
  } finally {
    $lock.Dispose()
  }
}

function Find-Task($State, [string]$Name, [string]$RepoName, [switch]$NoThrow) {
  if ([string]::IsNullOrWhiteSpace($Name)) { Fail 'bad-args' 'task name is required' 'pass -Task <name>' }
  $props = @($State.tasks.PSObject.Properties)
  $hits = @()
  if ($Name.Contains('/')) {
    $hits = @($props | Where-Object { $_.Name -eq $Name })
  } else {
    $hits = @($props | Where-Object { $_.Value.task -eq $Name -and ((-not $RepoName) -or $_.Value.repo -eq $RepoName) })
  }
  if ($hits.Count -gt 1) {
    $live = @($hits | Where-Object { $_.Value.status -ne 'closed' })
    if ($live.Count -ge 1) { $hits = $live }
  }
  if ($hits.Count -eq 1) { return $hits[0].Value }
  if ($NoThrow) { return $null }
  if ($hits.Count -eq 0) {
    Fail 'unknown-task' "unknown task '$Name'" 'run new-task first, or check the name with `list` / `tree`'
  }
  Fail 'ambiguous-task' "task name '$Name' exists in several repos" 'pass -Repo <repo>' @{ candidates = @($hits | ForEach-Object { $_.Name }) }
}

function Get-OpenTask($State, [string]$Name, [string]$RepoName) {
  $rec = Find-Task $State $Name $RepoName
  if ($rec.status -eq 'closed') { Fail 'task-closed' "task '$($rec.key)' is closed" 'create a new task with new-task' }
  return $rec
}

function Update-Record {
  param([string]$Key, [hashtable]$Fields)
  Update-State {
    param($s)
    $p = $s.tasks.PSObject.Properties[$Key]
    if (-not $p) { Fail 'unknown-task' "task '$Key' disappeared from the state" 'concurrent close?' }
    foreach ($k in $Fields.Keys) { Set-Field $p.Value $k $Fields[$k] }
  }
}

function Update-DispatchRecord {
  param([string]$Key, [string]$DispatchId, [hashtable]$Fields)
  Update-State {
    param($s)
    $p = $s.tasks.PSObject.Properties[$Key]
    if (-not $p) { Fail 'unknown-task' "task '$Key' disappeared from the state" 'concurrent close?' }
    $d = (Get-Dispatches $p.Value) | Where-Object { $_.id -eq $DispatchId } | Select-Object -First 1
    if ($d) { foreach ($k in $Fields.Keys) { Set-Field $d $k $Fields[$k] } }
  }
}

function Get-DispatchById($Rec, [string]$Id) {
  $all = @(Get-Dispatches $Rec)
  if ($all.Count -eq 0) { return $null }
  if ($Id) { return ($all | Where-Object { $_.id -eq $Id } | Select-Object -First 1) }
  return $all[$all.Count - 1]
}

function Add-ToList($Obj, [string]$Name, $Item) {
  $cur = @()
  if ($Obj.PSObject.Properties.Name -contains $Name -and $null -ne $Obj.$Name) { $cur = @($Obj.$Name) }
  if ($cur -notcontains $Item) { $cur += $Item }
  Set-Field $Obj $Name $cur
}

# ---------------------------------------------------------------- orca queries

function Get-Worktrees {
  $r = Invoke-Orca @('worktree', 'list', '--json', '--limit', '500')
  if ($r.result.truncated) { Add-Warning 'worktree list is truncated (more than 500 worktrees)' }
  return @($r.result.worktrees)
}

function Get-Terminals {
  $r = Invoke-Orca @('terminal', 'list', '--json', '--limit', '500')
  if ($r.result.truncated) { Add-Warning 'terminal list is truncated (more than 500 terminals)' }
  return @($r.result.terminals)
}

function Get-RepoInfo([string]$Name) {
  $r = Invoke-Orca @('repo', 'show', '--repo', "name:$Name", '--json')
  return $r.result.repo
}

function Get-Sessions { return @(Invoke-OpenCodeApi '/api/session?limit=200') }

# ---------------------------------------------------------------- provider spend
# PlusVibe returns priceRub per request in /v1/usage, while the chat completion itself
# carries no cost field, so OpenCode stores 0 for those sessions. A dispatch owns the
# requests created inside its own start..finish window; that is the only reliable
# attribution available, and it is exact while tasks run one at a time.

function Get-PlusVibeKey {
  # The key is checked separately from the usage query so `reprice` can prove the provider is
  # reachable *before* it writes anything.
  $keyFile = Join-Path $env:USERPROFILE '.config\opencode\secrets\plusvibe.key'
  if (-not (Test-Path -LiteralPath $keyFile)) { return '' }
  $key = ([IO.File]::ReadAllText($keyFile, [Text.Encoding]::UTF8)).Trim()
  return $key
}

function Get-PlusVibeUsage([string]$FromIso, [string]$ToIso) {
  if (-not $FromIso -or -not $ToIso) { return $null }
  $key = Get-PlusVibeKey
  if (-not $key) { return $null }
  $uri = 'https://plusvibeapi.ru/v1/usage?from=' + [uri]::EscapeDataString($FromIso) +
    '&to=' + [uri]::EscapeDataString($ToIso) + '&limit=1000'
  try {
    return (Invoke-RestMethod -Uri $uri -Headers @{ Authorization = "Bearer $key" } -TimeoutSec 30)
  } catch { return $null }
}

function Get-DispatchPrice($D) {
  if ([string]$D.runtime -ne 'opencode') { return $null }
  $model = [string]$D.model
  if ($model -and ($model -notmatch '^plusvibe/')) { return $null }
  $from = ConvertTo-UtcDate $D.startedAt
  $to = ConvertTo-UtcDate $D.finishedAt
  if (-not $from -or -not $to) { return $null }
  $toEdge = $to.AddSeconds(2)
  $u = Get-PlusVibeUsage ($from.ToString('o')) ($toEdge.ToString('o'))
  if (-not $u -or -not $u.data) { return $null }
  # The window alone is not enough: another agent (or the owner's own chat) can spend
  # inside it. When the dispatch records its model, only that model's rows count, and
  # foreign rows are reported instead of silently inflating the task.
  $want = ''
  if ($model) { $want = ($model -replace '^plusvibe/', '') }
  $sum = 0.0; $n = 0; $foreign = 0; $models = @{}
  foreach ($row in @($u.data)) {
    $t = ConvertTo-UtcDate $row.createdAt
    if (-not $t) { continue }
    if ($t -lt $from -or $t -gt $toEdge) { continue }
    $rm = [string]$row.model
    if ($models.ContainsKey($rm)) { $models[$rm]++ } else { $models[$rm] = 1 }
    if ($want) {
      $nm = ($rm -replace '^plusvibe/', '')
      $req = [string]$row.requestedModel
      $isMine = ($nm -eq $want) -or ($req -eq $want) -or ($req -eq $model) -or ($rm -eq $model)
      if (-not $isMine) { $foreign++; continue }
    }
    $sum += [double]$row.priceRub
    $n++
  }
  if ($n -eq 0) { return $null }
  return [pscustomobject]@{
    costRub  = [math]::Round($sum, 4)
    requests = $n
    foreign  = $foreign
    models   = (($models.GetEnumerator() | ForEach-Object { "$($_.Key)x$($_.Value)" }) -join ', ')
    filtered = [bool]$want
  }
}

# Prices every dispatch that has no costRub yet and returns the task total. A dispatch
# priced earlier is reused, so calling this twice does not double count.
function Price-Dispatches($Rec) {
  $total = 0.0; $priced = 0; $unknown = 0; $unfiltered = 0
  foreach ($d in @(Get-Dispatches $Rec)) {
    $have = Get-Field $d 'costRub' $null
    if ($null -ne $have) { $total += [double]$have; $priced++; continue }
    if ([string]$d.runtime -ne 'opencode') { continue }
    $p = Get-DispatchPrice $d
    if (-not $p) { $unknown++; continue }
    if (-not $p.filtered) { $unfiltered++ }
    Update-DispatchRecord $Rec.key ([string]$d.id) @{ costRub = $p.costRub; pricedRequests = $p.requests; costForeign = $p.foreign; costModels = $p.models; costFiltered = $p.filtered; costSource = 'plusvibe-window' }
    $total += $p.costRub; $priced++
  }
  return [pscustomobject]@{ costRub = [math]::Round($total, 4); priced = $priced; unknown = $unknown; unfiltered = $unfiltered }
}

function Get-TaskBudget($Rec, $Sessions) {
  $taskCredits = 0.0
  foreach ($bd in @(Get-Dispatches $Rec)) { if ($bd.credits) { $taskCredits += [double]$bd.credits } }
  $taskCap = [int](Get-Field $Rec 'maxCredits' 0)
  $dir = Normalize-Path $Rec.path
  $mine = @($Sessions | Where-Object { (Normalize-Path $_.location.directory) -eq $dir })
  $cost = 0.0; $inT = 0; $outT = 0; $cache = 0; $costReported = 0
  foreach ($s in $mine) {
    $cost += [double]$s.cost
    if ([double]$s.cost -gt 0) { $costReported++ }
    $inT += [int64]$s.tokens.input
    $outT += [int64]$s.tokens.output
    $cache += [int64]$s.tokens.cache.read
  }
  return [pscustomobject]@{
    worktree      = $Rec.path
    sessions      = $mine.Count
    cost_rub      = [math]::Round($cost, 3)
    cost_reported = $costReported
    input         = $inT
    output        = $outT
    cache_read    = $cache
    credits       = [math]::Round($taskCredits, 4)
    credit_cap    = $taskCap
  }
}

# ---------------------------------------------------------------- reprice
# A dispatch started without -Model cannot be priced: the provider window is filtered by the
# model, so Get-DispatchPrice needs one and returns nothing without it. The model is still
# recoverable from the OpenCode session of the same worktree - that is what `reprice` is for.

function Get-RepriceNow {
  # One "now" per command run, so every window that has no finishedAt ends at the same instant
  # and the report of one run is reproducible.
  if (-not $script:RepriceNow) { $script:RepriceNow = [DateTime]::UtcNow }
  return $script:RepriceNow
}

function Get-DispatchWindow($Rec, $Dispatch) {
  # -> @{ from; to; endSource = finishedAt|now } or $null when startedAt is missing.
  # A worker that hung never reported a finish (ra-2, ra-3 sat "running" until their task was
  # closed), so its recorded window has no end. Requirement 4.1: such a window ends at the
  # moment the command runs - NOT at the task's closedAt. Ending ra-2 and ra-3 at the same task
  # close is exactly what let each of them bill the same 12:31-12:40 provider requests (7.3479
  # twice). $Rec is kept in the signature because the caller has it and older code passed it in.
  $from = ConvertTo-UtcDate (Get-Field $Dispatch 'startedAt' $null)
  if (-not $from) { return $null }
  $to = ConvertTo-UtcDate (Get-Field $Dispatch 'finishedAt' $null)
  $endSource = 'finishedAt'
  if (-not $to) { $to = Get-RepriceNow; $endSource = 'now' }
  if ($to -lt $from) { $to = $from }
  return [pscustomobject]@{ from = $from; to = $to; endSource = $endSource }
}

function Test-WindowOverlap($A, $B) {
  # Windows that merely touch (one ends where the next starts) do not overlap.
  if (-not $A -or -not $B) { return $false }
  return (($A.from -lt $B.to) -and ($B.from -lt $A.to))
}

function Get-PricedWindows([string]$Model, [string]$SkipKey, [string]$SkipId) {
  # Requirement 4.2: the provider window is account-wide, so two dispatches running at the same
  # time with the same model claim the same requests. Every dispatch that already carries money
  # for that model blocks a real overlap - including one this run priced a moment ago, because
  # the state is read fresh. A dispatch priced earlier can therefore never be double counted.
  if (-not $Model) { return @() }
  $out = @()
  $st = Get-State
  foreach ($p in $st.tasks.PSObject.Properties) {
    $key = [string]$p.Value.key
    if (-not $key) { $key = $p.Name }
    foreach ($d in @(Get-Dispatches $p.Value)) {
      if (-not $d) { continue }
      if ($null -eq (Get-Field $d 'costRub' $null)) { continue }
      if ([string](Get-Field $d 'model' '') -ne $Model) { continue }
      if ($key -eq $SkipKey -and [string]$d.id -eq $SkipId) { continue }
      $w = Get-DispatchWindow $p.Value $d
      if (-not $w) { continue }
      $out += [pscustomobject]@{ task = $key; id = [string]$d.id; window = $w }
    }
  }
  return @($out)
}

function Resolve-DispatchModel($Rec, $Dispatch, $Sessions, $Window) {
  # -> @{ model; source = record|session; reason = no-window|no-session|ambiguous-model; window }
  # The window is resolved once by Get-DispatchWindow and passed in, so the model lookup and the
  # price lookup cannot disagree about what the window was. It is returned so the report can say
  # which window (and which end) produced a null costRub.
  $win = $Window
  if (-not $win) { $win = Get-DispatchWindow $Rec $Dispatch }
  if (-not $win) { return [pscustomobject]@{ model = ''; source = ''; reason = 'no-window'; window = $null } }
  $from = $win.from
  $to = $win.to
  $have = [string](Get-Field $Dispatch 'model' '')
  if ($have) { return [pscustomobject]@{ model = $have; source = 'record'; reason = $null; window = $win } }
  $lo = $from.AddSeconds(-60)
  $hi = $to.AddSeconds(60)
  $dir = Normalize-Path (Get-Field $Rec 'path' '')
  $models = @()
  foreach ($s in @($Sessions)) {
    if (-not $s) { continue }
    if ((Normalize-Path (Get-Field $s.location 'directory' '')) -ne $dir) { continue }
    $created = ConvertFrom-EpochMs (Get-Field $s.time 'created' $null)
    if (-not $created) { continue }
    if ($created -lt $lo -or $created -gt $hi) { continue }
    $providerId = [string](Get-Field $s.model 'providerID' '')
    $modelId = [string](Get-Field $s.model 'id' '')
    if (-not $providerId -or -not $modelId) { continue }
    $tag = "$providerId/$modelId"
    if ($models -notcontains $tag) { $models += $tag }
  }
  if ($models.Count -eq 1) { return [pscustomobject]@{ model = $models[0]; source = 'session'; reason = $null; window = $win } }
  if ($models.Count -eq 0) { return [pscustomobject]@{ model = ''; source = ''; reason = 'no-session'; window = $win } }
  return [pscustomobject]@{ model = ''; source = ''; reason = 'ambiguous-model'; window = $win }
}

function Reprice-Task($Rec, $Sessions) {
  # Prices only dispatches with runtime=opencode and costRub=null, then rebuilds the budget
  # snapshot from the stored costRub values. Returns a report; never throws for a missing
  # session, an empty provider window or an overlap.
  $rows = @()
  $todo = @()
  foreach ($d in @(Get-Dispatches $Rec)) {
    if (-not $d) { continue }
    $cost = Get-Field $d 'costRub' $null
    $win = Get-DispatchWindow $Rec $d
    $row = [ordered]@{
      id           = [string]$d.id
      role         = [string]$d.role
      runtime      = [string]$d.runtime
      model        = [string](Get-Field $d 'model' '')
      modelSource  = [string](Get-Field $d 'modelSource' '')
      action       = 'kept'
      reason       = $null
      window       = ''
      windowStart  = ''
      windowEnd    = ''
      windowEndSource = ''
      overlapTask  = ''
      overlapDispatch = ''
      overlapAll   = ''
      costBefore   = $cost
      costAfter    = $cost
      filtered     = Get-Field $d 'costFiltered' $null
    }
    if ($win) {
      $row['window'] = ($win.from.ToString('o') + '..' + $win.to.ToString('o'))
      $row['windowStart'] = $win.from.ToString('o')
      $row['windowEnd'] = $win.to.ToString('o')
      $row['windowEndSource'] = $win.endSource
    }
    $rows += $row
    if ($null -eq $cost -and [string]$d.runtime -eq 'opencode') {
      $todo += [pscustomobject]@{ Dispatch = $d; Row = $row; Window = $win }
    }
  }
  $costBefore = 0.0
  foreach ($r in $rows) { if ($null -ne $r.costAfter) { $costBefore += [double]$r.costAfter } }
  $costBefore = [math]::Round($costBefore, 4)
  $report = [ordered]@{
    task           = [string]$Rec.key
    path           = [string](Get-Field $Rec 'path' '')
    skipped        = $null
    restored       = (New-Object System.Collections.ArrayList)
    priced         = (New-Object System.Collections.ArrayList)
    processed      = (New-Object System.Collections.ArrayList)
    costBefore     = $costBefore
    costAfter      = $costBefore
    budgetChanged  = $false
    budget         = $null
  }
  if ($todo.Count -eq 0) {
    $report['skipped'] = 'all-priced'
    return [pscustomobject]$report
  }
  $restoredModels = @()
  foreach ($t in $todo) {
    $d = $t.Dispatch
    $row = $t.Row
    $m = Resolve-DispatchModel $Rec $d $Sessions $t.Window
    if (-not $m.model) {
      $row['action'] = 'unpriced'
      $row['reason'] = $m.reason
      [void]$report['processed'].Add($row)
      continue
    }
    $row['model'] = $m.model
    if ($m.source -eq 'session') {
      # The model itself is a repair, not a price: record it even when the provider window
      # has nothing left to charge. A model already in the record is left exactly as it is.
      Update-DispatchRecord ([string]$Rec.key) ([string]$d.id) @{ model = $m.model; modelSource = 'session' }
      if ($restoredModels -notcontains $m.model) { $restoredModels += $m.model }
      [void]$report['restored'].Add($m.model)
    } elseif (-not [string]$row['modelSource']) {
      # Requirement 1.5: a model that came from the record is labelled `record`, once.
      Update-DispatchRecord ([string]$Rec.key) ([string]$d.id) @{ modelSource = 'record' }
    }
    $row['modelSource'] = $m.source
    if ($m.model -notmatch '^plusvibe/') {
      # Get-DispatchPrice only prices plusvibe models; say so instead of blaming an empty window.
      $row['action'] = 'unpriced'
      $row['reason'] = 'no-plusvibe-model'
      [void]$report['processed'].Add($row)
      continue
    }
    # The existing pricer reads $D.model, so it gets a clone carrying the recovered model
    # rather than a second window query with its own filter logic. A window that never reported
    # a finish ends at the moment this command runs (requirement 4.1); the clone carries that
    # end so the pricer bills the same span the report shows.
    $window = $m.window
    if (-not $window) { $window = $t.Window }
    if (-not $window) {
      $row['action'] = 'unpriced'
      $row['reason'] = 'no-window'
      [void]$report['processed'].Add($row)
      continue
    }
    # Requirement 4.2: the provider window is account-wide, so a window that reaches into an
    # already priced dispatch of the same model would bill those requests twice. Open windows
    # (endSource=now) are the usual case - ra-2 and ra-3 both hung and both claimed the same
    # 12:31-12:40 spend - but the check is on the window, not on how it ended. Report the
    # overlap instead of picking a winner: the owner decides whose task those requests are.
    $hits = @()
    foreach ($pw in (Get-PricedWindows $m.model ([string]$Rec.key) ([string]$d.id))) {
      if (Test-WindowOverlap $window $pw.window) { $hits += $pw }
    }
    if ($hits.Count -gt 0) {
      $row['action'] = 'unpriced'
      $row['reason'] = 'overlapping-window'
      $row['overlapTask'] = [string]$hits[0].task
      $row['overlapDispatch'] = [string]$hits[0].id
      $row['overlapAll'] = (@($hits | ForEach-Object { "$($_.task)/$($_.id) [$($_.window.from.ToString('o'))..$($_.window.to.ToString('o'))]" }) -join '; ')
      [void]$report['processed'].Add($row)
      continue
    }
    $clone = $d | Select-Object -Property *
    $clone.model = $m.model
    if (-not (Get-Field $d 'finishedAt' $null)) { $clone.finishedAt = $window.to.ToString('o') }
    $p = Get-DispatchPrice $clone
    if (-not $p) {
      $row['action'] = 'unpriced'
      $row['reason'] = 'no-requests-in-window'
      [void]$report['processed'].Add($row)
      continue
    }
    Update-DispatchRecord ([string]$Rec.key) ([string]$d.id) @{
      costRub = $p.costRub; pricedRequests = $p.requests; costForeign = $p.foreign
      costModels = $p.models; costFiltered = $p.filtered; costSource = 'plusvibe-window'
    }
    $row['action'] = 'priced'
    $row['costAfter'] = $p.costRub
    $row['filtered'] = $p.filtered
    [void]$report['priced'].Add([ordered]@{
        id = [string]$d.id; model = $m.model; modelSource = $m.source
        costRub = $p.costRub; requests = $p.requests; foreign = $p.foreign; models = $p.models
      })
    [void]$report['processed'].Add($row)
  }

  # Money and coverage come from the values already stored on the dispatches - no second
  # provider query - so a dispatch priced earlier cannot move. Sessions, tokens and credits
  # are measurements of their own: they are carried over from the stored snapshot. The
  # snapshot is written only when a number really changed (the timestamp alone is not a change),
  # which is what makes a second run write nothing at all.
  $sum = 0.0; $reported = 0; $unknown = 0; $unfiltered = 0
  foreach ($r in $rows) {
    if ($null -ne $r['costAfter']) {
      $sum += [double]$r['costAfter']
      $reported++
      if ($r['filtered'] -eq $false) { $unfiltered++ }
    } elseif ($r['runtime'] -eq 'opencode') { $unknown++ }
  }
  $sum = [math]::Round($sum, 4)
  $old = Get-Field $Rec 'budget' $null
  $snap = [ordered]@{}
  if ($old) {
    foreach ($p in $old.PSObject.Properties) { $snap[$p.Name] = $p.Value }
  } else {
    $live = Get-TaskBudget $Rec $Sessions
    $snap['sessions'] = $live.sessions
    $snap['sessionCostRub'] = $live.cost_rub
    $snap['sessionCostReported'] = $live.cost_reported
    $snap['tokensIn'] = $live.input
    $snap['tokensOut'] = $live.output
    $snap['cacheRead'] = $live.cache_read
    $snap['credits'] = $live.credits
  }
  $snap['costRub'] = $sum
  $snap['costReported'] = $reported
  $snap['costUnknown'] = $unknown
  $snap['costUnfiltered'] = $unfiltered
  $snap['pricingSource'] = 'plusvibe-window'
  $changed = $false
  if (-not $old) { $changed = $true }
  else {
    foreach ($k in @('costRub', 'costReported', 'costUnknown', 'costUnfiltered', 'pricingSource')) {
      if ([string](Get-Field $old $k '') -ne [string]$snap[$k]) { $changed = $true; break }
    }
  }
  if ($changed) {
    $snap['at'] = Get-NowIso
    Update-Record ([string]$Rec.key) @{ budget = [pscustomobject]$snap }
    $report['budgetChanged'] = $true
  }
  $report['budget'] = $snap
  $report['costAfter'] = $sum
  return [pscustomobject]$report
}

function Reset-TaskPrices($Rec) {
  # -Reset is the only way back from a wrong price: it clears the money fields of one task's
  # dispatches so requirements 4.1-4.2 are applied from scratch. The model and its source stay -
  # they are a repair, not money - and the budget snapshot is rebuilt afterwards from the
  # cleared values, so a reset task cannot keep rubles in its budget either.
  $clear = @{
    costRub = $null; pricedRequests = $null; costForeign = $null
    costModels = $null; costFiltered = $null; costSource = $null
  }
  $cleared = @()
  $costBefore = 0.0
  foreach ($d in @(Get-Dispatches $Rec)) {
    if (-not $d) { continue }
    $cur = Get-Field $d 'costRub' $null
    if ($null -eq $cur) { continue }
    $costBefore += [double]$cur
    $cleared += [string]$d.id
  }
  foreach ($id in $cleared) { Update-DispatchRecord ([string]$Rec.key) $id $clear }
  return [pscustomobject]@{ cleared = $cleared; costBefore = [math]::Round($costBefore, 4) }
}

function Read-Terminal([string]$Handle, [int]$Lines) {
  # Returns text (ANSI stripped), status running|exited|gone.
  try {
    $r = Invoke-Orca @('terminal', 'read', '--terminal', $Handle, '--limit', "$Lines", '--json')
    $t = $r.result.terminal
    $text = ''
    if ($t -and ($t.PSObject.Properties.Name -contains 'tail')) { $text = (@($t.tail) -join "`n") }
    $st = 'running'
    if ($t -and ($t.PSObject.Properties.Name -contains 'status') -and $t.status) { $st = [string]$t.status }
    return [pscustomobject]@{ text = (Remove-Ansi $text); status = $st }
  } catch {
    return [pscustomobject]@{ text = ''; status = 'gone' }
  }
}

function Close-TerminalSafe([string]$Handle) {
  try { Invoke-Orca @('terminal', 'close', '--terminal', $Handle, '--json') | Out-Null; return $true }
  catch {
    $m = $_.Exception.Message
    if ($m -match 'not.found|no such|unknown terminal|gone') { return $true }
    return $false
  }
}

function Evict-Location($Dir) {
  try {
    $enc = [uri]::EscapeDataString(($Dir -replace '/', '\'))
    Invoke-OpenCodeDelete "/api/debug/location?location%5Bdirectory%5D=$enc" | Out-Null
    return $true
  } catch { return $false }
}

# ---------------------------------------------------------------- verdicts

function Get-VerdictFromText([string]$Text) {
  # ANSI, markdown and interleaved Kiro log tags (e.g. "APPROVED[INFO] [KRS] ...") are stripped; case-insensitive;
  # "Verdict: X", "**X**", "X." all match; last match wins.
  $plain = Remove-Ansi $Text
  $plain = [regex]::Replace($plain, '\[(?:INFO|WARN|WARNING|ERROR|DEBUG|TRACE)\][^\r\n]*', '')
  $found = $null
  foreach ($line in ($plain -split "`r?`n")) {
    $t = $line.Trim()
    if ($t -eq '') { continue }
    $t = $t -replace '[\*`_#>|]', ''
    $t = $t.Trim()
    $t = $t -replace '^[\-\u2022\u2013\u2014]+\s*', ''
    $t = $t -replace '^(final\s+)?(verdict|result|decision|status)\s*[:=\-]\s*', ''
    $t = $t.Trim().TrimEnd('.', '!').Trim()
    if ($t -match '^(APPROVED|CHANGES\s+REQUESTED|NEEDS\s+DEEP\s+REVIEW)$') {
      $found = (($Matches[1].ToUpperInvariant()) -replace '\s+', ' ')
    }
  }
  return $found
}

function Get-DeepScopeText([string]$Text) {
  $plain = Remove-Ansi $Text
  $ms = [regex]::Matches($plain, '(?is)DEEP SCOPE:\s*(.+?)(?:\r?\n\s*\r?\n|\r?\n[\s\*]*(?:APPROVED|CHANGES REQUESTED|NEEDS DEEP REVIEW)\b|\z)')
  if ($ms.Count -eq 0) { return $null }
  return $ms[$ms.Count - 1].Groups[1].Value.Trim()
}

# ---------------------------------------------------------------- kiro credits

function Get-KiroCredits {
  # Attribute credits to one dispatch: the session whose workspacePaths contains the worktree and
  # whose timestamps fall in the dispatch window. Several candidates => unknown, never a guess.
  param([string]$WorkPath, $StartedAt, $FinishedAt, [bool]$IsContinuation)
  $res = [pscustomobject]@{ credits = $null; confidence = 'unknown'; source = $null; session = $null }
  $root = Join-Path $env:USERPROFILE '.kiro\sessions'
  if (-not (Test-Path -LiteralPath $root)) { return $res }
  $start = ConvertTo-UtcDate $StartedAt
  if ($null -eq $start) { return $res }
  $end = ConvertTo-UtcDate $FinishedAt
  if ($null -eq $end) { $end = [DateTime]::UtcNow }
  $lo = $start.AddSeconds(-5)
  $hi = $end.AddSeconds(90)
  $want = Normalize-Path $WorkPath
  $cands = @()
  foreach ($sf in @(Get-ChildItem -LiteralPath $root -Recurse -File -Filter session.json -ErrorAction SilentlyContinue)) {
    if ($sf.LastWriteTimeUtc -lt $lo) { continue }
    $sj = $null
    try { $sj = [IO.File]::ReadAllText($sf.FullName, [Text.Encoding]::UTF8) | ConvertFrom-Json } catch { continue }
    $paths = @()
    if ($sj.PSObject.Properties.Name -contains 'workspacePaths') { $paths += @($sj.workspacePaths) }
    if ($sj.PSObject.Properties.Name -contains 'rootPaths') { $paths += @($sj.rootPaths) }
    $match = $false
    foreach ($p in $paths) { if ((Normalize-Path ([string]$p)) -eq $want) { $match = $true } }
    if (-not $match) { continue }
    $created = ConvertTo-UtcDate $sj.createdAt
    if ($null -eq $created -or $created -gt $hi) { continue }
    if (-not $IsContinuation -and $created -lt $lo) { continue }
    $msg = Join-Path $sf.DirectoryName 'messages.jsonl'
    if (-not (Test-Path -LiteralPath $msg)) { continue }
    $sum = 0.0
    $hit = $false
    foreach ($line in [IO.File]::ReadLines($msg)) {
      if ($line.IndexOf('"usage_summary"') -lt 0) { continue }
      $o = $null
      try { $o = $line | ConvertFrom-Json } catch { continue }
      if (-not $o.payload -or $o.payload.type -ne 'usage_summary') { continue }
      $ts = ConvertTo-UtcDate $o.timestamp
      if ($null -eq $ts -or $ts -lt $lo -or $ts -gt $hi) { continue }
      foreach ($pt in @($o.payload.promptTurnSummaries)) { $sum += [double]$pt.usage; $hit = $true }
    }
    if ($hit) { $cands += [pscustomobject]@{ id = [string]$sj.id; credits = $sum } }
  }
  if ($cands.Count -eq 1) {
    $res.credits = [math]::Round($cands[0].credits, 4)
    $res.confidence = 'exact'
    $res.source = 'kiro-session'
    $res.session = $cands[0].id
  } elseif ($cands.Count -gt 1) {
    $res.source = 'ambiguous: ' + (($cands | ForEach-Object { $_.id }) -join ',')
  }
  return $res
}

# ---------------------------------------------------------------- spec checkbox helpers

function Get-MarkerChar([string]$St) {
  if ($St -eq 'started') { return '~' }
  if ($St -eq 'done') { return 'x' }
  if ($St -eq 'todo') { return ' ' }
  Fail 'bad-status' 'status must be started|done|todo' 'use -Status started|done|todo'
}

function Get-SpecTasks([string]$Text) {
  # Parse "- [ ] 1.2 Title" / "- [ ]* 1.3 Title" into num -> marker/index/optional/depth.
  $pattern = '(?m)^(\s*-\s*\[)( |~|x)(\]\*?\s*(\d+(?:\.\d+)*)\.?(?:\s+|$))'
  $out = @{}
  foreach ($m in [regex]::Matches($Text, $pattern)) {
    $n = $m.Groups[4].Value
    if ($out.ContainsKey($n)) { continue }
    $out[$n] = [pscustomobject]@{
      num      = $n
      marker   = [string]$m.Groups[2].Value
      index    = $m.Groups[2].Index
      optional = (($m.Groups[0].Value -match '\]\*') -or ($m.Groups[0].Value -match '\(опционально\)'))
      depth    = ($n -split '\.').Count
    }
  }
  return $out
}

function Get-ChildNums($Tasks, $Statuses, [string]$Parent) {
  $depth = ($Parent -split '\.').Count + 1
  $out = @()
  foreach ($k in $Statuses.Keys) {
    if (($k -split '\.').Count -eq $depth -and $k.StartsWith($Parent + '.')) { $out += $k }
  }
  return $out
}

function Get-RollupStatus($Tasks, $Statuses, [string]$Parent) {
  # Parent is x when every non-optional child is x; ~ when any child is x or ~; otherwise space.
  $children = @(Get-ChildNums $Tasks $Statuses $Parent)
  if ($children.Count -eq 0) { return $null }
  $required = @($children | Where-Object { -not $Tasks[$_].optional })
  $pool = $children
  if ($required.Count -gt 0) { $pool = $required }
  $allDone = $true; $anyStarted = $false
  foreach ($c in $pool) {
    $s = [string]$Statuses[$c]
    if ($s -ne 'x') { $allDone = $false }
    if ($s -eq 'x' -or $s -eq '~') { $anyStarted = $true }
  }
  if ($allDone) { return 'x' }
  if ($anyStarted) { return '~' }
  return ' '
}

function Update-Ancestors($Tasks, $Statuses, $Changes, [string]$Num) {
  $cur = $Num
  while ($true) {
    $m = [regex]::Match($cur, '^(.+)\.\d+$')
    if (-not $m.Success) { break }
    $parent = $m.Groups[1].Value
    if (-not $Tasks.ContainsKey($parent)) { break }
    $newStatus = Get-RollupStatus $Tasks $Statuses $parent
    if ($null -eq $newStatus) { break }
    if ([string]$Statuses[$parent] -ne $newStatus) {
      $Statuses[$parent] = $newStatus
      $Changes[$parent] = $newStatus
    }
    $cur = $parent
  }
}

function Apply-SpecChanges([string]$Text, $Tasks, $Changes) {
  $items = @()
  foreach ($n in $Changes.Keys) {
    if (-not $Tasks.ContainsKey($n)) { continue }
    $t = $Tasks[$n]
    if ($t.marker -eq [string]$Changes[$n]) { continue }
    $items += [pscustomobject]@{ index = $t.index; marker = [string]$Changes[$n] }
  }
  foreach ($it in @($items | Sort-Object index -Descending)) {
    $Text = $Text.Substring(0, $it.index) + $it.marker + $Text.Substring($it.index + 1)
  }
  return $Text
}

function Write-SpecFile([string]$SpecPath, [string]$Text, [bool]$HadBom) {
  $enc = $Utf8NoBom
  if ($HadBom) { $enc = $Utf8Bom }
  [IO.File]::WriteAllText($SpecPath, $Text, $enc)
}

function Read-SpecFile([string]$SpecPath) {
  $bytes = [IO.File]::ReadAllBytes($SpecPath)
  $hadBom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
  return [pscustomobject]@{ text = [IO.File]::ReadAllText($SpecPath, [Text.Encoding]::UTF8); hadBom = $hadBom }
}

function Set-TaskStatus($SpecPath, $Num, $St) {
  if (-not $SpecPath) { return $null }
  if (-not (Test-Path -LiteralPath $SpecPath)) { Fail 'spec-not-found' "spec not found: $SpecPath" 'pass the path to an existing tasks.md' }
  if (-not $Num) { Fail 'bad-args' 'task number is required (-TaskNum)' 'pass -TaskNum <n>' }
  $marker = Get-MarkerChar $St
  $sf = Read-SpecFile $SpecPath
  $text = $sf.text
  $tasks = Get-SpecTasks $text
  if (-not $tasks.ContainsKey($Num)) { Fail 'task-not-in-spec' "task '$Num' not found in $SpecPath" 'check the number with `tasks -Spec <path>`' }
  $statuses = @{}
  foreach ($k in $tasks.Keys) { $statuses[$k] = [string]$tasks[$k].marker }
  $changes = @{}
  $statuses[$Num] = $marker
  $changes[$Num] = $marker
  Update-Ancestors $tasks $statuses $changes $Num
  $newText = Apply-SpecChanges $text $tasks $changes
  if ($newText -ne $text) { Write-SpecFile $SpecPath $newText $sf.hadBom }
  $rolled = @($changes.Keys | Where-Object { $_ -ne $Num } | ForEach-Object { [pscustomobject]@{ task = $_; marker = [string]$changes[$_] } })
  return [pscustomobject]@{ spec = $SpecPath; task = $Num; status = $St; marker = $marker; rolledUp = $rolled }
}

function Invoke-Rollup {
  if (-not $Spec) { Fail 'bad-args' 'rollup requires -Spec <tasks.md>' 'orca-orch.ps1 rollup -Spec <tasks.md>' }
  if (-not (Test-Path -LiteralPath $Spec)) { Fail 'spec-not-found' "spec not found: $Spec" 'pass the path to an existing tasks.md' }
  $sf = Read-SpecFile $Spec
  $text = $sf.text
  $tasks = Get-SpecTasks $text
  if ($tasks.Count -eq 0) { Fail 'no-tasks' "no checkbox tasks found in $Spec" 'expected lines like "- [ ] 1. Title"' }
  $statuses = @{}
  foreach ($k in $tasks.Keys) { $statuses[$k] = [string]$tasks[$k].marker }
  $changes = @{}
  $originals = @{}
  # Deepest parents first so a cascade is computed from already-updated children.
  $parents = @($tasks.Keys | Where-Object { @(Get-ChildNums $tasks $statuses $_).Count -gt 0 } |
      Sort-Object { -$tasks[$_].depth })
  foreach ($p in $parents) {
    if ($null -eq $statuses[$p]) { continue }
    $newStatus = Get-RollupStatus $tasks $statuses $p
    if ($null -eq $newStatus) { continue }
    if ([string]$statuses[$p] -ne $newStatus) {
      $originals[$p] = [string]$statuses[$p]
      $statuses[$p] = $newStatus
      $changes[$p] = $newStatus
    }
  }
  $newText = Apply-SpecChanges $text $tasks $changes
  if ($newText -ne $text) { Write-SpecFile $Spec $newText $sf.hadBom }
  $rows = @()
  foreach ($k in $changes.Keys) { $rows += [pscustomobject]@{ task = $k; from = $originals[$k]; to = [string]$changes[$k] } }
  Write-Json ([ordered]@{ spec = $Spec; changed = @($rows | Sort-Object { ($_.task -split '\.').Count }, task); count = $rows.Count }) 4
}

# ---------------------------------------------------------------- orchestration (best effort)

function Get-Sender($Rec) {
  if ($env:ORCA_TERMINAL_HANDLE) { return $env:ORCA_TERMINAL_HANDLE }
  foreach ($h in @(Get-Field $Rec 'initialTerminals' @())) { if ($h) { return [string]$h } }
  return $null
}

$script:RunBound = @{}

function Invoke-Orch {
  # Never throws. Returns the parsed orca response or $null (a warning explains why).
  # A Run is bound to one sender terminal; run-use rebinds it to this caller before the first call.
  param($Rec, [string[]]$OArgs, [switch]$NoFrom, [string]$RunId)
  $all = @('orchestration') + $OArgs
  if (-not $NoFrom) {
    $sender = Get-Sender $Rec
    if (-not $sender) { Add-Warning "orchestration $($OArgs[0]) skipped: no sender terminal (set ORCA_TERMINAL_HANDLE)"; return $null }
    if (-not $RunId) { $RunId = [string](Get-Field $Rec 'runId' '') }
    if ($RunId -and $OArgs[0] -ne 'run-create') {
      $bk = "$RunId|$sender"
      if (-not $script:RunBound.ContainsKey($bk)) {
        try { Invoke-Orca @('orchestration', 'run-use', '--id', $RunId, '--from', $sender, '--json') | Out-Null; $script:RunBound[$bk] = $true }
        catch { Add-Warning ("orchestration run-use failed: " + $_.Exception.Message) }
      }
    }
    $all += @('--from', $sender)
  }
  $all += '--json'
  try { return (Invoke-Orca $all) }
  catch { Add-Warning ("orchestration $($OArgs[0]) failed: " + $_.Exception.Message); return $null }
}

function Register-Orchestration {
  param([string]$Key)
  $state = Get-State
  $rec = $state.tasks.PSObject.Properties[$Key].Value
  $runId = $null
  $rp = $state.runs.PSObject.Properties[[string]$rec.repo]
  if ($rp) { $runId = [string]$rp.Value }
  if (-not $runId) {
    $r = Invoke-Orch $rec @('run-create', '--objective', ("orca-orch " + $rec.repo))
    if ($r) { $runId = [string]$r.result.runId }
    if ($runId) {
      Update-State { param($s) Set-Field $s.runs ([string]$rec.repo) $runId }
    }
  }
  if (-not $runId) { return }
  $specText = ("orca-orch task " + $rec.key + "; branch " + (Short-Branch $rec.branch) + "; base " + $rec.base) -replace '"', "'"
  $targs = @('task-create', '--spec', $specText, '--task-title', [string]$rec.key, '--run', $runId)
  if ($rec.parent) {
    $pRec = $state.tasks.PSObject.Properties[[string]$rec.parent]
    if ($pRec -and $pRec.Value.taskId) { $targs += @('--parent', [string]$pRec.Value.taskId) }
  }
  $depIds = @()
  foreach ($dk in @(Get-Field $rec 'deps' @())) {
    $dp = $state.tasks.PSObject.Properties[[string]$dk]
    if ($dp -and $dp.Value.taskId) { $depIds += [string]$dp.Value.taskId }
  }
  if ($depIds.Count -gt 0) {
    $targs += @('--deps', (ConvertTo-NativeJsonArg (ConvertTo-Json -InputObject @($depIds) -Compress)))
  }
  $t = Invoke-Orch $rec $targs -RunId $runId
  if ($t) {
    Update-Record $Key @{ runId = $runId; taskId = [string]$t.result.taskId }
  }
}

function Complete-Orchestration($Rec, [string]$FinalStatus, [string]$ResultText) {
  # worker-release for every bound dispatch, then close the Orca task. Returns $true if all releases worked.
  $allOk = $true
  $any = $false
  foreach ($d in @(Get-Dispatches $Rec)) {
    $oid = Get-Field $d 'orcaDispatchId' $null
    if (-not $oid) { continue }
    $any = $true
    # worker-release needs a settled dispatch: settle the dispatch's own sub-task first when nobody did.
    $otid = Get-Field $d 'orcaTaskId' $null
    if ($otid -and $Rec.runId -and (Get-Field $d 'status' 'running') -eq 'running') {
      Invoke-Orch $Rec @('task-update', '--id', [string]$otid, '--status', $FinalStatus, '--result', 'settled by close', '--run', [string]$Rec.runId) | Out-Null
    }
    $r = Invoke-Orch $Rec @('worker-release', '--dispatch', [string]$oid) -NoFrom
    if (-not $r) { $allOk = $false }
  }
  if ($Rec.taskId -and $Rec.runId) {
    $a = @('task-update', '--id', [string]$Rec.taskId, '--status', $FinalStatus, '--run', [string]$Rec.runId)
    if ($ResultText) { $a += @('--result', ($ResultText -replace '"', "'")) }
    Invoke-Orch $Rec $a | Out-Null
  }
  return ($any -and $allOk)
}

# ---------------------------------------------------------------- dispatch

function Get-KiroAgentProfile([string]$AgentName, [string]$WorkDir = '') {
  if (-not $AgentName -or $AgentName -eq 'backend') { return [pscustomobject]@{ arg = ''; profile = 'none' } }
  # Workspace agents first: Kiro CLI runs inside the worktree and resolves <cwd>/.kiro/agents itself,
  # so a profile committed to the repo (e.g. cinder-visual) is applied with plain --agent.
  $dirs = @()
  if ($WorkDir) { $dirs += (Join-Path $WorkDir '.kiro\agents') }
  $dirs += (Join-Path $env:USERPROFILE '.kiro\agents')
  foreach ($dir in $dirs) {
    if ((Test-Path -LiteralPath (Join-Path $dir "$AgentName.json")) -or (Test-Path -LiteralPath (Join-Path $dir "$AgentName.md"))) {
      $source = 'global'
      if ($WorkDir -and $dir -eq $dirs[0]) { $source = 'workspace' }
      return [pscustomobject]@{ arg = " --agent $AgentName"; profile = 'applied'; source = $source }
    }
  }
  return [pscustomobject]@{ arg = ''; profile = 'missing'; source = $null }
}

function Q([string]$S) { return ("'" + ($S -replace "'", "''") + "'") }

# ---------------------------------------------------------------- dispatch map

# Репозиторий может объявить замены профилей в <repo>/.kiro/agents/dispatch.json:
#   { "replace": { "ui-polisher": "cinder-visual" }, "reason": "почему" }
# Зачем это в скрипте, а не в промпте: глобальный профиль несёт правила, которые проект
# запрещает. `ui-polisher` обязан грузить `impeccable` (463 KB веб-фронтенда, ~210k токенов),
# а Godot-проект это исключает. Отказ здесь, в скрипте, который зовут оба оркестратора
# (OpenCode conductor и Kiro orca-conductor), сильнее строки в промпте: неверная метка
# падает сразу, а не тихо подхватывает чужие правила и чужой набор инструментов.
function Get-AgentReplacement([string]$AgentName, [string]$WorkDir = '') {
  if (-not $AgentName -or -not $WorkDir) { return $null }
  $file = Join-Path $WorkDir '.kiro\agents\dispatch.json'
  if (-not (Test-Path -LiteralPath $file)) { return $null }
  $map = $null
  try { $map = Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json } catch {
    Fail 'bad-dispatch-map' ("dispatch.json is not valid JSON: " + $file) 'fix the file: { "replace": { "ui-polisher": "cinder-visual" } }'
  }
  $replace = Get-Field $map 'replace' $null
  if (-not $replace) { return $null }
  $replacement = Get-Field $replace $AgentName $null
  if (-not $replacement) { return $null }
  return [pscustomobject]@{
    agent       = $AgentName
    replacement = [string]$replacement
    reason      = [string](Get-Field $map 'reason' '')
    file        = $file
  }
}

function Assert-AgentAllowed([string]$AgentName, [string]$WorkDir = '') {
  $rep = Get-AgentReplacement $AgentName $WorkDir
  if (-not $rep) { return }
  $msg = "agent '" + $rep.agent + "' is replaced in this repository by '" + $rep.replacement + "' (" + $rep.file + ")"
  if ($rep.reason) { $msg += ": " + $rep.reason }
  Fail 'agent-replaced' $msg ("dispatch -Agent " + $rep.replacement + "; escalation goes by -Model, not by another profile") @{ agent = $rep.agent; replacement = $rep.replacement; map = $rep.file }
}

# Kiro asks "Trust this workspace?" the first time it opens a folder, and a headless
# start cannot answer it. The trust file is deterministic: SHA-256 of the lowercased
# path with forward slashes, first 16 hex chars, under ~/.kiro/workspace-roots/<hash>/.
# Pre-writing it removes the only interactive step from a Kiro dispatch.
function Set-KiroWorkspaceTrust([string]$Path) {
  if ([string]::IsNullOrWhiteSpace($Path)) { return $false }
  $norm = ($Path -replace '\\', '/').ToLower()
  $sha = [Security.Cryptography.SHA256]::Create()
  try { $hex = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($norm))) -replace '-', '').ToLower() }
  finally { $sha.Dispose() }
  $dir = Join-Path $env:USERPROFILE ('.kiro\workspace-roots\' + $hex.Substring(0, 16))
  $file = Join-Path $dir 'permissions.yaml'
  try {
    if (Test-Path -LiteralPath $file) {
      $raw = [IO.File]::ReadAllText($file, [Text.Encoding]::UTF8)
      if ($raw -match '(?m)^workspaceTrusted:\s*true') { return $false }
      $raw = $raw.TrimEnd() + "`r`nworkspaceTrusted: true`r`n"
    } else {
      if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
      $raw = "rules: []`r`nworkspaceTrusted: true`r`n"
    }
    [IO.File]::WriteAllText($file, $raw, (New-Object System.Text.UTF8Encoding($false)))
    return $true
  } catch {
    Add-Warning ('kiro workspace trust not written: ' + $_.Exception.Message)
    return $false
  }
}

# OpenCode 2 refuses --model and reads the model from config, so the model is written
# into the worktree's own .opencode/opencode.jsonc. The file is kept out of the gate's
# view through the repository's .git/info/exclude: it is harness plumbing, not a change.
function Set-WorktreeModel($Rec, [string]$ModelId) {
  if ([string]::IsNullOrWhiteSpace($ModelId)) { return }
  $wtPath = ($Rec.path -replace '/', '\')
  $file = Join-Path $wtPath '.opencode\opencode.jsonc'
  # Never overwrite a project config the repository tracks: it carries its own agents and
  # skills, and a dispatch must not edit it behind the owner's back. In that project the
  # model has to live in the committed config, and -Model is only recorded on the dispatch.
  $tracked = $false
  try {
    $probe = Invoke-Git $Rec.path @('ls-files', '--error-unmatch', '.opencode/opencode.jsonc')
    $tracked = ($probe.code -eq 0)
  } catch { $tracked = $false }
  if ($tracked) {
    $raw = ''
    try { $raw = [IO.File]::ReadAllText($file, [Text.Encoding]::UTF8) } catch { $raw = '' }
    $hasModel = ($raw -match '(?s)"build"\s*:\s*\{[^}]*"model"\s*:') -or ($raw -match '(?m)^\s*"model"\s*:')
    if (-not $hasModel) {
      Fail 'model-not-set' ("'{0}' tracks .opencode/opencode.jsonc and it sets no model for `build`: opencode2 would fall back to the global default, silently billing another provider" -f $Rec.key) ('add "agent": {"build": {"model": "<provider/model>"}} to that file, or dispatch with -Launcher terminal')
    }
    Add-Warning ("'{0}' tracks .opencode/opencode.jsonc: its build model governs this dispatch, -Model {1} is recorded only" -f $Rec.key, $ModelId)
    return
  }
  $dir = Join-Path $wtPath '.opencode'
  if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
  $json = '{"$schema":"https://opencode.ai/config.json","agent":{"build":{"model":"' + $ModelId + '"}}}'
  [IO.File]::WriteAllText($file, $json, $Utf8NoBom)
  try {
    $common = Get-GitLine $Rec.path @('rev-parse', '--git-common-dir')
    if ($common) {
      if (-not [IO.Path]::IsPathRooted($common)) { $common = Join-Path ($Rec.path -replace '/', '\') $common }
      $info = Join-Path $common 'info'
      if (-not (Test-Path -LiteralPath $info)) { New-Item -ItemType Directory -Force -Path $info | Out-Null }
      $excl = Join-Path $info 'exclude'
      $cur = if (Test-Path -LiteralPath $excl) { [IO.File]::ReadAllText($excl, [Text.Encoding]::UTF8) } else { '' }
      if ($cur -notmatch '(?m)^\.opencode/$') {
        [IO.File]::WriteAllText($excl, $cur.TrimEnd() + "`r`n.opencode/`r`n", (New-Object System.Text.UTF8Encoding($false)))
      }
    }
  } catch { Add-Warning ('could not exclude .opencode from git: ' + $_.Exception.Message) }
}

# ---------------------------------------------------------------- spec mode# The test policy belongs to the spec, not to the task text: a task that does not
# ask for a test must not produce one. Resolved once per dispatch and written into
# the brief itself, because a rule that lives only in a skill or a wiki is a rule
# the worker can interpret away.

function Resolve-SpecFile($Rec, [string]$SpecGiven) {
  $candidates = @()
  if ($SpecGiven) { $candidates += $SpecGiven }
  $stored = Get-Field $Rec 'spec' $null
  if ($stored) { $candidates += [string]$stored }
  $wt = ([string]$Rec.path) -replace '/', '\'
  foreach ($c in @($candidates)) {
    if ([string]::IsNullOrWhiteSpace($c)) { continue }
    if (Test-Path -LiteralPath $c) { return $c }
    if ($wt) {
      $joined = Join-Path $wt ($c -replace '/', '\')
      if (Test-Path -LiteralPath $joined) { return $joined }
    }
  }
  return $null
}

function Get-ModeFromSpec($Rec, [string]$SpecGiven) {
  $file = Resolve-SpecFile $Rec $SpecGiven
  if (-not $file) { return '' }
  $hit = Select-String -Path $file -Pattern '^\s*Mode:\s*([A-Za-z]+)' | Select-Object -First 1
  if (-not $hit) { return '' }
  return ([string]$hit.Matches[0].Groups[1].Value).ToLower()
}

function Get-ModeFromProject($Rec) {
  $wt = ([string]$Rec.path) -replace '/', '\'
  if (-not $wt) { return '' }
  $file = Join-Path $wt '.orca\mode'
  if (-not (Test-Path -LiteralPath $file)) { return '' }
  $raw = ([IO.File]::ReadAllText($file, [Text.Encoding]::UTF8)).Trim()
  if (-not $raw) { return '' }
  return ([string](($raw -split '\s+')[0])).ToLower()
}

function Resolve-Mode($Rec, [string]$SpecGiven) {
  $found = @()
  if ($Mode) { $found += @{ source = 'param'; value = $Mode.ToLower() } }
  $fromSpec = Get-ModeFromSpec $Rec $SpecGiven
  if ($fromSpec) { $found += @{ source = 'spec'; value = $fromSpec } }
  $fromProject = Get-ModeFromProject $Rec
  if ($fromProject) { $found += @{ source = 'project'; value = $fromProject } }
  foreach ($o in $found) {
    if ($o.value -eq 'experiment' -or $o.value -eq 'stabilize') { return $o }
  }
  if ($found.Count -gt 0) { return $found[0] }
  return @{ source = 'none'; value = '' }
}

function Get-ModeBlock([string]$ModeName) {
  if ($ModeName -eq 'experiment') {
    return @(
      'MODE: experiment (spec-level policy; it overrides anything the task text says about tests)',
      '',
      '- Write and rewrite no tests in this task.',
      '- If a test of the mechanic goes red because behaviour changed: move the test file',
      '  (with its scene or fixture) to the project''s quarantine location and add a debt',
      '  row there. Do not fix it in this task.',
      '- The only exception is a bugfix task: one reproduction test is allowed, inside an',
      '  existing owner test file. A new test file, or a test pinned to the bug''s numbers',
      '  and internals, is deleted once the fix is green.',
      '- Your verification is the check named in the task, not a test suite.',
      ''
    ) -join "`r`n"
  }
  if ($ModeName -eq 'stabilize') {
    return @(
      'MODE: stabilize (spec-level policy; it overrides anything the task text says about tests)',
      '',
      '- Tests are expected in this task: one owner test per behaviour, 0.3-0.8 test lines',
      '  per production line, file limits from the project''s testing docs.',
      '- Do not create a second test file for behaviour that already has an owner.',
      ''
    ) -join "`r`n"
  }
  return ''
}

function New-Dispatch {
  param($Rec, [string]$AgentName, [string]$BriefText, [string]$ModelId, [bool]$Cont, [string]$RuntimeName, [string]$Role, [string]$EffortLevel, [string]$ModeName = '', [string]$LauncherName = 'terminal')
  # Раньше любых файлов и терминалов: профиль, заменённый репозиторием, не должен дойти до воркера.
  Assert-AgentAllowed $AgentName ([string]$Rec.path)
  $id = 'd-' + [DateTime]::UtcNow.ToString('yyyyMMddHHmmssfff') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 6)
  $dir = Join-Path $DispatchRoot ("$($Rec.repo)-$($Rec.task)")
  if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
  $briefFile = Join-Path $dir "brief-$id.txt"
  $runnerPs1 = Join-Path $dir "run-$id.ps1"
  $runnerCmd = Join-Path $dir "run-$id.cmd"
  $exitFile = Join-Path $dir "exit-$id.txt"
  # The brief is stored verbatim. The worker is told to read the file, so quotes and newlines never
  # pass through a command line. The mode block, when present, goes first: it is the one rule that
  # outranks the task text.
  $modeBlock = Get-ModeBlock $ModeName
  if ($modeBlock) { $BriefText = $modeBlock + "---`r`n`r`n" + $BriefText }
  [IO.File]::WriteAllText($briefFile, $BriefText, $Utf8NoBom)

  if ($LauncherName -eq 'worker' -and $RuntimeName -eq 'opencode') {
    # Orca's own launcher: the agent is supervised and sends worker_done, so no false
    # "stopped without reporting" alarm, and worker-show/worker-read replace the exit
    # marker. Model and role come from the worktree config because opencode2 refuses
    # --model and does not take our agent profiles.
    if ($ModelId) { Set-WorktreeModel $Rec $ModelId }
    $wargs = @('worker-start', '--spec-file', $briefFile, '--worktree', ('path:' + $Rec.path),
      '--agent', 'opencode2', '--task-title', ($Rec.key + ' ' + $id))
    if ($Rec.taskId) { $wargs += @('--parent', [string]$Rec.taskId) }
    if ($Rec.runId) { $wargs += @('--run', [string]$Rec.runId) }
    $st = Invoke-Orch $Rec $wargs
    if (-not $st -or -not $st.result -or -not $st.result.dispatchId) {
      Fail 'worker-start' 'Orca did not start the worker' 'check `orca orchestration worker-list` and the opencode2 launcher'
    }
    return [pscustomobject]@{
      id = $id; role = $Role; agent = $AgentName; runtime = $RuntimeName; model = [string]$ModelId
      terminal = [string]$st.result.terminal; briefPath = $briefFile; runnerPath = $null; exitFile = $null
      startedAt = (Get-NowIso); finishedAt = $null; status = 'running'; exitCode = $null
      credits = $null; creditsConfidence = 'unknown'; continuationOf = $null
      orcaDispatchId = [string]$st.result.dispatchId; orcaTaskId = [string]$st.result.taskId
      terminalClosed = $false; agentProfile = 'opencode2'; effort = $EffortLevel
      mode = $ModeName; launcher = 'worker'
    }
  }

  $prompt = "Read the brief file at $briefFile and follow every instruction in it exactly. Work only inside the current directory."
  $profile = 'none'
  $exe = $null
  $argLine = ''
  if ($RuntimeName -eq 'kiro') {
    $exe = Get-KiroExe
    $ap = Get-KiroAgentProfile $AgentName ([string]$Rec.path)
    $profile = $ap.profile
    if ($profile -eq 'applied' -and $ap.source) { $profile = "applied:$($ap.source)" }
    if ($ap.profile -eq 'missing') {
      Add-Warning "kiro agent profile '$AgentName' not found in <worktree>/.kiro/agents or ~/.kiro/agents: running under the DEFAULT profile (no role rules, tools fully trusted)"
    }
    $kModel = ''
    if ($ModelId) { $kModel = " --model $ModelId" }
    $kCont = ''
    $kEffort = ''
    # Only Claude Sonnet/Opus expose effort levels; haiku, glm, qwen and auto warn and ignore it.
    if ($EffortLevel -and ($ModelId -eq '' -or $ModelId -like 'claude-sonnet-*' -or $ModelId -like 'claude-opus-*')) { $kEffort = " --effort $EffortLevel" }
    if ($Cont) { $kCont = ' --resume' }
    $argLine = "chat --no-interactive --trust-all-tools$kModel$($ap.arg)$kCont$kEffort " + (Q $prompt)
  } elseif ($RuntimeName -eq 'opencode') {
    $exe = Get-OpencodeExe
    $mArg = ''
    if ($ModelId) { $mArg = " --model $ModelId" }
    $cArg = ''
    if ($Cont) { $cArg = ' --continue' }
    $argLine = "run --agent $AgentName --auto$mArg$cArg " + (Q $prompt)
  } else {
    Fail 'bad-runtime' "unknown runtime '$RuntimeName'" 'use -Runtime opencode or -Runtime kiro'
  }
  $ps1 = @(
    '$ErrorActionPreference = ''Continue''',
    '$code = 1',
    'try {',
    ('  & ' + (Q $exe) + ' ' + $argLine),
    '  $code = $LASTEXITCODE',
    '  if ($null -eq $code) { $code = 0 }',
    '} catch {',
    '  Write-Host (''runner error: '' + $_.Exception.Message)',
    '  $code = 1',
    '}',
    ('[IO.File]::WriteAllText(' + (Q $exitFile) + ', [string]$code)'),
    ('Write-Host ("__ORCA_ORCH_EXIT__ ' + $id + ' " + $code)'),
    'exit $code'
  )
  [IO.File]::WriteAllText($runnerPs1, ($ps1 -join "`r`n") + "`r`n", $Utf8Bom)
  $cmdLines = @(
    '@echo off',
    ('powershell -NoProfile -ExecutionPolicy Bypass -File "' + $runnerPs1 + '"'),
    ('if not exist "' + $exitFile + '" echo %ERRORLEVEL%> "' + $exitFile + '"')
  )
  [IO.File]::WriteAllLines($runnerCmd, $cmdLines, $Utf8NoBom)
  $typed = $runnerCmd
  if ($runnerCmd -match '\s') { $typed = '& "' + $runnerCmd + '"' }
  $startedAt = Get-NowIso
  $r = Invoke-Orca @('terminal', 'create', '--worktree', "path:$($Rec.path)", '--title', "$($Rec.task) :: $AgentName", '--command', $typed, '--json')
  $handle = $null
  if ($r.result.PSObject.Properties.Name -contains 'terminal') { $handle = $r.result.terminal.handle }
  if (-not $handle -and $r.result.PSObject.Properties.Name -contains 'handle') { $handle = $r.result.handle }
  if (-not $handle) { Fail 'no-terminal-handle' ('cannot find terminal handle in: ' + ($r.result | ConvertTo-Json -Compress -Depth 5)) 'orca terminal create returned an unexpected shape' }
  $last = Get-DispatchById $Rec ''
  $contOf = $null
  if ($Cont -and $last) { $contOf = $last.id }
  return [pscustomobject]@{
    id = $id; role = $Role; agent = $AgentName; runtime = $RuntimeName; model = $ModelId
    terminal = $handle; briefPath = $briefFile; runnerPath = $runnerCmd; exitFile = $exitFile
    startedAt = $startedAt; finishedAt = $null; status = 'running'; exitCode = $null
    credits = $null; creditsConfidence = 'unknown'; continuationOf = $contOf; orcaDispatchId = $null
    terminalClosed = $false; agentProfile = $profile; effort = $EffortLevel; mode = $ModeName
  }
}

function Add-DispatchToRecord([string]$Key, $Disp) {
  Update-State {
    param($s)
    $p = $s.tasks.PSObject.Properties[$Key]
    if (-not $p) { Fail 'unknown-task' "task '$Key' disappeared from the state" 'concurrent close?' }
    $r = $p.Value
    Set-Field $r 'dispatches' (@(Get-Dispatches $r) + $Disp)
    if ($Disp.role -eq 'work') {
      Set-Field $r 'terminal' $Disp.terminal
      Set-Field $r 'agent' $Disp.agent
      Set-Field $r 'runtime' $Disp.runtime
      Set-Field $r 'startedAt' $Disp.startedAt
      Set-Field $r 'status' 'active'
    }
  }
}

function Get-DispatchLive {
  # running | exited | crashed, from the exit marker first, then from the terminal.
  param($D, $TermStatus)
  # A worker dispatch has no exit marker: Orca owns the lifecycle, so its state is the truth.
  if ((Get-Field $D 'launcher' '') -eq 'worker') {
    $storedWorker = [string](Get-Field $D 'status' 'running')
    if ($storedWorker -eq 'exited' -or $storedWorker -eq 'crashed') {
      return [pscustomobject]@{ status = $storedWorker; exitCode = (Get-Field $D 'exitCode' $null); reason = 'recorded' }
    }
    $wid = [string](Get-Field $D 'orcaDispatchId' '')
    if (-not $wid) { return [pscustomobject]@{ status = 'running'; exitCode = $null; reason = 'worker-without-dispatch-id' } }
    try {
      $wr = Invoke-Orca @('orchestration', 'worker-show', '--dispatch', $wid, '--json')
      $ws = [string]$wr.result.state
      switch ($ws) {
        'succeeded' { return [pscustomobject]@{ status = 'exited'; exitCode = 0; reason = 'worker-succeeded' } }
        'failed' { return [pscustomobject]@{ status = 'crashed'; exitCode = 1; reason = 'worker-failed' } }
        'stopped' { return [pscustomobject]@{ status = 'crashed'; exitCode = $null; reason = 'worker-stopped' } }
        'abandoned' { return [pscustomobject]@{ status = 'crashed'; exitCode = $null; reason = 'worker-abandoned' } }
        default { return [pscustomobject]@{ status = 'running'; exitCode = $null; reason = ('worker-' + $ws) } }
      }
    } catch {
      return [pscustomobject]@{ status = 'running'; exitCode = $null; reason = 'worker-show-failed' }
    }
  }
  $stored = [string](Get-Field $D 'status' 'running')
  if ($stored -eq 'exited' -or $stored -eq 'crashed') {
    return [pscustomobject]@{ status = $stored; exitCode = (Get-Field $D 'exitCode' $null); reason = 'recorded' }
  }
  $ef = Get-Field $D 'exitFile' $null
  if ($ef) {
    if (Test-Path -LiteralPath $ef) {
      $raw = ''
      try { $raw = ([IO.File]::ReadAllText($ef)).Trim() } catch { }
      $c = 0
      if ([int]::TryParse($raw, [ref]$c)) {
        if ($c -eq 0) { return [pscustomobject]@{ status = 'exited'; exitCode = 0; reason = 'exit-marker' } }
        return [pscustomobject]@{ status = 'crashed'; exitCode = $c; reason = 'exit-marker' }
      }
    }
    if ($TermStatus -eq 'gone' -or $TermStatus -eq 'exited') {
      return [pscustomobject]@{ status = 'crashed'; exitCode = $null; reason = 'terminal-ended-without-exit-marker' }
    }
    return [pscustomobject]@{ status = 'running'; exitCode = $null; reason = 'no-exit-marker-yet' }
  }
  # Legacy dispatch without a marker: nothing explicit to go on.
  if ($TermStatus -eq 'gone' -or $TermStatus -eq 'exited') {
    return [pscustomobject]@{ status = 'crashed'; exitCode = $null; reason = 'legacy-terminal-ended' }
  }
  return [pscustomobject]@{ status = 'running'; exitCode = $null; reason = 'legacy-no-marker' }
}

function Wait-Dispatch {
  param($Rec, $D, [string]$UntilText, [int]$TimeoutMilliseconds, [int]$StableSec, [bool]$StopOnVerdict, [int]$ReadLines)
  $started = Get-Date
  $deadline = $started.AddMilliseconds($TimeoutMilliseconds)
  $stable = [math]::Max(90, $StableSec)
  $prev = $null
  $lastChange = Get-Date
  $hasMarker = [bool](Get-Field $D 'exitFile' $null)
  $text = ''
  $verdictSeenAt = $null
  while ($true) {
    $t = Read-Terminal ([string]$D.terminal) $ReadLines
    if ($t.status -ne 'gone' -and $t.text) { $text = $t.text }
    $live = Get-DispatchLive $D $t.status
    $matched = $false
    if ($UntilText -and ($text -like ('*' + [System.Management.Automation.WildcardPattern]::Escape($UntilText) + '*'))) { $matched = $true }
    if ($live.status -ne 'running') {
      return [pscustomobject]@{ status = $live.status; exitCode = $live.exitCode; reason = $live.reason; text = $text; matched = $matched; quiet = $false; elapsedMs = [int]((Get-Date) - $started).TotalMilliseconds }
    }
    if ($matched) {
      return [pscustomobject]@{ status = 'running'; exitCode = $null; reason = 'marker-matched'; text = $text; matched = $true; quiet = $false; elapsedMs = [int]((Get-Date) - $started).TotalMilliseconds }
    }
    if ($StopOnVerdict -and (Get-VerdictFromText $text)) {
      if ($null -eq $verdictSeenAt) { $verdictSeenAt = Get-Date }
      if (((Get-Date) - $verdictSeenAt).TotalSeconds -ge 30) {
        return [pscustomobject]@{ status = 'running'; exitCode = $null; reason = 'verdict-printed-process-still-running'; text = $text; matched = $false; quiet = $false; elapsedMs = [int]((Get-Date) - $started).TotalMilliseconds }
      }
    }
    if ($text -ne $prev) { $prev = $text; $lastChange = Get-Date }
    if (-not $hasMarker -and ((Get-Date) - $lastChange).TotalSeconds -ge $stable) {
      return [pscustomobject]@{ status = 'running'; exitCode = $null; reason = 'legacy-output-quiet'; text = $text; matched = $false; quiet = $true; elapsedMs = [int]((Get-Date) - $started).TotalMilliseconds }
    }
    if ((Get-Date) -ge $deadline) {
      return [pscustomobject]@{ status = 'timeout'; exitCode = $null; reason = 'timeout'; text = $text; matched = $false; quiet = $false; elapsedMs = [int]((Get-Date) - $started).TotalMilliseconds }
    }
    Start-Sleep -Seconds 3
  }
}

function Sync-DispatchResult {
  # Persist exit status, finish time and credits for one dispatch.
  param($Rec, $D, $Live, [string]$TermText)
  $fields = @{}
  if ($Live.status -eq 'exited' -or $Live.status -eq 'crashed') {
    $fin = Get-Field $D 'finishedAt' $null
    if (-not $fin) { $fin = Get-NowIso }
    $fields.status = $Live.status
    $fields.exitCode = $Live.exitCode
    $fields.finishedAt = $fin
  }
  if ((Get-Field $D 'runtime' '') -eq 'kiro' -and (Get-Field $D 'creditsConfidence' '') -ne 'exact' -and ($Live.status -eq 'exited' -or $Live.status -eq 'crashed')) {
    $cr = Get-KiroCredits $Rec.path $D.startedAt $fields.finishedAt ([bool](Get-Field $D 'continuationOf' $null))
    $fields.credits = $cr.credits
    $fields.creditsConfidence = $cr.confidence
    $fields.creditsSource = $cr.source
  }
  if ($fields.ContainsKey('status') -and (Get-Field $D 'orcaTaskId' $null) -and (Get-Field $D 'status' 'running') -eq 'running' -and $Rec.runId -and (Get-Field $D 'launcher' 'terminal') -ne 'worker') {
    $fs = 'completed'
    if ($fields.status -eq 'crashed') { $fs = 'failed' }
    Invoke-Orch $Rec @('task-update', '--id', [string]$D.orcaTaskId, '--status', $fs, '--result', ('exit ' + $fields.exitCode), '--run', [string]$Rec.runId) | Out-Null
  }  if ($fields.Count -gt 0 -and -not $D.legacy) { Update-DispatchRecord $Rec.key $D.id $fields }
  return $fields
}

# ---------------------------------------------------------------- git / merge

function Assert-WorktreeFresh($Rec) {
  if (-not (Test-Path -LiteralPath $Rec.path)) {
    Fail 'worktree-missing' "worktree for '$($Rec.key)' does not exist: $($Rec.path)" 'recreate the task with new-task'
  }
  $bc = Get-Field $Rec 'baseCommit' $null
  if (-not $bc) { Add-Warning "task '$($Rec.key)' has no baseCommit (legacy record): freshness not checked"; return }
  $g = Invoke-Git $Rec.path @('merge-base', '--is-ancestor', [string]$bc, 'HEAD')
  if ($g.code -ne 0) {
    Fail 'stale-worktree' "worktree HEAD does not contain base commit $bc (a dependency is missing)" 'recreate the worktree from the updated base/parent branch' @{ baseCommit = $bc; git = ($g.lines -join "`n") }
  }
}

function Test-ApprovalForMerge($Rec, [string]$Override) {
  if ($Override) {
    if ($Override.Trim().ToUpperInvariant() -ne 'APPROVED') { Fail 'bad-verdict' "-Verdict accepts only APPROVED, got '$Override'" 'run gate first, or pass -Verdict APPROVED explicitly' }
    return [pscustomobject]@{ via = 'manual-override'; by = ($env:USERNAME + ' via -Verdict APPROVED'); at = (Get-NowIso) }
  }
  $g = Get-Field $Rec 'lastGate' $null
  if (-not $g) { Fail 'no-approval' "task '$($Rec.key)' has no gate verdict" 'run `gate` and get APPROVED, or pass -Verdict APPROVED explicitly' }
  if ($g.verdict -ne 'APPROVED' -or -not (Get-Field $Rec 'approvedAt' $null)) {
    Fail 'no-approval' "last gate verdict for '$($Rec.key)' is '$($g.verdict)', not APPROVED" 'fix the findings and run `gate` again; NEEDS DEEP REVIEW needs a deep gate' @{ lastGate = $g }
  }
  $head = Get-GitLine $Rec.path @('rev-parse', (Short-Branch $Rec.branch))
  if ($head -and $g.headAtReview -and $head -ne $g.headAtReview) {
    Fail 'stale-approval' "branch moved after the gate: reviewed $($g.headAtReview), now $head" 'run `gate` again on the current head' @{ reviewed = $g.headAtReview; current = $head }
  }
  return [pscustomobject]@{ via = 'gate'; by = ($g.kind + ' gate ' + $g.dispatchId); at = (Get-Field $Rec 'approvedAt' $null) }
}

function Invoke-BaseMerge {
  # Merge the task branch into the REQUESTED base branch, never into whatever the main worktree has
  # checked out by accident. Merges in the worktree that owns the base, or in a throwaway one.
  param($Rec, [string]$BaseName)
  $branch = Short-Branch $Rec.branch
  if ([string]::IsNullOrWhiteSpace($branch)) { Fail 'no-branch' "task '$($Rec.key)' has no branch recorded" 'cannot merge' }
  $worktrees = Get-Worktrees
  $repoId = [string](Get-Field $Rec 'repoId' '')
  $main = $worktrees | Where-Object { $_.isMainWorktree -and $_.repoId -eq $repoId } | Select-Object -First 1
  if (-not $main) { Fail 'no-main-worktree' "main worktree for repo '$($Rec.repo)' not found" 'is the repo still registered in Orca?' }
  $repoPath = ($main.path -replace '/', '\')
  $baseBranch = Short-Branch $BaseName
  if ([string]::IsNullOrWhiteSpace($baseBranch)) {
    $head = Invoke-Git $repoPath @('rev-parse', '--abbrev-ref', 'HEAD')
    if ($head.code -ne 0) { Fail 'git-failed' ("cannot read current branch of main worktree '$repoPath': " + ($head.lines -join ' ')) 'pass -Base explicitly' }
    $baseBranch = ([string]($head.lines | Select-Object -First 1)).Trim()
    if (-not $baseBranch -or $baseBranch -eq 'HEAD') {
      Fail 'detached-head' "main worktree '$repoPath' is on a detached HEAD" 'pass -Base explicitly'
    }
  }
  if ($baseBranch -eq $branch) { Fail 'self-merge' "refusing to merge '$branch' into itself" 'pass a different -Base' }

  $owner = $worktrees | Where-Object { $_.repoId -eq $repoId -and (Short-Branch ([string]$_.branch)) -eq $baseBranch } | Select-Object -First 1
  $mergePath = $null
  $tempPath = $null
  if ($owner) {
    $mergePath = ($owner.path -replace '/', '\')
    $st = Invoke-Git $mergePath @('status', '--porcelain')
    if ($st.code -ne 0) { Fail 'git-failed' ("cannot read status of base worktree '$mergePath': " + ($st.lines -join ' ')) 'check the base worktree' }
    # Untracked files (??) do not block a merge: git itself refuses to overwrite them.
    $dirty = @($st.lines | Where-Object { ([string]$_).Trim() -ne '' -and -not ([string]$_).StartsWith('??') })
    # Another agent's edits in the base only block when the task branch touches the same files.
    if ($dirty.Count -gt 0) {
      $touched = Invoke-Git $mergePath @('diff', '--name-only', ($baseBranch + '...' + $branch))
      $touchedSet = @{}
      foreach ($f in $touched.lines) { $touchedSet[([string]$f).Trim()] = $true }
      $dirty = @($dirty | Where-Object { $touchedSet.ContainsKey((([string]$_).Substring(3)).Trim().Trim('"')) })
    }
    if ($dirty.Count -gt 0) {
      Fail 'dirty-base-worktree' "base worktree '$mergePath' has uncommitted changes" 'commit, stash or discard these changes before merging into this base' @{ base = $baseBranch; worktree = $mergePath; dirty = @($dirty | ForEach-Object { ([string]$_).Trim() }) }
    }
  } else {
    $repoParent = Split-Path $repoPath -Parent
    $safeTask = ($Rec.task -replace '[^A-Za-z0-9_.-]', '_')
    $tempPath = Join-Path $repoParent ('.orca-merge-' + $safeTask + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    $add = Invoke-Git $repoPath @('worktree', 'add', $tempPath, $baseBranch)
    if ($add.code -ne 0) {
      Fail 'temp-worktree-failed' "cannot create a temporary worktree for '$baseBranch'" 'check that the base branch exists' @{ base = $baseBranch; worktree = $tempPath; git = ($add.lines -join "`n") }
    }
    $mergePath = $tempPath
  }

  $tip = $null
  try {
    $merge = Invoke-Git $mergePath @('merge', '--no-ff', '-m', "merge $branch into $baseBranch", $branch)
    if ($merge.code -ne 0) {
      Invoke-Git $mergePath @('merge', '--abort') | Out-Null
      Fail 'merge-failed' "merge of '$branch' into '$baseBranch' failed" 'resolve conflicts in the task branch and gate again' @{ base = $baseBranch; branch = $branch; worktree = $mergePath; git = ($merge.lines -join "`n") }
    }
    $anc = Invoke-Git $mergePath @('merge-base', '--is-ancestor', $branch, $baseBranch)
    if ($anc.code -ne 0) {
      Fail 'merge-not-landed' "'$branch' is not an ancestor of '$baseBranch' after the merge" 'inspect the base worktree' @{ base = $baseBranch; branch = $branch; worktree = $mergePath; git = ($anc.lines -join "`n") }
    }
    $rev = Invoke-Git $mergePath @('rev-parse', '--short', $baseBranch)
    if ($rev.code -ne 0) { Fail 'git-failed' ("cannot read tip of '$baseBranch': " + ($rev.lines -join ' ')) 'inspect the base worktree' }
    $tip = ([string]($rev.lines | Select-Object -First 1)).Trim()
  } finally {
    if ($tempPath) { Invoke-Git $repoPath @('worktree', 'remove', '--force', $tempPath) | Out-Null }
  }
  return [pscustomobject]@{
    merged            = $true
    baseBranch        = $baseBranch
    mergeHead         = $tip
    mergeWorktree     = $mergePath
    temporaryWorktree = [bool]$tempPath
  }
}

function Get-LiveChildren($State, $Rec) {
  $out = @()
  foreach ($ck in @(Get-Field $Rec 'children' @())) {
    $p = $State.tasks.PSObject.Properties[[string]$ck]
    if ($p -and $p.Value.status -ne 'closed') { $out += [string]$ck }
  }
  return $out
}

function Get-GateBrief {
  param($Rec, [string]$GateKind, [string]$ScopeText)
  $branch = Short-Branch $Rec.branch
  $baseRef = [string]$Rec.base
  $bc = Get-Field $Rec 'baseCommit' $null
  $head = Get-GitLine $Rec.path @('rev-parse', $branch)
  $range = "$baseRef...$branch"
  $lines = @()
  $lines += "Review task '$($Rec.key)' in the current worktree ($($Rec.path))."
  $lines += 'This is a READ-ONLY review: do not edit, create or delete any file and do not run git commands that change state.'
  $lines += 'Allowed shell: one command per call, no compound commands with ; or &&. Allowed: git diff, git log, git status, git show, git rev-parse.'
  $lines += ''
  $lines += "Branch under review: $branch"
  $lines += "Base branch: $baseRef"
  if ($bc) { $lines += "Base commit at task creation: $bc" }
  if ($head) { $lines += "Branch head: $head" }
  $lines += 'Exact diff to review:'
  $lines += "  git diff $range"
  $lines += "  git log --oneline $baseRef..$branch"
  $lines += 'If the diff is empty, say so and answer CHANGES REQUESTED with the reason.'
  $lines += ''
  $lines += 'Read the diff first. Open a file only when the diff alone is not enough to judge it.'
  $lines += 'Context budget: never read requirements.md, design.md or tasks.md in full — they are tens of kilobytes; read at most 60 lines around a requirement the task names.'
  if ($GateKind -eq 'deep') {
    $lines += ''
    $lines += "Focus only on: $ScopeText"
    $lines += 'Start with `git diff ' + $range + ' --stat`, then request the hunks of the scope only.'
    $lines += 'Stay under ~20k tokens of context: the scope names the files and hunks, nothing else needs opening.'
    $lines += 'If the full `git diff` above is longer than 300 lines, do not read it: use --stat and open only the hunks named in the scope.'
    $lines += 'Check backward compatibility of public contracts, money arithmetic and partial failure, idempotency, authorization boundaries, migrations and rollback, concurrency, and whether the tests really cover the change.'
    $lines += 'Answer with a findings checklist (file:line -> problem -> blocker or not). The last line must be exactly APPROVED or CHANGES REQUESTED.'
  } else {
    $lines += ''
    $lines += 'Review the diff against the spec: conformance, architecture, tests.'
    $lines += 'Report findings. The last line must be exactly APPROVED, CHANGES REQUESTED or NEEDS DEEP REVIEW.'
    $lines += 'Answer NEEDS DEEP REVIEW only for semantic risk (public API/DTO/events, DB schema or migrations, money, auth/permissions, concurrency/transactions, data deletion); then add a block starting with "DEEP SCOPE:" naming the exact files and hunks, before the last line.'
  }
  return [pscustomobject]@{ text = ($lines -join "`n"); range = $range; baseCommit = $bc; head = $head }
}

# ---------------------------------------------------------------- command implementations

function Show-Status {
  $wts = Get-Worktrees
  $terms = Get-Terminals
  if ($Repo) { $wts = @($wts | Where-Object { $_.path -like "*$Repo*" }) }
  $sessions = @()
  try { $sessions = Get-Sessions } catch { Add-Warning ('cost unavailable: ' + $_.Exception.Message) }
  $state = Get-State
  $byPath = @{}
  foreach ($p in @($state.tasks.PSObject.Properties)) { $byPath[(Normalize-Path $p.Value.path)] = $p.Value }
  $rows = @()
  foreach ($w in $wts) {
    $dir = Normalize-Path $w.path
    $tc = @($terms | Where-Object { (Normalize-Path $_.worktreePath) -eq $dir })
    $ss = @($sessions | Where-Object { (Normalize-Path $_.location.directory) -eq $dir })
    $cost = 0.0
    foreach ($s in $ss) { $cost += [double]$s.cost }
    $rec = $null
    if ($byPath.ContainsKey($dir)) { $rec = $byPath[$dir] }
    $rows += [pscustomobject]@{
      path      = $w.path
      branch    = $w.branch
      main      = $w.isMainWorktree
      terminals = $tc.Count
      sessions  = $ss.Count
      cost_rub  = [math]::Round($cost, 3)
      task      = $(if ($rec) { $rec.key } else { $null })
      parent    = $(if ($rec) { $rec.parent } else { $null })
      parentWorktreeId = (Get-Field $w 'parentWorktreeId' $null)
    }
  }
  Write-Output (ConvertTo-AsciiJson @($rows) 5)
}

function Show-Orphans {
  $state = Get-State
  $wts = Get-Worktrees
  $terms = Get-Terminals
  $repoId = $null
  if ($Repo) { try { $repoId = (Get-RepoInfo $Repo).id } catch { Add-Warning "cannot resolve repo '$Repo': $($_.Exception.Message)" } }
  $wtByPath = @{}
  foreach ($w in $wts) { $wtByPath[(Normalize-Path $w.path)] = $w }
  $recPaths = @{}
  $noWt = @(); $noRec = @(); $legacy = @(); $unTerm = @()
  foreach ($p in @($state.tasks.PSObject.Properties)) {
    $r = $p.Value
    if ($Repo -and $r.repo -ne $Repo) { continue }
    $np = Normalize-Path $r.path
    $recPaths[$np] = $true
    if ($r.status -eq 'closed' -or $r.status -eq 'creating') { continue }
    if (-not $wtByPath.ContainsKey($np)) {
      $noWt += [pscustomobject]@{ task = $r.key; path = $r.path; status = $r.status; reason = 'recorded task, worktree no longer exists in Orca' }
      continue
    }
    $known = @{}
    foreach ($h in @(Get-Field $r 'initialTerminals' @())) { $known[[string]$h] = $true }
    foreach ($d in @(Get-Dispatches $r)) { if ($d.terminal) { $known[[string]$d.terminal] = $true } }
    $inWt = @($terms | Where-Object { (Normalize-Path $_.worktreePath) -eq $np })
    $extra = @($inWt | Where-Object { -not $known.ContainsKey([string]$_.handle) } | ForEach-Object { [string]$_.handle })
    if ($extra.Count -gt 0) {
      $unTerm += [pscustomobject]@{ task = $r.key; path = $r.path; unrecordedTerminals = $extra }
    }
    if ((Get-Field $r 'migratedFrom' 0) -eq 1) {
      $merged = $null
      $br = Short-Branch $r.branch
      if ($br -and $r.base) {
        $g = Invoke-Git $r.path @('merge-base', '--is-ancestor', $br, [string]$r.base)
        if ($g.code -eq 0) { $merged = $true } elseif ($g.code -eq 1) { $merged = $false }
      }
      $wtObj = $wtByPath[$np]
      $parentOnWt = Get-Field $wtObj 'parentWorktreeId' $null
      $legacy += [pscustomobject]@{
        task = $r.key; path = $r.path; branch = $r.branch; base = $r.base; createdAt = (Get-Field $r 'createdAt' $null)
        dispatches = @(Get-Dispatches $r).Count; orchestrationTask = $false; branchContainedInBase = $merged
        worktreeIdleMinutes = $(if ($wtObj -and (Get-Field $wtObj 'lastActivityAt' $null)) { [int](([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() - [int64]$wtObj.lastActivityAt) / 60000) } else { $null })
        terminalsInWorktree = $inWt.Count; recordedTerminals = $known.Count; orcaParentWorktreeId = $parentOnWt
        reason = 'v1 record: no dispatch ids, no lineage, never closed'
      }
    }
  }
  foreach ($w in $wts) {
    if ($w.isMainWorktree) { continue }
    if ($repoId -and $w.repoId -ne $repoId) { continue }
    $np = Normalize-Path $w.path
    if ($recPaths.ContainsKey($np)) { continue }
    $cli = $false
    if ($w.PSObject.Properties.Name -contains 'cliProvenance' -and $w.cliProvenance) { $cli = $true }
    $noRec += [pscustomobject]@{ path = $w.path; branch = $w.branch; repoId = $w.repoId; createdByCli = $cli; parentWorktreeId = (Get-Field $w 'parentWorktreeId' $null) }
  }
  $out = [ordered]@{
    recordsWithoutWorktree = @($noWt)
    worktreesWithoutRecord = @($noRec)
    legacyRecords          = @($legacy)
    unrecordedTerminals    = @($unTerm)
    note                   = 'report only: nothing is deleted automatically'
  }
  Write-Json $out 7
}

function Show-Tree {
  $state = Get-State
  $terms = @()
  try { $terms = Get-Terminals } catch { }
  $alive = @{}
  foreach ($t in $terms) { $alive[[string]$t.handle] = $true }
  $rows = @()
  $roots = @()
  foreach ($p in @($state.tasks.PSObject.Properties)) {
    $r = $p.Value
    if ($Repo -and $r.repo -ne $Repo) { continue }
    if (-not $All -and $r.status -eq 'closed') { continue }
    $d = Get-DispatchById $r ''
    $dInfo = $null
    if ($d) {
      $ts = 'gone'
      if ($alive.ContainsKey([string]$d.terminal)) { $ts = 'running' }
      $live = Get-DispatchLive $d $ts
      $dInfo = [pscustomobject]@{ id = $d.id; role = (Get-Field $d 'role' 'work'); status = $live.status; exitCode = $live.exitCode; reason = $live.reason; terminal = $d.terminal; startedAt = $d.startedAt; finishedAt = (Get-Field $d 'finishedAt' $null) }
    }
    $g = Get-Field $r 'lastGate' $null
    $rows += [pscustomobject]@{
      key = $r.key; task = $r.task; repo = $r.repo; status = $r.status
      parent = $r.parent; children = @(Get-Field $r 'children' @())
      runtime = (Get-Field $r 'runtime' $null); agent = (Get-Field $r 'agent' $null)
      branch = $r.branch; base = $r.base; baseCommit = (Get-Field $r 'baseCommit' $null)
      dispatches = @(Get-Dispatches $r).Count; lastDispatch = $dInfo
      lastGateVerdict = $(if ($g) { $g.verdict } else { $null }); approvedAt = (Get-Field $r 'approvedAt' $null)
      merged = [bool](Get-Field $r 'merged' $false); taskId = (Get-Field $r 'taskId' $null)
    }
    if (-not $r.parent) { $roots += [string]$r.key }
  }
  Write-Json ([ordered]@{ count = $rows.Count; roots = @($roots); tasks = @($rows) }) 7
}

function Invoke-NewTask {
  if ((-not $Repo -and -not $Parent) -or -not $Task) { Fail 'bad-args' 'new-task requires -Task and -Repo (or -Parent)' 'orca-orch.ps1 new-task -Repo <repo> -Task <name> [-Parent <task>] [-Base <branch>]' }
  Assert-Name $Task 'task name'
  $state = Get-State
  $parentRec = $null
  $repoName = $Repo
  if ($Parent) {
    $parentRec = Get-OpenTask $state $Parent $Repo
    if (-not $repoName) { $repoName = $parentRec.repo }
    if ($parentRec.repo -ne $repoName) { Fail 'repo-mismatch' "parent '$($parentRec.key)' belongs to repo '$($parentRec.repo)', not '$repoName'" 'a child must live in the same repo as its parent' }
    if (-not (Test-Path -LiteralPath $parentRec.path)) { Fail 'worktree-missing' "parent worktree is gone: $($parentRec.path)" 'the parent cannot be nested under' }
  }
  $key = "$repoName/$Task"
  $repoInfo = Get-RepoInfo $repoName
  $repoId = [string]$repoInfo.id
  $repoPath = ([string]$repoInfo.path -replace '/', '\')

  if ($script:BaseGiven -and $Base) { $baseRef = $Base }
  elseif ($parentRec) { $baseRef = Short-Branch $parentRec.branch }
  else { $baseRef = $Base }
  $commitDir = $repoPath
  if ($parentRec) { $commitDir = $parentRec.path }
  $baseCommit = Get-GitLine $commitDir @('rev-parse', '--verify', ($baseRef + '^{commit}'))
  if (-not $baseCommit) { Add-Warning "could not resolve base '$baseRef' to a commit in $commitDir" }

  $depKeys = @()
  if ($Deps) {
    foreach ($dn in ($Deps -split '[,;\s]+' | Where-Object { $_ })) {
      $dr = Find-Task $state $dn $repoName
      $depKeys += [string]$dr.key
    }
  }

  $wtId = $null
  # Reserve the key first so a concurrent new-task for the same repo+task fails instead of racing.
  Update-State {
    param($s)
    $existing = $s.tasks.PSObject.Properties[$key]
    if ($existing) {
      $old = $existing.Value
      $stale = $false
      if ($old.status -eq 'creating') {
        $age = (Get-Date).ToUniversalTime() - (ConvertTo-UtcDate $old.createdAt)
        if ($age.TotalMinutes -gt 5) { $stale = $true }
      }
      if ($old.status -ne 'closed' -and -not $stale) {
        Fail 'task-exists' "task '$key' already exists (status $($old.status))" 'close it first, or pick another -Task name'
      }
      Set-Field $s 'archive' (@($s.archive) + $old)
      $s.tasks.PSObject.Properties.Remove($key)
    }
    $placeholder = [pscustomobject]@{ key = $key; task = $Task; repo = $repoName; status = 'creating'; createdAt = (Get-NowIso); dispatches = @(); children = @() }
    $s.tasks | Add-Member -NotePropertyName $key -NotePropertyValue $placeholder
  }

  $created = $false
  try {
    $cargs = @('worktree', 'create', '--name', $Task, '--repo', "name:$repoName", '--base-branch', $baseRef)
    if ($parentRec) { $cargs += @('--parent-worktree', ('id:' + $parentRec.worktreeId)) }
    $cargs += '--json'
    $r = Invoke-Orca $cargs
    $created = $true
    $w = $r.result.worktree
    $wtId = $w.id
    # Every fresh worktree is pre-trusted for Kiro: the prompt is the only interactive
    # step left in a headless dispatch, and it would block the very first start.
    Set-KiroWorkspaceTrust ([string]$w.path) | Out-Null
    if ($parentRec -and (Get-Field $w 'parentWorktreeId' $null) -ne $parentRec.worktreeId) {
      Add-Warning ("orca recorded parentWorktreeId=" + (Get-Field $w 'parentWorktreeId' 'null') + ", expected " + $parentRec.worktreeId)
    }
    $initial = @()
    try {
      $np = Normalize-Path $w.path
      $initial = @(Get-Terminals | Where-Object { (Normalize-Path $_.worktreePath) -eq $np } | ForEach-Object { [string]$_.handle })
    } catch { }
    $rec = [pscustomobject]@{
      key = $key; task = $Task; repo = $repoName; repoId = $repoId
      base = $baseRef; baseCommit = $baseCommit
      path = $w.path; branch = $w.branch; worktreeId = $w.id
      parent = $(if ($parentRec) { [string]$parentRec.key } else { $null })
      children = @(); deps = @($depKeys)
      taskId = $null; runId = $null
      spec = $(if ($Spec) { $Spec } else { $null }); taskNum = $(if ($TaskNum) { $TaskNum } else { $null })
      status = 'created'
      terminal = $null; dispatch = $null
      initialTerminals = @($initial)
      dispatches = @()
      lastGate = $null; approvedAt = $null; merged = $false
      createdAt = (Get-NowIso)
    }
    $pk = $null
    if ($parentRec) { $pk = [string]$parentRec.key }
    Update-State {
      param($s)
      $s.tasks.PSObject.Properties.Remove($key)
      $s.tasks | Add-Member -NotePropertyName $key -NotePropertyValue $rec
      if ($pk) {
        $pp = $s.tasks.PSObject.Properties[$pk]
        if ($pp) { Add-ToList $pp.Value 'children' $key }
      }
    }
  } catch {
    if (-not $created) {
      Update-State { param($s) if ($s.tasks.PSObject.Properties[$key] -and $s.tasks.PSObject.Properties[$key].Value.status -eq 'creating') { $s.tasks.PSObject.Properties.Remove($key) } }
    }
    throw
  }
  Register-Orchestration $key
  $final = (Get-State).tasks.PSObject.Properties[$key].Value
  Write-Json $final 8
}

function Invoke-Start {
  if (-not $Task -or -not $Agent) { Fail 'bad-args' 'start requires -Task and -Agent' 'orca-orch.ps1 start -Task <t> -Agent <a> -Brief <text|@file>' }
  $state = Get-State
  $rec = Get-OpenTask $state $Task $Repo
  $briefText = Resolve-Text $Brief
  if ([string]::IsNullOrWhiteSpace($briefText)) { Fail 'bad-args' 'start requires -Brief (text or @file)' 'pass -Brief "text" or -Brief @path\to\brief.md' }

  # Test policy is resolved before anything is created, so -DryRun can show it and a
  # contradiction is caught while it is still free to fix.
  if ($Mode) {
    $modeLower = $Mode.ToLower()
    if ($modeLower -ne 'experiment' -and $modeLower -ne 'stabilize') {
      Fail 'bad-mode' ("unknown mode '{0}'" -f $Mode) 'use experiment or stabilize'
    }
  }
  $specMode = Get-ModeFromSpec $rec $Spec
  $resolved = Resolve-Mode $rec $Spec
  $modeName = [string]$resolved.value
  if ($modeName -and $modeName -ne 'experiment' -and $modeName -ne 'stabilize') {
    Fail 'bad-mode' ("unknown mode '{0}'" -f $modeName) 'use experiment or stabilize'
  }
  if (-not $modeName) {
    Add-Warning ("no test mode for '{0}': pass -Mode experiment|stabilize, add 'Mode:' to the spec, or create <project>/.orca/mode - the test policy is undefined for this dispatch" -f $rec.key)
  }
  if ($Mode -and $specMode -and ($Mode.ToLower() -ne $specMode)) {
    Add-Warning ("-Mode {0} contradicts Mode: {1} in the spec for '{2}' - the parameter wins" -f $Mode, $specMode, $rec.key)
  }
  # Money attribution needs the model: the window alone can swallow a concurrent task's
  # spend. A warning, not a failure, so existing dispatches keep working.
  if ($Runtime -eq 'opencode' -and -not $Model) {
    Add-Warning ("no -Model for an opencode dispatch of '{0}': the cost window cannot be filtered by model, so another task's spend inside the same window may be charged here" -f $rec.key)
  }
  if ($Launcher -ne 'terminal' -and $Launcher -ne 'worker' -and $Launcher -ne 'auto') {
    Fail 'bad-launcher' ("unknown launcher '{0}'" -f $Launcher) 'use -Launcher auto, terminal or worker'
  }
  if ($Launcher -eq 'worker' -and $Runtime -ne 'opencode') {
    Add-Warning ("-Launcher worker is only wired for opencode; '{0}' runs on the terminal launcher" -f $rec.key)
  }
  # A spec item that is already ticked means its acceptance is in the base branch: a
  # dispatch would redo merged work and pay for a gate round. Measured on dd-13-2:
  # two gate rejections spent on a branch whose spec item had been closed by c998ac6.
  $specPathEarly = $Spec
  if (-not $specPathEarly) { $specPathEarly = Get-Field $rec 'spec' $null }
  $numEarly = $TaskNum
  if (-not $numEarly) { $numEarly = Get-Field $rec 'taskNum' $null }
  $specMarker = ''
  if ($specPathEarly -and $numEarly -and (Test-Path -LiteralPath $specPathEarly)) {
    try {
      $sf = Read-SpecFile $specPathEarly
      $tasks = Get-SpecTasks $sf.text
      if ($tasks.ContainsKey([string]$numEarly)) { $specMarker = ([string]$tasks[[string]$numEarly].marker).Trim() }
    } catch { }
    if ($specMarker -eq 'x' -and -not $Force) {
      Fail 'spec-item-done' ("spec item {0} of {1} is already marked done: its acceptance is in the base branch, and this dispatch would redo merged work" -f $numEarly, $specPathEarly) 'check tasks.md before dispatch, or pass -Force when the item is genuinely reopened'
    }
  }

  if ($DryRun) {
    Write-Json ([ordered]@{
        task = $rec.task; key = $rec.key; mode = $modeName; modeSource = $resolved.source
        specMode = $specMode; specStatus = $specMarker; briefChars = $briefText.Length; modeBlock = (Get-ModeBlock $modeName)
      }) 5
    return
  }
  Assert-WorktreeFresh $rec
  # Kiro's first-run trust prompt is the only thing standing between worker-start and a
  # headless Kiro dispatch, so the trust file is written before anything is launched.
  if ($Runtime -eq 'kiro') { Set-KiroWorkspaceTrust ([string]$rec.path) | Out-Null }
  $effortLevel = $Effort
  if (-not $effortLevel -and $Runtime -eq 'kiro') {
    $effortLevel = 'low'
    if ($Agent -eq 'ui-polisher') { $effortLevel = 'medium' }
  }
  $priorCredits = 0.0
  foreach ($pd in @(Get-Dispatches $rec)) { if ($pd.credits) { $priorCredits += [double]$pd.credits } }
  $cap = $MaxCredits
  if ($cap -le 0) { $cap = [int](Get-Field $rec 'maxCredits' 0) }
  if ($cap -le 0 -and $Runtime -eq 'kiro') { $cap = 15 }
  if ($cap -gt 0 -and $priorCredits -ge $cap -and -not $Force) {
    Fail 'credit-cap' ("task '" + $rec.key + "' already spent " + [math]::Round($priorCredits, 2) + " credits (cap " + $cap + ")") 'split the task, raise -MaxCredits, or pass -Force after reviewing the spend' @{ creditsTotal = [math]::Round($priorCredits, 4); creditCap = $cap }
  }
  if (-not $Force) {
    foreach ($dk in @(Get-Field $rec 'deps' @())) {
      $dp = $state.tasks.PSObject.Properties[[string]$dk]
      if ($dp -and -not ($dp.Value.status -eq 'closed' -and $dp.Value.merged)) {
        Fail 'deps-unmet' "dependency '$dk' is not merged and closed yet" 'merge and close the dependency first (or -Force)' @{ dependency = $dk }
      }
    }
  }
  if (-not $rec.taskId -and -not (Get-Field $rec 'migratedFrom' $null)) {
    # new-task could not register the task in Orca (no sender, run not bound...): retry now.
    Register-Orchestration $rec.key
    $rec = (Get-State).tasks.PSObject.Properties[$rec.key].Value
  }
  $effLauncher = $Launcher
  if ($effLauncher -eq 'auto') { if ($Runtime -eq 'opencode') { $effLauncher = 'worker' } else { $effLauncher = 'terminal' } }
  if ($effLauncher -eq 'worker' -and $Continue) { Add-Warning '-Continue is a terminal concept; a worker follow-up uses `orchestration send` to the same dispatch. Falling back to the terminal launcher.'; $effLauncher = 'terminal' }
  $disp = New-Dispatch $rec $Agent $briefText $Model ([bool]$Continue) $Runtime 'work' $effortLevel $modeName $effLauncher
  if ($Continue -and -not $disp.continuationOf) { Add-Warning '-Continue given but the task has no previous dispatch' }
  Add-DispatchToRecord $rec.key $disp
  $upd = @{}
  if ($modeName) { $upd.mode = $modeName }
  if ($specMarker) { $upd.specStatusAtDispatch = $specMarker }
  $orcaDispatchId = $null
  if ($Spec) { $upd.spec = $Spec }
  if ($TaskNum) { $upd.taskNum = $TaskNum }
  if ($cap -gt 0) { $upd.maxCredits = $cap }
  # Bind the terminal to Orca WITHOUT --inject: nothing is typed into the terminal. Orca accepts one
  # active dispatch per task, so every dispatch gets its own sub-task under the record's task.
  # A worker dispatch is already created and bound by worker-start, so this block is terminal-only.
  if ($rec.taskId -and $rec.runId -and (Get-Field $disp 'launcher' 'terminal') -ne 'worker') {
    $seq = @(Get-Dispatches $rec).Count + 1
    $subSpec = ("orca-orch dispatch " + $disp.id + " (" + $Runtime + "/" + $Agent + ") for " + $rec.key) -replace '"', "'"
    $tt = Invoke-Orch $rec @('task-create', '--spec', $subSpec, '--task-title', ($rec.key + ' #' + $seq + ' ' + $Agent), '--parent', [string]$rec.taskId, '--run', [string]$rec.runId)
    if ($tt) {
      $orcaTaskId = [string]$tt.result.taskId
      $r = Invoke-Orch $rec @('dispatch', '--task', $orcaTaskId, '--to', [string]$disp.terminal, '--run', [string]$rec.runId)
      if ($r -and $r.result.dispatch.id) {
        $orcaDispatchId = [string]$r.result.dispatch.id
        Update-DispatchRecord $rec.key $disp.id @{ orcaDispatchId = $orcaDispatchId; orcaTaskId = $orcaTaskId }
        $upd.dispatch = $orcaDispatchId
        if ($r.result.PSObject.Properties.Name -contains 'injected' -and $r.result.injected) {
          Add-Warning 'orca reported injected=true for a dispatch bound without --inject: check the terminal'
        }
      } else {
        Update-DispatchRecord $rec.key $disp.id @{ orcaTaskId = $orcaTaskId }
      }
    }
  }  if ($upd.Count -gt 0) { Update-Record $rec.key $upd }
  $specPath = $Spec; $numVal = $TaskNum
  if (-not $specPath) { $specPath = Get-Field $rec 'spec' $null }
  if (-not $numVal) { $numVal = Get-Field $rec 'taskNum' $null }
  $marked = $null
  if ($specPath -and $numVal) { $marked = Set-TaskStatus $specPath $numVal 'started' }
  Write-Json ([ordered]@{
      task = $rec.task; key = $rec.key; terminal = $disp.terminal; agent = $Agent; runtime = $Runtime; marked = $marked
      mode = $modeName; modeSource = $resolved.source
      dispatchId = $disp.id; orcaDispatchId = $(if ($orcaDispatchId) { $orcaDispatchId } else { (Get-Field $disp 'orcaDispatchId' $null) })
      continuationOf = $disp.continuationOf; agentProfile = $disp.agentProfile; effort = $effortLevel; creditsTotal = [math]::Round($priorCredits, 4); creditCap = $cap
    }) 5
}

function Invoke-Wait {
  if (-not $Task) { Fail 'bad-args' 'wait requires -Task' 'orca-orch.ps1 wait -Task <t>' }
  if ($For -ne 'exit' -and $For -ne 'tui-idle') { Fail 'bad-args' "-For must be exit or tui-idle, got '$For'" 'use -For exit or -For tui-idle' }
  $state = Get-State
  $rec = Find-Task $state $Task $Repo
  $d = Get-DispatchById $rec $Dispatch
  if (-not $d) { Fail 'no-dispatch' "task '$($rec.key)' has no dispatch yet" 'run start first' }
  $w = Wait-Dispatch $rec $d $Until $TimeoutMs $StableSeconds $false 200
  $settled = ($w.status -eq 'exited' -or $w.status -eq 'crashed')
  if ($settled) { Sync-DispatchResult $rec $d ([pscustomobject]@{ status = $w.status; exitCode = $w.exitCode }) $w.text | Out-Null }
  $orch = $null
  $oid = Get-Field $d 'orcaDispatchId' $null
  if ($oid) {
    $ws = Invoke-Orch $rec @('worker-show', '--dispatch', [string]$oid) -NoFrom
    if ($ws) { $orch = [pscustomobject]@{ state = $ws.result.state; stage = $ws.result.stage; liveness = $ws.result.liveness } }
  }
  Write-Json ([ordered]@{
      task = $rec.task; key = $rec.key; terminal = $d.terminal; dispatchId = $d.id
      status = $w.status; settled = $settled; exitCode = $w.exitCode; reason = $w.reason
      marker = $Until; matched = $w.matched; quiet = $w.quiet; elapsedMs = $w.elapsedMs
      orchestration = $orch
      tail = (Get-TailText $w.text 8)
    }) 5
}

function Invoke-Read {
  if (-not $Task) { Fail 'bad-args' 'read requires -Task' 'orca-orch.ps1 read -Task <t>' }
  $state = Get-State
  $rec = Find-Task $state $Task $Repo
  $d = Get-DispatchById $rec $Dispatch
  if (-not $d) { Fail 'no-dispatch' "task '$($rec.key)' has no dispatch yet" 'run start first' }
  $t = Read-Terminal ([string]$d.terminal) $Limit
  $text = $t.text
  if ($t.status -eq 'gone' -or ($t.status -eq 'exited' -and -not $text)) {
    $oid = Get-Field $d 'orcaDispatchId' $null
    if ($oid) {
      $wr = Invoke-Orch $rec @('worker-read', '--dispatch', [string]$oid, '--limit', "$Limit") -NoFrom
      if ($wr -and $wr.result.terminal -and $wr.result.terminal.tail) { $text = Remove-Ansi (@($wr.result.terminal.tail) -join "`n") }
    }
  }
  $live = Get-DispatchLive $d $t.status
  $credits = Get-Field $d 'credits' $null
  $conf = [string](Get-Field $d 'creditsConfidence' 'unknown')
  $src = Get-Field $d 'creditsSource' $null
  if ((Get-Field $d 'runtime' '') -eq 'kiro') {
    if ($live.status -eq 'exited' -or $live.status -eq 'crashed') {
      $fields = Sync-DispatchResult $rec $d $live $text
      if ($fields.ContainsKey('credits')) { $credits = $fields.credits; $conf = $fields.creditsConfidence; $src = $fields.creditsSource }
    }
  } else {
    $credits = $null
    $conf = 'not-applicable'
  }
  $gateRecorded = $false
  $gInfo = Get-Field $d 'gate' $null
  $lg = Get-Field $rec 'lastGate' $null
  if ($gInfo -and ($live.status -eq 'exited' -or $live.status -eq 'crashed') -and (Get-VerdictFromText $text) -and (-not $lg -or $lg.dispatchId -ne $d.id)) {
    # A gate that timed out earlier has finished since: record its verdict now.
    Save-GateResult $rec.key $gInfo (Get-VerdictFromText $text) (Get-DeepScopeText $text) $d.id $text | Out-Null
    $gateRecorded = $true
  }
  $qFile = Join-Path ($rec.path -replace '/', '\') '.orca\QUESTIONS.md'
  $questions = $null
  if (Test-Path -LiteralPath $qFile) { $questions = [IO.File]::ReadAllText($qFile, [Text.Encoding]::UTF8) }
  $fresh = (Get-State).tasks.PSObject.Properties[$rec.key].Value
  $creditsTotal = 0.0
  foreach ($pd in @(Get-Dispatches $fresh)) { if ($pd.credits) { $creditsTotal += [double]$pd.credits } }
  $creditCap = [int](Get-Field $fresh 'maxCredits' 0)
  $overCap = ($creditCap -gt 0 -and $creditsTotal -ge $creditCap)
  Write-Json ([ordered]@{
      task = $rec.task; key = $rec.key; dispatchId = $d.id; terminal = $d.terminal
      status = $live.status; exitCode = $live.exitCode
      verdict = (Get-VerdictFromText $text)
      blockers = $(if ($lg) { $lg.blockers } else { $null })
      deepScope = ($text -match 'DEEP SCOPE:')
      deepScopeText = (Get-DeepScopeText $text)
      credits = $credits; creditsConfidence = $conf; creditsSource = $src; creditsTotal = [math]::Round($creditsTotal, 4); creditCap = $creditCap; overCap = $overCap
      gateRecorded = $gateRecorded
      questions = $questions
      tail = (Get-TailText $text 25)
    }) 5
}

function Get-BlockersText([string]$Text) {
  # The gate's verdict alone cannot break a loop: the next brief has to quote the blocker
  # verbatim. Terminals are closed after a gate, so the text is captured here or lost.
  if (-not $Text) { return '' }
  $plain = Remove-Ansi $Text
  $m = [regex]::Match($plain, '(?s)##\s*Blockers\s*(.*?)(?=\r?\n##\s|\z)')
  $t = if ($m.Success) { $m.Groups[1].Value.Trim() } else { (Get-TailText $plain 30) }
  if ($t.Length -gt 1500) { $t = $t.Substring(0, 1500) + ' ...' }
  return $t
}

function Save-GateResult {
  param([string]$Key, $GateInfo, [string]$GateVerdict, $DeepScope, [string]$DispatchId, [string]$Text = '')
  $now = Get-NowIso
  $gate = [pscustomobject]@{
    kind = $GateInfo.kind; verdict = $GateVerdict; dispatchId = $DispatchId; at = $now
    range = $GateInfo.range; base = $GateInfo.base; baseCommit = $GateInfo.baseCommit; headAtReview = $GateInfo.head
    scope = $GateInfo.scope; deepScope = $DeepScope; agent = $GateInfo.agent; runtime = $GateInfo.runtime
    blockers = (Get-BlockersText $Text)
  }
  $approved = $null
  if ($GateVerdict -eq 'APPROVED') { $approved = $now }
  Update-State {
    param($s)
    $p = $s.tasks.PSObject.Properties[$Key]
    if ($p) {
      Set-Field $p.Value 'lastGate' $gate
      Set-Field $p.Value 'approvedAt' $approved
      Set-Field $p.Value 'deepScope' $DeepScope
      Set-Field $p.Value 'gates' (@(Get-List (Get-Field $p.Value 'gates' @())) + $gate)
    }
  }
  return $gate
}

function Invoke-Gate {
  if (-not $Task -or -not $Kind) { Fail 'bad-args' 'gate requires -Task and -Kind routine|deep' 'orca-orch.ps1 gate -Task <t> -Kind routine|deep' }
  if ($Kind -ne 'routine' -and $Kind -ne 'deep') { Fail 'bad-args' "-Kind must be routine or deep, got '$Kind'" 'use -Kind routine or -Kind deep' }
  $state = Get-State
  $rec = Get-OpenTask $state $Task $Repo
  if (-not (Test-Path -LiteralPath $rec.path)) { Fail 'worktree-missing' "worktree is gone: $($rec.path)" 'nothing to review' }
  $gateRuntime = $Runtime
  if (-not $gateRuntime) { $gateRuntime = 'opencode' }
  $gateModel = $Model
  $scopeText = ''
  if ($Kind -eq 'deep') {
    if ([string]::IsNullOrWhiteSpace($Scope)) { Fail 'bad-args' 'gate -Kind deep requires -Scope (files/hunks or @file)' 'pass -Scope "<files and hunks>" or -Scope @file' }
    $scopeText = Resolve-Text $Scope
  }
  $gateAgent = $Agent
  if (-not $gateAgent) { if ($Kind -eq 'deep') { $gateAgent = 'reviewer-deep' } else { $gateAgent = 'reviewer' } }
  if ($gateRuntime -eq 'opencode' -and -not $gateModel) {
    Add-Warning ("no -Model for the {0} gate of '{1}': the cost window cannot be filtered by model" -f $Kind, $rec.key)
  }
  if ($Kind -eq 'deep' -and $gateRuntime -eq 'kiro' -and -not $gateModel) { $gateModel = 'claude-sonnet-5.5' }
  $gateEffort = $Effort
  if (-not $gateEffort -and $gateRuntime -eq 'kiro') { $gateEffort = 'medium' }
  $gb = Get-GateBrief $rec $Kind $scopeText
  $disp = New-Dispatch $rec $gateAgent $gb.text $gateModel $false $gateRuntime "gate:$Kind" $gateEffort
  $gateInfo = [pscustomobject]@{ kind = $Kind; range = $gb.range; base = [string]$rec.base; baseCommit = $gb.baseCommit; head = $gb.head; scope = $scopeText; agent = $gateAgent; runtime = $gateRuntime }
  $disp | Add-Member -NotePropertyName gate -NotePropertyValue $gateInfo
  Add-DispatchToRecord $rec.key $disp
  $w = Wait-Dispatch $rec $disp '' $TimeoutMs $StableSeconds $true 400
  $text = $w.text
  $gv = Get-VerdictFromText $text
  $scopeOut = Get-DeepScopeText $text
  $outStatus = $w.status
  $closed = $false
  if ($w.status -eq 'exited' -or $w.status -eq 'crashed' -or $gv) {
    $liveObj = [pscustomobject]@{ status = $w.status; exitCode = $w.exitCode }
    if ($w.status -eq 'running') { $liveObj.status = 'exited' }
    Sync-DispatchResult $rec $disp $liveObj $text | Out-Null
    $closed = Close-TerminalSafe ([string]$disp.terminal)
    Update-DispatchRecord $rec.key $disp.id @{ terminalClosed = $closed }
  }
  $savedGate = $null
  if ($gv) {
    $savedGate = Save-GateResult $rec.key $gateInfo $gv $scopeOut $disp.id $text
    $outStatus = 'verdict'
  }
  $out = [ordered]@{
    ok = [bool]$gv
    task = $rec.task; key = $rec.key; kind = $Kind
    status = $outStatus; verdict = $gv; approvedAt = $(if ($gv -eq 'APPROVED' -and $savedGate) { $savedGate.at } else { $null })
    dispatchId = $disp.id; terminal = $disp.terminal; terminalClosed = $closed
    range = $gb.range; baseCommit = $gb.baseCommit; headAtReview = $gb.head
    deepScopePresent = [bool]$scopeOut; deepScope = $scopeOut
    exitCode = $w.exitCode; agentProfile = $disp.agentProfile; effort = $gateEffort
    tail = (Get-TailText $text 80)
  }
  if (-not $gv) {
    $out.code = 'gate-no-verdict'
    $out.error = "gate produced no verdict (status: $($w.status))"
    if ($w.status -eq 'timeout') { $out.hint = "reviewer still running: terminal $($disp.terminal) is kept open; run: wait -Task $($rec.task) -Dispatch $($disp.id) , then read, or close" }
    else { $out.hint = 'reviewer ended without a verdict line; read the tail and rerun the gate' }
    Write-Json $out 5
    exit 1
  }
  Write-Json $out 5
}

function Invoke-Close {
  if (-not $Task) { Fail 'bad-args' 'close requires -Task' 'orca-orch.ps1 close -Task <t> [-Merge]' }
  $state = Get-State
  $rec = Find-Task $state $Task $Repo
  if ($rec.status -eq 'closed') { Fail 'task-closed' "task '$($rec.key)' is already closed" 'nothing to do' }
  $result = [ordered]@{ task = $rec.task; key = $rec.key; merged = $false; released = $false; terminalClosed = $false; worktreeRemoved = $false }

  $live = @(Get-LiveChildren $state $rec)
  if ($live.Count -gt 0) {
    if (-not $Force) {
      Fail 'has-live-children' "task '$($rec.key)' still has live children" 'close or merge the children first, or pass -Force to skip this check' @{ children = $live }
    }
    $result.skippedChildren = $live
    Add-Warning ("-Force: closing '$($rec.key)' although children are still live: " + ($live -join ', '))
  }

  $approval = $null
  $alreadyMerged = [bool](Get-Field $rec 'merged' $false)
  if ($Merge -and -not $alreadyMerged) {
    $approval = Test-ApprovalForMerge $rec $Verdict
    # -Base wins when the caller passed it; a child merges into its parent's branch; otherwise the branch
    # the main worktree actually has checked out.
    $baseArg = ''
    if ($script:BaseGiven) { $baseArg = $Base }
    elseif ($rec.parent) { $baseArg = [string]$rec.base }
    $m = Invoke-BaseMerge $rec $baseArg
    $result.merged = $m.merged
    $result.base = $m.baseBranch
    $result.mergeHead = $m.mergeHead
    $result.mergeWorktree = $m.mergeWorktree
    $result.temporaryWorktree = $m.temporaryWorktree
    $result.approval = $approval
    Update-Record $rec.key @{ merged = $true; mergedAt = (Get-NowIso); mergeHead = $m.mergeHead; mergeBase = $m.baseBranch; approval = $approval }
  } elseif ($Merge -and $alreadyMerged) {
    $result.merged = $true
    $result.base = Get-Field $rec 'mergeBase' $null
    $result.mergeHead = Get-Field $rec 'mergeHead' $null
    Add-Warning 'task was already merged by an earlier close; merge skipped'
  } else {
    # Merged outside this script? Then [x] is still honest.
    $br = Short-Branch $rec.branch
    $bc0 = Get-Field $rec 'baseCommit' ''
    if ($bc0 -and (Test-Path -LiteralPath $rec.path)) {
      $anc = Invoke-Git $rec.path @('merge-base', '--is-ancestor', $br, [string]$rec.base)
      if ($anc.code -eq 0 -and (Get-GitLine $rec.path @('rev-parse', $br)) -ne $bc0) {
        $alreadyMerged = $true
        $result.mergedExternally = $true
      }
    }
  }

  $fresh = (Get-State).tasks.PSObject.Properties[$rec.key].Value
  $statusText = 'completed'
  if (-not ($result.merged -or $alreadyMerged)) { $statusText = 'failed' }
  $result.released = [bool](Complete-Orchestration $fresh $statusText $(if ($statusText -eq 'failed') { 'cancelled: closed without merge' } else { 'merged' }))

  # Close EVERY terminal: dispatches, the terminal Orca opened with the worktree, and strays in the worktree.
  $handles = @()
  foreach ($d in @(Get-Dispatches $fresh)) { if ($d.terminal) { $handles += [string]$d.terminal } }
  foreach ($h in @(Get-Field $fresh 'initialTerminals' @())) { if ($h) { $handles += [string]$h } }
  try {
    $np = Normalize-Path $fresh.path
    foreach ($t in @(Get-Terminals | Where-Object { (Normalize-Path $_.worktreePath) -eq $np })) { $handles += [string]$t.handle }
  } catch { }
  $handles = @($handles | Select-Object -Unique)
  $closedList = @(); $failedList = @()
  foreach ($h in $handles) { if (Close-TerminalSafe $h) { $closedList += $h } else { $failedList += $h } }
  $result.terminalsClosed = $closedList
  if ($failedList.Count -gt 0) { $result.terminalsFailed = $failedList }
  $result.terminalClosed = ($handles.Count -gt 0 -and $failedList.Count -eq 0)

  # Persist the cost before anything is evicted. Sessions outlive the worktree for a
  # while, but the 200-session window eventually drops them, and the ledger has to show
  # per-task tokens and rubles long after the branch is gone.
  try {
    $price = Price-Dispatches $fresh
    $b = Get-TaskBudget $fresh (Get-Sessions)
    $snapshot = [ordered]@{
      sessions = $b.sessions; costRub = $price.costRub; costReported = $price.priced; costUnknown = $price.unknown; costUnfiltered = $price.unfiltered
      pricingSource = 'plusvibe-window'
      sessionCostRub = $b.cost_rub; sessionCostReported = $b.cost_reported
      tokensIn = $b.input; tokensOut = $b.output; cacheRead = $b.cache_read
      credits = $b.credits; at = (Get-NowIso)
    }
    Update-Record $fresh.key @{ budget = $snapshot }
    $result.budget = $snapshot
  } catch {
    Add-Warning ('budget capture skipped: ' + $_.Exception.Message)
  }

  $result.locationEvicted = Evict-Location $fresh.path

  $removed = $false
  for ($i = 1; $i -le 5; $i++) {
    Start-Sleep -Seconds 2
    try {
      Invoke-Orca @('worktree', 'rm', '--worktree', ('id:' + $fresh.worktreeId), '--force', '--json') | Out-Null
      $removed = $true
      break
    } catch {
      $result.worktreeError = $_.Exception.Message
      $np2 = Normalize-Path $fresh.path
      $still = @(Get-Worktrees | Where-Object { (Normalize-Path $_.path) -eq $np2 })
      if ($still.Count -eq 0) { $removed = $true; break }
    }
  }
  $result.worktreeRemoved = $removed

  if (-not $removed) {
    Update-Record $fresh.key @{ status = 'closing'; closeError = [string]$result.worktreeError }
    $result.ok = $false
    $result.code = 'worktree-not-removed'
    $result.error = "worktree of '$($fresh.key)' could not be removed: $($result.worktreeError)"
    $result.hint = 'the record is kept (status closing); fix the cause and run close again - merge is not repeated'
    Write-Json $result 6
    exit 1
  }

  $specPath = $Spec; $numVal = $TaskNum
  if (-not $specPath) { $specPath = Get-Field $fresh 'spec' $null }
  if (-not $numVal) { $numVal = Get-Field $fresh 'taskNum' $null }
  if ($specPath -and $numVal) {
    if ($result.merged -or $alreadyMerged) { $result.marked = Set-TaskStatus $specPath $numVal 'done' }
    else {
      $result.marked = $null
      $result.markSkipped = 'branch was not merged: [x] is set only after merge and worktree removal'
    }
  }
  Update-Record $fresh.key @{ status = 'closed'; closedAt = (Get-NowIso); worktreeRemoved = $true }
  Write-Json $result 6
}

function Invoke-Spec {
  if (-not $Brief) { Fail 'bad-args' 'spec requires -Brief <text|@file>' 'orca-orch.ps1 spec -Brief @brief.md [-Scope <dir>] [-Agent <profile>]' }
  $dir = $Scope
  if (-not $dir) { $dir = (Get-Location).Path }
  if (-not (Test-Path -LiteralPath $dir)) { Fail 'dir-not-found' "directory not found: $dir" 'pass an existing -Scope directory' }
  # spec работает в самом репозитории, без worktree: карта замен читается из -Scope.
  Assert-AgentAllowed $Agent ([string](Resolve-Path -LiteralPath $dir).Path)
  $modelId = $Model
  if (-not $modelId) { $modelId = 'claude-sonnet-4.5' }
  $briefText = Resolve-Text $Brief
  $kiro = Get-KiroExe
  $ap = Get-KiroAgentProfile $Agent $dir
  if ($ap.profile -eq 'missing') { Add-Warning "kiro agent profile '$Agent' not found in <scope>/.kiro/agents or ~/.kiro/agents: running under the DEFAULT profile (no role rules, tools fully trusted)" }
  $started = Get-NowIso
  if (-not (Test-Path -LiteralPath $DispatchRoot)) { New-Item -ItemType Directory -Force -Path $DispatchRoot | Out-Null }
  $briefFile = Join-Path $DispatchRoot ('spec-' + [guid]::NewGuid().ToString('N') + '.txt')
  [IO.File]::WriteAllText($briefFile, $briefText, $Utf8NoBom)
  $effortLevel = $Effort
  if (-not $effortLevel) { $effortLevel = 'medium' }
  $kargs = @('chat', '--no-interactive', '--trust-all-tools', '--model', $modelId)
  if ($modelId -like 'claude-sonnet-*' -or $modelId -like 'claude-opus-*') { $kargs += @('--effort', $effortLevel) }
  if ($ap.profile -eq 'applied') { $kargs += @('--agent', $Agent) }
  $kargs += "Read the brief file at $briefFile and follow every instruction in it exactly. Work only inside the current directory."
  $r = Invoke-Native $kiro $kargs $dir
  $finished = Get-NowIso
  $plain = Remove-Ansi ($r.out)
  $cr = Get-KiroCredits $dir $started $finished $false
  Write-Json ([ordered]@{
      kind = 'spec'; dir = $dir; model = $modelId; agent = $(if ($Agent) { $Agent } else { $null }); agentProfile = $ap.profile; effort = $effortLevel
      exitCode = $r.code
      credits = $cr.credits; creditsConfidence = $cr.confidence; creditsSource = $cr.source
      verdict = (Get-VerdictFromText $plain)
      tail = (Get-TailText $plain 30)
    }) 5
}

# ---------------------------------------------------------------- spec-run marker
# The lifecycle marker of one spec: `-Start` opens a row, `-Done` closes it and prices the
# conductor of that window. The row lives in harness-spec-runs.jsonl next to the ledger and
# is the only source the server has for the conductor's share of a spec's cost.

function Get-SpecRunsPath {
  if ($env:ORCA_ORCH_SPEC_RUNS) { return $env:ORCA_ORCH_SPEC_RUNS }
  return (Join-Path $StateDir 'harness-spec-runs.jsonl')
}

function Get-SpecRunIdentity([string]$SpecPath) {
  # <repo>\.kiro\specs\<name>\tasks.md and <repo>\.opencode\specs\<name>\tasks.md both resolve
  # to the repository name (the directory two levels above "specs") and the spec folder name.
  if ([string]::IsNullOrWhiteSpace($SpecPath)) {
    Fail 'bad-args' 'spec-run requires -Spec <path to tasks.md>' 'pass the tasks.md being marked, e.g. <repo>\.opencode\specs\<name>\tasks.md'
  }
  $full = [IO.Path]::GetFullPath($SpecPath)
  if (-not (Test-Path -LiteralPath $full)) { Fail 'spec-not-found' "spec not found: $full" 'pass an existing tasks.md' }
  # Split-Path -LiteralPath has no -Parent in PS 5.1, so the pure .NET split is used here.
  # The layout is <repo>\.kiro\specs\<name>\ or <repo>\.opencode\specs\<name>\ : the directory
  # holding "specs" is the tool's dot-directory, and the repository is one level above it.
  $specDir = [IO.Path]::GetDirectoryName($full)
  $specsDir = [IO.Path]::GetDirectoryName($specDir)
  $container = [IO.Path]::GetDirectoryName($specsDir)
  $repoRoot = $container
  if ([IO.Path]::GetFileName($container) -like '.*') { $repoRoot = [IO.Path]::GetDirectoryName($container) }
  if ([IO.Path]::GetFileName($specsDir) -ne 'specs') {
    Add-Warning ("spec path is not under a 'specs' directory: $full")
  }
  return [pscustomobject]@{
    specPath = $full
    repoRoot = $repoRoot
    repo     = [IO.Path]::GetFileName($repoRoot)
    spec     = [IO.Path]::GetFileName($specDir)
  }
}

function Read-SpecRuns([string]$Path) {
  $rows = @()
  if (-not (Test-Path -LiteralPath $Path)) { return $rows }
  foreach ($line in [IO.File]::ReadLines($Path)) {
    if ([string]::IsNullOrWhiteSpace($line)) { continue }
    $o = $null
    try { $o = $line | ConvertFrom-Json } catch { $o = $null }
    if ($null -eq $o) { Add-Warning "skipped an unreadable line in $Path"; continue }
    $rows += $o
  }
  return $rows
}

function Save-SpecRuns([string]$Path, $Rows) {
  # temp + Move-Item: a reader never sees half a marker file (requirement 1.6).
  $dir = [IO.Path]::GetDirectoryName($Path)
  if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
  $sb = New-Object System.Text.StringBuilder
  foreach ($r in @($Rows)) { [void]$sb.AppendLine((ConvertTo-Json -InputObject $r -Depth 8 -Compress)) }
  $tmp = $Path + '.tmp'
  [IO.File]::WriteAllText($tmp, $sb.ToString(), $Utf8NoBom)
  Move-Item -LiteralPath $tmp -Destination $Path -Force
}

function Get-TaskDirs {
  # Every task path recorded in the state file, normalized. A task lives in its worktree, so its
  # sessions are the task's work, never the conductor's (requirement 2.3).
  $set = @{}
  try {
    $state = Get-State
    foreach ($p in $state.tasks.PSObject.Properties) {
      $dir = Normalize-Path ([string](Get-Field $p.Value 'path' ''))
      if ($dir) { $set[$dir] = $true }
    }
  } catch {
    Add-Warning ('task paths are unavailable from the state file: ' + $_.Exception.Message)
  }
  return $set
}

function Get-KiroRunSessions([string]$RepoRoot, $Lo, $Hi) {
  # A Kiro conductor writes nothing into the OpenCode session API, so its credits come from
  # ~/.kiro/sessions: a session whose workspacePaths (or rootPaths) contains the repository root
  # and whose createdAt falls inside the run window. The credit figure is the sum of its
  # usage_summary prompt turns inside the window - the same extraction Get-KiroCredits uses.
  $res = @()
  $root = $env:ORCA_ORCH_KIRO_SESSIONS
  if (-not $root) { $root = Join-Path $env:USERPROFILE '.kiro\sessions' }
  if (-not (Test-Path -LiteralPath $root)) { return $res }
  $want = Normalize-Path $RepoRoot
  foreach ($sf in @(Get-ChildItem -LiteralPath $root -Recurse -File -Filter session.json -ErrorAction SilentlyContinue)) {
    if ($sf.LastWriteTimeUtc -lt $Lo) { continue }
    $sj = $null
    try { $sj = [IO.File]::ReadAllText($sf.FullName, [Text.Encoding]::UTF8) | ConvertFrom-Json } catch { continue }
    $paths = @()
    if ($sj.PSObject.Properties.Name -contains 'workspacePaths') { $paths += @($sj.workspacePaths) }
    if ($sj.PSObject.Properties.Name -contains 'rootPaths') { $paths += @($sj.rootPaths) }
    $match = $false
    foreach ($p in $paths) { if ((Normalize-Path ([string]$p)) -eq $want) { $match = $true } }
    if (-not $match) { continue }
    $created = ConvertTo-UtcDate $sj.createdAt
    if ($null -eq $created) { continue }
    if ($created -lt $Lo -or $created -gt $Hi) { continue }
    $msg = Join-Path $sf.DirectoryName 'messages.jsonl'
    if (-not (Test-Path -LiteralPath $msg)) { continue }
    $sum = 0.0
    $hit = $false
    foreach ($line in [IO.File]::ReadLines($msg)) {
      if ($line.IndexOf('"usage_summary"') -lt 0) { continue }
      $o = $null
      try { $o = $line | ConvertFrom-Json } catch { continue }
      if (-not $o.payload -or $o.payload.type -ne 'usage_summary') { continue }
      $ts = ConvertTo-UtcDate $o.timestamp
      if ($null -eq $ts -or $ts -lt $Lo -or $ts -gt $Hi) { continue }
      foreach ($pt in @($o.payload.promptTurnSummaries)) { $sum += [double]$pt.usage; $hit = $true }
    }
    if (-not $hit) { continue }
    $res += [pscustomobject]@{ id = [string]$sj.id; credits = [math]::Round($sum, 4); createdAt = $created }
  }
  return $res
}

function Start-SpecRun([string]$SpecPath) {
  $id = Get-SpecRunIdentity $SpecPath
  $path = Get-SpecRunsPath
  $rows = @(Read-SpecRuns $path)
  foreach ($r in $rows) {
    if ([string](Get-Field $r 'status' '') -ne 'running') { continue }
    if ((Normalize-Path ([string](Get-Field $r 'specPath' ''))) -ne (Normalize-Path $id.specPath)) { continue }
    # One open marker per spec: a second -Start returns the first instead of doubling the window.
    Add-Warning 'already-running'
    return [ordered]@{ ok = $true; created = $false; warning = 'already-running'; file = $path; record = $r }
  }
  $sid = ''
  if ($env:OPENCODE_SESSION_ID) { $sid = [string]$env:OPENCODE_SESSION_ID }
  $now = Get-NowIso
  $rec = [ordered]@{
    key          = ($id.repo + '\' + $id.spec + '\' + $now)
    repo         = $id.repo
    spec         = $id.spec
    specPath     = $id.specPath
    startedAt    = $now
    finishedAt   = $null
    status       = 'running'
    sessionId    = $sid
    sessionIds   = @()
    conductorRub = $null
  }
  $rows += ([pscustomobject]$rec)
  Save-SpecRuns $path $rows
  return [ordered]@{ ok = $true; created = $true; warning = $null; file = $path; record = $rec }
}

function Finish-SpecRun([string]$SpecPath, [string]$SessionArg) {
  $id = Get-SpecRunIdentity $SpecPath
  $path = Get-SpecRunsPath
  $rows = @()
  if (Test-Path -LiteralPath $path) { $rows = @(Read-SpecRuns $path) }
  $idx = -1
  for ($i = 0; $i -lt $rows.Count; $i++) {
    if ([string](Get-Field $rows[$i] 'status' '') -ne 'running') { continue }
    if ((Normalize-Path ([string](Get-Field $rows[$i] 'specPath' ''))) -ne (Normalize-Path $id.specPath)) { continue }
    $idx = $i
  }
  if ($idx -lt 0) {
    # Nothing is written: a -Done without -Start is a mistake, not a zero-cost run (requirement 1.4).
    Fail 'not-running' ("no open spec-run for " + $id.specPath) 'run spec-run -Spec <tasks.md> -Start first; -Done never creates a record'
  }
  $rec = $rows[$idx]
  $startedAt = ConvertTo-UtcDate (Get-Field $rec 'startedAt' $null)
  $finishedAt = [DateTime]::UtcNow
  $finishedIso = $finishedAt.ToString('o')
  # The window opens 120 s before the marker: the conductor session is created before the
  # command runs, so an exact start would always miss it. A broken startedAt keeps the same
  # tight fallback instead of a wide window that would sweep unrelated sessions.
  $lo = $finishedAt.AddSeconds(-120)
  if ($startedAt) { $lo = $startedAt.AddSeconds(-120) }
  else { Add-Warning 'startedAt is missing or unreadable: the window falls back to the last 120 s' }
  $hi = $finishedAt

  $sessionIds = @()
  $kiroIds = @()
  $cost = 0.0; $costHit = $false
  $tin = [int64]0; $tout = [int64]0; $cache = [int64]0
  $creditsSum = 0.0; $creditsHit = $false
  $kiroSum = 0.0; $kiroHit = $false
  $shared = $false
  $recordedId = [string](Get-Field $rec 'sessionId' '')
  $apiSource = $false
  $windowSource = $false

  if ($recordedId) {
    # The session id is known, so the cost is read straight from it and no window search runs
    # (requirement 2.2).
    $wanted = @($recordedId)
    if ($SessionArg -and ($wanted -notcontains $SessionArg)) { $wanted += $SessionArg }
    foreach ($sid in $wanted) {
      $s = $null
      try { $s = Invoke-OpenCodeApi ('/api/session/' + $sid) } catch { Add-Warning ('session ' + $sid + ' is not readable: ' + $_.Exception.Message) }
      if (-not $s) { continue }
      $sessionIds += $sid
      $c = Get-Field $s 'cost' $null
      if ($null -ne $c) { $cost += [double]$c; $costHit = $true }
      $tk = Get-Field $s 'tokens' $null
      $tin += [int64](Get-Field $tk 'input' 0)
      $tout += [int64](Get-Field $tk 'output' 0)
      $cache += [int64](Get-Field (Get-Field $tk 'cache' $null) 'read' 0)
      $cr = Get-Field $s 'credits' $null
      if ($null -ne $cr) { $creditsSum += [double]$cr; $creditsHit = $true }
    }
    $apiSource = ($sessionIds.Count -gt 0)
  } else {
    $taskDirs = Get-TaskDirs
    $earlier = @{}
    foreach ($r2 in $rows) {
      if ([string](Get-Field $r2 'status' '') -ne 'done') { continue }
      if ([string](Get-Field $r2 'repo' '') -ne [string]$id.repo) { continue }
      foreach ($sid2 in @(Get-Field $r2 'sessionIds' @())) { if ($sid2) { $earlier[[string]$sid2] = $true } }
    }
    $rootNorm = Normalize-Path $id.repoRoot
    $list = @()
    try { $list = @(Get-Sessions) } catch { Add-Warning ('opencode sessions are unavailable: ' + $_.Exception.Message) }
    foreach ($s in $list) {
      if (-not $s) { continue }
      $sid = [string](Get-Field $s 'id' '')
      $dirN = Normalize-Path ([string](Get-Field $s.location 'directory' ''))
      if ($dirN -ne $rootNorm) { continue }
      if ($taskDirs.ContainsKey($dirN)) { continue }
      $created = ConvertFrom-EpochMs (Get-Field $s.time 'created' $null)
      if (-not $created) { continue }
      if ($created -lt $lo -or $created -gt $hi) { continue }
      if ($earlier.ContainsKey($sid)) { $shared = $true; continue }
      $sessionIds += $sid
      $c = Get-Field $s 'cost' $null
      if ($null -ne $c) { $cost += [double]$c; $costHit = $true }
      $tk = Get-Field $s 'tokens' $null
      $tin += [int64](Get-Field $tk 'input' 0)
      $tout += [int64](Get-Field $tk 'output' 0)
      $cache += [int64](Get-Field (Get-Field $tk 'cache' $null) 'read' 0)
      $cr = Get-Field $s 'credits' $null
      if ($null -ne $cr) { $creditsSum += [double]$cr; $creditsHit = $true }
    }
    $windowSource = ($sessionIds.Count -gt 0)
    if ($SessionArg) {
      # -Session adds one session explicitly; outside the window it is refused, not guessed.
      $s = $null
      try { $s = Invoke-OpenCodeApi ('/api/session/' + $SessionArg) } catch { Add-Warning ('session ' + $SessionArg + ' is not readable: ' + $_.Exception.Message) }
      if ($s -and (@($sessionIds) -notcontains $SessionArg)) {
        $created = ConvertFrom-EpochMs (Get-Field $s.time 'created' $null)
        if ($null -eq $created -or $created -lt $lo -or $created -gt $hi) {
          Add-Warning ('session-out-of-window: ' + $SessionArg)
        } else {
          $sessionIds += $SessionArg
          $windowSource = $true
          $c = Get-Field $s 'cost' $null
          if ($null -ne $c) { $cost += [double]$c; $costHit = $true }
          $tk = Get-Field $s 'tokens' $null
          $tin += [int64](Get-Field $tk 'input' 0)
          $tout += [int64](Get-Field $tk 'output' 0)
          $cache += [int64](Get-Field (Get-Field $tk 'cache' $null) 'read' 0)
          $cr = Get-Field $s 'credits' $null
          if ($null -ne $cr) { $creditsSum += [double]$cr; $creditsHit = $true }
        }
      }
    }
  }

  # The Kiro source belongs to the window branch only: a marker that recorded its OpenCode session
  # reads that session and nothing else (requirements 2.2 and 2.10 keep conductorCredits null there).
  if (-not $recordedId) {
    $kiro = @(Get-KiroRunSessions $id.repoRoot $lo $hi)
    foreach ($k in $kiro) {
      if (@($kiroIds) -contains $k.id) { continue }
      $kiroIds += $k.id
      $kiroSum += [double]$k.credits
      $kiroHit = $true
    }
  }
  if ($shared) { Add-Warning 'shared-sessions' }

  # Rubles and credits never mix here: credits are their own unit and stay in their own field
  # (requirement 2.8).
  $conductorRub = $null
  if ($costHit) { $conductorRub = [math]::Round($cost, 4) }
  $conductorCredits = $null
  if ($kiroHit) { $conductorCredits = [math]::Round($kiroSum, 4) }
  $credits = $null
  if ($creditsHit) { $credits = [math]::Round($creditsSum, 4) }

  $hasOpen = (@($sessionIds).Count -gt 0)
  $hasKiro = (@($kiroIds).Count -gt 0)
  $runtime = $null
  if ($hasOpen -and $hasKiro) { $runtime = 'mixed' }
  elseif ($hasOpen) { $runtime = 'opencode' }
  elseif ($hasKiro) { $runtime = 'kiro' }

  $metricsSource = $null
  if ($hasOpen -and $hasKiro) { $metricsSource = 'mixed' }
  elseif ($apiSource) { $metricsSource = 'session-api' }
  elseif ($windowSource) { $metricsSource = 'window' }
  elseif ($hasKiro) { $metricsSource = 'kiro-session' }

  # Absence of a metric is "unknown", never 0 (requirement 2.7).
  $status = 'unknown'
  if ($costHit -or $kiroHit) { $status = 'ok' }
  elseif ($hasOpen) { Add-Warning 'conductor-cost-missing: the session carries no cost field' }

  Set-Field $rec 'finishedAt' $finishedIso
  Set-Field $rec 'status' 'done'
  Set-Field $rec 'sessionIds' @($sessionIds)
  Set-Field $rec 'kiroSessionIds' @($kiroIds)
  Set-Field $rec 'conductorRub' $conductorRub
  Set-Field $rec 'conductorCredits' $conductorCredits
  Set-Field $rec 'credits' $credits
  Set-Field $rec 'tokensIn' $tin
  Set-Field $rec 'tokensOut' $tout
  Set-Field $rec 'cacheRead' $cache
  Set-Field $rec 'metricsSource' $metricsSource
  Set-Field $rec 'runtime' $runtime
  Set-Field $rec 'conductorStatus' $status
  Set-Field $rec 'sharedSessions' $shared
  Save-SpecRuns $path $rows

  return [ordered]@{
    ok = $true; created = $false; warning = $null; file = $path
    conductorStatus = $status; runtime = $runtime; metricsSource = $metricsSource
    record = $rec
  }
}

# ---------------------------------------------------------------- dispatcher

function Invoke-Reprice {
  # Both sources are proven before the first write, so a failure cannot leave the record
  # half-updated: Get-Sessions throws opencode-api, the key check throws plusvibe-key, and
  # neither has touched the state.
  # -Reset without -Task is refused: clearing money across every task at once is not something
  # this command may do by accident (requirement 4.4).
  if ($Reset -and -not $Task) {
    Fail 'bad-args' 'reprice -Reset requires -Task' 'pass -Task <name>; a reset over every task is not allowed'
  }
  $sessions = Get-Sessions
  if (-not (Get-PlusVibeKey)) {
    Fail 'plusvibe-key' 'the PlusVibe key is missing, so no dispatch price can be read' 'put the key into ~/.config/opencode/secrets/plusvibe.key'
  }
  $script:RepriceNow = [DateTime]::UtcNow
  $state = Get-State
  $targets = @()
  if ($Task) {
    $targets = @(Find-Task $state $Task $Repo)
  } else {
    foreach ($p in $state.tasks.PSObject.Properties) { $targets += $p.Value }
  }
  $resets = @()
  if ($Reset) {
    foreach ($rec in $targets) {
      $rs = Reset-TaskPrices $rec
      $resets += [ordered]@{ task = [string]$rec.key; cleared = $rs.cleared; costBefore = $rs.costBefore }
    }
    # Reprice-Task must see the cleared values, and the overlap guard must see every other task
    # as it really is now, so both read a fresh state instead of the pre-reset snapshot.
    $state = Get-State
    $fresh = @()
    foreach ($rec in $targets) { $fresh += (Find-Task $state ([string]$rec.key) $null) }
    $targets = $fresh
  }
  $reports = @()
  $restored = 0; $priced = 0; $unpriced = 0; $budgets = 0
  foreach ($rec in $targets) {
    $r = Reprice-Task $rec $sessions
    $reports += $r
    $restored += @($r.restored).Count
    $priced += @($r.priced).Count
    if ($r.budgetChanged) { $budgets++ }
    foreach ($row in @($r.processed)) { if ($row['action'] -eq 'unpriced') { $unpriced++ } }
  }
  Write-Json ([ordered]@{
      ok                = $true
      reset             = $resets
      tasks             = $reports.Count
      restoredModels    = $restored
      pricedDispatches  = $priced
      unpricedDispatches = $unpriced
      budgetsWritten    = $budgets
      reports           = $reports
    }) 8
}

try {
  switch ($Command) {

    'list' {
      $state = Get-State
      Write-Output (ConvertTo-AsciiJson $state.tasks 10)
    }

    'status' {
      if ($Orphans) { Show-Orphans } else { Show-Status }
    }

    'tree' { Show-Tree }

    'new-task' { Invoke-NewTask }

    'start' { Invoke-Start }

    'wait' { Invoke-Wait }

    'read' { Invoke-Read }

    'budget' {
      if (-not $Task) { Fail 'bad-args' 'budget requires -Task' 'orca-orch.ps1 budget -Task <t>' }
      $state = Get-State
      $rec = Find-Task $state $Task $Repo
      $b = Get-TaskBudget $rec (Get-Sessions)
      if ($Store) {
        $price = Price-Dispatches $rec
        $snapshot = [ordered]@{
          sessions = $b.sessions; costRub = $price.costRub; costReported = $price.priced; costUnknown = $price.unknown; costUnfiltered = $price.unfiltered
          pricingSource = 'plusvibe-window'
          sessionCostRub = $b.cost_rub; sessionCostReported = $b.cost_reported
          tokensIn = $b.input; tokensOut = $b.output; cacheRead = $b.cache_read
          credits = $b.credits; at = (Get-NowIso)
        }
        Update-Record $rec.key @{ budget = $snapshot }
      }
      Write-Json $b 4
    }

    'gate' { Invoke-Gate }

    'reprice' { Invoke-Reprice }

    'close' { Invoke-Close }

    'evict' {
      $dir = $Scope
      if (-not $dir -and $Task) { $state = Get-State; $dir = (Find-Task $state $Task $Repo).path }
      if (-not $dir) { Fail 'bad-args' 'evict requires -Task or -Scope <directory>' 'pass -Task <t> or -Scope <dir>' }
      Write-Json ([ordered]@{ directory = $dir; evicted = (Evict-Location $dir) }) 3
    }

    'spec' { Invoke-Spec }

    'spec-run' {
      if (-not $Spec) { Fail 'bad-args' 'spec-run requires -Spec <path to tasks.md>' 'orca-orch.ps1 spec-run -Spec <tasks.md> (-Start|-Done) [-Session <id>]' }
      if ($Start -and $Done) { Fail 'bad-args' 'spec-run takes -Start or -Done, not both' 'run -Start when the spec work begins and -Done when it ends' }
      if (-not $Start -and -not $Done) { Fail 'bad-args' 'spec-run requires -Start or -Done' 'orca-orch.ps1 spec-run -Spec <tasks.md> (-Start|-Done)' }
      if ($Start) { Write-Json (Start-SpecRun $Spec) 8 }
      else { Write-Json (Finish-SpecRun $Spec $Session) 8 }
    }

    'tasks' {
      if (-not $Spec) { Fail 'bad-args' 'tasks requires -Spec <path to tasks.md>' 'pass -Spec <path>' }
      if (-not (Test-Path -LiteralPath $Spec)) { Fail 'spec-not-found' "spec not found: $Spec" 'pass an existing tasks.md' }
      $text = [IO.File]::ReadAllText($Spec, [Text.Encoding]::UTF8)
      $rows = @()
      # Kiro: "- [ ] 1. Title", "  - [ ] 1.1 Title", optional "  - [ ]* 2.3 Title".
      # The Russian "optional" tag is matched by escapes so this file stays ASCII.
      $optTag = '\(\u043e\u043f\u0446\u0438\u043e\u043d\u0430\u043b\u044c\u043d\u043e\)'
      foreach ($m in [regex]::Matches($text, '(?m)^(\s*)-\s*\[( |~|x)\](\*?)\s*(\d+(?:\.\d+)*)\.?\s+(.+?)\s*$')) {
        $num = $m.Groups[4].Value
        $parentNum = $null
        if ($num -match '^(\d+)\.') { $parentNum = $Matches[1] }
        $rows += [pscustomobject]@{
          n        = $num
          status   = $m.Groups[2].Value
          optional = ($m.Groups[3].Value -eq '*' -or [regex]::IsMatch($m.Groups[5].Value, $optTag))
          parent   = $parentNum
          title    = $m.Groups[5].Value
        }
      }
      Write-Json ([ordered]@{ spec = $Spec; total = $rows.Count; tasks = @($rows) }) 4
    }

    'rollup' { Invoke-Rollup }

    'mark' {
      if (-not $Spec -or -not $Task) { Fail 'bad-args' 'mark requires -Spec and -Task' 'orca-orch.ps1 mark -Spec <tasks.md> -Task <n> -Status started|done|todo' }
      if ([string]::IsNullOrWhiteSpace($Status)) { Fail 'bad-args' 'mark requires -Status started|done|todo' 'pass -Status started|done|todo' }
      Write-Json (Set-TaskStatus $Spec $Task $Status) 3
    }

    default {
      Fail 'unknown-command' ("unknown or missing command '$Command'") 'commands: status | list | tree | new-task | start | wait | read | budget | reprice | gate | close | evict | tasks | mark | rollup | spec | spec-run'
    }
  }
} catch {
  Write-Failure $_
  exit 1
}
