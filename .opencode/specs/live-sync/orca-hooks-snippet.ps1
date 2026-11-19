# Snapshot of the harness-db hooks in orca-orch.ps1 (outside git).
# Source: C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1
# Helper block: lines 126-316. Call sites: 337, 366, 452, 2120, 2693, 2861, 2888
# The hooks write the lifecycle into state/harness.db via scripts/harness-db.py;
# a failing write prints db-write-failed: and never changes the command's exit code.

### helper functions
  126  # The single writer of the dashboard's database. Inside the harness-dashboard checkout:
  127  # $env:ORCA_ORCH_HARNESS_DB wins, so a gate run can point at the copy under test.
  128  $HarnessDbCli = 'E:\my-projects\harness-dashboard\scripts\harness-db.py'
  129  $Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
  130  $Utf8Bom = New-Object System.Text.UTF8Encoding($true)
  131  $script:Warnings = New-Object System.Collections.ArrayList
  132  # $PSBoundParameters is empty inside functions, so remember here whether -Base was passed.
  133  $script:BaseGiven = $PSBoundParameters.ContainsKey('Base')
  134  $script:StateMigrated = $false
  135  
  136  # ---------------------------------------------------------------- errors and output
  137  
  138  function Add-Warning([string]$Text) {
  139    [void]$script:Warnings.Add($Text)
  140    [Console]::Error.WriteLine("warning: $Text")
  141  }
  142  
  143  function Fail {
  144    param([string]$Code, [string]$Message, [string]$Hint = '', $Extra = $null)
  145    $ex = New-Object System.Exception($Message)
  146    $ex.Data['code'] = $Code
  147    $ex.Data['hint'] = $Hint
  148    if ($null -ne $Extra) { $ex.Data['extra'] = (ConvertTo-Json -InputObject $Extra -Depth 6 -Compress) }
  149    throw $ex
  150  }
  151  
  152  function ConvertTo-AsciiJson($Obj, [int]$Depth = 8) {
  153    $json = ConvertTo-Json -InputObject $Obj -Depth $Depth
  154    return [regex]::Replace($json, '[^\x00-\x7F]', { param($m) ('\u{0:x4}' -f [int][char]$m.Value) })
  155  }
  156  
  157  function Write-Json($Obj, [int]$Depth = 8) {
  158    if ($script:Warnings.Count -gt 0) {
  159      if ($Obj -is [System.Collections.IDictionary]) {
  160        if (-not $Obj.Contains('warnings')) { $Obj['warnings'] = @($script:Warnings) }
  161      } elseif ($Obj -is [System.Management.Automation.PSCustomObject]) {
  162        if (-not ($Obj.PSObject.Properties.Name -contains 'warnings')) { $Obj | Add-Member -NotePropertyName warnings -NotePropertyValue @($script:Warnings) }
  163      }
  164    }
  165    Write-Output (ConvertTo-AsciiJson $Obj $Depth)
  166  }
  167  
  168  function Write-Failure($Err) {
  169    $ex = $Err.Exception
  170    $payload = [ordered]@{ ok = $false; error = $ex.Message; code = 'error'; hint = '' }
  171    if ($ex.Data.Contains('code')) { $payload.code = [string]$ex.Data['code'] }
  172    if ($ex.Data.Contains('hint')) { $payload.hint = [string]$ex.Data['hint'] }
  173    if ($ex.Data.Contains('extra')) {
  174      try {
  175        $extra = ConvertFrom-Json ([string]$ex.Data['extra'])
  176        foreach ($p in $extra.PSObject.Properties) { if (-not $payload.Contains($p.Name)) { $payload[$p.Name] = $p.Value } }
  177      } catch { }
  178    }
  179    if ($payload.hint -eq '') { $payload.hint = 'see stderr; fix the arguments or the environment and retry' }
  180    if ($script:Warnings.Count -gt 0) { $payload['warnings'] = @($script:Warnings) }
  181    Write-Output (ConvertTo-AsciiJson $payload)
  182  }
  183  
  184  # ---------------------------------------------------------------- native commands
  185  
  186  function Invoke-Native {
  187    # Runs a native command. Native stderr never becomes a terminating error (PS 5.1 + Stop).
  188    param([string]$Exe, [string[]]$NativeArgs, [string]$WorkDir)
  189    $prev = $ErrorActionPreference
  190    $ErrorActionPreference = 'Continue'
  191    $pushed = $false
  192    $outL = New-Object System.Collections.ArrayList
  193    $errL = New-Object System.Collections.ArrayList
  194    $code = 0
  195    try {
  196      if ($WorkDir) { Push-Location -LiteralPath $WorkDir; $pushed = $true }
  197      $items = @(& $Exe @NativeArgs 2>&1)
  198      $code = $LASTEXITCODE
  199      foreach ($i in $items) {
  200        if ($i -is [System.Management.Automation.ErrorRecord]) { [void]$errL.Add([string]$i.ToString()) }
  201        else { [void]$outL.Add([string]$i) }
  202      }
  203    } finally {
  204      if ($pushed) { Pop-Location }
  205      $ErrorActionPreference = $prev
  206    }
  207    return [pscustomobject]@{ code = $code; out = ($outL -join "`n"); err = ($errL -join "`n"); lines = @($outL + $errL) }
  208  }
  209  
  210  # ---------------------------------------------------------------- harness.db hooks
  211  # The dashboard reads ~/.config/opencode/state/harness.db and must see an event when it
  212  # happens, not when someone runs the producer. The only writer is harness-db.py; these
  213  # hooks call it at each lifecycle point. A hook never changes a command's own exit code or
  214  # stdout: a failed write prints "db-write-failed:" to stderr, and the writer itself queues
  215  # the lost invocation in harness-db-outbox.jsonl for the next successful call.
  216  
  217  $script:HarnessDbPython = ''
  218  $script:HarnessDbReady = $false
  219  # Task keys this process has inserted; the first row of a new task is a full `task` upsert.
  220  $script:HarnessDbTasks = @{}
  221  
  222  function Get-HarnessDbCli([string]$Root = '') {
  223    # The configured copy wins, so a database reset (the outbox test) hits the same file the
  224    # server reads. Next to it the checkout under test, then the repo the record names.
  225    if ($env:ORCA_ORCH_HARNESS_DB) { return $env:ORCA_ORCH_HARNESS_DB }
  226    if (Test-Path -LiteralPath $script:HarnessDbCli) { return $script:HarnessDbCli }
  227    foreach ($repo in @($Root, 'E:\my-projects\harness-dashboard', (Join-Path $env:USERPROFILE 'harness-dashboard'))) {
  228      if ($repo) {
  229        $p = Join-Path $repo 'scripts\harness-db.py'
  230        if (Test-Path -LiteralPath $p) { return $p }
  231      }
  232    }
  233    return $script:HarnessDbCli
  234  }
  235  
  236  function Get-HarnessDbPython {
  237    # py, then python, then python3: the writer is stdlib-only, so any modern 3.x does.
  238    if ($script:HarnessDbPython) { return $script:HarnessDbPython }
  239    foreach ($name in @('py', 'python', 'python3')) {
  240      if (Get-Command $name -ErrorAction SilentlyContinue) { $script:HarnessDbPython = $name; return $name }
  241    }
  242    return ''
  243  }
  244  
  245  function Resolve-HarnessDbCli($Rec, [string]$Path) {
  246    # A relative env override is resolved once, against the caller's directory: every command
  247    # below changes $PWD (git -C, worktrees), and a second resolution would miss it.
  248    if (-not $Path) { return '' }
  249    if ([IO.Path]::IsPathRooted($Path)) { return $Path }
  250    $root = ''
  251    if ($null -ne $Rec) {
  252      $p = [string](Get-Field $Rec 'path' '')
  253      $repo = [string](Get-Field $Rec 'repo' '')
  254      if ($p -and $repo) {
  255        $up = [IO.Path]::GetDirectoryName($p)
  256        if ([IO.Path]::GetFileName($up) -eq $repo) { $root = [IO.Path]::GetDirectoryName($up) }
  257      }
  258    }
  259    $base = $root
  260    if (-not $base) { $base = (Get-Location).ProviderPath }
  261    $full = [IO.Path]::Combine($base, $Path)
  262    if (Test-Path -LiteralPath $full) { return $full }
  263    return (Join-Path (Get-Location).ProviderPath $Path)
  264  }
  265  
  266  function Write-HarnessDb {
  267    # Runs one harness-db.py subcommand. Returns $true only when the row is in the database.
  268    # -Exe and -File separate the interpreter from the script: an @-splat cannot stay inside
  269    # a parameter array.
  270    param([string]$Exe, [string]$File, [string[]]$CliArgs, $Rec = $null)
  271    $prev = $ErrorActionPreference
  272    $ErrorActionPreference = 'Continue'
  273    try {
  274      $cli = Resolve-HarnessDbCli $Rec (Get-HarnessDbCli ([string](Get-Field $Rec 'path' '')))
  275      if (-not $cli -or -not (Test-Path -LiteralPath $cli)) {
  276        [Console]::Error.WriteLine("db-write-failed: harness-db.py not found ($cli)")
  277        return $false
  278      }
  279      $run = @(Invoke-Native $Exe (@($cli) + @($CliArgs)))
  280      $r = $run[$run.Count - 1]
  281      if ($r.code -eq 0) { return $true }
  282      $detail = ''
  283      foreach ($line in @($r.lines)) {
  284        $t = ([string]$line).Trim()
  285        if ($t) { $detail = $t; break }
  286      }
  287      if ($r.code -eq 3) {
  288        # The writer's own contract: it queued this argv in harness-db-outbox.jsonl itself.
  289        [Console]::Error.WriteLine('db-write-failed: database unavailable; the write is queued in harness-db-outbox.jsonl')
  290      } else {
  291        [Console]::Error.WriteLine("db-write-failed: $Exe $($CliArgs[0]) exited $($r.code)" + $(if ($detail) { ': ' + $detail } else { '' }))
  292      }
  293      return $false
  294    } catch {
  295      [Console]::Error.WriteLine('db-write-failed: ' + $_.Exception.Message)
  296      return $false
  297    } finally {
  298      $ErrorActionPreference = $prev
  299    }
  300  }
  301  
  302  function Invoke-HarnessDb {
  303    # One subcommand per process, and `init` once before the first of them (idempotent), so a
  304    # fresh machine bootstraps itself instead of waiting for a manual setup step.
  305    param([string[]]$DbArgs, $Rec = $null)
  306    $exe = Get-HarnessDbPython
  307    if (-not $exe) {
  308      [Console]::Error.WriteLine('db-write-failed: no python interpreter (py, python, python3) on PATH')
  309      return $false
  310    }
  311    if (-not $script:HarnessDbReady) {
  312      if (Write-HarnessDb -Exe $exe -File '' -CliArgs @('init') -Rec $Rec) { $script:HarnessDbReady = $true }
  313      else { return $false }
  314    }
  315    return (Write-HarnessDb -Exe $exe -File '' -CliArgs $DbArgs -Rec $Rec)
  316  }

### call sites

--- around line 337 ---
  327    # Append-only events. The writer's own --payload-json takes the document inline, and
  328    # PowerShell 5.1 must hand it to a native exe with the inner quotes escaped: an unescaped
  329    # `{"a":1}` reaches Python as `{a:1}` and is rejected as invalid JSON.
  330    param([string]$Kind, [string]$TaskKey = '', $Payload = $null, $Rec = $null)
  331    $a = @('event', '--kind', $Kind)
  332    if ($TaskKey) { $a += @('--task', $TaskKey) }
  333    if ($null -ne $Payload) {
  334      $json = ConvertTo-Json -InputObject ([pscustomobject]$Payload) -Compress
  335      $a += @('--payload-json', ($json -replace '"', '\"'))
  336    }
  337    return (Invoke-HarnessDb $a $Rec)
  338  }
  339  
  340  function Write-HarnessTask {
  341    # Upsert of the lifecycle columns a hook owns. Money is never written here.
  342    param($Rec)
  343    if ($null -eq $Rec) { return $false }
  344    $key = [string](Get-Field $Rec 'key' '')
  345    if (-not $key) { return $false }
  346    $a = @('task', '--key', $key)
  347    # An empty value is left out: the writer keeps the stored column, and an absent one is null.
  348    $pairs = @(

--- around line 366 ---
  356      @('--parent', [string](Get-Field $Rec 'parent' '')),
  357      @('--status', [string](Get-Field $Rec 'status' '')),
  358      @('--created-at', (Get-HarnessDbText (Get-Field $Rec 'createdAt' $null))),
  359      @('--closed-at', (Get-HarnessDbText (Get-Field $Rec 'closedAt' $null))),
  360      @('--merged-at', (Get-HarnessDbText (Get-Field $Rec 'mergedAt' $null))),
  361      @('--merge-head', [string](Get-Field $Rec 'mergeHead' '')),
  362      @('--last-commit-at', (Get-HarnessDbText (Get-Field $Rec 'lastCommitAt' $null))),
  363      @('--last-commit-sha', [string](Get-Field $Rec 'lastCommitSha' ''))
  364    )
  365    foreach ($pair in $pairs) { if ($pair[1] -ne '') { $a += $pair[0]; $a += $pair[1] } }
  366    $ok = (Invoke-HarnessDb $a $Rec)
  367    if ($ok) { $script:HarnessDbTasks[[string]$key] = $true }
  368    return $ok
  369  }
  370  
  371  function Get-HarnessDbCommit {
  372    # A commit after this call would leave claim.stale blind, so every hook that can move the
  373    # branch records the tip it can see. Nothing here changes a command's exit code.
  374    param($Rec)
  375    $out = [ordered]@{ at = ''; sha = '' }
  376    try {
  377      $path = [string](Get-Field $Rec 'path' '')

--- around line 452 ---
  442    if (-not $id.repo) {
  443      [Console]::Error.WriteLine("db-write-failed: cannot resolve the spec folder of $SpecPath")
  444      return $false
  445    }
  446    $ok = $true
  447    foreach ($it in $items) {
  448      $num = [string](Get-Field $it 'task' '')
  449      if (-not $num) { $num = [string](Get-Field $it 'num' '') }
  450      $marker = [string](Get-Field $it 'marker' '')
  451      if (-not $num -or -not $marker) { continue }
  452      $wrote = Invoke-HarnessDb @('spec-item', '--repo', $id.repo, '--spec', $id.spec, '--num', $num, '--marker', $marker) $Rec
  453      if (-not $wrote) { $ok = $false }
  454      # The event records the move even when the row above is queued: a lost marker would
  455      # otherwise leave no trace of which item moved.
  456      Write-HarnessEvent 'spec-item' $TaskKey (@{ spec = $id.spec; num = $num; marker = $marker }) $Rec | Out-Null
  457    }
  458    return $ok
  459  }
  460  
  461  function Get-HarnessDbText($Value) {
  462    if ($null -eq $Value) { return '' }
  463    if ($Value -is [datetime]) { return $Value.ToUniversalTime().ToString('o') }

--- around line 2120 ---
 2110    }  if ($fields.Count -gt 0 -and -not $D.legacy) { Update-DispatchRecord $Rec.key $D.id $fields }
 2111    # R1.3: the exit is recorded here, by the call that observed it, not by a later producer.
 2112    # A record that already holds a finish time means this exit was written before.
 2113    if ($fields.ContainsKey('status')) {
 2114      $had = Get-Field $D 'finishedAt' $null
 2115      if (-not $had) {
 2116        $fa = @('dispatch', '--id', [string]$D.id, '--task', [string]$Rec.key, '--status', [string]$fields.status, '--finished-at', (Get-HarnessDbText $fields.finishedAt))
 2117        $ec = ''
 2118        if ($null -ne $fields['exitCode']) { $ec = [string]$fields['exitCode'] }
 2119        if ($ec -ne '') { $fa += @('--exit-code', $ec) }
 2120        if (Invoke-HarnessDb $fa) {
 2121          Write-HarnessEvent 'dispatch-finished' ([string]$Rec.key) (@{ dispatch = [string]$D.id; status = [string]$fields.status; exitCode = $ec }) $Rec | Out-Null
 2122        }
 2123      }
 2124    }
 2125    return $fields
 2126  }
 2127  
 2128  # ---------------------------------------------------------------- git / merge
 2129  
 2130  function Assert-WorktreeFresh($Rec) {
 2131    if (-not (Test-Path -LiteralPath $Rec.path)) {

--- around line 2693 ---
 2683      if ($cm.at) { $f0.lastCommitAt = $cm.at }
 2684      if ($cm.sha) { $f0.lastCommitSha = $cm.sha }
 2685      if ($f0.Count -gt 0) { Update-Record $rec.key $f0; $freshRec = (Get-State).tasks.PSObject.Properties[$rec.key].Value }
 2686      Write-HarnessTask $freshRec | Out-Null
 2687    }
 2688    $da = @('dispatch', '--id', [string]$disp.id, '--task', [string]$rec.key, '--role', 'work', '--status', 'running')
 2689    if ($disp.agent) { $da += @('--agent', [string]$disp.agent) }
 2690    if ($disp.runtime) { $da += @('--runtime', [string]$disp.runtime) }
 2691    if ($disp.model) { $da += @('--model', [string]$disp.model) }
 2692    if ($disp.startedAt) { $da += @('--started-at', (Get-HarnessDbText $disp.startedAt)) }
 2693    if (Invoke-HarnessDb $da $freshRec) {
 2694      Write-HarnessEvent 'dispatch-started' ([string]$rec.key) (@{ dispatch = [string]$disp.id; agent = [string]$Agent; runtime = [string]$Runtime }) $freshRec | Out-Null
 2695    }
 2696    if ($marked) {
 2697      $rows = @($marked)
 2698      foreach ($r in @((Get-Field $marked 'rolledUp' @()))) { if ($r) { $rows += $r } }
 2699      Write-HarnessSpecItem $marked.spec $rows ([string]$rec.key) $freshRec | Out-Null
 2700    }
 2701    Write-Json (@{
 2702        task = $rec.task; key = $rec.key; terminal = $disp.terminal; agent = $Agent; runtime = $Runtime; marked = $marked
 2703        mode = $modeName; modeSource = $resolved.source
 2704        dispatchId = $disp.id; orcaDispatchId = $(if ($orcaDispatchId) { $orcaDispatchId } else { (Get-Field $disp 'orcaDispatchId' $null) })

--- around line 2861 ---
 2851    $gateInfo = [pscustomobject]@{ kind = $Kind; range = $gb.range; base = [string]$rec.base; baseCommit = $gb.baseCommit; head = $gb.head; scope = $scopeText; agent = $gateAgent; runtime = $gateRuntime }
 2852    $disp | Add-Member -NotePropertyName gate -NotePropertyValue $gateInfo
 2853    Add-DispatchToRecord $rec.key $disp
 2854    # R1.2: a gate's own dispatch gets the same running row a work dispatch does, so the
 2855    # dashboard can see the review in progress and its finish lands in Sync-DispatchResult.
 2856    $gda = @('dispatch', '--id', [string]$disp.id, '--task', [string]$rec.key, '--role', ('gate:' + [string]$Kind), '--status', 'running')
 2857    if ($gateAgent) { $gda += @('--agent', [string]$gateAgent) }
 2858    if ($gateRuntime) { $gda += @('--runtime', [string]$gateRuntime) }
 2859    if ($gateModel) { $gda += @('--model', [string]$gateModel) }
 2860    if ($disp.startedAt) { $gda += @('--started-at', (Get-HarnessDbText $disp.startedAt)) }
 2861    Invoke-HarnessDb $gda $rec | Out-Null
 2862    $w = Wait-Dispatch $rec $disp '' $TimeoutMs $StableSeconds $true 400
 2863    $text = $w.text
 2864    $gv = Get-VerdictFromText $text
 2865    $scopeOut = Get-DeepScopeText $text
 2866    $outStatus = $w.status
 2867    $closed = $false
 2868    if ($w.status -eq 'exited' -or $w.status -eq 'crashed' -or $gv) {
 2869      $liveObj = [pscustomobject]@{ status = $w.status; exitCode = $w.exitCode }
 2870      if ($w.status -eq 'running') { $liveObj.status = 'exited' }
 2871      Sync-DispatchResult $rec $disp $liveObj $text | Out-Null
 2872      $closed = Close-TerminalSafe ([string]$disp.terminal)

--- around line 2888 ---
 2878      $outStatus = 'verdict'
 2879      # R1.4: the verdict is the one row the state file keeps as `lastGate` only; the dashboard
 2880      # needs every round, including the rejected ones.
 2881      $gid = 'g-' + [string]$disp.id
 2882      $ga = @('gate', '--id', $gid, '--task', [string]$rec.key, '--kind', [string]$Kind, '--verdict', [string]$gv)
 2883      if ($gateModel) { $ga += @('--model', [string]$gateModel) }
 2884      if ($disp.startedAt) { $ga += @('--started-at', (Get-HarnessDbText $disp.startedAt)) }
 2885      if ($savedGate -and $savedGate.at) { $ga += @('--finished-at', (Get-HarnessDbText $savedGate.at)) }
 2886      $gc = Get-Field $disp 'credits' $null
 2887      if ($null -ne $gc -and [string]$gc -ne '') { $ga += @('--credits', [string]$gc) }
 2888      if (Invoke-HarnessDb $ga) {
 2889        Write-HarnessEvent 'gate-verdict' ([string]$rec.key) (@{ gate = $gid; kind = [string]$Kind; verdict = [string]$gv }) $rec | Out-Null
 2890      }
 2891    }
 2892    $out = [ordered]@{
 2893      ok = [bool]$gv
 2894      task = $rec.task; key = $rec.key; kind = $Kind
 2895      status = $outStatus; verdict = $gv; approvedAt = $(if ($gv -eq 'APPROVED' -and $savedGate) { $savedGate.at } else { $null })
 2896      dispatchId = $disp.id; terminal = $disp.terminal; terminalClosed = $closed
 2897      range = $gb.range; baseCommit = $gb.baseCommit; headAtReview = $gb.head
 2898      deepScopePresent = [bool]$scopeOut; deepScope = $scopeOut
 2899      exitCode = $w.exitCode; agentProfile = $disp.agentProfile; effort = $gateEffort
