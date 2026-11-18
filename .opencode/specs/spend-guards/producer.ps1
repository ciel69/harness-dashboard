# Model guard for orca-orch start, extracted verbatim from
# C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1 (that script is outside git).
# These two functions are pure: no Fail, no warnings, no global state, so they can be executed and
# tested on their own. The caller decides whether a missing model is fatal.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File producer.ps1 -SelfTest

[CmdletBinding()]
param([switch]$SelfTest)

function Get-WorktreeModel([string]$WorktreePath) {
  # The supervised launcher writes the model here; a repository that tracks the file keeps it
  # under version control, and the tracked value governs the dispatch. Pure: a missing or broken
  # file is an empty answer, never a warning or an exception.
  if (-not $WorktreePath) { return '' }
  $file = Join-Path $WorktreePath '.opencode\opencode.jsonc'
  if (-not (Test-Path -LiteralPath $file)) { return '' }
  try {
    $cfg = [IO.File]::ReadAllText($file, [Text.Encoding]::UTF8) | ConvertFrom-Json
  } catch {
    return ''
  }
  if (-not $cfg -or -not $cfg.agent -or -not $cfg.agent.build) { return '' }
  return [string]$cfg.agent.build.model
}

# Returns @{ ok; model; source; gap; code; message; hint } and never throws: the caller decides
# whether a missing model is fatal. Kiro does not need a model at all.
function Resolve-DispatchModel([string]$ModelArg, [string]$RuntimeName, [string]$WorktreePath) {
  $res = [ordered]@{
    ok = $true; model = ''; source = ''; gap = $false
    code = $null; message = $null; hint = $null
  }
  if ($ModelArg) {
    $res.model = $ModelArg
    $res.source = 'flag'
    return [pscustomobject]$res
  }
  if ($RuntimeName -ne 'opencode') {
    $res.source = 'runtime'
    return [pscustomobject]$res
  }
  $fromConfig = Get-WorktreeModel $WorktreePath
  if ($fromConfig) {
    $res.model = $fromConfig
    $res.source = 'config'
    return [pscustomobject]$res
  }
  $res.ok = $false
  $res.gap = $true
  $res.code = 'model-required'
  $res.message = 'no -Model for an opencode dispatch and its worktree config sets none'
  $res.hint = 'pass -Model <provider/model>, set agent.build.model in the worktree .opencode/opencode.jsonc, or pass -AllowNoModel to accept an unpriceable task'
  return [pscustomobject]$res
}


function Invoke-SelfTest {
  $fail = 0
  function Check($name, $cond, $detail) {
    if ($cond) { Write-Output ("[ok]   " + $name) }
    else { Write-Output ("[fail] " + $name + " " + $detail); $script:fail++ }
  }

  $r = Resolve-DispatchModel -ModelArg '' -RuntimeName 'opencode' -WorktreePath 'C:\no-such-worktree'
  Check 'no model, no config -> model-required' ((-not $r.ok) -and $r.code -eq 'model-required' -and $r.gap) (ConvertTo-Json $r -Compress)

  $r = Resolve-DispatchModel -ModelArg 'plusvibe/deepseek-v4.1-flash-1017' -RuntimeName 'opencode' -WorktreePath 'C:\no-such-worktree'
  Check 'model from the flag -> ok, source flag' ($r.ok -and $r.source -eq 'flag' -and $r.model -eq 'plusvibe/deepseek-v4.1-flash-1017') (ConvertTo-Json $r -Compress)

  $r = Resolve-DispatchModel -ModelArg '' -RuntimeName 'kiro' -WorktreePath 'C:\no-such-worktree'
  Check 'kiro needs no model -> ok, source runtime' ($r.ok -and $r.source -eq 'runtime') (ConvertTo-Json $r -Compress)

  $tmp = Join-Path ([IO.Path]::GetTempPath()) ('model-guard-' + [guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Force -Path (Join-Path $tmp '.opencode') | Out-Null
  [IO.File]::WriteAllText((Join-Path $tmp '.opencode\opencode.jsonc'), '{"agent":{"build":{"model":"plusvibe/deepseek-v4.1-flash-1017"}}}')
  $r = Resolve-DispatchModel -ModelArg '' -RuntimeName 'opencode' -WorktreePath $tmp
  Check 'model from the worktree config -> ok, source config' ($r.ok -and $r.source -eq 'config') (ConvertTo-Json $r -Compress)

  [IO.File]::WriteAllText((Join-Path $tmp '.opencode\opencode.jsonc'), '{ broken json')
  $r = Resolve-DispatchModel -ModelArg '' -RuntimeName 'opencode' -WorktreePath $tmp
  Check 'broken config -> model-required, no throw' ((-not $r.ok) -and $r.code -eq 'model-required') (ConvertTo-Json $r -Compress)
  Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue

  if ($script:fail -gt 0) { Write-Output ("SELFTEST FAILED: " + $script:fail) ; exit 1 }
  Write-Output 'SELFTEST ok'
  exit 0
}

if ($SelfTest) { Invoke-SelfTest }
