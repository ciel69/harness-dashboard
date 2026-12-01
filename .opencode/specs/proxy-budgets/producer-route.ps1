# producer-route.ps1 - proxy-budgets task 6, review copy of the routing functions and their callers.
#
# This file is NOT executed: the live code is C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1,
# which is outside git. Every function and both dispatch call sites below are copied from it verbatim
# so the diff gate can read what actually shipped; tests/test_routing.py compares this copy against
# the live script and fails when the two drift, runs the lane table and the PlusVibe cap out of this
# copy (so both are provable without the live file and without a network call), and checks that the
# route's answer really reaches a dispatch and a `--model` argument.
#
#   Get-PlusVibeSpendTodayRub  today's PlusVibe spend in RUB; ORCA_ORCH_PLUSVIBE_SPEND_RUB pins it
#   Assert-PlusVibeBudget      refuses at/over the daily cap with code plusvibe-daily-cap
#   Get-ModelRouting           modelRouting.paid (proxy|direct) from opencode.jsonc, ORCA_ORCH_MODEL_ROUTING wins
#   Get-ModelLane              the model -> lane table (Requirement 4), resolved against what the lane declares
#   Get-ModelRoute             {"in","out","lane","routing"} - the `orca-orch.ps1 route` answer and its refusals
#   Set-WorktreeModel          writes the routed id into the worktree config (`-Launcher worker` path)
#   Show-DispatchCallSites     never called: the two launcher call sites, copied so this file shows
#                              where Set-WorktreeModel and `--model` consume the answer
#
# Requirement 4.7 (the row this table follows): the two routing mechanisms must agree - opencode.jsonc
# routes an interactive session, `orca-orch.ps1 route` routes a dispatch, and under
# `modelRouting.paid = "proxy"` both give the same model -> lane pair: `pv-deep` for Sonnet/Opus,
# `pv-flash` for flash, `bots` for DeepSeek Flash. Requirement 4.8 keeps Sonnet *and* Opus in
# `pv-deep`, or a T3 gate on Opus lands in the flash lane and eats its budget.
#
# Under `proxy` a paid id that the table cannot place is refused rather than sent to the provider
# directly: `model-no-lane` when no rule matches the model at all (`plusvibe/gpt-6.1-sol`,
# `deepseek/deepseek-v4-pro`), `model-not-in-lane` when a family rule matches but that lane does not
# declare the concrete id (`google/gemini-4-argon`, `claude-sonnet-6.0`). `direct` is the documented
# escape hatch (Requirement 3.6) and leaves a paid id exactly as the caller typed it.
#
# Everything below the "model routing" comment is also the source of the pair comparison against
# opencode.jsonc: the config rewrites a session's model, this rewrites a dispatch's model, and
# Requirement 4.7 requires the two tables to agree.

# OpenCode 2 refuses --model and reads the model from config, so the model is written
# into the worktree's own .opencode/opencode.jsonc. The file is kept out of the gate's
# view through the repository's .git/info/exclude: it is harness plumbing, not a change.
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

# ---------------------------------------------------------------- model routing
# Requirement 4.7: one table decides a model's lane, and both callers consult it - opencode.jsonc
# rewrites an interactive session's model, this rewrites a dispatch's model - and the two must agree.
# tests/test_routing.py compares the pair instead of leaving it to eyes.
#
# `paid` is "proxy" (the model is called through the LiteLLM proxy and billed to its lane) or
# "direct" (the model is called on its own provider). The value lives in modelRouting.paid of
# ~/.config/opencode/opencode.jsonc and ORCA_ORCH_MODEL_ROUTING overrides it for one run.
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

# The lane table. Requirement 4.7: the pair a paid model goes to is `pv-deep` (Sonnet/Opus),
# `pv-flash` (flash) and `bots` (DeepSeek Flash); Requirement 4.8 keeps both Sonnet and Opus in
# `pv-deep`, so a T3 gate never eats the flash budget.
#
# A rule below names a lane, not a version, so the concrete id is also resolved against what that
# lane declares in opencode.jsonc (Requirement 4.2/4.6). Without that second step a version bump
# (`claude-sonnet-6.0`) or a family sibling (`google/gemini-4-argon`) would be routed into a lane
# under an id the provider does not carry, and the proxy would answer 400.
#
# Returns $null for a model no paid provider bills; a `problem` record for a paid one the table
# cannot place. Get-ModelRoute turns the problem into a refusal instead of a silent direct call.
function Get-ModelLane([string]$ModelId) {
  if ([string]::IsNullOrWhiteSpace($ModelId)) { return $null }
  $provider = ''
  $model = $ModelId
  if ($ModelId -match '^([^/]+)/(.+)$') { $provider = $Matches[1]; $model = $Matches[2] }
  # Only the two paid providers are rerouted. `opencode-go` (the subscription), a local provider and
  # a bare Kiro id (`claude-sonnet-4.5`, no slash) stay exactly as asked: routing them would bill a
  # lane for a call that was never meant to be paid from one.
  $proxies = @{ 'litellm-deep' = 'pv-deep'; 'litellm-flash' = 'pv-flash'; 'litellm-bots' = 'bots' }
  if (@('plusvibe', 'deepseek') -notcontains $provider -and -not $proxies.ContainsKey($provider)) { return $null }
  $lanes = @{
    'pv-deep'  = @{ provider = 'litellm-deep';  models = @('claude-sonnet-5.5', 'claude-opus-5.5', 'google/gemini-4-carbon') }
    'pv-flash' = @{ provider = 'litellm-flash'; models = @('deepseek-v4.1-flash-1017') }
    'bots'     = @{ provider = 'litellm-bots';  models = @('deepseek-flash') }
  }
  $lane = $null
  if ($proxies.ContainsKey($provider)) {
    # A proxy id already names its lane; the open question is only whether that lane carries the model.
    $lane = $proxies[$provider]
  } elseif ($model -match '^claude-(opus|sonnet)-') { $lane = 'pv-deep' }
  elseif ($model -match '^deepseek-v4\.1-flash') { $lane = 'pv-flash' }
  elseif ($model -eq 'deepseek-flash') { $lane = 'bots' }
  # Gemini is a paid premium model with no lane of its own: it belongs to the paid deep lane, so a
  # T3-style escalation keeps its budget instead of escaping the proxy entirely.
  elseif ($model -match '^google/gemini-') { $lane = 'pv-deep' }
  if (-not $lane) {
    return [pscustomobject]@{ problem = 'model-no-lane'; lane = ''; provider = ''; model = $model
      message = ("model '{0}' belongs to no lane: under proxy it would be called at the provider directly, outside every daily budget" -f $ModelId)
      hint = 'add it to a lane in Get-ModelLane and declare it in opencode.jsonc, or dispatch with ORCA_ORCH_MODEL_ROUTING=direct'
    }
  }
  if (@($lanes[$lane].models) -notcontains $model) {
    return [pscustomobject]@{ problem = 'model-not-in-lane'; lane = $lane; provider = ''; model = $model
      message = ("model '{0}' matches lane {1}, which declares only {2}: the routed id would not exist at the proxy" -f $ModelId, $lane, (@($lanes[$lane].models) -join ', '))
      hint = ("declare '{0}' in that lane (opencode.jsonc and this table) or route a declared model" -f $model)
    }
  }
  return [pscustomobject]@{ provider = $lanes[$lane].provider; lane = $lane; model = $model; problem = '' }
}

# The one entry point. Idempotent on purpose: a model that already names a proxy provider comes back
# unchanged, so routing twice (Set-WorktreeModel, then the terminal launcher) cannot double-prefix it.
function Get-ModelRoute([string]$ModelId) {
  $routing = Get-ModelRouting
  $lane = Get-ModelLane $ModelId
  # Requirement 4.7 under `proxy`: a paid id must land in a lane. One the table cannot place is a
  # refusal, not a pass-through - a silent direct call is exactly the escape the daily budgets exist
  # to prevent. `direct` is the documented escape hatch (Requirement 3.6) and leaves the id alone.
  if ($routing -eq 'proxy' -and $lane -and $lane.problem) { Fail $lane.problem $lane.message $lane.hint }
  $out = $ModelId
  if ($routing -eq 'proxy' -and $lane -and -not $lane.problem) { $out = $lane.provider + '/' + $lane.model }
  $res = [ordered]@{}
  $res['in'] = $ModelId
  $res['out'] = $out
  $res['lane'] = $(if ($lane -and -not $lane.problem) { $lane.lane } else { '' })
  $res['routing'] = $routing
  return $res
}

function Set-WorktreeModel($Rec, [string]$ModelId) {
  if ([string]::IsNullOrWhiteSpace($ModelId)) { return }
  # R4.7: what the supervisor writes into the worktree config is the routed id, not the one the
  # caller typed, so an interactive opencode2 session bills the same lane a dispatch would.
  $routed = Get-ModelRoute $ModelId
  $ModelId = [string]$routed['out']
  $wtPath = ($Rec.path -replace '/', '\')
  $file = Join-Path $wtPath '.opencode\opencode.jsonc'
  # Never overwrite a project config the repository tracks: it carries its own agents and
  # skills, and a dispatch must not edit it behind the owner's back. In that project the
  # model has to live in the committed config, and -Model is only recorded on the dispatch.
  $tracked = $false
  try {
    $probe = Invoke-Git $Rec.path @('ls-files', '--error-unmatch', '.opencode/opencode.jsonc')
    $tracked = ($probe.code -eq 0)
  } catch { $tracked = $false }
  if ($tracked) {
    $raw = ''
    try { $raw = [IO.File]::ReadAllText($file, [Text.Encoding]::UTF8) } catch { $raw = '' }
    $hasModel = ($raw -match '(?s)"build"\s*:\s*\{[^}]*"model"\s*:') -or ($raw -match '(?m)^\s*"model"\s*:')
    if (-not $hasModel) {
      Fail 'model-not-set' ("'{0}' tracks .opencode/opencode.jsonc and it sets no model for `build`: opencode2 would fall back to the global default, silently billing another provider" -f $Rec.key) ('add "agent": {"build": {"model": "<provider/model>"}} to that file, or dispatch with -Launcher terminal')
    }
    Add-Warning ("'{0}' tracks .opencode/opencode.jsonc: its build model governs this dispatch, -Model {1} is recorded only" -f $Rec.key, $ModelId)
    return
  }
  $dir = Join-Path $wtPath '.opencode'
  if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
  $json = '{"$schema":"https://opencode.ai/config.json","agent":{"build":{"model":"' + $ModelId + '"}}}'
  [IO.File]::WriteAllText($file, $json, $Utf8NoBom)
  try {
    $common = Get-GitLine $Rec.path @('rev-parse', '--git-common-dir')
    if ($common) {
      if (-not [IO.Path]::IsPathRooted($common)) { $common = Join-Path ($Rec.path -replace '/', '\') $common }
      $info = Join-Path $common 'info'
      if (-not (Test-Path -LiteralPath $info)) { New-Item -ItemType Directory -Force -Path $info | Out-Null }
      $excl = Join-Path $info 'exclude'
      $cur = if (Test-Path -LiteralPath $excl) { [IO.File]::ReadAllText($excl, [Text.Encoding]::UTF8) } else { '' }
      if ($cur -notmatch '(?m)^\.opencode/\*$') {
        [IO.File]::WriteAllText($excl, $cur.TrimEnd() + "`r`n.opencode/*`r`n!.opencode/specs/`r`n", (New-Object System.Text.UTF8Encoding($false)))
      }
    }
  } catch { Add-Warning ('could not exclude .opencode from git: ' + $_.Exception.Message) }
}

# The two call sites the routing answer has to reach, copied from the live dispatch path so the gate
# can read them here (Requirement 1.1, design.md:120: Set-WorktreeModel, the `-Launcher worker` path
# and the terminal launcher's `--model`). They are wrapped in a function that is never called only so
# this review copy stays valid PowerShell on its own; the body is the live text, line for line, and
# tests/test_routing.py fails when either block stops matching the live script.
function Show-DispatchCallSites {
#=== call-site: worker launcher ===
  if ($LauncherName -eq 'worker' -and $RuntimeName -eq 'opencode') {
    # Orca's own launcher: the agent is supervised and sends worker_done, so no false
    # "stopped without reporting" alarm, and worker-show/worker-read replace the exit
    # marker. Model and role come from the worktree config because opencode2 refuses
    # --model and does not take our agent profiles.
    if ($ModelId) { Set-WorktreeModel $Rec $ModelId }
    $wargs = @('worker-start', '--spec-file', $briefFile, '--worktree', ('path:' + $Rec.path),
      '--agent', 'opencode2', '--task-title', ($Rec.key + ' ' + $id))
    if ($Rec.taskId) { $wargs += @('--parent', [string]$Rec.taskId) }
    if ($Rec.runId) { $wargs += @('--run', [string]$Rec.runId) }
    $st = Invoke-Orch $Rec $wargs
    if (-not $st -or -not $st.result -or -not $st.result.dispatchId) {
      Fail 'worker-start' 'Orca did not start the worker' 'check `orca orchestration worker-list` and the opencode2 launcher'
    }
    # The tab title is what a human sees in Orca. Without it every supervised worker is
    # "Terminal 1" in a worktree, and the owner cannot tell which task runs where - his
    # standing order, 29.11.2026: everything must be visible inside Orca. Best effort: a
    # failed rename is a warning, never a failed dispatch.
    $stTerminal = [string]$st.result.terminal
    if ($stTerminal) {
      $tabTitle = $AgentName + ' · ' + $Rec.key + ' · ' + $RuntimeName
      try {
        Invoke-Orca @('terminal', 'rename', '--terminal', $stTerminal, '--title', $tabTitle, '--json') | Out-Null
      } catch {
        Add-Warning ("terminal " + $stTerminal + " kept its default title; wanted '" + $tabTitle + "'")
      }
    }
    return [pscustomobject]@{
      id = $id; role = $Role; agent = $AgentName; runtime = $RuntimeName; model = [string]$ModelId; modelGap = ($RuntimeName -eq 'opencode' -and -not $ModelId); modelSource = ''
      terminal = [string]$st.result.terminal; briefPath = $briefFile; runnerPath = $null; exitFile = $null
      startedAt = (Get-NowIso); finishedAt = $null; status = 'running'; exitCode = $null
      credits = $null; creditsConfidence = 'unknown'; continuationOf = $null
      orcaDispatchId = [string]$st.result.dispatchId; orcaTaskId = [string]$st.result.taskId
      terminalClosed = $false; agentProfile = 'opencode2'; effort = $EffortLevel
      mode = $ModeName; launcher = 'worker'
      traceId = $otelTraceId; spanId = $otelSpanId; parentSpanId = $otelParentSpanId
      traceSkip = $otelSkip; spanStatus = 'pending'
    }
  }
#=== end call-site: worker launcher ===

#=== call-site: terminal launcher ===
  if ($RuntimeName -eq 'kiro') {
    $exe = Get-KiroExe
    $ap = Get-KiroAgentProfile $AgentName ([string]$Rec.path)
    $profile = $ap.profile
    if ($profile -eq 'applied' -and $ap.source) { $profile = "applied:$($ap.source)" }
    if ($ap.profile -eq 'missing') {
      Add-Warning "kiro agent profile '$AgentName' not found in <worktree>/.kiro/agents or ~/.kiro/agents: running under the DEFAULT profile (no role rules, tools fully trusted)"
    }
    $kModel = ''
    if ($ModelId) { $kModel = " --model $ModelId" }
    $kCont = ''
    $kEffort = ''
    # Only Claude Sonnet/Opus expose effort levels; haiku, glm, qwen and auto warn and ignore it.
    if ($EffortLevel -and ($ModelId -eq '' -or $ModelId -like 'claude-sonnet-*' -or $ModelId -like 'claude-opus-*')) { $kEffort = " --effort $EffortLevel" }
    if ($Cont) { $kCont = ' --resume' }
    $argLine = "chat --no-interactive --trust-all-tools$kModel$($ap.arg)$kCont$kEffort " + (Q $prompt)
  } elseif ($RuntimeName -eq 'opencode') {
    $exe = Get-OpencodeExe
    $mArg = ''
    # R4.7: the terminal launcher's --model is routed through the same table as the worktree config.
    if ($ModelId) {
      $routed = Get-ModelRoute $ModelId
      $mArg = " --model " + [string]$routed['out']
    }
    $cArg = ''
    if ($Cont) { $cArg = ' --continue' }
    # `--standalone`: a private server per dispatch. Without it the CLI attaches to the
    # background service, which read its environment when *it* started, so the injected
    # traceparent never reaches the process that emits spans (measured 2026-11-23: four
    # probes and one live dispatch, every span in an unrelated trace; with the flag the
    # session's spans land in the dispatch trace and carry harness.dispatch_id).
    $argLine = "run --standalone --agent $AgentName --auto$mArg$cArg " + (Q $prompt)
  } else {
    Fail 'bad-runtime' "unknown runtime '$RuntimeName'" 'use -Runtime opencode or -Runtime kiro'
  }
#=== end call-site: terminal launcher ===
}
