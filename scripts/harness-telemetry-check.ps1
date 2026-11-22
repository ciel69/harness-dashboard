# harness-telemetry-check.ps1 - the acceptance line of telemetry-plane task 6.
#
# The check itself is `scripts/harness-telemetry-check.py`: the adapter and the
# store reader are Python, and a second implementation in PowerShell would be a
# second source of truth for the same numbers. This file only launches it and
# returns its exit code unchanged, which is what the specification's acceptance
# asks for:
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts/harness-telemetry-check.ps1
#
# Exit codes: 0 - tokens agree and every session has a turn span; 1 - token-drift
# or lost turn coverage, which the report names session by session.
#
# Options are passed through: `-Store <path>` to read a copy, `-StateDir <path>`
# to read a fixture state dir. Nothing is written.
param(
    [string]$Store = '',
    [string]$StateDir = ''
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$check = Join-Path $root 'scripts/harness-telemetry-check.py'
if (-not (Test-Path -LiteralPath $check)) {
    Write-Host ("telemetry-check: missing " + $check)
    exit 1
}

$arguments = @($check)
if ($Store) { $arguments += @('--store', $Store) }
if ($StateDir) { $arguments += @('--state-dir', $StateDir) }

& py -3 @arguments
exit $LASTEXITCODE
