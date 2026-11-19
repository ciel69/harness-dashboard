# Snapshot: `~/.config/opencode/scripts/harness-ledger.ps1` (outside git, edited atomically).
# Task 4 of live-sync: the producer fills `harness.db` from the ledger and overhead files it
# has just rebuilt. The file itself is unchanged in every other part. Order of the fragments
# below is file order; `…` marks untouched code between them.

# ================================================================ 1. header (lines 1-29)

# harness-ledger.ps1
#
# Retrospective ledger: one row per orchestrated task, joined from the orca-orch state.
# Read-only. It never touches Orca, the state lock, or any worktree.
#
# Why: the harness (briefs, routing, gates, models) is changed by prose rules that nobody
# measures. This script turns the recorded history into numbers so a rule can be accepted
# or rejected on evidence instead of on the memory of one bad night.
#
# What a row answers:
#   - how many worker attempts the task took, and how many were continuations (-Continue)
#   - how long it took to reach the first gate (the 90-minute rule)
#   - how many gate rounds it burned before APPROVED (fix rounds)
#   - what it cost in Kiro credits, and whether it hit the credit cap
#   - which runtime/model/agent did the work
#   - what happened in the end: merged, closed, active, or a leftover
#
# Usage:
#   powershell -File harness-ledger.ps1                 # rebuild the ledger, print nothing
#   powershell -File harness-ledger.ps1 -Summary        # rebuild and print the aggregate table
#   powershell -File harness-ledger.ps1 -Repo cinderhold -Since 2026-11-10
#   powershell -File harness-ledger.ps1 -OutFile x.jsonl -Summary
#   powershell -File harness-ledger.ps1 -NoOverhead   # ledger only; skip the account-bill step
#   powershell -File harness-ledger.ps1 -PartsCache x.json   # where per-session currency splits are kept
#   powershell -File harness-ledger.ps1 -ToDb           # also fill harness.db from the files just written
#
# Exit codes: 0 ok, 1 bad state file.

# ================================================================ 2. param block (lines 30-58)

param(
  [string]$StatePath = (Join-Path $env:USERPROFILE '.config\opencode\state\orca-orch.json'),
  [string]$OutFile = (Join-Path $env:USERPROFILE '.config\opencode\state\harness-ledger.jsonl'),
  [string]$Repo = '',
  [string]$Since = '',
  [switch]$Summary,
  # Rule check: compares recorded history with the rules in the harness docs.
  [switch]$Check,
  [string]$RepoRoot = '',
  [string]$TestPathRegex = '(^|/)tests?/|_test\.(gd|py|ts|js|mjs)$',
  [double]$MaxWorkP90 = 30,
  [double]$MinTestFreeShare = 80,
  [double]$MaxFixShare = 10,
  [string]$Propose = '',
  [switch]$Soft,
  # Machine-readable output for the review step and the dashboard.
  [switch]$Json,
  # Overhead step: money spent outside task worktrees (see .opencode/specs/orchestrator-overhead).
  [string]$OverheadFile = '',
  # Per-session currency split cache for the overhead step (requirement 10.6); lives in the
  # state directory and is never committed.
  [string]$PartsFile = '',
  [switch]$NoOverhead,
  # History into the database: after the ledger and overhead files are written, call
  # `harness-db.py backfill` with the same paths. It only writes money and inserts missing
  # task rows, so a fresh event can never be rolled back by this step.
  [switch]$ToDb
)

# ================================================================ 3. CLI resolution (lines 686-698)

# ---------------------------------------------------------------- database step
# The writer is the single owner of harness.db; this step only hands it the files it just
# rebuilt. Resolution mirrors the orchestrator hooks: an explicit env override, else the
# checkout the dashboard runs from. A missing CLI is a warning, never a failed producer:
# the ledger file is still the history, and the next run with -ToDb repeats the call.
$script:HarnessDbCli = 'E:\my-projects\harness-dashboard\scripts\harness-db.py'

function Get-HarnessDbCliPath {
  if ($env:ORCA_ORCH_HARNESS_DB_CLI) { return [string]$env:ORCA_ORCH_HARNESS_DB_CLI }
  return $script:HarnessDbCli
}

# ================================================================ 4. call site (lines 931-968, +10 lines of context)

# … (the ledger file is written at line ~880, the overhead file by Write-OverheadFile at ~894) …
#   $overheadRows = Get-OverheadRows $records $sessions $kiroSessions $sinceStamp $PartsFile
#   Write-OverheadFile $OverheadFile $overheadRows
#   Write-Host ("parts-fetched:{0} cached:{1}" -f $script:PartsFetched, $script:PartsCached)
# }
#
# ---------------------------------------------------------------- database step
# One call per run; idempotence is the writer's job (`costs` upsert by key, `tasks` insert
# only when missing). A non-zero exit prints the detail and keeps the producer's own exit
# code: the files are written either way, and code 3 (database unavailable) is already
# queued by the writer itself in harness-db-outbox.jsonl.
if ($ToDb) {
  $dbCli = Get-HarnessDbCliPath
  $dbPython = ''
  foreach ($name in @('py', 'python', 'python3')) {
    if (Get-Command $name -ErrorAction SilentlyContinue) { $dbPython = $name; break }
  }
  if (-not (Test-Path -LiteralPath $dbCli)) {
    Write-Host ("harness-db-cli-missing: {0}" -f $dbCli)
  } elseif (-not $dbPython) {
    Write-Host 'harness-db-cli-missing: no python interpreter (py, python, python3) on PATH'
  } elseif (-not $OverheadFile -or -not (Test-Path -LiteralPath $OverheadFile)) {
    # -NoOverhead skipped the overhead step, so there is nothing to hand over but the ledger.
    Write-Host 'harness-db-cli-missing: overhead file not written this run (-NoOverhead)'
  } else {
    $dbArgs = @('-3', $dbCli, 'backfill', '--ledger', $OutFile, '--overhead', $OverheadFile, '--state', $StatePath)
    if ($dbPython -ne 'py') { $dbArgs = $dbArgs[1..($dbArgs.Count - 1)] }
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
      $dbOut = & $dbPython @dbArgs 2>&1
      $dbCode = $LASTEXITCODE
    } finally {
      $ErrorActionPreference = $prevEap
    }
    $dbLine = @($dbOut | Where-Object { ([string]$_).Trim() } | Select-Object -Last 1)
    if ($dbCode -eq 0) {
      Write-Host ([string]$dbLine)
    } else {
      Write-Host ("db-backfill-failed: exit {0}: {1}" -f $dbCode, [string]$dbLine)
    }
  }
}
#
# ---------------------------------------------------------------- summary
# if ($Summary) { … }
