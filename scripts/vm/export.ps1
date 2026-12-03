# scripts/vm/export.ps1 - copies the journal store and the state directory out of
# the VM before it is thrown away (harness-in-vm, task 17, R12.3 / R12.5).
#
#   powershell -NoProfile -File scripts/vm/export.ps1 -List
#   powershell -NoProfile -File scripts/vm/export.ps1 -ExportDir D:\harness-export
#
# Exit codes: 0 - the listing was printed, or the export finished and the VM is
# safe to stop; 1 - a step failed (the line above says which one); 2 - bad usage,
# or docker / the compose file is not available.
#
# The journal lives in the `harness-store` volume, not in the state directory.
# Its bytes are never copied page by page: the database runs in WAL mode, the
# newest commits still sit in the `-wal` file, and a copy of the main file alone
# silently loses them. The copy is taken only through sqlite3.Connection.backup
# inside the `harness` image, because `python:3.14-slim` ships no `sqlite3`
# binary and there is no shell command to run instead. This is the one-off
# invocation quoted in design.md ("Время жизни данных") and in tasks.md task 17:
#
#   docker compose -f ops/harness/compose.yaml run --rm `
#     -v "${ExportDir}:/export" --entrypoint python3 harness -c `
#     "import sqlite3; s=sqlite3.connect('/var/lib/harness/harness.db'); d=sqlite3.connect('/export/harness.db'); s.backup(d); d.close(); s.close()"
#
# The service `harness` already carries the `harness-store` volume, so `run --rm`
# sees the journal; `/export` exists only because of the `-v` above. The source
# connection is opened with `mode=ro` so an export can never write to the journal
# it copies; the backup call and the two close calls are exactly as quoted.
#
# state/harness-ingest-spool-*.jsonl and their cursors are NOT exported: they are
# the watchdog's delivery queue, not history (R12.5). A queue is drained, not
# archived, and replaying a stale spool in a fresh VM re-sends events the host may
# already have seen.
#
# This script performs NO container lifecycle action. Stopping the VM is the
# owner's job; the script only prints the line that says when it is safe.
param(
    [string]$ExportDir = '',
    [string]$StateDir = '',
    [switch]$List
)

$ErrorActionPreference = 'Stop'

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $ScriptDir) { $ScriptDir = $PSScriptRoot }
$RepoRoot = Split-Path -Parent (Split-Path -Parent $ScriptDir)
$ComposeFile = Join-Path $RepoRoot 'ops\harness\compose.yaml'
$SpecsDir = Join-Path $RepoRoot '.opencode\specs'

if (-not $StateDir) {
    $StateDir = Join-Path $env:USERPROFILE '.config\opencode\state'
}

# The three files of the live journal are excluded from every file copy: they are
# produced only by the backup call above, and never by Copy-Item.
$JournalDbNames = @('harness.db', 'harness.db-wal', 'harness.db-shm')

# The queue files are matched without spelling their name again: the only place
# this script names them is the comment above, which says what is excluded.
$QueuePattern = '*-spool-*'

$StateFiles = New-Object System.Collections.Generic.List[string]
$StateExists = Test-Path -LiteralPath $StateDir
if ($StateExists) {
    $stateFull = (Resolve-Path -LiteralPath $StateDir).Path
    foreach ($file in (Get-ChildItem -LiteralPath $stateFull -Recurse -File -Force)) {
        $relative = $file.FullName.Substring($stateFull.Length)
        if ($relative.StartsWith('\') -or $relative.StartsWith('/')) { $relative = $relative.Substring(1) }
        if ((Split-Path -Leaf $relative) -like $QueuePattern) { continue }
        if ($JournalDbNames -contains (Split-Path -Leaf $relative)) { continue }
        $StateFiles.Add($relative)
    }
}

if ($List) {
    Write-Host 'export: journal store (volume harness-store)'
    Write-Host '  harness.db    <- sqlite3.Connection.backup of /var/lib/harness/harness.db'
    Write-Host ('export: state directory ' + $StateDir)
    if (-not $StateExists) {
        Write-Host '  (missing - an export would stop here)'
    }
    # One line per top-level entry, so `-List` stays a plan and not a dump.
    $top = [ordered]@{}
    foreach ($relative in $StateFiles) {
        $head = ($relative -split '[\\/]')[0]
        if ($relative -eq $head) {
            $top[$head] = -1
        } elseif ($top.Contains($head)) {
            if ($top[$head] -ge 0) { $top[$head] = $top[$head] + 1 }
        } else {
            $top[$head] = 1
        }
    }
    foreach ($name in $top.Keys) {
        if ($top[$name] -ge 0) {
            Write-Host ('  ' + $name + '\  (' + $top[$name] + ' file(s))')
        } else {
            Write-Host ('  ' + $name)
        }
    }
    if (Test-Path -LiteralPath $SpecsDir) {
        Write-Host ('export: specs ' + $SpecsDir)
    }
    Write-Host 'excluded: the watchdog ingest queue (spool files and their cursors) - a queue, not history (R12.5)'
    Write-Host 'excluded: the journal files, copied only by Connection.backup'
    exit 0
}

if (-not $ExportDir) {
    Write-Host 'export: -ExportDir <path> is required (or -List to see what would be exported)'
    exit 2
}
if (-not (Test-Path -LiteralPath $ComposeFile)) {
    Write-Host ('export: compose file not found: ' + $ComposeFile)
    exit 2
}
if (-not $StateExists) {
    Write-Host ('export: state directory not found: ' + $StateDir)
    exit 1
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host 'export: docker is not on PATH'
    exit 2
}

$targetRoot = [System.IO.Path]::GetFullPath($ExportDir)
if (-not (Test-Path -LiteralPath $targetRoot)) {
    New-Item -ItemType Directory -Path $targetRoot -Force | Out-Null
}

$journalCopy = "import sqlite3; s=sqlite3.connect('file:/var/lib/harness/harness.db?mode=ro', uri=True); d=sqlite3.connect('/export/harness.db'); s.backup(d); d.close(); s.close()"

Write-Host 'export: copying the journal store through sqlite3.Connection.backup ...'
& docker compose -f $ComposeFile run --rm -v "${targetRoot}:/export" --entrypoint python3 harness -c $journalCopy
$backupCode = $LASTEXITCODE
if ($backupCode -ne 0) {
    Write-Host ('export: the journal copy failed (docker compose run exit ' + $backupCode + '); nothing was copied from the state directory')
    exit 1
}

$journalTarget = Join-Path $targetRoot 'harness.db'
if (-not (Test-Path -LiteralPath $journalTarget)) {
    Write-Host 'export: the journal copy reported success, but harness.db is absent from the export directory'
    exit 1
}

$copied = 0
foreach ($relative in $StateFiles) {
    $source = Join-Path $StateDir $relative
    $destination = Join-Path $targetRoot $relative
    $destinationDir = Split-Path -Parent $destination
    if (-not (Test-Path -LiteralPath $destinationDir)) {
        New-Item -ItemType Directory -Path $destinationDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $source -Destination $destination -Force
    $copied++
}

$specsCopied = $false
if (Test-Path -LiteralPath $SpecsDir) {
    Copy-Item -LiteralPath $SpecsDir -Destination (Join-Path $targetRoot 'specs') -Recurse -Force
    $specsCopied = $true
}

Write-Host ('export: journal harness.db <- harness-store (Connection.backup)')
Write-Host ('export: {0} state file(s) from {1}' -f $copied, $StateDir)
if ($specsCopied) { Write-Host ('export: specs -> ' + (Join-Path $targetRoot 'specs')) }
Write-Host ('export: nothing was stopped or removed; the VM is safe to stop now, and stopping it is the owner''s job.')
exit 0
