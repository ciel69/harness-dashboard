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
    [string]$BaseUrl = 'http://127.0.0.1:3000'
)

$ErrorActionPreference = 'Stop'

$here = $PSScriptRoot
$envFile = Join-Path $here '..\otel\.env'
$outDir = Join-Path $here 'dashboards'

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
