# Extracted verbatim from C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1
# (the producer lives outside git; this file is the reviewable copy of the change).
# Functions: Get-SpecRunsPath, Get-SpecRunIdentity, Read-SpecRuns, Save-SpecRuns,
#            Get-TaskDirs, Get-KiroRunSessions, Start-SpecRun, Finish-SpecRun.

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

  # Gates inside the run window: without the marker there is no window, so the count stays null
  # (requirement 4.1). A spec is matched by the directory name inside the recorded spec path.
  $gateCount = $null
  try {
    $gateState = Get-State
    $n = 0
    foreach ($tp in $gateState.tasks.PSObject.Properties) {
      $taskRec = $tp.Value
      $taskSpec = [string](Get-Field $taskRec 'spec' '')
      if (-not $taskSpec) { continue }
      if ($taskSpec -notmatch [regex]::Escape($id.spec)) { continue }
      foreach ($g in @(Get-Field $taskRec 'gates' @())) {
        $at = ConvertTo-UtcDate ([string](Get-Field $g 'at' ''))
        if ($null -eq $at) { continue }
        if ($at -lt $lo -or $at -gt $hi) { continue }
        $n++
      }
    }
    $gateCount = $n
  } catch {
    Add-Warning ('gates could not be counted: ' + $_.Exception.Message)
  }

  Set-Field $rec 'finishedAt' $finishedIso
  Set-Field $rec 'status' 'done'
  Set-Field $rec 'sessionIds' @($sessionIds)
  Set-Field $rec 'conductorRub' $conductorRub
  Set-Field $rec 'conductorCredits' $conductorCredits
  Set-Field $rec 'credits' $credits
  Set-Field $rec 'tokensIn' $tin
  Set-Field $rec 'tokensOut' $tout
  Set-Field $rec 'cacheRead' $cache
  Set-Field $rec 'metricsSource' $metricsSource
  Set-Field $rec 'runtime' $runtime
  Set-Field $rec 'conductorStatus' $status
  Set-Field $rec 'gates' $gateCount
  Set-Field $rec 'sharedSessions' $shared
  Save-SpecRuns $path $rows

  return [ordered]@{
    ok = $true; created = $false; warning = $null; file = $path
    conductorStatus = $status; runtime = $runtime; metricsSource = $metricsSource
    record = $rec
  }
}


# --- mentions in the dispatcher and help text ---
    spec-run  -Spec <tasks.md> (-Start|-Done) [-Session id]   lifecycle marker of a spec + the
              conductor's cost for that window (harness-spec-runs.jsonl, next to the ledger)
          ~/.config/opencode/state/harness-spec-runs.jsonl holds the spec lifecycle markers that
          `spec-run` writes (override: $env:ORCA_ORCH_SPEC_RUNS).
  # spec-run: open the lifecycle marker (-Start) or close it and price the conductor (-Done).
  # spec-run: one conductor session added explicitly on top of what the window found.
# ---------------------------------------------------------------- spec-run marker
# conductor of that window. The row lives in harness-spec-runs.jsonl next to the ledger and
  return (Join-Path $StateDir 'harness-spec-runs.jsonl')
    Fail 'bad-args' 'spec-run requires -Spec <path to tasks.md>' 'pass the tasks.md being marked, e.g. <repo>\.opencode\specs\<name>\tasks.md'
    Fail 'not-running' ("no open spec-run for " + $id.specPath) 'run spec-run -Spec <tasks.md> -Start first; -Done never creates a record'
    'spec-run' {
      if (-not $Spec) { Fail 'bad-args' 'spec-run requires -Spec <path to tasks.md>' 'orca-orch.ps1 spec-run -Spec <tasks.md> (-Start|-Done) [-Session <id>]' }
      if ($Start -and $Done) { Fail 'bad-args' 'spec-run takes -Start or -Done, not both' 'run -Start when the spec work begins and -Done when it ends' }
      if (-not $Start -and -not $Done) { Fail 'bad-args' 'spec-run requires -Start or -Done' 'orca-orch.ps1 spec-run -Spec <tasks.md> (-Start|-Done)' }
      Fail 'unknown-command' ("unknown or missing command '$Command'") 'commands: status | list | tree | new-task | start | wait | read | budget | reprice | gate | close | evict | tasks | mark | rollup | spec | spec-run'
