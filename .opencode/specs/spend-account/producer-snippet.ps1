# Snapshot of the changed fragment of the producer, kept in the repository because
# the producer itself lives outside git: C:\Users\alex4\.config\opencode\scripts\harness-ledger.ps1
# Source: harness-ledger.ps1, function Get-OverheadRows, lines 356-394 (after the change);
# the changed block is lines 371-379.
# Change: exactly one field added to the kind = 'session' row -- `currency`, mapped from the
# `$provider` value the row already carries (plusvibe/routerai/lmstudio -> RUB,
# deepseek -> USD, any other provider -> $null). No field renamed, reordered or removed;
# `costRub` keeps its meaning: as the provider reported it. The kind = 'kiro' row is unchanged.
# Lines 356-370 are the 15 lines before the changed block, lines 380-394 the 15 lines after it.
        kind           = 'session'
        at             = $created.ToString('yyyy-MM-dd')
        repo           = (Get-RepoFromPath $dir)
        dir            = $dir
        agent          = [string](Get-Field $s 'agent' '')
        model          = $modelLabel
        provider       = $provider
        startedAt      = $created.ToString('yyyy-MM-ddTHH:mm:ssZ')
        title          = [string](Get-Field $s 'title' '')
        costRub        = $costRub
        priced         = $priced
        tokensIn       = (Get-Field $tokens 'input' $null)
        tokensOut      = (Get-Field $tokens 'output' $null)
        cacheRead      = (Get-Field $cache 'read' $null)
        unpricedReason = $reason
        # Currency of this row's money. costRub stays exactly as the provider reported it;
        # the currency travels next to it so the dashboard never guesses from a model name.
        currency       = switch ($provider) {
          'plusvibe' { 'RUB' }
          'routerai' { 'RUB' }
          'lmstudio' { 'RUB' }
          'deepseek' { 'USD' }
          default    { $null }
        }
      })
  }

  foreach ($k in $KiroSessions) {
    $owned = $false
    foreach ($p in $k.paths) { if ($worktrees.Contains((Normalize-Path $p))) { $owned = $true; break } }
    if ($owned) { continue }
    if (-not $k.createdAt) { continue }
    if ($null -eq $earliest -or $k.createdAt -lt $earliest) { $earliest = $k.createdAt }
    $sum = Get-KiroCredits $k.messages
    $credits = $null
    if ($null -ne $sum.credits -and $sum.credits -gt 0) { $credits = $sum.credits }
    $out.Add([pscustomobject][ordered]@{
        key            = ('kiro:' + $k.id)
        kind           = 'kiro'
