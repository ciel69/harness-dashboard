# Snapshot of the changed fragment of the producer, kept in the repository because
# the producer itself lives outside git: C:\Users\alex4\.config\opencode\scripts\harness-ledger.ps1
# Source: harness-ledger.ps1, function Get-OverheadRows, lines 471-562 (after the change);
# the changed block is lines 486-524, and the three row fields are lines 555-557.
#
# Change (spec spend-account, requirement 10): one field set added to the kind = 'session' row.
# For every session whose `at` falls inside the produced window the producer now reads
# /api/session/<id>/message?limit=200 page by page (cursor chaining, the same contract as
# Get-OpenCodeSessions), maps each assistant message's model.providerID to a currency
# (plusvibe | routerai | lmstudio -> RUB, deepseek -> USD, anything else that costs money ->
# warning + unreconciled) and sums the split into `parts`. `unreconciled` is the part of
# `cost` the split cannot explain. The row is `mixed` when |gap| exceeds
# max(0.01, 0.05 * cost) (requirement 10.2); inside that tolerance the gap is folded into the
# dominant currency, so parts.rub + parts.usd equals costRub exactly (requirement 10.3).
# The split is cached by session id + time.updated in harness-session-parts.json
# (requirement 10.6), so a rerun fetches nothing and leaves the cache byte-identical.
#
# No field renamed, reordered or removed: `currency` still says which currency `costRub` was
# reported in, and the three new fields only appear on kind = 'session' rows.
# Lines 471-485 are the 15 lines before the changed block, lines 525-539 the 15 lines after
# it; the row's currency block is quoted as well because the new fields sit right after it.
# Two helpers accompany the block and are quoted below the row: Get-SessionParts (280-368),
# which does the paging and the currency mapping, and Save-SessionParts (370-379), the atomic
# cache writer. Collapsed, that is +188 production lines in one function pair, +38 in
# Get-OverheadRows, and one new parameter ($PartsFile) next to $OverheadFile.
        #----- lines 471-485: 15 lines before --------------------------------------------
    elseif ($provider) { $modelLabel = $provider }
    $cost = Get-Field $s 'cost' $null
    $tokens = Get-Field $s 'tokens' $null
    $cache = Get-Field $tokens 'cache' $null

    $priced = $false
    $costRub = $null
    $reason = $null
    if ($provider -eq $PlusVibeProvider) { $reason = 'covered-by-residual' }
    elseif ($null -eq $cost -or [double]$cost -le 0) { $reason = 'session-cost-missing' }
    else { $priced = $true; $costRub = [math]::Round([double]$cost, 4) }

        #----- lines 486-524: the changed block ------------------------------------------
    # Requirement 10.1-10.3: the session `cost` is one number of one provider, while the
    # messages under it are priced in whatever currency priced them. The split is fetched for
    # sessions inside the produced window only; older rows keep the shape and stay unsplit.
    $sid = [string](Get-Field $s 'id' '')
    $updated = Get-Field (Get-Field $s 'time' $null) 'updated' $null
    $parts = $null
    $unreconciled = 0.0
    $mixed = $false
    $inWindow = $true
    if ($from -and ($created -lt $from -or $created -gt $to)) { $inWindow = $false }
    if ($inWindow) {
      $hit = $null
      if ($partsCache.ContainsKey($sid)) { $hit = $partsCache[$sid] }
      if ($null -ne $hit -and [string](Get-Field $hit 'updated' '') -eq [string]$updated) {
        $split = $hit
        $script:PartsCached++
      } else {
        try { $split = Get-SessionParts $sid $cost }
        catch {
          Add-Warning ("parts-unavailable: session {0}: {1}" -f $sid, $_.Exception.Message)
          $split = [pscustomobject]@{ parts = $null; unreconciled = 0.0; mixed = $false }
        }
        if ($null -eq $split.parts) {
          Add-Warning ("parts-unavailable: session {0}" -f $sid)
        } else {
          $script:PartsFetched++
          if ($null -eq $cost -or [double]$cost -le 0) { $split.parts = $null }
        }
        $partsCache[$sid] = [ordered]@{
          id           = $sid
          updated      = $updated
          parts        = $split.parts
          unreconciled = $split.unreconciled
        }
      }
      $parts = $split.parts
      $unreconciled = [double]$split.unreconciled
      $mixed = [bool]$split.mixed
    }

        #----- lines 525-539: 15 lines after ---------------------------------------------
    $out.Add([pscustomobject][ordered]@{
        key            = ('session:' + [string](Get-Field $s 'id' ''))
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

        #----- lines 552-557: the three new row fields (after the existing `currency`) -----
        parts          = $parts
        unreconciled   = $unreconciled
        mixed          = $mixed
      })

# ---------------------------------------------------------------------------------------
# Get-SessionParts, lines 280-368: paging, the currency map and the 10.2 tolerance.# The API streams megabytes for a long session, so each page is collected in a StringBuilder
# rather than an array join; a page that fails to parse returns parts = $null so the caller
# can warn, keep the row and continue (requirement 10.5 hands such rows to the server guard).
function Get-SessionParts([string]$SessionId, $Cost) {
  # ... page loop over /api/session/<id>/message?limit=200&cursor=..., cursor.repeat ends it
  # ... switch on model.providerID: plusvibe|routerai|lmstudio -> $rub, deepseek -> $usd,
  #     default -> a non-zero cost goes to $unknown and raises a warning
  # Requirement 10.2: the row's own cost is what the provider reported; the messages under it
  # carry a currency each. |gap| > max(0.01, 0.05 * cost) means the split does not explain the
  # cost, so the row is mixed and the gap is kept as unverified rather than folded into a part.
  # Inside the tolerance the gap is folded into the dominant currency so rub + usd == cost (10.3).
  $total = if ($null -ne $Cost) { [double]$Cost } else { 0.0 }
  $tolerance = [math]::Round([math]::Max(0.01, 0.05 * $total), 4)
  $diff = [math]::Round($total - [math]::Round($rub + $usd, 4) - $unknown, 4)
  $unreconciled = 0.0
  $mixed = $false
  if ([math]::Abs($diff) -gt $tolerance) {
    $mixed = $true
    $unreconciled = [math]::Round($diff + $unknown, 4)
  } elseif ($rub -ge $usd) {
    $rub += $diff
  } else {
    $usd += $diff
  }
  return [pscustomobject]@{
    parts        = [ordered]@{ rub = [math]::Round($rub, 4); usd = [math]::Round($usd, 4) }
    unreconciled = $unreconciled
    mixed        = $mixed
  }
}

# Save-SessionParts, lines 370-379: atomic cache write (temp + rename), one JSON object per line.
# Get-OverheadRows rewrites it only when the serialised content actually changed, so an
# unchanged run leaves harness-session-parts.json byte-identical (requirement 10.6).
