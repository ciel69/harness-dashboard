# producer-route.ps1 - proxy-budgets task 6, review copy of the routing functions.
#
# This file is NOT executed: the live code is C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1,
# which is outside git. Every function below is copied from it verbatim so the diff gate can read
# what actually shipped; tests/test_routing.py compares this copy against the live script and fails
# when the two drift, and it runs the lane table and the PlusVibe cap out of this copy, so both are
# provable without the live file and without a network call.
#
#   Get-PlusVibeSpendTodayRub  today's PlusVibe spend in RUB; ORCA_ORCH_PLUSVIBE_SPEND_RUB pins it
#   Assert-PlusVibeBudget      refuses at/over the daily cap with code plusvibe-daily-cap
#   Get-ModelRouting           modelRouting.paid (proxy|direct) from opencode.jsonc, ORCA_ORCH_MODEL_ROUTING wins
#   Get-ModelLane              the model -> lane table (Requirement 4)
#   Get-ModelRoute             {"in","out","lane","routing"} - the `orca-orch.ps1 route` answer
#
# Everything below the "model routing" comment is also the source of the pair comparison against
# opencode.jsonc: the config rewrites a session's model, this rewrites a dispatch's model, and
# Requirement 4.7 requires the two tables to agree.

function Get-PlusVibeSpendTodayRub {
  # Today's spend on the PlusVibe key, in rubles, from the provider's own counter. A failed call
  # returns $null and never throws: a network hiccup must not block a dispatch, it only means the
  # cap cannot be checked this once.
  # Test seam: ORCA_ORCH_PLUSVIBE_SPEND_RUB pins the counter, so the refusal below is proven without
  # a network call and without waiting for a real balance to pass the cap (tests/test_routing.py).
  if ($env:ORCA_ORCH_PLUSVIBE_SPEND_RUB) {
    $pinned = 0.0
    if ([double]::TryParse($env:ORCA_ORCH_PLUSVIBE_SPEND_RUB, [ref]$pinned)) { return $pinned }
  }
  $keyFile = Join-Path $HOME '.config\opencode\secrets\plusvibe.key'
  if (-not (Test-Path -LiteralPath $keyFile)) { return $null }
  try {
    $key = ([IO.File]::ReadAllText($keyFile)).Trim()
    $resp = Invoke-RestMethod -Uri 'https://plusvibeapi.ru/api/key/usage' -Headers @{ Authorization = ('Bearer ' + $key) } -TimeoutSec 15
    if ($null -ne $resp.spendTodayRub) { return [double]$resp.spendTodayRub }
    return $null
  } catch { return $null }
}

function Assert-PlusVibeBudget([string]$ModelId) {
  # The owner's hard cap (decision 01.12.2026): 300 RUB per day on PlusVibe, enforced here rather
  # than in prose. Measured the day before: an Opus spec gate for a UI spec cost 16 RUB that nobody
  # had budgeted, because the ceiling lived only in a paragraph of the doctrine.
  if (-not $ModelId -or $ModelId -notmatch '^plusvibe/') { return }
  $cap = 300.0
  if ($env:ORCA_ORCH_PLUSVIBE_DAILY_RUB) {
    $parsed = 0.0
    if ([double]::TryParse($env:ORCA_ORCH_PLUSVIBE_DAILY_RUB, [ref]$parsed)) { $cap = $parsed }
  }
  $spent = Get-PlusVibeSpendTodayRub
  if ($null -eq $spent) { Add-Warning 'plusvibe spend unavailable: the daily cap could not be checked'; return }
  if ($spent -ge $cap) {
    Fail 'plusvibe-daily-cap' ("PlusVibe spent {0:N2} RUB today against a {1:N2} RUB daily cap: the next call is refused" -f $spent, $cap) 'wait for midnight, raise ORCA_ORCH_PLUSVIBE_DAILY_RUB, or use a non-PlusVibe model'
  }
}

function Get-ModelRouting() {
  if ($env:ORCA_ORCH_MODEL_ROUTING) {
    $override = ([string]$env:ORCA_ORCH_MODEL_ROUTING).Trim().ToLowerInvariant()
    if ($override -eq 'proxy' -or $override -eq 'direct') { return $override }
    Add-Warning ("ORCA_ORCH_MODEL_ROUTING='" + [string]$env:ORCA_ORCH_MODEL_ROUTING + "' is neither proxy nor direct: modelRouting.paid decides")
  }
  # The raw text is read, not the parsed document: stripping JSONC comments by hand is how a config
  # gets truncated and every agent and MCP server silently disappears (AGENTS.md, config safety).
  $file = Join-Path $HOME '.config\opencode\opencode.jsonc'
  if (-not (Test-Path -LiteralPath $file)) { return 'proxy' }
  try { $raw = [IO.File]::ReadAllText($file, [Text.Encoding]::UTF8) } catch { return 'proxy' }
  $m = [regex]::Match($raw, '"modelRouting"\s*:\s*\{[^}]*"paid"\s*:\s*"([A-Za-z]+)"')
  if ($m.Success) {
    $value = $m.Groups[1].Value.ToLowerInvariant()
    if ($value -eq 'proxy' -or $value -eq 'direct') { return $value }
  }
  # Missing means proxy: the spec's default, and the state a config without the line is meant to be in.
  return 'proxy'
}

function Get-ModelLane([string]$ModelId) {
  if ([string]::IsNullOrWhiteSpace($ModelId)) { return $null }
  $provider = ''
  $model = $ModelId
  if ($ModelId -match '^([^/]+)/(.+)$') { $provider = $Matches[1]; $model = $Matches[2] }
  # Only the two paid providers are rerouted. `opencode-go` (the subscription), a local provider and
  # a bare Kiro id (`claude-sonnet-4.5`, no slash) stay exactly as asked: routing them would bill a
  # lane for a call that was never meant to be paid from one.
  if (@('plusvibe', 'deepseek', 'litellm-deep', 'litellm-flash', 'litellm-bots') -notcontains $provider) { return $null }
  $target = $null
  if ($model -match '^claude-(opus|sonnet)-') { $target = @{ provider = 'litellm-deep'; lane = 'pv-deep' } }
  elseif ($model -match '^deepseek-v4\.1-flash') { $target = @{ provider = 'litellm-flash'; lane = 'pv-flash' } }
  elseif ($model -eq 'deepseek-flash') { $target = @{ provider = 'litellm-bots'; lane = 'bots' } }
  # Gemini is a paid premium model and there is no gemini lane: it belongs to the same paid lane as
  # Sonnet/Opus, so T3-style escalation keeps its budget instead of escaping the proxy entirely.
  elseif ($model -match '^google/gemini-') { $target = @{ provider = 'litellm-deep'; lane = 'pv-deep' } }
  if (-not $target) { return $null }
  return [pscustomobject]@{ provider = $target.provider; lane = $target.lane; model = $model }
}

function Get-ModelRoute([string]$ModelId) {
  $routing = Get-ModelRouting
  $lane = Get-ModelLane $ModelId
  $out = $ModelId
  if ($routing -eq 'proxy' -and $lane) { $out = $lane.provider + '/' + $lane.model }
  $res = [ordered]@{}
  $res['in'] = $ModelId
  $res['out'] = $out
  $res['lane'] = $(if ($lane) { $lane.lane } else { '' })
  $res['routing'] = $routing
  return $res
}
