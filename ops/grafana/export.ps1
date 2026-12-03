# Exports a Grafana dashboard (authored in the UI) to ops/grafana/dashboards/<uid>.json,
# so the source of truth for dashboards is a file in the repository (design D4).
#
#   .\export.ps1 -Uid <dashboard-uid>
#
# Reads the Grafana admin password from ops/otel/.env (written by install.ps1) and strips the
# volatile `id`/`version` fields the way Grafana's own "export for sharing externally" does.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Uid,
    # Built from `ops/harness/env.example` when empty: `STACK_HOST` + `GRAFANA_PORT`.
    [string]$BaseUrl = ''
)

$ErrorActionPreference = 'Stop'

$here = $PSScriptRoot
$repoRoot = (Resolve-Path (Join-Path $here '..\..')).Path
$envFile = Join-Path $here '..\otel\.env'
$outDir = Join-Path $here 'dashboards'

# The Grafana address is configuration, never a literal: `ops/harness/env.example` is the
# documented copy of the defaults outside `harness/config.py` (task 14 keeps the three copies
# equal). `scripts/harness-env.ps1` renders `ops/harness/.env` from the secrets and does not
# answer for ports, so this reader takes that documented copy - and a missing key throws
# rather than compiling a fourth number in here. An explicit `-BaseUrl` still wins.
$envExample = Join-Path $repoRoot 'ops\harness\env.example'

function Get-StackSetting([string]$name) {
    if (Test-Path -LiteralPath $envExample) {
        $pattern = '^\s*' + [regex]::Escape($name) + '\s*=\s*(.*?)\s*$'
        foreach ($line in Get-Content -LiteralPath $envExample) {
            if ($line -match $pattern) { return $Matches[1] }
        }
    }
    throw "ops/harness/env.example has no ${name}: the stack address is configuration, not a literal"
}

if (-not $BaseUrl) {
    $BaseUrl = 'http://{0}:{1}' -f (Get-StackSetting 'STACK_HOST'), (Get-StackSetting 'GRAFANA_PORT')
}

if (-not (Test-Path $envFile)) { throw "Missing ${envFile} - run ops/otel/install.ps1 first." }
$password = $null
foreach ($line in Get-Content -Path $envFile) {
    if ($line -match '^GF_SECURITY_ADMIN_PASSWORD=(.*)$') { $password = $Matches[1].Trim(); break }
}
if ([string]::IsNullOrWhiteSpace($password)) { throw "GF_SECURITY_ADMIN_PASSWORD not found in ${envFile}" }

$pair = 'admin:' + $password
$authHeader = @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($pair)) }

$resp = Invoke-RestMethod -Uri ("$BaseUrl/api/dashboards/uid/$Uid") -Headers $authHeader -Method Get
if (-not $resp.dashboard) { throw "Dashboard uid '$Uid' not found at $BaseUrl" }

# Export for sharing externally: drop runtime identifiers Grafana adds on import.
$dashboard = $resp.dashboard
$dashboard.PSObject.Properties.Remove('id')
$dashboard.PSObject.Properties.Remove('version')

if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir -Force | Out-Null }
$outFile = Join-Path $outDir ($Uid + '.json')
# No BOM: `Set-Content -Encoding utf8` on PowerShell 5.1 writes one, and both Grafana's
# provisioning file provider and `json.load` reject a BOM at byte 0.
$json = $dashboard | ConvertTo-Json -Depth 100
[System.IO.File]::WriteAllText($outFile, $json, (New-Object System.Text.UTF8Encoding($false)))

Write-Host "Exported '$($resp.dashboard.title)' -> $outFile" -ForegroundColor Green
