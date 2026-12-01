# proxy-budgets task 5: a review copy of this file lives at
# .opencode/specs/proxy-budgets/producer-watchdog.ps1, because this script is outside git.
# harness-watchdog.ps1 - keep the orchestration honest between waves.
#
# Three jobs, all without a model:
#   1. reconcile: record the exit of every dispatch whose worker already finished.
#      A conductor that dispatches and ends its turn never reads the exit file, so the
#      row stays `running` forever and the wave never continues (measured 27.11.2026:
#      236 of 338 `running` dispatches had an exit file on disk).
#   2. throttle: kill a dispatch that runs past its budget (proxy-budgets R6) - 40 minutes
#      wall-clock, 60 turns or 5 000 000 tokens, whichever comes first; the local coder
#      (runtime = "local") gets 25 minutes. Turns and tokens come from the journal's
#      `sessions` table by dispatch_id; a DB that cannot be read leaves the minutes only.
#   3. nudge: when a repository has open tasks, no dispatch in flight and no activity
#      for IdleMinutes, send one continuation into the repository's conductor session
#      (opencode run --session). Cooldown keeps it from re-arming every cycle.
#
# Once per pass, after reconcile, the FX trigger (proxy-budgets R6.7) refreshes the proxy
# config's USD prices and daily budgets when state/fx-config.json is missing or its
# lastRunAt is 24 h old or older; `-FxRun` does only that and nothing else.
#
# Config: state/harness-watchdog.json
#   { "repos": { "harness-dashboard": "ses_..." }, "cooldownMinutes": 30,
#     "lastNudge": { "harness-dashboard": "2026-11-27T09:00:00Z" } }
# A repository with no session id is never nudged: the watchdog only reports.
#
# Testability (proxy-budgets R7): every path is a parameter whose default is the old one,
# `-Now` replaces the clock in every comparison, and `-DryRun` prints the decisions it
# would act on and writes nothing beyond an explicit -LogPath.

[CmdletBinding()]
param(
  [switch]$DryRun,
  [switch]$FxRun,
  [int]$IdleMinutes = 15,
  [int]$CooldownMinutes = 30,
  [string]$StatePath,
  [string]$CfgPath,
  [string]$DbPath,
  [string]$DispatchRoot,
  [string]$FxStatePath,
  [string]$LogPath,
  [string]$Now
)

$ErrorActionPreference = 'Stop'
# The defaults are the live paths, unchanged: an automation call passes no arguments.
# An explicit -StatePath moves the whole default set next to it, so a test that feeds one
# scratch state file never reaches the live state directory through a side door.
if ($StatePath) {
  $StateDir = Split-Path $StatePath -Parent
} else {
  $StateDir = Join-Path $env:USERPROFILE '.config\opencode\state'
  $StatePath = Join-Path $StateDir 'orca-orch.json'
}
if (-not $CfgPath) { $CfgPath = Join-Path $StateDir 'harness-watchdog.json' }
if (-not $LogPath) { $LogPath = Join-Path $StateDir 'harness-watchdog.log' }
if (-not $DbPath) { $DbPath = Join-Path $StateDir 'harness.db' }
if (-not $DispatchRoot) { $DispatchRoot = Join-Path $StateDir 'dispatch' }
if (-not $FxStatePath) { $FxStatePath = Join-Path $StateDir 'fx-config.json' }
$OrchPath = Join-Path $PSScriptRoot 'orca-orch.ps1'
# The journal and the FX script live in the repository checkout, not in this folder. The DB
# CLI honours the same override `orca-orch.ps1` uses, so a test can name the copy it guards.
$HarnessDbCli = if ($env:ORCA_ORCH_HARNESS_DB) { [string]$env:ORCA_ORCH_HARNESS_DB }
                 else { 'E:\my-projects\harness-dashboard\scripts\harness-db.py' }
$FxConfigScript = 'E:\my-projects\harness-dashboard\scripts\fx-config.py'
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$DoneStatuses = @('merged', 'closed', 'abandoned', 'cancelled', 'timeout')
# A -DryRun pass may write one file: an explicit -LogPath. Without one it logs to stdout only,
# so the live harness-watchdog.log is never touched by a test.
$script:LogEnabled = -not ($DryRun -and -not $PSBoundParameters.ContainsKey('LogPath'))

function Write-Log([string]$Text) {
  # Local time with its offset: the owner reads this log next to his own clock, and a
  # bare UTC stamp looked like the log was hours behind (27.11.2026, UTC+3 machine).
  $line = ([DateTimeOffset]::Now.ToString('yyyy-MM-ddTHH:mm:sszzz')) + ' ' + $Text
  if ($script:LogEnabled) { Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8 }
  Write-Output $line
}

function Get-UtcDate([string]$Text) {
  if (-not $Text) { return $null }
  try { return ([DateTimeOffset]::Parse($Text)).UtcDateTime } catch { return $null }
}

function Get-Count($Value) {
  # A NULL integer column (turns before the writer learnt to fill it) counts as zero.
  if ($null -eq $Value -or "$Value" -eq '') { return [int64]0 }
  $n = [int64]0
  if ([int64]::TryParse([string]$Value, [ref]$n)) { return $n }
  return [int64]0
}

function Test-DispatchOverBudget($Dispatch, $Sessions, $Now) {
  # proxy-budgets R6.1/R6.2: the first threshold met wins, in the order the requirement
  # lists them. Minutes need only startedAt and the clock.
  $minuteLimit = 40
  if ([string]$Dispatch.runtime -eq 'local') { $minuteLimit = 25 }
  $started = Get-UtcDate ([string]$Dispatch.startedAt)
  if ($started) {
    if (($Now - $started).TotalMinutes -ge $minuteLimit) {
      return [pscustomobject]@{ over = $true; reason = 'minutes'; threshold = $minuteLimit }
    }
  }
  # R6.6/R6.7: turns and tokens are the sum over the dispatch's `sessions` rows. No rows - or a
  # DB this pass could not read, which arrives here as $null - skips both and keeps the minutes.
  $id = [string]$Dispatch.id
  $rows = 0
  $turns = [int64]0
  $tokens = [int64]0
  foreach ($r in @($Sessions)) {
    if ($null -eq $r) { continue }
    if ([string]$r.dispatch_id -ne $id) { continue }
    $rows = $rows + 1
    $turns = $turns + (Get-Count $r.turns)
    $tokens = $tokens + (Get-Count $r.tokens_in) + (Get-Count $r.tokens_out) + (Get-Count $r.cache_read) + (Get-Count $r.cache_write)
  }
  if ($rows -gt 0) {
    if ($turns -ge 60) { return [pscustomobject]@{ over = $true; reason = 'turns'; threshold = 60 } }
    if ($tokens -ge 5000000) { return [pscustomobject]@{ over = $true; reason = 'tokens'; threshold = 5000000 } }
  }
  return [pscustomobject]@{ over = $false; reason = $null; threshold = $null }
}

function Get-SessionRows([string]$Path) {
  # The `sessions` rows the throttle reads, through the journal's own CLI: the DDL and the
  # query stay the writer's, and `query` refuses to create a missing file, so a pass over a
  # scratch state cannot leave a DB behind. Exit 3 (unavailable) and a v1 file without the
  # table both end in $null - that is R6.7's degradation, not a crash.
  if (-not $Path -or -not (Test-Path -LiteralPath $Path)) { return $null }
  if (-not (Test-Path -LiteralPath $HarnessDbCli)) { return $null }
  $sql = 'SELECT dispatch_id, turns, tokens_in, tokens_out, cache_read, cache_write FROM sessions WHERE dispatch_id IS NOT NULL'
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $raw = & py -3 $HarnessDbCli --db $Path query --sql $sql 2>$null
  $code = $LASTEXITCODE
  $ErrorActionPreference = $prev
  if ($code -ne 0) { return $null }
  try {
    $parsed = (($raw | Out-String) | ConvertFrom-Json)
    if ($parsed -and $parsed.PSObject.Properties.Name -contains 'rows') { return @($parsed.rows) }
  } catch { }
  return $null
}

function Invoke-OrcaCli([string[]]$OArgs) {
  # A refusal is data, never a stopped sweep (R6.5): the caller puts the text in payload.killError
  # and still writes the event, the timeout status and the state change.
  $exe = Get-Command orca -ErrorAction SilentlyContinue
  if (-not $exe) { return [pscustomobject]@{ ok = $false; error = 'orca CLI not found in PATH' } }
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $out = (& $exe.Source @OArgs 2>&1 | Out-String)
  $code = $LASTEXITCODE
  $ErrorActionPreference = $prev
  if ($code -ne 0) { return [pscustomobject]@{ ok = $false; error = (($out -replace '\s+', ' ').Trim()) } }
  return [pscustomobject]@{ ok = $true; error = $null }
}

function Stop-Dispatch($Dispatch, $TaskKey, $Reason, $Threshold) {
  # R6.5: the kill depends on the launcher and is named explicitly. `worker-stop` does nothing
  # to a terminal launcher, so the two paths are separate and neither is a fallback for the other.
  $id = [string]$Dispatch.id
  $launcher = [string]$Dispatch.launcher
  $killError = $null
  if ($launcher -eq 'worker') {
    # The worker launcher has no exit marker: Orca owns its lifecycle (R6.5).
    $wid = [string]$Dispatch.orcaDispatchId
    if ($wid) {
      $r = Invoke-OrcaCli @('orchestration', 'worker-stop', '--dispatch', $wid)
      if (-not $r.ok) { $killError = $r.error }
    } else {
      $killError = 'worker launcher without orcaDispatchId'
    }
  } elseif ($launcher -eq 'terminal') {
    $handle = [string]$Dispatch.terminal
    if ($handle) {
      $r = Invoke-OrcaCli @('terminal', 'close', '--terminal', $handle)
      if (-not $r.ok) { $killError = $r.error }
    } else {
      $killError = 'terminal launcher without a terminal handle'
    }
    # Closing the terminal writes no marker by itself (only the runner does), and `reconcile`
    # counts a dispatch live until it sees one. 137 is SIGKILL: proof the end was not the worker's.
    $exitFile = [string]$Dispatch.exitFile
    if (-not $exitFile) {
      $exitFile = Join-Path (Join-Path $DispatchRoot ($TaskKey -replace '/', '-')) ("exit-$id.txt")
    }
    try {
      $parent = Split-Path $exitFile -Parent
      if ($parent -and -not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
      [IO.File]::WriteAllText($exitFile, '137', $Utf8NoBom)
    } catch {
      if (-not $killError) { $killError = 'exit marker not written: ' + $_.Exception.Message }
    }
  } else {
    $killError = "launcher '$launcher' is neither terminal nor worker: no process was killed"
  }

  # R6.3/R9.1: the `killed` event, with the refused kill named in the payload, never instead of it.
  $payload = [ordered]@{ reason = $Reason; threshold = $Threshold; dispatch = $id }
  if ($killError) { $payload.killError = $killError }
  $payloadJson = ConvertTo-Json -InputObject $payload -Compress
  # `--payload-file`, never `--payload-json`: PowerShell 5.1 mangles a quoted JSON argument
  # on its way to a native command (the journal's own test names the two-word case), and a
  # broken payload would make the event unreadable exactly when it matters.
  $payloadFile = Join-Path ([IO.Path]::GetTempPath()) ("watchdog-killed-" + $id + ".json")
  [IO.File]::WriteAllText($payloadFile, $payloadJson, $Utf8NoBom)
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  & py -3 $HarnessDbCli --db $DbPath event --kind killed --task $TaskKey --payload-file $payloadFile 2>&1 | Out-Null
  Remove-Item -LiteralPath $payloadFile -ErrorAction SilentlyContinue
  # R6.4/R9.3: the journal row becomes terminal in the same pass.
  $finished = ([DateTime]::UtcNow.ToString('o'))
  & py -3 $HarnessDbCli --db $DbPath dispatch --id $id --task $TaskKey --status timeout --finished-at $finished 2>&1 | Out-Null
  $ErrorActionPreference = $prev
  # R6.4: the state file has one writer. `orca-orch.ps1 timeout` takes its lock and updates the
  # record; writing orca-orch.json from here would race every other orca-orch call.
  & powershell -NoProfile -ExecutionPolicy Bypass -File $OrchPath timeout -Task $TaskKey -Dispatch $id 2>&1 | Out-Null
  return [pscustomobject]@{ killError = $killError; exitFile = $exitFile }
}

function Invoke-FxRefresh($Clock) {
  # R6.7/R7.3: the daily FX trigger. The condition is the stamp, not a schedule: fx-config.py
  # rewrites USD prices and daily budgets in the live proxy config, and a failed run leaves
  # lastRunAt alone so the next pass ten minutes later tries again.
  $lastRunAt = $null
  $reason = 'missing'
  if (Test-Path -LiteralPath $FxStatePath) {
    try {
      $fx = (Get-Content -LiteralPath $FxStatePath -Raw -Encoding UTF8 | ConvertFrom-Json)
      if ($fx -and ($fx.PSObject.Properties.Name -contains 'lastRunAt')) {
        $lastRunAt = Get-UtcDate ([string]$fx.lastRunAt)
      }
    } catch { $lastRunAt = $null }
    if ($lastRunAt) {
      $reason = if (($Clock - $lastRunAt).TotalHours -ge 24) { 'older-than-24h' } else { 'fresh' }
    }
  }
  $stamp = $null
  if ($lastRunAt) { $stamp = $lastRunAt.ToString('o') }
  if ($DryRun) {
    $decision = [ordered]@{
      fx = $(if ($reason -eq 'fresh') { 'fresh' } else { 'refresh' })
      lastRunAt = $stamp
      reason = $reason
    }
    Write-Output (ConvertTo-Json -InputObject $decision -Compress)
    return
  }
  if ($reason -eq 'fresh') {
    Write-Log 'fx: fresh' | Out-Null
    return
  }
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $out = (& py -3 $FxConfigScript 2>&1 | Out-String)
  $code = $LASTEXITCODE
  $ErrorActionPreference = $prev
  if ($code -eq 0) {
    Write-Log 'fx: refresh' | Out-Null
  } else {
    Write-Log ('fx: refresh failed (' + $code + '): ' + ($out.Trim() -replace '\s+', ' ')) | Out-Null
  }
}

try {
  # ---- 0. clock -------------------------------------------------------------
  # -Now is the test's clock: it replaces the wall clock in every comparison, so the 40-minute
  # threshold is verified without waiting for it (R7.4).
  $Clock = $null
  if ($Now) { $Clock = Get-UtcDate $Now }
  if (-not $Clock -and $Now) { Write-Log ('-Now is not ISO-8601: ' + $Now) | Out-Null; exit 2 }
  if (-not $Clock) { $Clock = (Get-Date).ToUniversalTime() }

  # ---- 0b. FX only ----------------------------------------------------------
  # R7.3: `-FxRun` is the only switch that runs fx-config.py, and it cannot reach a dispatch.
  if ($FxRun) {
    Invoke-FxRefresh $Clock
    exit 0
  }

  # ---- 1. reconcile ---------------------------------------------------------
  $reconciled = 0
  if (-not $DryRun) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $raw = & powershell -NoProfile -ExecutionPolicy Bypass -File $OrchPath reconcile 2>$null
    $ErrorActionPreference = $prev
    $text = ($raw | Out-String)
    if ($text -match '"reconciled"\s*:\s*(\d+)') { $reconciled = [int]$Matches[1] }
    if ($reconciled -gt 0) { Write-Log ("reconciled " + $reconciled + " finished dispatch(es)") | Out-Null }
  }

  # ---- 1a. daily FX ---------------------------------------------------------
  # Once per pass, after reconcile and before the dispatches are judged (R6.7).
  Invoke-FxRefresh $Clock

  if (-not (Test-Path -LiteralPath $StatePath)) { Write-Log 'no orchestration state'; exit 0 }
  $state = (Get-Content -LiteralPath $StatePath -Raw -Encoding UTF8 | ConvertFrom-Json)

  # ---- 1b. throttle ---------------------------------------------------------
  # R6: a dispatch past its budget is killed first and judged by its row second - the conductor
  # decides re-issue or post-mortem (R6.8), the watchdog only makes the fact true.
  $sessions = Get-SessionRows $DbPath
  foreach ($prop in @($state.tasks.PSObject.Properties)) {
    $rec = $prop.Value
    $key = [string]$prop.Name
    foreach ($d in @($rec.dispatches)) {
      if (-not $d) { continue }
      if ([string]$d.status -ne 'running') { continue }
      $verdict = Test-DispatchOverBudget $d $sessions $Clock
      if (-not $verdict.over) { continue }
      if ($DryRun) {
        # R7.2: one decision per dispatch, and nothing else happens.
        $decision = [ordered]@{
          dispatch = [string]$d.id
          task = $key
          reason = $verdict.reason
          threshold = $verdict.threshold
          action = 'would-kill'
        }
        Write-Output (ConvertTo-Json -InputObject $decision -Compress)
        continue
      }
      $stop = Stop-Dispatch $d $key $verdict.reason $verdict.threshold
      Write-Log ('killed ' + $key + ' dispatch ' + [string]$d.id + ' (' + $verdict.reason + ' >= ' + $verdict.threshold + ')' + $(if ($stop.killError) { '; kill refused: ' + $stop.killError } else { '' })) | Out-Null
      # The picture below must not count the row it just killed as live work.
      if ($d.PSObject.Properties.Name -contains 'status') { $d.status = 'timeout' }
    }
  }

  # ---- config ---------------------------------------------------------------
  $cfg = $null
  if (Test-Path -LiteralPath $CfgPath) {
    $cfg = (Get-Content -LiteralPath $CfgPath -Raw -Encoding UTF8 | ConvertFrom-Json)
  }
  if ($null -eq $cfg) {
    if ($DryRun) {
      # R7.2: a -DryRun pass writes nothing, and creating the template is a write.
      $cfg = [pscustomobject]@{ repos = [pscustomobject]@{}; cooldownMinutes = $CooldownMinutes; lastNudge = [pscustomobject]@{} }
    } else {
      $template = [ordered]@{
        note = 'repo -> conductor session id; a repo without an id is only reported'
        repos = [ordered]@{}
        cooldownMinutes = $CooldownMinutes
        lastNudge = [ordered]@{}
      }
      ($template | ConvertTo-Json -Depth 6) | Set-Content -LiteralPath $CfgPath -Encoding UTF8
      Write-Log ("created config template at " + $CfgPath)
      exit 0
    }
  }

  # ---- 2. per-repo picture --------------------------------------------------
  # ($Now is the -Now string parameter; PowerShell names are case-insensitive, so the resolved clock lives in $Clock and this pass has no $now local.)
  $repos = @{}
  foreach ($prop in $state.tasks.PSObject.Properties) {
    $rec = $prop.Value
    $repo = [string]$rec.repo
    if (-not $repo) { continue }
    if (-not $repos.ContainsKey($repo)) {
      $repos[$repo] = [ordered]@{ open = 0; specOpen = 0; running = 0; phantom = 0; last = $null; tasks = @() }
    }
    $entry = $repos[$repo]
    if ($DoneStatuses -notcontains [string]$rec.status) {
      $entry.open = $entry.open + 1
      $entry.tasks += $prop.Name
    }
    foreach ($d in @($rec.dispatches)) {
      if (-not $d) { continue }
      $started = Get-UtcDate ([string]$d.startedAt)
      if ([string]$d.status -eq 'running') {
        # A row older than two idle windows with no exit marker is a phantom, not work:
        # the worker is gone and nothing can prove how it ended. Counting it as running
        # is exactly what kept the pipeline from ever being nudged.
        if ($started -and (($Clock - $started).TotalMinutes -le [math]::Max(90, $IdleMinutes * 2))) {
          $entry.running = $entry.running + 1
        } else {
          $entry.phantom = $entry.phantom + 1
        }
      }
      foreach ($stamp in @($d.finishedAt, $d.startedAt)) {
        # `unknown` closures carry a synthetic finish time (the moment the sweep noticed
        # the row), so they must not reset the idle clock: only a real exit counts.
        if ([string]$d.status -eq 'unknown') { continue }
        $moment = Get-UtcDate ([string]$stamp)
        if ($moment -and (-not $entry.last -or $moment -gt $entry.last)) { $entry.last = $moment }
      }
    }
  }

  # ---- 2b. open work also lives in specs ------------------------------------
  # A conductor whose Orca records are all closed but whose branch still carries open spec
  # checkboxes has work to do, and its silence is exactly what the owner notices. Measured
  # 30.11.2026: harness-dashboard sat from 14:12 to 14:45 with four open specs, no dispatch and
  # no task record, so `open=0` here and the nudge never fired - the watchdog only read task
  # records, and specs that have not been dispatched yet have none.
  foreach ($repo in @($repos.Keys)) {
    $root = Join-Path (Join-Path 'E:\my-projects' $repo) '.opencode\specs'
    if (-not (Test-Path -LiteralPath $root)) { continue }
    $openItems = 0
    foreach ($specDir in (Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue)) {
      $tasksFile = Join-Path $specDir.FullName 'tasks.md'
      if (-not (Test-Path -LiteralPath $tasksFile)) { continue }
      $text = [IO.File]::ReadAllText($tasksFile)
      $openItems += ([regex]::Matches($text, '(?m)^\s*- \[ \]')).Count
    }
    if ($openItems -gt 0) {
      $repos[$repo].specOpen = $openItems
      if ($repos[$repo].open -eq 0) { $repos[$repo].open = 1 }
    }
    # A gate call is work too: while a spec gate runs there is no dispatch to see, and a nudge
    # sent into it would start a second one. The role-call file is the only record of that work.
    $callsPath = Join-Path $StateDir 'harness-role-calls.jsonl'
    if (Test-Path -LiteralPath $callsPath) {
      $lastCall = $null
      foreach ($line in @(Get-Content -LiteralPath $callsPath -Tail 200)) {
        if (-not $line) { continue }
        try { $call = $line | ConvertFrom-Json } catch { continue }
        if ([string]$call.dir -notlike ('*' + $repo + '*')) { continue }
        $moment = Get-UtcDate ([string]$call.at)
        if ($moment -and (-not $lastCall -or $moment -gt $lastCall)) { $lastCall = $moment }
      }
      if ($lastCall -and (-not $repos[$repo].last -or $lastCall -gt $repos[$repo].last)) {
        $repos[$repo].last = $lastCall
      }
      # A commit is work too: the architect's spec fixes land on the conductor's branch without
      # a dispatch and without a role call.
      $repoRoot = Join-Path 'E:\my-projects' $repo
      if (Test-Path -LiteralPath $repoRoot) {
        $headStamp = & git -C $repoRoot log -1 --format=%cI 2>$null
        $headMoment = Get-UtcDate ([string]$headStamp)
        if ($headMoment -and (-not $repos[$repo].last -or $headMoment -gt $repos[$repo].last)) {
          $repos[$repo].last = $headMoment
        }
      }
    }
  }

  $nudged = 0
  foreach ($repo in $repos.Keys) {
    $entry = $repos[$repo]
    if (-not $entry.open -and -not $entry.running) { continue }
    $idle = if ($entry.last) { [int]($Clock - $entry.last).TotalMinutes } else { 9999 }
    # Spec-only work is quieter than a wave: a gate takes 5-15 minutes and commits nothing, so the
    # window before a nudge is wider than for a running dispatch. Otherwise every gate looks like
    # an idle conductor and gets a duplicate continuation.
    $threshold = if ($entry.specOpen -gt 0 -and @($entry.tasks).Count -eq 0) { [math]::Max($IdleMinutes, 40) } else { $IdleMinutes }
    $line = ('{0}: open={1} running={2} phantom={3} idle={4}m' -f $repo, $entry.open, $entry.running, $entry.phantom, $idle)
    $session = ''
    if ($cfg.repos -and $cfg.repos.PSObject.Properties.Name -contains $repo) {
      $session = [string]$cfg.repos.$repo
    }
    if ($entry.running -gt 0 -or $entry.open -eq 0 -or $idle -lt $threshold -or -not $session) {
      Write-Log ($line + ' -> observe') | Out-Null
      continue
    }
    $lastNudge = $null
    if ($cfg.lastNudge -and $cfg.lastNudge.PSObject.Properties.Name -contains $repo) {
      $lastNudge = Get-UtcDate ([string]$cfg.lastNudge.$repo)
    }
    $cool = if ($cfg.cooldownMinutes) { [int]$cfg.cooldownMinutes } else { $CooldownMinutes }
    if ($lastNudge -and (($Clock - $lastNudge).TotalMinutes -lt $cool)) {
      Write-Log ($line + ' -> cooldown') | Out-Null
      continue
    }
    # One run per session. Without this guard every cycle stacked another `opencode run
    # --session` on the same conductor: measured 29.11.2026, three concurrent runs at
    # 19:43, 19:53 and 20:23, duplicate dispatches in the same second and a spec
    # directory written by two authors at once.
    $liveRun = @(Get-CimInstance Win32_Process -Filter "Name='opencode.exe'" -ErrorAction SilentlyContinue |
      Where-Object { $_.CommandLine -and $_.CommandLine -match ('run\s+--session\s+' + [regex]::Escape($session)) })
    if ($liveRun.Count -gt 0) {
      Write-Log ($line + ' -> run-alive (' + $session + ')') | Out-Null
      continue
    }
    # The repository is named in the message. A nudge that says only "this repository" was
    # read by whichever conductor the session id pointed at, which is how a Kanji Flow agent
    # ended up being told to continue a harness-dashboard wave.
    $message = ('Continue the wave for repository ' + $repo + ': reconcile ran, no dispatch of this repository has been in flight for ' + $idle + ' minutes, ' + $entry.open + ' task(s) are open and ' + $entry.specOpen + ' spec item(s) still carry an unchecked box. You own ' + $repo + ' and no other repository: never dispatch, gate, merge or tick a spec of another one. Run `orca-orch.ps1 status`, pick the next wave, dispatch it and wait for every dispatch id to exit before you report. Do not ask for permission.')
    if ($DryRun) {
      Write-Log ($line + ' -> would nudge ' + $session) | Out-Null
      continue
    }
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    # Blocking, but the watchdog itself runs from an automation: a conductor turn can take
    # many minutes and the cooldown is what prevents a second nudge meanwhile.
    $out = & opencode run --session $session --auto $message 2>&1 | Out-String
    $ErrorActionPreference = $prev
    if ($LASTEXITCODE -eq 0) {
      $cfg.lastNudge | Add-Member -NotePropertyName $repo -NotePropertyValue ((Get-Date).ToUniversalTime().ToString('o')) -Force
      ($cfg | ConvertTo-Json -Depth 8) | Set-Content -LiteralPath $CfgPath -Encoding UTF8
      $nudged = $nudged + 1
      Write-Log ($line + ' -> nudged ' + $session) | Out-Null
    } else {
      Write-Log ($line + ' -> nudge failed: ' + ($out.Trim() -replace '\s+', ' ')) | Out-Null
    }
  }
  exit 0
} catch {
  Write-Log ('watchdog error: ' + $_.Exception.Message) | Out-Null
  exit 1
}
