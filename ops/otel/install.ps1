# Installs (or refreshes) the local Grafana stack defined in ops/harness/compose.yaml (--profile observability).
#
#   .\install.ps1                 # write .env, chown the collector volume, docker compose up -d
#   .\install.ps1 -SmokeTest      # ... and then smoke-test the OTLP pipeline end to end
#
# Secrets: GF_SECURITY_ADMIN_PASSWORD is read from ~/.config/opencode/secrets/grafana.key and written
# to ops/otel/.env (gitignored). If the key file is absent, a placeholder is created so the stack
# comes up; rotate it by writing the real password into that file and re-running this script.
[CmdletBinding()]
param(
    [switch]$SmokeTest
)

$ErrorActionPreference = 'Stop'

$here = $PSScriptRoot
$repoRoot = (Resolve-Path (Join-Path $here '..\..')).Path
$composeFile = Join-Path $repoRoot 'ops\harness\compose.yaml'
$envFile = Join-Path $here '.env'
$keyFile = Join-Path $env:USERPROFILE '.config\opencode\secrets\grafana.key'
$collectorVolume = 'harness_harness-collector'

# Ports and the loopback host are configuration, never literals: `ops/harness/env.example`
# is the documented copy of the defaults outside `harness/config.py` (task 14 keeps the
# three copies equal). `scripts/harness-env.ps1` renders `ops/harness/.env` from the
# secrets and does not answer for ports, so this reader takes that documented copy - and a
# missing key throws rather than compiling a fourth number in here.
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

$stackHost = Get-StackSetting 'STACK_HOST'
$collectorUrl = 'http://{0}:{1}' -f $stackHost, (Get-StackSetting 'OTLP_HTTP_PORT')
$tempoUrl = 'http://{0}:{1}' -f $stackHost, (Get-StackSetting 'TEMPO_PORT')
$prometheusUrl = 'http://{0}:{1}' -f $stackHost, (Get-StackSetting 'PROMETHEUS_PORT')

function Write-Step([string]$text) { Write-Host "==> $text" -ForegroundColor Cyan }

# 1. .env from the Grafana secret key (R: no secret in a committed file).
Write-Step "Writing $envFile"
$keyDir = Split-Path $keyFile -Parent
if (-not (Test-Path $keyDir)) { New-Item -ItemType Directory -Path $keyDir -Force | Out-Null }
if (-not (Test-Path $keyFile)) {
    $placeholder = 'change-me-' + [guid]::NewGuid().ToString('N').Substring(0, 12)
    Set-Content -Path $keyFile -Value $placeholder -NoNewline -Encoding utf8
    Write-Host "    grafana.key was absent: wrote a placeholder to $keyFile (rotate it before sharing)." -ForegroundColor Yellow
}
$password = (Get-Content -Path $keyFile -Raw).Trim()
if ([string]::IsNullOrWhiteSpace($password)) { throw "grafana.key is empty: $keyFile" }
$envLines = @(
    "GF_SECURITY_ADMIN_PASSWORD=$password",
    'GF_SECURITY_ADMIN_USER=admin'
)
# UTF8 *without* BOM: `Set-Content -Encoding utf8` is UTF-8-with-BOM in PowerShell 5.1, and a BOM
# inside an env file becomes part of the value - Grafana then rejects the admin password and every
# `--panel` check returns 2 with "rejected the credentials" (measured 2026-11-23).
$envUtf8 = New-Object System.Text.UTF8Encoding($false)
[IO.File]::WriteAllLines($envFile, $envLines, $envUtf8)

# 2. One-off chown of the collector volume so file_storage (uid 10001) can write to it.
#    A named volume is created root-owned; without this the collector logs `permission denied`.
Write-Step "Ensuring $collectorVolume exists"
docker volume create $collectorVolume | Out-Null
Write-Step "chown -R 10001:10001 on $collectorVolume (one-off, prevents file_storage permission denied)"
docker run --rm -v "${collectorVolume}:/v" alpine chown -R 10001:10001 /v
if ($LASTEXITCODE -ne 0) { throw "chown of $collectorVolume failed (exit $LASTEXITCODE)" }

# 3. Bring the stack up.
Write-Step "docker compose up -d"
docker compose -f $composeFile --profile observability up -d
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed (exit $LASTEXITCODE)" }

if (-not $SmokeTest) { return }

# ---------------------------------------------------------------------------
# Smoke test: one OTLP/JSON POST with one span + one metric to :4318, then
# verify the span in Tempo and the metric in Prometheus. Non-zero exit if either is missing.
# ---------------------------------------------------------------------------
Write-Step "Smoke test"
$runId = [guid]::NewGuid().ToString('N')                     # 32 hex chars
$traceId = $runId
$spanId = $runId.Substring(0, 16)
$metricName = 'smoke.metric.' + $runId.Substring(0, 12)   # per-run name: the series must be this run's
$metricValue = Get-Random -Minimum 1 -Maximum 1000000
$nowNs = [string]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() * 1000000L)
$serviceName = 'otel-smoke'

$body = @{
    resourceSpans = @(@{
        resource   = @{ attributes = @(
            @{ key = 'service.name'; value = @{ stringValue = $serviceName } }
            @{ key = 'harness.smoke.id'; value = @{ stringValue = $runId } }
        ) }
        scopeSpans = @(@{
            scope = @{ name = 'otel-smoke' }
            spans = @(@{
                traceId           = $traceId
                spanId            = $spanId
                name              = 'smoke.span'
                kind              = 1
                startTimeUnixNano = $nowNs
                endTimeUnixNano   = $nowNs
                status            = @{ code = 1 }
                attributes        = @(
                    @{ key = 'harness.smoke.id'; value = @{ stringValue = $runId } }
                )
            })
        })
    })
} | ConvertTo-Json -Depth 20

$metricBody = @{
    resourceMetrics = @(@{
        resource   = @{ attributes = @(
            @{ key = 'service.name'; value = @{ stringValue = $serviceName } }
            @{ key = 'harness.smoke.id'; value = @{ stringValue = $runId } }
        ) }
        scopeMetrics = @(@{
            scope   = @{ name = 'otel-smoke' }
            metrics = @(@{
                name = $metricName
                sum  = @{
                    dataPoints          = @(@{
                        asInt              = [string]$metricValue
                        startTimeUnixNano  = $nowNs
                        timeUnixNano       = $nowNs
                    })
                    aggregationTemporality = 2
                    isMonotonic            = $true
                }
            })
        })
    })
} | ConvertTo-Json -Depth 20

Write-Step "POST trace traceId=$traceId"
Invoke-RestMethod -Method Post -Uri ($collectorUrl + '/v1/traces') -ContentType 'application/json' -Body $body | Out-Null
Write-Step "POST metric $metricName value=$metricValue"
Invoke-RestMethod -Method Post -Uri ($collectorUrl + '/v1/metrics') -ContentType 'application/json' -Body $metricBody | Out-Null

function Wait-Span([string]$id, [int]$timeoutSec) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    $traceql = '{ span.harness.smoke.id = "' + $runId + '" }'
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-RestMethod -Uri ($tempoUrl + '/api/search?q=' + [uri]::EscapeDataString($traceql))
            if ($r.traces -and $r.traces.Count -gt 0) { return $r }
        } catch { }
        Start-Sleep -Seconds 3
    }
    return $null
}

function Wait-Metric([string]$name, [int]$timeoutSec) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    # Prometheus normalizes OTLP names: dots/other separators -> `_`, and a monotonic sum gains `_total`.
    # Resource attributes (service.name, harness.smoke.id) do NOT become labels on the OTLP path, so the
    # series is matched by name only; uniqueness comes from a per-run metric name below.
    $seriesName = ($name -replace '[^a-zA-Z0-9_]', '_') + '_total'
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-RestMethod -Uri ($prometheusUrl + '/api/v1/query?query=' + [uri]::EscapeDataString($seriesName))
            if ($r.data.result -and $r.data.result.Count -gt 0) { return $r }
        } catch { }
        Start-Sleep -Seconds 3
    }
    return $null
}

Write-Step "Waiting up to 60 s for the span in Tempo"
$tempo = Wait-Span $traceId 60
Write-Step "Waiting up to 90 s for the metric in Prometheus"
$prom = Wait-Metric $metricName 90

$failed = $false
if ($tempo) { Write-Host "    span found: $($tempo.traces.Count) trace(s)" -ForegroundColor Green }
else { Write-Host "    FAIL: span not found in Tempo within 60 s" -ForegroundColor Red; $failed = $true }
if ($prom) { Write-Host "    metric found: $($prom.data.result.Count) series ($metricName)" -ForegroundColor Green }
else { Write-Host "    FAIL: metric not found in Prometheus within 90 s" -ForegroundColor Red; $failed = $true }

if ($failed) { exit 1 }
Write-Host "Smoke test OK" -ForegroundColor Green
