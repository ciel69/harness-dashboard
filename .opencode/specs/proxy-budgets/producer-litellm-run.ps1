<#
litellm-run.ps1 - proxy-budgets task 4: the LiteLLM proxy as a local service on 127.0.0.1:4000.

Spec: .opencode/specs/proxy-budgets (tasks.md item 4; requirements 5.1-5.5; design.md "scripts/litellm-run.ps1").
The review copy committed with the task is .opencode/specs/proxy-budgets/producer-litellm-run.ps1 and holds
the same content as this live file (git may normalise its line endings on checkout).

  litellm-run.ps1 start    litellm --config <litellm.config.yaml> --port 4000,
                           stdout+stderr appended to ~/.config/opencode/state/litellm.log,
                           the process pid written to ~/.config/opencode/state/litellm.pid;
                           requires LITELLM_DATABASE_URL (see Environment); after the process answers
                           liveliness, the budget store is probed through GET /key/list and a failure
                           stops the process it just started and exits 1
  litellm-run.ps1 stop     kills the process recorded in state/litellm.pid (with its process tree)
  litellm-run.ps1 status   {"port":4000,"pid":<pid>,"healthy":true|false,"config":"<path>"};
                           exit code 1 when healthy is false
                           (a failure of `start` adds "error":"<reason>" to the same JSON)

Health has two halves, and both must hold before `start` reports healthy:true.

Liveliness: GET http://127.0.0.1:4000/health/liveliness answers 200; no model is called, and it never
touches the database. Measured 2026-12-02: a proxy with an unreachable budget store answered liveliness
200 forever while every budget call would have died, so liveliness alone is not a readiness signal.

Readiness: GET http://127.0.0.1:4000/key/list with the master key in the Authorization header hits the
budget store itself. A non-200 there (or a connection failure) means the DSN in LITELLM_DATABASE_URL is
wrong or the store is down: `start` stops the process it just started, writes the reason to
state/litellm.log and exits 1, and `status` reports healthy:false instead of a green process. The 2026-12-02
defect this closes: `start` with LITELLM_DATABASE_URL removed printed a green JSON built from a proxy
somebody else had started, which read as success.

Why cmd.exe: Windows PowerShell's Start-Process refuses to point standard output and standard error at the
same file, and reading the two redirected pipes from this script would stop the moment the script exits -
a service launcher must not depend on its launcher staying alive to drain a pipe. So the child is started
through the system command interpreter with `>> log 2>&1`, which merges both streams in the filesystem and
keeps the log growing while nobody is watching. The pid file holds the litellm process itself (the first
child of the wrapper), not the wrapper, so `stop` kills exactly what it recorded; the wrapper exits by
itself once its child is gone.

Environment: the child is started with the PROVIDER keys loaded from ~/.config/opencode/secrets/*.key into its
environment (requirement 5.4), never from the config file, so the config carries no secret. The two secrets are
kept apart on purpose (task 8, measured 2026-12-01): LITELLM_DEEP_KEY and LITELLM_FLASH_KEY carry the PlusVibe
provider key (secrets/plusvibe.key) and LITELLM_BOTS_KEY the DeepSeek provider key (secrets/deepseek.key),
because litellm.config.yaml sends those variables UPSTREAM as the provider credential. The LiteLLM VIRTUAL lane
keys (secrets/litellm-<lane>.key) belong to the CLIENT (opencode.jsonc, {file:...}) and never enter this
process's environment: sending one upstream is exactly what refused every paid call on 2026-12-01
(litellm.AuthenticationError while the proxy answered healthy:true). LITELLM_MASTER_KEY is loaded the same way
because the config reads os.environ/LITELLM_MASTER_KEY (litellm.config.yaml:161) and the proxy refuses to start
without it. The config directory goes on the child's PYTHONPATH because litellm_settings.callbacks names a
module that sits next to the config (litellm.config.yaml:135-139).

LITELLM_DATABASE_URL is NOT loaded here and has no default: `start` refuses with exit 1 when it is unset
(harness-compose task 3; PowerShell 5.1 deletes a variable on an empty assignment, so "empty" and "unset" are
one state). The config reads general_settings.database_url as os.environ/LITELLM_DATABASE_URL because the same
file serves two paths that need different DSNs - the container `litellm-db:5432` behind compose, and this host
process, which can only reach the loopback port published by that container. On this path set it to
postgresql://litellm:litellm@127.0.0.1:15440/litellm; substituting a default here would silently open a
different budget store instead of refusing. The refusal prints healthy:false (never the health of a proxy
somebody started earlier) and carries "error":"<reason>", so a green line cannot be mistaken for success.
#>

[CmdletBinding()]
param(
  [Parameter(Position = 0)]
  [ValidateSet('start', 'stop', 'status')]
  [string]$Command = 'status',

  # Config the proxy is started with. Defaults to the live proxy config; an explicit path is what the
  # "missing config" acceptance case uses instead of touching the real file.
  [string]$Config,

  # How long `start` waits for the health endpoint before it reports failure. A cold start runs the Prisma
  # migration check inside the proxy (252 migrations, measured 2026-12-01: ~100 s), a warm start ~10 s.
  [int]$TimeoutSec = 240
)

$ErrorActionPreference = 'Stop'

$RootDir       = Join-Path $env:USERPROFILE '.config\opencode'
$StateDir      = Join-Path $RootDir 'state'
$SecretsDir    = Join-Path $RootDir 'secrets'
$DefaultConfig = Join-Path $RootDir 'scripts\litellm.config.yaml'
$LogPath       = Join-Path $StateDir 'litellm.log'
$PidPath       = Join-Path $StateDir 'litellm.pid'
$Port          = 4000
$HealthUrl     = "http://127.0.0.1:$Port/health/liveliness"
$ReadyUrl      = "http://127.0.0.1:$Port/key/list"
$MasterKeyFile = Join-Path $SecretsDir 'litellm-master.key'

# Variable name in the child environment -> file the value is read from.
# These are PROVIDER credentials, sent upstream by litellm.config.yaml `api_key: os.environ/<name>`.
# The virtual lane keys (secrets/litellm-<lane>.key) are the client's and must never appear here.
$KeyFiles = [ordered]@{
  'LITELLM_DEEP_KEY'   = 'plusvibe.key'
  'LITELLM_FLASH_KEY'  = 'plusvibe.key'
  'LITELLM_BOTS_KEY'   = 'deepseek.key'
  'LITELLM_MASTER_KEY' = 'litellm-master.key'
}

$script:ExitCode = 0
$script:LogFallback = Join-Path $StateDir 'litellm-run.log'
# Lines the launcher owed state/litellm.log while the running proxy held it exclusively (measured
# 2026-12-02: neither Add-Content, nor a shared FileStream, nor a second cmd append can write to it).
# They are queued here and moved into the journal by Sync-PendingLog as soon as the journal is free, so
# "the variable name is in state/litellm.log" holds even when the refusal happens beside a live proxy.
$script:PendingPath = Join-Path $StateDir 'litellm-run.pending'

function Add-LogLine {
  param(
    [Parameter(Mandatory = $true)][string]$Path,
    [Parameter(Mandatory = $true)][string]$Line
  )
  # Plain append first: it is the normal case (nothing holds the file).
  try {
    Add-Content -LiteralPath $Path -Value $Line -Encoding UTF8 -ErrorAction Stop
    return $true
  } catch { }

  # While the proxy runs, the wrapper that owns its redirection holds state/litellm.log and a plain append
  # is denied ("the file is being used by another process"). A shared append handle gets the launcher's own
  # line into the same file the operator reads, which is what a refusal must do: the variable name has to be
  # in state/litellm.log even when a proxy from an earlier run is still writing there.
  $bytes = [System.Text.Encoding]::UTF8.GetBytes($Line + [Environment]::NewLine)
  for ($attempt = 0; $attempt -lt 6; $attempt++) {
    $stream = $null
    try {
      $stream = [System.IO.FileStream]::new($Path, [System.IO.FileMode]::Append, [System.IO.FileAccess]::Write, [System.IO.FileShare]::ReadWrite)
      $stream.Write($bytes, 0, $bytes.Length)
      $stream.Flush()
      return $true
    } catch {
      Start-Sleep -Milliseconds 150
    } finally {
      if ($null -ne $stream) { $stream.Dispose() }
    }
  }
  return $false
}

function Write-Log {
  param(
    [Parameter(Mandatory = $true)][string]$Text,
    [ValidateSet('info', 'warn', 'error')][string]$Level = 'info'
  )
  $line = '{0} [{1}] {2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Level.ToUpperInvariant(), $Text
  if (-not (Test-Path -LiteralPath $StateDir)) {
    New-Item -ItemType Directory -Path $StateDir -Force | Out-Null
  }
  if (Add-LogLine -Path $LogPath -Line $line) { return }
  # The journal is held by a running proxy: keep the line for the journal (Sync-PendingLog) and write the
  # sidecar copy so the operator sees it immediately.
  try { Add-Content -LiteralPath $script:PendingPath -Value $line -Encoding UTF8 -ErrorAction Stop } catch { }
  [void](Add-LogLine -Path $script:LogFallback -Line $line)
}

function Sync-PendingLog {
  # Move queued launcher lines into state/litellm.log once the running proxy releases it. Skipped while the
  # proxy answers, because its wrapper holds the file and every attempt would just wait out the retry loop.
  if (-not (Test-Path -LiteralPath $script:PendingPath)) { return }
  if (Test-Health) { return }
  $lines = @()
  try { $lines = @(Get-Content -LiteralPath $script:PendingPath -ErrorAction Stop) } catch { return }
  if ($lines.Count -eq 0) {
    Remove-Item -LiteralPath $script:PendingPath -Force -ErrorAction SilentlyContinue
    return
  }
  foreach ($queued in $lines) {
    if (-not (Add-LogLine -Path $LogPath -Line $queued)) { return }
  }
  Remove-Item -LiteralPath $script:PendingPath -Force -ErrorAction SilentlyContinue
}

function Resolve-ConfigPath {
  $candidate = if ([string]::IsNullOrWhiteSpace($Config)) { $DefaultConfig } else { $Config }
  if (-not [System.IO.Path]::IsPathRooted($candidate)) {
    $candidate = Join-Path (Get-Location).ProviderPath $candidate
  }
  return [System.IO.Path]::GetFullPath($candidate)
}

function Test-ServiceProcess {
  param([Parameter(Mandatory = $true)][int]$ProcessId)
  $info = Get-CimInstance Win32_Process -Filter ("ProcessId={0}" -f $ProcessId) -ErrorAction SilentlyContinue
  if (-not $info) { return $false }
  if ([string]$info.CommandLine -match 'litellm') { return $true }
  # Windows recycles pids: a recorded pid that now belongs to something else must never be killed. The
  # proxy port is the second witness, for a process whose command line could not be read.
  $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  return ($null -ne $listener -and [int]$listener.OwningProcess -eq $ProcessId)
}

function Get-TrackedProcessId {
  if (-not (Test-Path -LiteralPath $PidPath)) { return $null }
  $raw = ''
  try { $raw = (Get-Content -LiteralPath $PidPath -Raw).Trim() } catch { return $null }
  $n = 0
  if (-not [int]::TryParse($raw, [ref]$n)) { return $null }
  if (-not (Get-Process -Id $n -ErrorAction SilentlyContinue)) { return $null }
  if (-not (Test-ServiceProcess -ProcessId $n)) { return $null }
  return $n
}

function Set-TrackedProcessId {
  param([Parameter(Mandatory = $true)][int]$ProcessId)
  Set-Content -LiteralPath $PidPath -Value $ProcessId -Encoding Ascii -NoNewline
}

function Clear-TrackedProcessId {
  if (Test-Path -LiteralPath $PidPath) { Remove-Item -LiteralPath $PidPath -Force }
}

function Test-Health {
  try {
    $response = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 4 -ErrorAction Stop
    return ([int]$response.StatusCode -eq 200)
  } catch {
    return $false
  }
}

function Get-MasterKey {
  # Read from the file, never from $env:PROCESS, so `status` can probe the store without having been the
  # process that loaded the keys (a master key left in a caller's environment would also be a leak).
  if (-not (Test-Path -LiteralPath $MasterKeyFile)) { return $null }
  try {
    $value = (Get-Content -Raw -LiteralPath $MasterKeyFile).Trim()
  } catch {
    return $null
  }
  if ([string]::IsNullOrWhiteSpace($value)) { return $null }
  return $value
}

function Test-DatabaseReady {
  # Liveliness never touches the budget store; /key/list does. A proxy with a dead DSN answers liveliness
  # 200 and dies on every budget call, which is the exact silent-green this spec exists to remove (measured
  # 2026-12-02). Returns @{ Ok = <bool>; Detail = <why not> }, never throws.
  $key = Get-MasterKey
  if (-not $key) {
    return @{ Ok = $false; Detail = ('master key file {0} is missing or empty, so {1} cannot be probed' -f $MasterKeyFile, $ReadyUrl) }
  }
  try {
    $response = Invoke-WebRequest -Uri $ReadyUrl -Headers @{ Authorization = ('Bearer {0}' -f $key) } `
      -UseBasicParsing -TimeoutSec 15 -ErrorAction Stop
    if ([int]$response.StatusCode -eq 200) { return @{ Ok = $true; Detail = '' } }
    return @{ Ok = $false; Detail = ('{0} answered HTTP {1}' -f $ReadyUrl, [int]$response.StatusCode) }
  } catch {
    $detail = $_.Exception.Message
    if ($_.Exception.PSObject.Properties['Response'] -and $_.Exception.Response) {
      $code = 0
      try { $code = [int]$_.Exception.Response.StatusCode } catch { }
      if ($code -gt 0) { $detail = ('{0} answered HTTP {1}' -f $ReadyUrl, $code) }
    }
    return @{ Ok = $false; Detail = ('{0} failed: {1}' -f $ReadyUrl, $detail) }
  }
}

function New-StatusJson {
  param(
    [bool]$Healthy,
    [string]$Reason
  )
  $tracked = Get-TrackedProcessId
  $pidValue = $null
  if ($null -ne $tracked) { $pidValue = $tracked }
  $record = [ordered]@{
    port    = $Port
    pid     = $pidValue
    healthy = $Healthy
    config  = $script:ConfigPath
  }
  if (-not [string]::IsNullOrWhiteSpace($Reason)) { $record['error'] = $Reason }
  return ($record | ConvertTo-Json -Compress)
}

function Resolve-LiteLLM {
  $command = Get-Command litellm -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($command -and $command.Source) { return @{ File = $command.Source; Prefix = @() } }

  $toolPath = Join-Path $env:USERPROFILE '.local\bin\litellm.exe'
  if (Test-Path -LiteralPath $toolPath) { return @{ File = $toolPath; Prefix = @() } }

  $uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($uv -and $uv.Source) { return @{ File = $uv.Source; Prefix = @('tool', 'run', 'litellm') } }

  return $null
}

function Find-ChildProcessId {
  param([Parameter(Mandatory = $true)][int]$ParentId)
  $child = Get-CimInstance Win32_Process -Filter ("ParentProcessId={0}" -f $ParentId) -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -notmatch '^(conhost|OpenConsole)\.exe$' } |
    Select-Object -First 1
  if ($child) { return [int]$child.ProcessId }
  return $null
}

function Invoke-Start {
  # Required precondition of this host path (harness-compose task 3): the config reads
  # general_settings.database_url as os.environ/LITELLM_DATABASE_URL, because the container path needs
  # litellm-db:5432 and this path needs the loopback 127.0.0.1:15440. No default is substituted - a
  # silently wrong DSN would open a different budget store. An empty assignment deletes the variable in
  # PowerShell 5.1, so an empty and an unset variable are one state here.
  if ([string]::IsNullOrWhiteSpace($env:LITELLM_DATABASE_URL)) {
    $reason = 'LITELLM_DATABASE_URL is not set - the config reads database_url: os.environ/LITELLM_DATABASE_URL; set it to the host DSN postgresql://litellm:litellm@127.0.0.1:15440/litellm and re-run; no proxy process launched'
    Write-Log -Level error ('start: {0}' -f $reason)
    # healthy is false whatever else is listening on the port: this call did not produce a service, and a
    # green JSON here is exactly how the 2026-12-02 run was read as success while nothing had been launched.
    Write-Output (New-StatusJson -Healthy $false -Reason $reason)
    $script:ExitCode = 1
    return
  }

  $exe = Resolve-LiteLLM
  if (-not $exe) {
    $reason = "litellm is not on PATH and uv is not available either; install it with: uv tool install 'litellm[proxy,extra_proxy]'"
    Write-Log -Level error ('start: {0}' -f $reason)
    Write-Output (New-StatusJson -Healthy $false -Reason $reason)
    $script:ExitCode = 1
    return
  }

  if (-not (Test-Path -LiteralPath $script:ConfigPath)) {
    $reason = ('config not found: {0} - no proxy process launched' -f $script:ConfigPath)
    Write-Log -Level error ('start: {0}' -f $reason)
    Write-Output (New-StatusJson -Healthy $false -Reason $reason)
    $script:ExitCode = 1
    return
  }

  $tracked = Get-TrackedProcessId
  if ($null -ne $tracked) {
    if (Test-Health) {
      $ready = Test-DatabaseReady
      if ($ready.Ok) {
        Write-Log ("start: already running (pid {0}), nothing launched" -f $tracked)
        Write-Output (New-StatusJson -Healthy $true)
        $script:ExitCode = 0
        return
      }
      $reason = ('pid {0} answers {1} but the budget store is unusable: {2}' -f $tracked, $HealthUrl, $ready.Detail)
      Write-Log -Level error ('start: {0} - not launching a second instance' -f $reason)
      Write-Output (New-StatusJson -Healthy $false -Reason $reason)
      $script:ExitCode = 1
      return
    }
    Write-Log -Level error ("start: pid {0} is alive but {1} does not answer 200; not launching a second instance (run 'stop' first)" -f $tracked, $HealthUrl)
    Write-Output (New-StatusJson -Healthy $false)
    $script:ExitCode = 1
    return
  }

  if (Test-Health) {
    $ready = Test-DatabaseReady
    if ($ready.Ok) {
      Write-Log -Level warn ("start: port {0} already answers {1} without a pid file; a foreign process owns the port, nothing launched" -f $Port, $HealthUrl)
      Write-Output (New-StatusJson -Healthy $true)
      $script:ExitCode = 0
      return
    }
    $reason = ('port {0} answers {1} without a pid file but the budget store is unusable: {2}' -f $Port, $HealthUrl, $ready.Detail)
    Write-Log -Level error ('start: {0} - nothing launched' -f $reason)
    Write-Output (New-StatusJson -Healthy $false -Reason $reason)
    $script:ExitCode = 1
    return
  }

  $missing = @()
  $loaded = @()
  foreach ($name in $KeyFiles.Keys) {
    $file = Join-Path $SecretsDir $KeyFiles[$name]
    if (-not (Test-Path -LiteralPath $file)) { $missing += $file; continue }
    $value = (Get-Content -Raw -LiteralPath $file).Trim()
    if ([string]::IsNullOrWhiteSpace($value)) { $missing += ('{0} (empty)' -f $file); continue }
    Set-Item -Path ("Env:{0}" -f $name) -Value $value
    $loaded += ('{0} <- {1} ({2} chars)' -f $name, $file, $value.Length)
  }
  if ($missing.Count -gt 0) {
    Write-Log -Level error ("start: missing or empty key file(s): {0} - no proxy process launched" -f ($missing -join '; '))
    Write-Output (New-StatusJson -Healthy $false)
    $script:ExitCode = 1
    return
  }

  $configDir = Split-Path -Parent $script:ConfigPath
  # The callbacks entry in the config names a module that lives next to the config file.
  $env:PYTHONPATH = $configDir
  # stdout/stderr go to a file, where Python would pick the ANSI code page (cp1251 here) and die on its own
  # Unicode startup banner: measured 2026-12-01, "UnicodeEncodeError: 'charmap' codec" aborted the proxy.
  $env:PYTHONIOENCODING = 'utf-8'
  $env:PYTHONUTF8 = '1'

  Write-Log ("start: config={0} port={1} litellm={2}" -f $script:ConfigPath, $Port, $exe.File)
  foreach ($line in $loaded) { Write-Log ("start: key {0}" -f $line) }

  $argParts = @()
  foreach ($part in $exe.Prefix) { $argParts += $part }
  $argParts += @('--config', $script:ConfigPath, '--port', "$Port")
  $quotedArgs = ($argParts | ForEach-Object { '"{0}"' -f $_ }) -join ' '
  # cmd needs the extra leading quote pair when the command itself starts with a quoted path.
  $inner = '""{0}" {1} >> "{2}" 2>&1"' -f $exe.File, $quotedArgs, $LogPath

  $wrapper = Start-Process -FilePath $env:ComSpec -ArgumentList ('/c ' + $inner) `
    -WorkingDirectory $configDir -WindowStyle Hidden -PassThru
  Write-Log ("start: wrapper cmd pid={0}, waiting up to {1}s for {2}" -f $wrapper.Id, $TimeoutSec, $HealthUrl)

  $childPid = $null
  $healthy = $false
  $deadline = (Get-Date).AddSeconds([Math]::Max(5, $TimeoutSec))
  while ((Get-Date) -lt $deadline) {
    if ($null -eq $childPid) { $childPid = Find-ChildProcessId -ParentId $wrapper.Id }
    if (Test-Health) { $healthy = $true; break }
    if ($wrapper.HasExited) { break }
    Start-Sleep -Milliseconds 1000
  }

  if ($healthy) {
    # Liveliness is green before the budget store is proven usable: probe the store itself before this call
    # may report success. A cold proxy needs a moment after liveliness for the Prisma client to connect, so
    # the probe is retried briefly; a permanent failure stops the process this call started.
    $ready = @{ Ok = $false; Detail = 'not probed' }
    $readyDeadline = (Get-Date).AddSeconds(20)
    while ($true) {
      $ready = Test-DatabaseReady
      if ($ready.Ok) { break }
      if ((Get-Date) -ge $readyDeadline) { break }
      Start-Sleep -Milliseconds 1000
    }

    if (-not $ready.Ok) {
      # Kill first: while the wrapper runs it holds state/litellm.log, and the reason belongs in that file.
      if (-not $wrapper.HasExited) {
        $previous = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        & taskkill.exe /T /F /PID $wrapper.Id *> $null
        $ErrorActionPreference = $previous
        Start-Sleep -Milliseconds 500
      }
      Clear-TrackedProcessId
      $reason = ('start: {0} answered 200 but the budget store is unusable ({1}); the process was stopped and no proxy is left running' -f $HealthUrl, $ready.Detail)
      Write-Log -Level error $reason
      Write-Output (New-StatusJson -Healthy $false -Reason $reason)
      $script:ExitCode = 1
      return
    }

    if ($null -eq $childPid) {
      $childPid = [int]$wrapper.Id
      Write-Log -Level warn ("start: the wrapper pid {0} is tracked because no child process could be identified; stop kills the tree" -f $childPid)
    }
    Set-TrackedProcessId -ProcessId $childPid
    Write-Log ("start: healthy on {0} and the budget store answers {1} (pid {2})" -f $HealthUrl, $ReadyUrl, $childPid)
    Write-Output (New-StatusJson -Healthy $true)
    $script:ExitCode = 0
    return
  }

  $wrapperState = 'still running'
  if ($wrapper.HasExited) { $wrapperState = 'exit={0}' -f $wrapper.ExitCode }
  $lastLines = ''
  if (Test-Path -LiteralPath $LogPath) {
    try { $lastLines = (Get-Content -LiteralPath $LogPath -Tail 5 -ErrorAction Stop) -join ' | ' } catch { $lastLines = '' }
  }
  # Stop the half-started proxy before writing the verdict: its wrapper holds the journal exclusively.
  if (-not $wrapper.HasExited) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & taskkill.exe /T /F /PID $wrapper.Id *> $null
    $ErrorActionPreference = $previous
    Start-Sleep -Milliseconds 500
  }
  $reason = ('start: {0} did not answer 200 within {1}s (wrapper {2}){3}' -f $HealthUrl, $TimeoutSec, $wrapperState, $(if ($lastLines) { '; last log lines: ' + $lastLines } else { '' }))
  Write-Log -Level error $reason
  Clear-TrackedProcessId
  Write-Output (New-StatusJson -Healthy $false -Reason $reason)
  $script:ExitCode = 1
}

function Invoke-Stop {
  $hadPidFile = Test-Path -LiteralPath $PidPath
  $tracked = Get-TrackedProcessId
  if ($null -eq $tracked) {
    Clear-TrackedProcessId
    if ($hadPidFile) {
      Write-Log -Level warn "stop: the recorded pid is gone or belongs to another process (stale pid file), nothing killed"
    } else {
      Write-Log "stop: nothing to stop (no pid file)"
    }
    Write-Output (New-StatusJson -Healthy (Test-Health))
    $script:ExitCode = 0
    return
  }

  # The kill comes first: while the proxy runs, the wrapper holds the journal and denies writers.
  $previous = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  & taskkill.exe /T /F /PID $tracked *> $null
  $ErrorActionPreference = $previous
  Write-Log ("stop: killed pid {0} with its process tree" -f $tracked)

  $waited = 0
  while ((Get-Process -Id $tracked -ErrorAction SilentlyContinue) -and $waited -lt 20) {
    Start-Sleep -Milliseconds 500
    $waited++
  }
  $leftover = Get-Process -Id $tracked -ErrorAction SilentlyContinue
  if ($leftover) {
    $leftover | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
  }

  # The journal is free now: anything a refusal could not write while the proxy held it lands here.
  Sync-PendingLog

  Clear-TrackedProcessId
  $healthy = Test-Health
  if ($healthy) {
    Write-Log -Level warn ("stop: pid {0} is gone but {1} still answers 200 - another process owns port {2}" -f $tracked, $HealthUrl, $Port)
  } else {
    Write-Log ("stop: pid {0} stopped, {1} does not answer" -f $tracked, $HealthUrl)
  }
  Write-Output (New-StatusJson -Healthy $healthy)
  $script:ExitCode = 0
}

function Invoke-Status {
  $healthy = Test-Health
  if (-not $healthy) {
    Write-Output (New-StatusJson -Healthy $false)
    $script:ExitCode = 1
    return
  }
  # "Process up" is not the same as "budget store usable": report a proxy whose DSN is dead as unhealthy
  # instead of a bare healthy:true that would send a caller into a 500 on every priced request.
  $ready = Test-DatabaseReady
  if (-not $ready.Ok) {
    Write-Log -Level warn ('status: {0} answers 200 but the budget store is unusable: {1}' -f $HealthUrl, $ready.Detail)
    Write-Output (New-StatusJson -Healthy $false)
    $script:ExitCode = 1
    return
  }
  Write-Output (New-StatusJson -Healthy $true)
  $script:ExitCode = 0
}

$script:ConfigPath = Resolve-ConfigPath

# A refusal written while a proxy held the journal reaches it here, before anything else is logged.
Sync-PendingLog

switch ($Command) {
  'start'  { Invoke-Start }
  'stop'   { Invoke-Stop }
  'status' { Invoke-Status }
}

exit $script:ExitCode
