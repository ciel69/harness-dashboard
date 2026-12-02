# producer-route.ps1 - proxy-budgets task 6, review copy of the routing functions and their callers.
#
# This file is NOT executed: the live code is C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1,
# which is outside git. Every function and every call site that consumes the route or the budget
# guard is copied from it verbatim so the diff gate can read what actually shipped;
# tests/test_routing.py compares this copy against the live script and fails when the two drift,
# runs the lane table and the PlusVibe cap out of this copy (so both are provable without the live
# file and without a network call), and checks that the route's answer really reaches a dispatch and
# a `--model` argument, that the `route` command answers it, and that the gate, start and spec paths
# guard the id they are about to spend: `$effectiveModel` (bound from the resolver) in Invoke-Start,
# `$gateModel` in Invoke-Gate, and `$modelId` (resolved from `-Model` before the guard) in
# Invoke-Spec. The spec path was the one uncovered case in task 6 - its guard ran before the branch
# that gives an absent or bare id its `plusvibe/` prefix; task 9 closed it, and the order is now
# asserted here by GUARDS and by the flat `tests/test_spec_cap_order.py`.
#
#   Get-PlusVibeSpendTodayRub  today's PlusVibe spend in RUB; ORCA_ORCH_PLUSVIBE_SPEND_RUB pins it
#   Assert-PlusVibeBudget      refuses at/over the daily cap with code plusvibe-daily-cap
#   Get-ModelRouting           modelRouting.paid (proxy|direct) from opencode.jsonc, ORCA_ORCH_MODEL_ROUTING wins
#   Get-ModelLane              the model -> lane table (Requirement 4), resolved against what the lane declares
#   Get-ModelRoute             {"in","out","lane","routing"} - the `orca-orch.ps1 route` answer and its refusals
#   Get-AttributionJson        the `x-litellm-end-user-id` fragment a proxy lane's spend row is named by
#   Set-WorktreeAttribution    writes that header for the terminal launcher, which passes `--model`
#   Set-WorktreeModel          writes the routed id (and the attribution header) into the worktree config
#   Show-CallSites             never called: every call site that consumes the answer or the guard,
#                              copied so this file shows where the route reaches a dispatch and where
#                              the cap fires (the two launchers, Invoke-Start, Invoke-Gate, Invoke-Spec)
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
# declare the concrete id (`google/gemini-4-argon`, `claude-sonnet-6.0`), and
# `model-unknown-provider` when the id names a provider no route declares at all (`foo/bar`).
# Providers that are billed elsewhere - `opencode-go` (the subscription), the two local runtimes and
# the audio-only `routerai` - are on an explicit allow-list and pass through untouched. `direct` is
# the documented escape hatch (Requirement 3.6) and leaves a paid id exactly as the caller typed it.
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
#
# Decision (proxy-budgets 6, pinned by `test_direct_leaves_a_proxy_id_where_it_is`): under `direct`
# a `litellm-*` id is left exactly as typed, its lane still reported. It already names the proxy's
# own provider, so rewriting it back to `plusvibe/*` would turn a loopback lane call into a directly
# billed provider call - a change of destination, not the escape hatch of Requirement 3.6, which
# exists for a proxy that is down (and then nobody asks for a `litellm-*` id in the first place).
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
# Returns $null for a model no paid provider bills and for a provider the allow-list below marks as
# untouched; a `problem` record for a paid one the table cannot place and for a provider no route
# declares at all (`model-unknown-provider`). Get-ModelRoute turns each problem into a refusal
# instead of a silent direct call.
function Get-ModelLane([string]$ModelId) {
  if ([string]::IsNullOrWhiteSpace($ModelId)) { return $null }
  $provider = ''
  $model = $ModelId
  if ($ModelId -match '^([^/]+)/(.+)$') { $provider = $Matches[1]; $model = $Matches[2] }
  # Only the two paid providers are rerouted. `opencode-go` (the subscription), a local provider and
  # a bare Kiro id (`claude-sonnet-4.5`, no slash) stay exactly as asked: routing them would bill a
  # lane for a call that was never meant to be paid from one.
  $proxies = @{ 'litellm-deep' = 'pv-deep'; 'litellm-flash' = 'pv-flash'; 'litellm-bots' = 'bots' }
  # The allow-list of providers a dispatch may name without a lane: the subscription, the two local
  # runtimes and the audio-only provider are billed by somebody else (or not at all), so `proxy`
  # passes them through untouched. Every other prefixed id names a provider no route declares, and
  # under `proxy` it would be called at that provider directly, outside every daily budget - so it
  # is refused (`model-unknown-provider`) instead of falling through the two lane refusals below.
  $untouched = @('opencode-go', 'lmstudio', 'llama-local', 'routerai')
  if ($provider -and @('plusvibe', 'deepseek') -notcontains $provider -and -not $proxies.ContainsKey($provider) -and $untouched -notcontains $provider) {
    return [pscustomobject]@{ problem = 'model-unknown-provider'; lane = ''; provider = $provider; model = $model
      message = ("model '{0}' names provider '{1}', which no route declares: under proxy it would be called at that provider directly, outside every daily budget" -f $ModelId, $provider)
      hint = 'add the provider to the untouched list in Get-ModelLane when it is not paid, or dispatch with ORCA_ORCH_MODEL_ROUTING=direct'
    }
  }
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

# -- per-dispatch attribution for the proxy lanes (owner's ask, 02.12.2026) ---
#
# LiteLLM records one row per request in `LiteLLM_SpendLogs`, but its `end_user` column stays
# empty unless the client sends it, so the proxy could say which lane and model spent the money
# and never which task. Measured 02.12.2026, three probes: a literal `x-litellm-end-user-id`
# header in the project's `.opencode/opencode.jsonc` lands in `end_user` (row d-clean-777);
# `body.user` does not, and `{env:HARNESS_DISPATCH_ID}` is not interpolated in either place.
# The header is therefore written per worktree, with the dispatch id the journal already uses -
# the same id in `dispatches.id`, in the OTEL resource attributes and now in the spend row.
function Get-AttributionJson([string]$ModelId, [string]$DispatchId) {
  if (-not $ModelId -or -not $DispatchId) { return '' }
  $slash = $ModelId.IndexOf('/')
  if ($slash -le 0) { return '' }
  $provider = $ModelId.Substring(0, $slash)
  # Only the LiteLLM routes have a spend row to attribute; the subscription and the local models
  # have no proxy in front of them, and an unknown header there is noise in another provider's API.
  if (-not $provider.StartsWith('litellm-')) { return '' }
  $model = $ModelId.Substring($slash + 1)
  return ',"provider":{"' + $provider + '":{"options":{"headers":{"x-litellm-end-user-id":"' + $DispatchId + '"}}}}'
}

# Writes the same header for a dispatch that runs through the terminal launcher, which passes
# `--model` on the command line and would otherwise leave no config to carry the id. Best effort:
# a project that tracks its own `.opencode/opencode.jsonc` keeps it, and the dispatch loses only
# its attribution, never its run.
function Set-WorktreeAttribution($Rec, [string]$ModelId, [string]$DispatchId) {
  if (-not $ModelId -or -not $DispatchId) { return }
  $json = Get-AttributionJson $ModelId $DispatchId
  if (-not $json) { return }
  $routed = Get-ModelRoute $ModelId
  $modelId = [string]$routed['out']
  $body = Get-AttributionJson $modelId $DispatchId
  if (-not $body) { return }
  try {
    $wtPath = ($Rec.path -replace '/', '\')
    $file = Join-Path $wtPath '.opencode\opencode.jsonc'
    $tracked = $false
    try {
      $probe = Invoke-Git $Rec.path @('ls-files', '--error-unmatch', '.opencode/opencode.jsonc')
      $tracked = ($probe.code -eq 0)
    } catch { $tracked = $false }
    if ($tracked) {
      Add-Warning ("'{0}' tracks .opencode/opencode.jsonc: no attribution header written, its spend will not name the dispatch" -f $Rec.key)
      return
    }
    $dir = Join-Path $wtPath '.opencode'
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $json = '{"$schema":"https://opencode.ai/config.json"' + $body + '}'
    [IO.File]::WriteAllText($file, $json, $Utf8NoBom)
  } catch {
    Add-Warning ('attribution header not written for {0}: {1}' -f $Rec.key, $_.Exception.Message)
  }
}

function Set-WorktreeModel($Rec, [string]$ModelId, [string]$DispatchId) {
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
  $json = '{"$schema":"https://opencode.ai/config.json","agent":{"build":{"model":"' + $ModelId + '"}}' + (Get-AttributionJson $ModelId $DispatchId) + '}'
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

# Every call site that consumes the routing answer or the budget guard, copied from the live script
# so the gate can read them here (Requirement 1.1, design.md:120). They are wrapped in a function that
# is never called only so this review copy stays valid PowerShell on its own; each block between its
# markers is the live text, line for line, starting on the live line its header names, and
# tests/test_routing.py fails when a block stops matching the live script, when the live line it
# claims is no longer where it starts, or when the live script grows a call site this file does not
# quote.
#
#   live :2469  Invoke-Start   the `-Launcher worker` path: Set-WorktreeModel writes the routed id
#   live :2513  Invoke-Start   the opencode terminal launcher: Set-WorktreeAttribution writes the
#                              dispatch header (:2533), then `--model` carries the routed id (:2538)
#   live :3368  Invoke-Start   the model argument is guarded before a dispatch spends it (:3370)
#   live :3406  Invoke-Start   the resolved model is guarded again: `$effectiveModel`, bound from
#                              `$resolved.model` at :3415 (after Resolve-DispatchModel at :3408), is
#                              what :3418 receives - never the `$Model` the caller typed
#   live :3743  Invoke-Gate    `$gateModel` (its own id, from -Model or the deep-gate default) is
#                              guarded at :3757, before the gate - the most expensive call the
#                              harness makes - is launched
#   live :4230  Invoke-Spec    the `spec` call is guarded at :4250, after `$modelId` is resolved at
#                              :4237-4244 (an absent id becomes `plusvibe/deepseek-v4.1-flash-1017`,
#                              a bare one gets the `plusvibe/` prefix) and before the branches run
#                              their side effects - the `$DispatchRoot` creation and the `$briefFile`
#                              write at :4268-4270 and :4292-4294. The guard receives `$modelId`,
#                              never `[string]$Model`: measured 02.12.2026, the raw form let a spec
#                              call without `-Model` reach PlusVibe with the cap unread
#
# The gate measured `Assert-PlusVibeBudget $effectiveModel` at :3341 and `$gateModel` at :3663; both
# sit at :3418 and :3757 now, because the live script grew the per-dispatch attribution block above
# them (02.12.2026). Same statements, same guards. All three guarded calls check the id they are
# made with: Invoke-Start's `$effectiveModel` (`function Invoke-Start` at :3364), Invoke-Gate's
# `$gateModel`, and Invoke-Spec's own `$modelId`, resolved at :4237-4244 in the function that starts
# at :4114 - no caller's argument is guarded in its place.
function Show-CallSites {
# live orca-orch.ps1:2469 (Invoke-Start: the -Launcher worker path, the call at :2474)
#=== call-site: worker launcher ===
  if ($LauncherName -eq 'worker' -and $RuntimeName -eq 'opencode') {
    # Orca's own launcher: the agent is supervised and sends worker_done, so no false
    # "stopped without reporting" alarm, and worker-show/worker-read replace the exit
    # marker. Model and role come from the worktree config because opencode2 refuses
    # --model and does not take our agent profiles.
    if ($ModelId) { Set-WorktreeModel $Rec $ModelId $id }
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

# live orca-orch.ps1:2513 (Invoke-Start: the opencode terminal launcher, the routed call at :2537)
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
    # The terminal launcher passes --model on the command line, so the dispatch id has to reach
    # the proxy some other way: the worktree config carries it as a header (see the function).
    if ($ModelId) { Set-WorktreeAttribution $Rec $ModelId $id }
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

# live orca-orch.ps1:3368 (Invoke-Start: the -Model the caller typed, the call at :3370)
#=== call-site: start budget guard ===
  $briefText = Resolve-Text $Brief
  # Same ceiling for spec gates: a T3 gate on PlusVibe is a paid call like any other.
  Assert-PlusVibeBudget ([string]$Model)
#=== end call-site: start budget guard ===

# live orca-orch.ps1:3406 (Invoke-Start: the resolved model, the call at :3418)
#=== call-site: start resolved budget guard ===
  # Money attribution needs the model: without it the provider window cannot be filtered and the
  # task stays unpriceable for good. The resolver is pure, so it can be tested on its own.
  $resolved = Resolve-DispatchModel -ModelArg ([string]$Model) -RuntimeName ([string]$Runtime) -WorktreePath ([string]$rec.path)
  if (-not $resolved.ok -and $AllowNoModel) {
    Add-Warning ("no -Model for an opencode dispatch of '{0}': the task will be unpriceable (modelGap)" -f $rec.key)
  }
  if (-not $resolved.ok -and -not $AllowNoModel) {
    Fail $resolved.code $resolved.message $resolved.hint
  }
  $effectiveModel = $resolved.model
  $modelSource = $resolved.source
  # The owner's daily PlusVibe ceiling is enforced here, before a paid dispatch is launched.
  Assert-PlusVibeBudget $effectiveModel
#=== end call-site: start resolved budget guard ===

# live orca-orch.ps1:3743 (Invoke-Gate: $gateModel from -Model, the call at :3757)
#=== call-site: gate budget guard ===
  $gateModel = $Model
  $scopeText = ''
  if ($Kind -eq 'deep') {
    if ([string]::IsNullOrWhiteSpace($Scope)) { Fail 'bad-args' 'gate -Kind deep requires -Scope (files/hunks or @file)' 'pass -Scope "<files and hunks>" or -Scope @file' }
    $scopeText = Resolve-Text $Scope
  }
  $gateAgent = $Agent
  if (-not $gateAgent) { if ($Kind -eq 'deep') { $gateAgent = 'reviewer-deep' } else { $gateAgent = 'reviewer' } }
  if ($gateRuntime -eq 'opencode' -and -not $gateModel) {
    Add-Warning ("no -Model for the {0} gate of '{1}': the cost window cannot be filtered by model" -f $Kind, $rec.key)
  }
  if ($Kind -eq 'deep' -and $gateRuntime -eq 'kiro' -and -not $gateModel) { $gateModel = 'claude-sonnet-5.5' }
  # The daily PlusVibe ceiling covers gates too: a deep gate is the most expensive call the harness
  # makes, so it is the first thing the cap must stop.
  Assert-PlusVibeBudget $gateModel
#=== end call-site: gate budget guard ===

# live orca-orch.ps1:4230 (Invoke-Spec: from `$modelId = $null` through the second $briefFile write,
# the guard at :4250 between the resolution at :4237-4244 and the side effects at :4268-4270 / :4292-4294)
#=== call-site: spec budget guard ===
  $modelId = $null

  # The model is resolved before the cap is checked: the cap exists to stop the id that is actually
  # billed. Measured 02.12.2026: the guard ran on the -Model as typed and returned for a bare or
  # absent id, so the opencode branch below then gave it a `plusvibe/` prefix and the call reached
  # PlusVibe with the daily ceiling never read. No branch has run a side effect yet (no
  # $DispatchRoot, no $briefFile), so a refusal here leaves no brief behind.
  if ($runtimePick -eq 'kiro') {
    $modelId = $Model
    if (-not $modelId) { $modelId = 'claude-sonnet-4.5' }
  } else {
    $modelId = $Model
    if (-not $modelId) { $modelId = 'plusvibe/deepseek-v4.1-flash-1017' }
    elseif ($modelId -notlike '*/*') { $modelId = 'plusvibe/' + $modelId }
  }

  # The owner's daily PlusVibe ceiling, before this call is paid for. Measured 01.12.2026: a spec
  # probe with the cap set to 1 RUB still reached the provider and cost 4.2 RUB, because the guard
  # had been wired into start only and not into spec. It receives the resolved $modelId, never
  # `-Model` as typed: a bare or absent id only becomes `plusvibe/*` in the resolution above.
  Assert-PlusVibeBudget ([string]$modelId)

  if ($runtimePick -eq 'kiro') {
    $ap = [pscustomobject]@{ arg = ''; profile = 'none' }
    if ($effRole) { $ap = Get-KiroAgentProfile $effRole $dir }
    if ($effRole -and $ap.profile -ne 'applied') {
      $rec = [ordered]@{
        at = (Get-NowIso); kind = $roleKey; role = $effRole; caller = $callerId
        runtime = 'kiro'; model = $modelId; dir = $dirResolved; spec = $specArg
        exit = $null; status = 'failed'; verdict = $null; credits = $null
        rub = $null; tokensIn = $null; tokensOut = $null; cacheRead = $null
        durationSec = $null; sessionId = $(if ($sessionEnv) { $sessionEnv } else { $null }); fallback = $fallback
      }
      $wf = -not (Write-RoleCall $rec)
      Fail 'role-profile-missing' ("role profile '" + $effRole + "' is not available on kiro") 'declare the profile (opencode.jsonc agent, or ~/.kiro/agents for kiro) or call without -Role' @{ role = $effRole; runtime = 'kiro'; status = 'failed'; writeFailed = $wf }
    }
    $outAgent = $(if ($effRole) { $effRole } else { $null })
    $outAgentProfile = $ap.profile
    if (-not (Test-Path -LiteralPath $DispatchRoot)) { New-Item -ItemType Directory -Force -Path $DispatchRoot | Out-Null }
    $briefFile = Join-Path $DispatchRoot ('spec-' + [guid]::NewGuid().ToString('N') + '.txt')
    [IO.File]::WriteAllText($briefFile, $briefText, $Utf8NoBom)
    $effortLevel = $Effort
    if (-not $effortLevel) { $effortLevel = 'medium' }
    $outEffort = $effortLevel
    $kargs = @('chat', '--no-interactive', '--trust-all-tools', '--model', $modelId)
    if ($modelId -like 'claude-sonnet-*' -or $modelId -like 'claude-opus-*') { $kargs += @('--effort', $effortLevel) }
    if ($ap.profile -eq 'applied') { $kargs += @('--agent', $effRole) }
    $kargs += "Read the brief file at $briefFile and follow every instruction in it exactly. Work only inside the current directory."
    $started = Get-NowIso
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $r = Invoke-Native $kiroExe $kargs $dir
    $sw.Stop()
    $finished = Get-NowIso
    $cr = Get-KiroCredits $dir $started $finished $false
  } else {
    $launchRole = $effRole
    if (-not $launchRole) {
      $launchRole = 'architect'
      Add-Warning 'implicit-role: running under architect (edit: allow), pass -Role spec-check for a read-only gate'
    }
    $outAgent = $launchRole
    $outAgentProfile = 'applied'
    if (-not (Test-Path -LiteralPath $DispatchRoot)) { New-Item -ItemType Directory -Force -Path $DispatchRoot | Out-Null }
    $briefFile = Join-Path $DispatchRoot ('spec-' + [guid]::NewGuid().ToString('N') + '.txt')
    [IO.File]::WriteAllText($briefFile, $briefText, $Utf8NoBom)
#=== end call-site: spec budget guard ===
}
