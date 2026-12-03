# harness-in-vm task 13: a review copy of this file lives at
# .opencode/specs/proxy-budgets/producer-watchdog.ps1, because this script is outside git.
# Both files must hold the same bytes: the review copy is the only proof a diff gate sees.
# harness-watchdog.ps1 - keep the orchestration honest between waves.
#
# Three jobs, all without a model:
#   1. reconcile: record the exit of every dispatch whose worker already finished.
#      A conductor that dispatches and ends its turn never reads the exit file, so the
#      row stays `running` forever and the wave never continues (measured 27.11.2026:
#      236 of 338 `running` dispatches had an exit file on disk).
#   2. throttle: kill a dispatch that runs past its budget (proxy-budgets R6) - 40 minutes
#      wall-clock, 60 turns or 5 000 000 tokens, whichever comes first; the local coder
#      (runtime = "local") gets 25 minutes. Turns and tokens come from
#      `GET /api/ingest/queries/sessions` (harness-in-vm R6.8); an unreadable answer
#      leaves the minutes only.
#   3. nudge: when a repository has open tasks, no dispatch in flight and no activity
#      for IdleMinutes, send one continuation into the repository's conductor session
#      (opencode run --session). Cooldown keeps it from re-arming every cycle.
#
# The ingest tick (harness-in-vm R5) runs between the FX trigger and the throttle, in the
# design's order - spool, then presence, then the budget read:
#   * spool: every producer's `state/harness-ingest-spool-<source>.jsonl` is pushed to
#     `POST /api/ingest/events` in batches of 500, append-only, the byte offset kept in
#     `state/harness-ingest-spool-<source>.cursor` and moved only after a 2xx; compaction
#     only when the cursor is at the end and the producer has been silent for 30 minutes.
#   * presence: `orca terminal list --json` (the same helper that closes terminals) becomes
#     one snapshot posted to `POST /api/ingest/presence` with a 5 s timeout; a failed call
#     or `result.truncated` sends nothing, a non-202 is one line. No snapshot queue.
#   * budget: `GET /api/ingest/queries/sessions?dispatchId=` replaces `query --sql`;
#     a 503 or a timeout keeps today's "we judge by minutes only".
# The token is read in one order for both modes: `HARNESS_INGEST_TOKEN`, then
# `/etc/harness/ingest.env` (NAME=value), then mode A's
# `%USERPROFILE%\.config\opencode\secrets\harness-ingest.token`; with none the ingest
# part is skipped with one line and the three jobs above still run.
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
# would act on and writes nothing beyond an explicit -LogPath. `-DryRun` performs no
# network write (no presence post, no spool push); it probes the harness with a TCP
# connect so "not delivered" is still a decision it can print.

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
  [string]$OrchPath,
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
if (-not $OrchPath) { $OrchPath = Join-Path $PSScriptRoot 'orca-orch.ps1' }
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$DoneStatuses = @('merged', 'closed', 'abandoned', 'cancelled', 'timeout')
# A -DryRun pass may write one file: an explicit -LogPath. Without one it logs to stdout only,
# so the live harness-watchdog.log is never touched by a test.
$script:LogEnabled = -not ($DryRun -and -not $PSBoundParameters.ContainsKey('LogPath'))

# The ingest state (harness-in-vm R5). The defaults mean "nothing was read and nothing was
# sent"; the ingest step fills them, the report line reads them, `${script:IngestToken}` is
# never printed.
$script:IngestToken = ''
$script:IngestBase = ''
$script:RepoRoot = ''
$script:RepoRoots = @{}
$script:ReportPresence = 0
$script:ReportAccepted = 0
$script:ReportSpooled = 0

# ---- repository root: configuration, never a literal ----------------------
# The journal writer, the FX script and the stack defaults live in the repository checkout.
# The absolute Windows checkout used to be spelled here; it is not any more
# (harness-in-vm R5.5/R10): the checkout is found from the script's own folder (the VM unit
# deploys it inside the repo), from the state the tick already reads (every task record
# carries an absolute `spec` path), or from `ORCA_ORCH_HARNESS_DB`, the writer's override.

function Test-StackRoot([string]$Candidate) {
  # A checkout is recognised by the file `scripts/harness-env.ps1` renders `.env` from and
  # `scripts/check-compose.py` reconciles (harness-compose R2).
  if (-not $Candidate) { return $false }
  return (Test-Path -LiteralPath (Join-Path $Candidate 'ops\harness\env.example'))
}

function Get-RootFromSpecPath([string]$SpecPath) {
  # `<root>\.opencode\specs\<spec>\tasks.md` (or `.kiro`): four parents up is the checkout.
  if (-not $SpecPath) { return '' }
  $root = $SpecPath
  foreach ($step in 1..4) { $root = Split-Path -Parent $root }
  if (Test-StackRoot $root) { return $root }
  return ''
}

function Get-RootFromStateText([string]$Path) {
  # The FX step runs before the state is parsed, so a second ConvertFrom-Json of a
  # multi-megabyte document is avoided: one regex over the raw text finds the first `spec`
  # string, and `ConvertFrom-Json` unescapes it.
  if (-not $Path -or -not (Test-Path -LiteralPath $Path)) { return '' }
  try { $raw = [IO.File]::ReadAllText($Path) } catch { return '' }
  $match = [regex]::Match($raw, '"spec"\s*:\s*"((?:[^"\\]|\\.)*)"')
  if (-not $match.Success) { return '' }
  try { $path = ('"' + $match.Groups[1].Value + '"') | ConvertFrom-Json } catch { return '' }
  return (Get-RootFromSpecPath ([string]$path))
}

function Get-RepoRoot {
  if ($script:RepoRoot) { return $script:RepoRoot }
  $candidate = Split-Path -Parent $PSScriptRoot
  if (Test-StackRoot $candidate) { $script:RepoRoot = $candidate; return $script:RepoRoot }
  $script:RepoRoot = Get-RootFromStateText $StatePath
  return $script:RepoRoot
}

function Set-RepoRoots($State) {
  # One `repo -> checkout` map from the absolute `spec` paths the task records carry: the
  # watchdog nags several repositories, and each has its own checkout.
  $script:RepoRoots = @{}
  $records = @()
  if ($State -and ($State.PSObject.Properties.Name -contains 'tasks')) {
    foreach ($prop in @($State.tasks.PSObject.Properties)) { $records += $prop.Value }
  }
  if ($State -and ($State.PSObject.Properties.Name -contains 'archive')) { $records += @($State.archive) }
  foreach ($rec in $records) {
    if (-not $rec) { continue }
    $repo = [string]$rec.repo
    if (-not $repo -or $script:RepoRoots.ContainsKey($repo)) { continue }
    $root = Get-RootFromSpecPath ([string]$rec.spec)
    if ($root) { $script:RepoRoots[$repo] = $root }
  }
}

function Get-RepoRootFor([string]$Repo) {
  if ($Repo -and $script:RepoRoots.ContainsKey($Repo)) { return $script:RepoRoots[$Repo] }
  return (Get-RepoRoot)
}

$script:DetectedRoot = Get-RepoRoot
$HarnessDbCli = if ($env:ORCA_ORCH_HARNESS_DB) { [string]$env:ORCA_ORCH_HARNESS_DB }
                 elseif ($script:DetectedRoot) { Join-Path $script:DetectedRoot 'scripts\harness-db.py' }
                 else { '' }
$FxConfigScript = if ($script:DetectedRoot) { Join-Path $script:DetectedRoot 'scripts\fx-config.py' } else { '' }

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

function Get-StackSetting([string]$Name, [string]$Default = '') {
  # `ops/harness/env.example` is the documented home of the stack defaults and the file
  # `scripts/harness-env.ps1` renders the container's `.env` from; `ops/otel/install.ps1`
  # and `ops/grafana/export.ps1` read it the same way (harness-in-vm R5.5). No address or
  # port is spelled in this script.
  $root = Get-RepoRoot
  if ($root) {
    $file = Join-Path $root 'ops\harness\env.example'
    if (Test-Path -LiteralPath $file) {
      foreach ($line in @(Get-Content -LiteralPath $file -ErrorAction SilentlyContinue)) {
        $text = ([string]$line).Trim()
        if (-not $text -or $text.StartsWith('#')) { continue }
        $at = $text.IndexOf('=')
        if ($at -lt 1) { continue }
        if ($text.Substring(0, $at).Trim() -cne $Name) { continue }
        return $text.Substring($at + 1).Trim()
      }
    }
  }
  return $Default
}

function Get-HarnessBase {
  $stackHost = if ($env:STACK_HOST) { [string]$env:STACK_HOST } else { Get-StackSetting 'STACK_HOST' '127.0.0.1' }
  $port = if ($env:HARNESS_PORT) { [string]$env:HARNESS_PORT } else { Get-StackSetting 'HARNESS_PORT' '8787' }
  return ('http://{0}:{1}' -f $stackHost, $port)
}

function Get-IngestToken {
  # One order for both modes (harness-in-vm R5.5/R13.5): the environment, then the VM's
  # `/etc/harness/ingest.env` (`NAME=value`), then mode A's token file. The value is
  # returned and never printed; no branch prints the file either.
  if ($env:HARNESS_INGEST_TOKEN) { return [string]$env:HARNESS_INGEST_TOKEN }
  $envFile = '/etc/harness/ingest.env'
  if (Test-Path -LiteralPath $envFile) {
    try {
      foreach ($line in @(Get-Content -LiteralPath $envFile -ErrorAction Stop)) {
        $text = ([string]$line).Trim()
        if (-not $text -or $text.StartsWith('#')) { continue }
        $at = $text.IndexOf('=')
        if ($at -lt 1) { continue }
        if ($text.Substring(0, $at).Trim() -cne 'HARNESS_INGEST_TOKEN') { continue }
        $value = $text.Substring($at + 1).Trim()
        if ($value) { return $value }
      }
    } catch { }
  }
  $modeA = Join-Path $env:USERPROFILE '.config\opencode\secrets\harness-ingest.token'
  if (Test-Path -LiteralPath $modeA) {
    try {
      $value = ([IO.File]::ReadAllText($modeA)).Trim()
      if ($value) { return $value }
    } catch { }
  }
  return ''
}

function Format-Reason([string]$Text, [int]$Limit = 120) {
  # A refusal is one line, and it never carries a body: the routes answer 401 without a
  # reason on purpose, and a printed body is how a token would leak into a log.
  $reason = ([string]$Text -replace '\s+', ' ').Trim()
  if ($reason.Length -gt $Limit) { $reason = $reason.Substring(0, $Limit) }
  return $reason
}

function Invoke-IngestRequest([string]$Method, [string]$Url, [string]$Token, $Body = $null) {
  # $Body is untyped on purpose: [string]$null is '', and an empty string would be sent
  # as a body on a GET - the route then refuses the request before it is read.
  # One shape for all three routes: a 5 s timeout, one header, bytes so PowerShell 5.1
  # cannot re-encode the payload, no keep-alive (the ingest answers close the connection)
  # and no proxy (a loopback address must never take the machine's proxy path). A refusal is
  # data - nothing here raises to the caller.
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $response = $null
  try {
    $web = [System.Net.WebRequest]::Create($Url)
    $web.Method = $Method
    $web.Timeout = 5000
    $web.ReadWriteTimeout = 5000
    $web.Proxy = $null
    $web.KeepAlive = $false
    $web.Headers['X-Harness-Token'] = $Token
    if ($null -ne $Body) {
      $payload = [Text.Encoding]::UTF8.GetBytes($Body)
      $web.ContentType = 'application/json; charset=utf-8'
      $web.ContentLength = $payload.Length
      $stream = $web.GetRequestStream()
      try { $stream.Write($payload, 0, $payload.Length) } finally { $stream.Close() }
    }
    $response = $web.GetResponse()
    $code = [int]$response.StatusCode
    $reader = New-Object IO.StreamReader($response.GetResponseStream(), [Text.Encoding]::UTF8)
    try { $text = $reader.ReadToEnd() } finally { $reader.Close() }
    return [pscustomobject]@{ code = $code; body = [string]$text; error = $null }
  } catch [System.Net.WebException] {
    $code = 0
    try { if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode } } catch { $code = 0 }
    return [pscustomobject]@{ code = $code; body = ''; error = $_.Exception.Message }
  } catch {
    return [pscustomobject]@{ code = 0; body = ''; error = $_.Exception.Message }
  } finally {
    if ($response) { try { $response.Close() } catch { } }
    $ErrorActionPreference = $prev
  }
}

function Test-HarnessReachable([string]$Base) {
  # `-DryRun` posts nothing; a TCP connect is the one read that lets it print the decision
  # "not delivered (connection refused)" without sending a snapshot.
  try {
    $uri = [Uri]$Base
    $client = New-Object System.Net.Sockets.TcpClient
    try {
      $task = $client.ConnectAsync($uri.Host, $uri.Port)
      if (-not $task.Wait(1000)) { return $false }
      return [bool]$client.Connected
    } finally { $client.Close() }
  } catch {
    return $false
  }
}

function Get-PresenceSnapshot([datetime]$Clock) {
  # R5.1/R5.2: the same helper that closes terminals. "Not collected" stays a fact: a
  # failed call, a non-JSON answer or `result.truncated` sends nothing at all, and an empty
  # list is sent only when the call succeeded and Orca really names no terminals.
  $called = Invoke-OrcaCli @('terminal', 'list', '--json')
  if (-not $called.ok) {
    return [pscustomobject]@{ ok = $false; reason = (Format-Reason $called.error); terminals = @() }
  }
  $doc = $null
  try { $doc = ($called.output | ConvertFrom-Json) } catch {
    return [pscustomobject]@{ ok = $false; reason = 'not JSON'; terminals = @() }
  }
  if ($null -eq $doc -or -not ($doc.PSObject.Properties.Name -contains 'result')) {
    return [pscustomobject]@{ ok = $false; reason = 'no result'; terminals = @() }
  }
  $result = $doc.result
  if ($null -eq $result -or -not ($result.PSObject.Properties.Name -contains 'terminals')) {
    return [pscustomobject]@{ ok = $false; reason = 'no result.terminals'; terminals = @() }
  }
  if (($result.PSObject.Properties.Name -contains 'truncated') -and $result.truncated) {
    return [pscustomobject]@{ ok = $false; reason = 'truncated'; terminals = @() }
  }
  $terminals = @()
  foreach ($terminal in @($result.terminals)) {
    if (-not $terminal) { continue }
    $handle = [string]$terminal.handle
    $title = [string]$terminal.title
    if (-not $handle.Trim() -or -not $title.Trim()) { continue }
    $status = if ($terminal.connected) { 'connected' } else { 'disconnected' }
    $lastOutputAt = $null
    if ($null -ne $terminal.lastOutputAt -and "$($terminal.lastOutputAt)" -ne '') {
      try {
        $lastOutputAt = [DateTimeOffset]::FromUnixTimeMilliseconds([int64]$terminal.lastOutputAt).UtcDateTime.ToString('o')
      } catch { $lastOutputAt = $null }
    }
    $terminals += [ordered]@{ handle = $handle; title = $title
                              status = $status; lastOutputAt = $lastOutputAt }
  }
  return [pscustomobject]@{ ok = $true; reason = $null; terminals = $terminals
                            pushedAt = $Clock.ToString('o') }
}

function Send-Presence([string]$Token, [string]$Base, $Snapshot) {
  # R5.3: one post, 5 s; every outcome except 202 is one line and exit 0. There is no
  # snapshot queue - the next tick is the retry.
  $body = [ordered]@{ pushedAt = $Snapshot.pushedAt; source = 'watchdog'
                      terminals = @($Snapshot.terminals) }
  $json = ConvertTo-Json -InputObject $body -Depth 6 -Compress
  return (Invoke-IngestRequest 'POST' ($Base + '/api/ingest/presence') $Token $json)
}

# R5.4: one spool file per producer, one cursor per file, batches of 500.
$script:SpoolSources = @('watchdog', 'harness-db', 'harness-ingest')
$script:SpoolBatch = 500

function Get-SpoolMax {
  # `HARNESS_INGEST_SPOOL_MAX_EVENTS`, default 20000; a bad value falls back to the default.
  $raw = $env:HARNESS_INGEST_SPOOL_MAX_EVENTS
  if ($raw) {
    $n = 0
    if ([int]::TryParse([string]$raw, [ref]$n) -and $n -ge 0) { return $n }
  }
  return 20000
}

function Get-SpoolSummary($PerSource) {
  # `watchdog 2, harness-db 0, harness-ingest 5` - the report's parenthesised half.
  $parts = @()
  foreach ($name in $script:SpoolSources) {
    $count = 0
    if ($PerSource -and $PerSource.Contains($name)) { $count = [int]$PerSource[$name] }
    $parts += ('{0} {1}' -f $name, $count)
  }
  return ($parts -join ', ')
}

function Get-SpoolLines([byte[]]$Bytes, [int64]$Offset) {
  # Complete lines only: a producer that is mid-write leaves no `\n`, and that tail waits
  # for the next tick instead of being sent half-written.
  $lines = New-Object System.Collections.Generic.List[object]
  $start = [int64]$Offset
  for ($i = [int64]$Offset; $i -lt $Bytes.Length; $i++) {
    if ($Bytes[$i] -ne 10) { continue }
    $length = [int64]($i - $start + 1)
    $text = [Text.Encoding]::UTF8.GetString($Bytes, [int]$start, [int]($length - 1))
    $lines.Add([pscustomobject]@{ text = $text.TrimEnd([char]13); bytes = $length })
    $start = $i + 1
  }
  return $lines.ToArray()
}

function Get-SpoolCursor([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return [int64]0 }
  try {
    $n = [int64]0
    $text = ([IO.File]::ReadAllText($Path)).Trim()
    if ([int64]::TryParse($text, [ref]$n) -and $n -ge 0) { return $n }
  } catch { }
  return [int64]0
}

function Set-SpoolCursor([string]$Path, [int64]$Offset) {
  [IO.File]::WriteAllText($Path, [string]$Offset, $Utf8NoBom)
}

function Send-Spool([string]$Token, [string]$Base) {
  # R5.4: append-only, one file per producer, one byte cursor each, batches of 500 until the
  # first non-2xx, and the cursor moves only after a 2xx. In `-DryRun` nothing is written and
  # nothing is posted: the same read produces the decision line.
  $max = Get-SpoolMax
  $totals = [ordered]@{ accepted = 0; spooled = 0; dropped = 0; perSource = [ordered]@{} }
  foreach ($source in $script:SpoolSources) {
    $path = Join-Path $StateDir ('harness-ingest-spool-{0}.jsonl' -f $source)
    $cursorPath = Join-Path $StateDir ('harness-ingest-spool-{0}.cursor' -f $source)
    $totals.perSource[$source] = 0
    if (-not (Test-Path -LiteralPath $path)) { continue }
    $bytes = $null
    try { $bytes = [IO.File]::ReadAllBytes($path) } catch { continue }
    $cursor = Get-SpoolCursor $cursorPath
    if ($cursor -gt $bytes.Length) { $cursor = 0 }
    $lines = @(Get-SpoolLines $bytes $cursor)
    $totals.spooled += $lines.Count
    $totals.perSource[$source] = $lines.Count
    if ($lines.Count -eq 0) {
      # Nothing pending, but a silent spool whose cursor is already at the end can still be
      # compacted (R5.4: three quiet ticks, mtime older than 30 minutes, by rename).
      if (-not $DryRun -and $cursor -ge $bytes.Length) {
        Remove-SilentSpool $source $path $cursorPath
      }
      continue
    }

    # R5.4: the ceiling drops the oldest events. Append-only forbids truncating the file, so
    # "drop" means the read offset skips them; one line says how many, per tick.
    if ($lines.Count -gt $max) {
      $drop = $lines.Count - $max
      for ($k = 0; $k -lt $drop; $k++) { $cursor += [int64]$lines[$k].bytes }
      if ($drop -ge $lines.Count) { $lines = @() } else { $lines = @($lines[$drop..($lines.Count - 1)]) }
      $totals.dropped += $drop
      $verb = if ($DryRun) { 'spool: would drop' } else { 'spool: dropped' }
      Write-Log ('{0} {1} oldest event(s) of {2} (HARNESS_INGEST_SPOOL_MAX_EVENTS={3})' -f $verb, $drop, $source, $max)
    }

    if ($DryRun) { continue }

    $index = 0
    $stopped = $false
    while ($index -lt $lines.Count -and -not $stopped) {
      $take = [Math]::Min($script:SpoolBatch, $lines.Count - $index)
      $batch = @($lines[$index..($index + $take - 1)])
      $events = @()
      $moved = [int64]0
      $bad = 0
      foreach ($line in $batch) {
        $moved += [int64]$line.bytes
        if (-not ([string]$line.text).Trim()) { continue }
        $event = $null
        try { $event = ($line.text | ConvertFrom-Json) } catch { $bad = $bad + 1; continue }
        if (-not $event -or -not $event.id -or -not $event.kind) { $bad = $bad + 1; continue }
        $events += $event
      }
      if ($bad -gt 0) {
        # A line that will never parse must not block the queue behind it; it is dropped and
        # counted, and the producer that wrote it is the one to fix.
        Write-Log ('spool: dropped {0} unparsable line(s) of {1}' -f $bad, $source)
      }
      if ($events.Count -gt 0) {
        $json = ConvertTo-Json -InputObject ([ordered]@{ source = $source; events = $events }) -Depth 10 -Compress
        $answer = Invoke-IngestRequest 'POST' ($Base + '/api/ingest/events') $Token $json
        if ($answer.code -lt 200 -or $answer.code -ge 300) {
          $why = if ($answer.code) { [string]$answer.code } else { Format-Reason $answer.error }
          Write-Log ('spool: {0} stopped at {1}' -f $source, $why)
          $stopped = $true
          break
        }
        $totals.accepted += $events.Count
      }
      $cursor += $moved
      Set-SpoolCursor $cursorPath $cursor
      $index += $take
    }
    if ($stopped) { continue }
    if ($cursor -ge $bytes.Length) { Remove-SilentSpool $source $path $cursorPath }
  }
  return [pscustomobject]$totals
}

function Remove-SilentSpool([string]$Source, [string]$Path, [string]$CursorPath) {
  # R5.4: compaction only when the cursor sits at the end and the producer has been silent for
  # three ticks (mtime older than 30 minutes); the file is renamed and removed, and a failed
  # rename is not a loss. The cursor goes with the file, or the next append (a shorter file)
  # would be read past its end.
  $age = (Get-Date) - (Get-Item -LiteralPath $Path).LastWriteTime
  if ($age.TotalMinutes -lt 30) { return }
  $older = $Path + '.compacting'
  try {
    Move-Item -LiteralPath $Path -Destination $older -Force
    Remove-Item -LiteralPath $older -Force
    Remove-Item -LiteralPath $CursorPath -Force -ErrorAction SilentlyContinue
    Write-Log ('spool: compacted {0}' -f $Source)
  } catch {
    Write-Log ('spool: compaction of {0} failed: {1}' -f $Source, (Format-Reason $_.Exception.Message))
  }
}

function Get-SessionRows([string]$DispatchId) {
  # R6.8: the one journal read the host keeps. A `503` (the store is unavailable), a timeout
  # and a refusal all end in `$null` - that is the "judge by minutes only" degradation, not
  # an empty answer. The route answers `{sessions: [{dispatchId, turns, tokens}]}`; the
  # throttle's shape wants the column names, so the rows are mapped back here.
  if (-not $script:IngestToken) { return $null }
  $url = $script:IngestBase + '/api/ingest/queries/sessions'
  if ($DispatchId) { $url += '?dispatchId=' + [Uri]::EscapeDataString($DispatchId) }
  $answer = Invoke-IngestRequest 'GET' $url $script:IngestToken
  if ($answer.code -ne 200) { return $null }
  $parsed = $null
  try { $parsed = ($answer.body | ConvertFrom-Json) } catch { return $null }
  if ($null -eq $parsed -or -not ($parsed.PSObject.Properties.Name -contains 'sessions')) { return $null }
  $rows = @()
  foreach ($row in @($parsed.sessions)) {
    if (-not $row) { continue }
    $rows += [pscustomobject]@{
      dispatch_id = [string]$row.dispatchId
      turns = $row.turns
      tokens_in = $row.tokens
      tokens_out = 0
      cache_read = 0
      cache_write = 0
    }
  }
  return ,$rows
}

function Invoke-OrcaCli([string[]]$OArgs) {
  # A refusal is data, never a stopped sweep (R6.5): the caller puts the text in payload.killError
  # and still writes the event, the timeout status and the state change. `output` is the
  # helper's stdout, so `terminal list --json` uses the same call as `terminal close`.
  $exe = Get-Command orca -ErrorAction SilentlyContinue
  if (-not $exe) { return [pscustomobject]@{ ok = $false; error = 'orca CLI not found in PATH'; output = '' } }
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $out = (& $exe.Source @OArgs 2>&1 | Out-String)
  $code = $LASTEXITCODE
  $ErrorActionPreference = $prev
  if ($code -ne 0) { return [pscustomobject]@{ ok = $false; error = (($out -replace '\s+', ' ').Trim()); output = $out } }
  return [pscustomobject]@{ ok = $true; error = $null; output = $out }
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

  # ---- 1b. ingest: spool, then presence (harness-in-vm R5) -------------------
  # The order is the design's, and it is not accidental: history (the spool) cannot be
  # recovered, so it goes first; presence is cheap to retry on the next tick; the budget
  # read below only decides a kill and may degrade to minutes.
  $script:IngestBase = Get-HarnessBase
  $script:IngestToken = Get-IngestToken
  if (-not $script:IngestToken) {
    # R5.5: without a token nothing is sent - and the tick still does its three jobs, so a
    # host without the secret never loses reconcile, throttle or nudge.
    Write-Log 'ingest: no token, skipped'
  }
  $spool = $null
  if ($DryRun) {
    # R5.7/R7.2: a dry pass prints decisions and posts nothing, with or without a token.
    $spool = Send-Spool $script:IngestToken $script:IngestBase
    $script:ReportSpooled = [int]$spool.spooled
    Write-Log ('spool: would send {0} event(s) ({1})' -f $spool.spooled, (Get-SpoolSummary $spool.perSource))
    $snapshot = Get-PresenceSnapshot $Clock
    if (-not $snapshot.ok) {
      Write-Log ('presence: not collected (' + $snapshot.reason + ')')
    } else {
      $script:ReportPresence = @($snapshot.terminals).Count
      if (-not (Test-HarnessReachable $script:IngestBase)) {
        Write-Log 'presence: not delivered (connection refused)'
      } else {
        Write-Log ('presence: would post {0} terminal(s)' -f $script:ReportPresence)
      }
    }
    Write-Log 'budget: would query sessions over HTTP'
  } elseif ($script:IngestToken) {
    $spool = Send-Spool $script:IngestToken $script:IngestBase
    $script:ReportAccepted = [int]$spool.accepted
    $script:ReportSpooled = [int]$spool.spooled
    Write-Log ('spool: {0} accepted of {1} in the spools ({2})' -f $spool.accepted, $spool.spooled, (Get-SpoolSummary $spool.perSource))
    $snapshot = Get-PresenceSnapshot $Clock
    if (-not $snapshot.ok) {
      Write-Log ('presence: not collected (' + $snapshot.reason + ')')
    } else {
      $script:ReportPresence = @($snapshot.terminals).Count
      $answer = Send-Presence $script:IngestToken $script:IngestBase $snapshot
      if ($answer.code -ne 202) {
        $why = if ($answer.code) { [string]$answer.code } else { Format-Reason $answer.error }
        Write-Log ('presence: not delivered (' + $why + ')')
      } else {
        Write-Log ('presence: delivered ' + $script:ReportPresence + ' terminal(s)')
      }
    }
  }
  # R5.7: one report line, no token, no bodies, no secret paths.
  Write-Log ('presence: {0} terminals, events: {1}/{2}' -f $script:ReportPresence, $script:ReportAccepted, $script:ReportSpooled)

  if (-not (Test-Path -LiteralPath $StatePath)) { Write-Log 'no orchestration state'; exit 0 }
  $state = (Get-Content -LiteralPath $StatePath -Raw -Encoding UTF8 | ConvertFrom-Json)
  Set-RepoRoots $state

  # ---- 1c. throttle ---------------------------------------------------------
  # R6: a dispatch past its budget is killed first and judged by its row second - the conductor
  # decides re-issue or post-mortem (R6.8), the watchdog only makes the fact true.
  $budgetRows = 0
  $budgetFailed = $false
  foreach ($prop in @($state.tasks.PSObject.Properties)) {
    $rec = $prop.Value
    $key = [string]$prop.Name
    foreach ($d in @($rec.dispatches)) {
      if (-not $d) { continue }
      if ([string]$d.status -ne 'running') { continue }
      # R6.8: the sessions of this dispatch, read over HTTP; `$null` is "could not read" and
      # keeps the minutes-only degradation, an empty list is "no rows for it". `-DryRun`
      # posts nothing and reads nothing over the wire: its budget line is a decision.
      $sessions = $null
      if (-not $DryRun) {
        $sessions = Get-SessionRows ([string]$d.id)
        if ($null -eq $sessions) { $budgetFailed = $true } else { $budgetRows += @($sessions).Count }
      }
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
  if (-not $DryRun -and $script:IngestToken) {
    if ($budgetFailed) {
      Write-Log 'budget: not read (harness unavailable); judging by minutes only'
    } else {
      Write-Log ('budget: {0} session row(s) by HTTP' -f $budgetRows)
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
    # The checkout of this repository comes from the state (its task records name absolute
    # spec paths); without a usable root the spec scan and the commit check are skipped.
    $repoRoot = Get-RepoRootFor $repo
    $root = if ($repoRoot) { Join-Path $repoRoot '.opencode\specs' } else { '' }
    if (-not $root -or -not (Test-Path -LiteralPath $root)) { continue }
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
      if ($repoRoot -and (Test-Path -LiteralPath $repoRoot)) {
        $headStamp = & git -C $repoRoot log -1 --format=%cI 2>$null
        $headMoment = Get-UtcDate ([string]$headStamp)
        if ($headMoment -and (-not $repos[$repo].last -or $headMoment -gt $repos[$repo].last)) {
          $repos[$repo].last = $headMoment
        }
      }
    }
  }

  # A deliberate stop outranks every nudge: `state/harness-pause.json` is written by a human (or by
  # `nudge-conductor.ps1` when it sees the provider refusing) and holds `until` plus a reason.
  # Measured 01.12.2026: the OpenCode Go weekly limit went at 22:54, workers died in seconds, and
  # "nothing is running" was true but meaningless - the watchdog kept nudgeing a queue that could
  # not start. One pause file, honoured by both loops, is the brake.
  $pauseFile = Join-Path $StateDir 'harness-pause.json'
  if (Test-Path -LiteralPath $pauseFile) {
    $pauseUntil = $null
    try {
      $pause = Get-Content -Raw -LiteralPath $pauseFile | ConvertFrom-Json
      if ($pause.until) { $pauseUntil = Get-UtcDate ([string]$pause.until) }
      $pauseReason = [string]$pause.reason
    } catch { $pauseReason = 'unreadable pause file' }
    if (-not $pauseUntil -or $pauseUntil -gt $Clock) {
      Write-Log ('paused until ' + $(if ($pauseUntil) { $pauseUntil.ToString('o') } else { 'resume' }) + ': ' + $pauseReason) | Out-Null
      # The kill sweep above has already run; only the nudges are held back, and there is
      # nothing after them to persist.
      exit 0
    }
    Remove-Item -LiteralPath $pauseFile -ErrorAction SilentlyContinue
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
  Write-Log ('watchdog error: ' + $_.Exception.Message + ' (line ' + $_.InvocationInfo.ScriptLineNumber + ')') | Out-Null
  exit 1
}
