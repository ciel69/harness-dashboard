# harness-env.ps1 - renders ops/harness/.env for the compose project `harness`.
#
# One generated file, two consumers (design.md, "Секреты и ops/harness/.env"):
# the `env_file` of the `litellm` container and Compose interpolation of
# ${LITELLM_CONFIG_DIR:?} - Compose reads `.env` from the project directory on its own.
# Exactly nine variables, in the order the design names them.
#
#   powershell -NoProfile -File scripts/harness-env.ps1
#
# Exit codes: 0 - the file was written; 1 - a secret file is missing, empty or
# unusable, and `.env` was left untouched (no partial file: the content is built in
# memory first and moved into place in one step).
#
# Secret values are never printed: the report names variables and source files only.
# The variables are PROVIDER keys (sent upstream by litellm.config.yaml
# `api_key: os.environ/<name>`). The virtual lane keys belong to the client
# (opencode.jsonc) and must never reach this file - on 2026-12-01 a lane key went
# upstream and every paid call answered 401 while the proxy reported healthy.
#
# Options: `-SecretsDir <path>` reads another directory (the acceptance uses an empty
# temporary one to prove the refusal). The output path is not an option: `ops/harness/.env`
# is the only path this script writes.
param(
    [string]$SecretsDir = ''
)

$ErrorActionPreference = 'Stop'

if (-not $PSScriptRoot) { $PSScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path }
$RootDir = Split-Path -Parent $PSScriptRoot
$OutPath = Join-Path $RootDir 'ops\harness\.env'

if (-not $SecretsDir) {
    $SecretsDir = Join-Path $env:USERPROFILE '.config\opencode\secrets'
}

# Variable name -> file the value is read from. Provider keys only.
$KeyFiles = [ordered]@{
    'LITELLM_DEEP_KEY'   = 'plusvibe.key'
    'LITELLM_FLASH_KEY'  = 'plusvibe.key'
    'LITELLM_BOTS_KEY'   = 'deepseek.key'
    'LITELLM_MASTER_KEY' = 'litellm-master.key'
}

# The remaining five values are not secrets and are fixed by the design. The config
# directory is spelled with forward slashes because Compose interpolates it into a
# volume source; the design names this exact path for this machine.
$ConfigDir = (Join-Path $env:USERPROFILE '.config\opencode\scripts') -replace '\\', '/'
$FixedValues = [ordered]@{
    'LITELLM_DATABASE_URL' = 'postgresql://litellm:litellm@litellm-db:5432/litellm'
    'LITELLM_CONFIG_DIR'   = $ConfigDir
    'POSTGRES_USER'        = 'litellm'
    'POSTGRES_PASSWORD'    = 'litellm'
    'POSTGRES_DB'          = 'litellm'
}

# Read and validate everything before anything is written.
$values = [ordered]@{}
$sources = [ordered]@{}
$problems = New-Object System.Collections.Generic.List[string]

foreach ($name in $KeyFiles.Keys) {
    $file = Join-Path $SecretsDir $KeyFiles[$name]
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        $problems.Add(('{0} (missing: {1})' -f $name, $KeyFiles[$name]))
        continue
    }
    $raw = Get-Content -Raw -LiteralPath $file
    if ($null -eq $raw) { $raw = '' }
    # A newline at the end of a key file is an artefact of the editor, not part of the value.
    $value = $raw.Trim()
    if ([string]::IsNullOrWhiteSpace($value)) {
        $problems.Add(('{0} (empty: {1})' -f $name, $KeyFiles[$name]))
        continue
    }
    if ($value -match "[`r`n]") {
        $problems.Add(('{0} (embedded newline: {1})' -f $name, $KeyFiles[$name]))
        continue
    }
    $values[$name] = $value
    $sources[$name] = $KeyFiles[$name]
}

if ($problems.Count -gt 0) {
    Write-Host ('harness-env: missing or unusable secret(s) in {0}:' -f $SecretsDir)
    foreach ($problem in $problems) { Write-Host ('  ' + $problem) }
    Write-Host ('harness-env: {0} not written - nothing was generated' -f $OutPath)
    exit 1
}

foreach ($name in $FixedValues.Keys) {
    $values[$name] = $FixedValues[$name]
    $sources[$name] = '(fixed)'
}

$lines = New-Object System.Collections.Generic.List[string]
foreach ($name in $values.Keys) {
    $lines.Add(('{0}={1}' -f $name, $values[$name]))
}
$content = ($lines -join "`n") + "`n"

# One write, then one move: a reader never sees half a file.
$outDir = Split-Path -Parent $OutPath
if (-not (Test-Path -LiteralPath $outDir)) {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
}
$tempPath = $OutPath + '.tmp'
try {
    [System.IO.File]::WriteAllText($tempPath, $content, (New-Object System.Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $tempPath -Destination $OutPath -Force
} catch {
    if (Test-Path -LiteralPath $tempPath) { Remove-Item -LiteralPath $tempPath -Force -ErrorAction SilentlyContinue }
    Write-Host ('harness-env: failed to write {0}: {1}' -f $OutPath, $_.Exception.Message)
    exit 1
}

Write-Host ('harness-env: wrote {0} ({1} variables)' -f $OutPath, $values.Count)
foreach ($name in $values.Keys) {
    Write-Host ('  {0} <- {1}' -f $name, $sources[$name])
}
exit 0
