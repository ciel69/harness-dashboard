# Extracted from C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1 (outside git).
# This is the change that makes an unpriceable opencode dispatch impossible.

function Get-WorktreeModel([string]$WorktreePath) {
  # The supervised launcher writes the model here; a repository that tracks the file keeps it
  # under version control, and the tracked value governs the dispatch.
  if (-not $WorktreePath) { return '' }
  $file = Join-Path $WorktreePath '.opencode\opencode.jsonc'
  if (-not (Test-Path -LiteralPath $file)) { return '' }
  try {
    $raw = [IO.File]::ReadAllText($file, [Text.Encoding]::UTF8)
    $cfg = $raw | ConvertFrom-Json
  } catch {
    Add-Warning ('worktree opencode config is unreadable: ' + $_.Exception.Message)
    return ''
  }
  if (-not $cfg -or -not $cfg.agent -or -not $cfg.agent.build) { return '' }
  return [string]$cfg.agent.build.model
}

  # Money attribution needs the model: without it the provider window cannot be filtered and
  # the task ends up unpriceable for good (190 of 237 rows were lost this way). The model may
  # also come from the worktree config, which is how the supervised opencode2 launcher works.
  $effectiveModel = [string]$Model
  $modelSource = ''
  if ($effectiveModel) { $modelSource = 'flag' }
  elseif ($Runtime -eq 'opencode') {
    $effectiveModel = Get-WorktreeModel $rec.path
    if ($effectiveModel) { $modelSource = 'config' }
  }
  if ($Runtime -eq 'opencode' -and -not $effectiveModel) {
    if ($AllowNoModel) {
      Add-Warning ("no -Model for an opencode dispatch of '{0}': the task will be unpriceable (modelGap)" -f $rec.key)
    } else {
      Fail 'model-required' ("no -Model for the opencode dispatch of '{0}' and its worktree config sets none" -f $rec.key) 'pass -Model <provider/model>, set agent.build.model in the worktree .opencode/opencode.jsonc, or pass -AllowNoModel to accept an unpriceable task'
    }
  }
  if ($ModelSource -and $false) { }
