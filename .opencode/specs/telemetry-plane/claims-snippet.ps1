# `orca-orch.ps1`: the `METRICS:` claim in the dispatch record (telemetry-plane task 9)

The launcher is a host script outside this repository, so the change it needs is recorded here as a
fragment. The Python half - the parser and the comparison - lives in `harness/telemetry/claims.py`
and is owned by `tests/test_claims.py`; this file only says how the launcher calls it.

## What the launcher already does

`Sync-DispatchResult` (`orca-orch.ps1`, ~line 2126) already saves the tail:

```powershell
    if ($TermText) {
      $tail = [string]$TermText
      if ($tail.Length -gt 8192) { $tail = $tail.Substring($tail.Length - 8192) }
      if ($tail.Trim().Length -gt 0) { $fields.reportTail = $tail }
    }
```

That cut is from the **end**, which is what the parser expects: a block at the very start of the
window may lose its `METRICS:` prefix, and `claims.parse_claim` then reports a missing block instead
of guessing a claim out of the stump.

## 1. Parse the tail into the record, one insertion after the tail is saved

```powershell
    # telemetry-plane T9: the claim the worker made, parsed from the tail that was just saved.
    # The parser never throws: a tail with no block answers every expected key in `missing`.
    if ($fields.reportTail) {
      try {
        $claimsPy = 'C:\Users\alex4\orca\workspaces\harness-dashboard\harness\telemetry\claims.py'
        $claimJson = $fields.reportTail | & py -3 $claimsPy --stdin 2>$null
        if ($LASTEXITCODE -eq 0 -and $claimJson) { $fields.claim = ($claimJson | ConvertFrom-Json) }
      } catch {
        Add-Warning ("claim not parsed for '{0}': {1}" -f (Get-Field $D 'id' ''), $_.Exception.Message)
      }
    }
```

`claims.py` is run as `py -3 claims.py --stdin` only when the dashboard checkout is present; a
default `python` is not assumed, because this machine's PATH has none. When the parse fails the
dispatch keeps its `reportTail` and simply has no `claim` - the dashboards then show "not claimed"
rather than a lie.

## 2. `claim_missing` at close, honouring `report: false`

The KPI contract (`harness-agents.jsonl`) carries `"report": true|false` per agent. An agent with
`report: false` is **not** expected to make a claim, so the close must not record `claim_missing`
for it - the absence is the design, not a defect:

```powershell
  # telemetry-plane T9: a claim the agent was expected to make and did not.
  $agentReport = Get-AgentReportSetting $AgentName      # true when the agent is absent from the file
  if ($agentReport -and -not (Get-Field $D 'claim' $null)) {
    Set-Field $D 'claimMissing' $true
  }
```

## Result shape on the dispatch record

```json
{"reportTail": "…", "claim": {"capability": "claimed",
  "values": {"files_changed": 4, "tests_passed": 12, "tests_failed": 0},
  "missing": [], "malformed": ["duration=38m: unit or padding"]},
 "claimMissing": false}
```

`orca-orch read` does not change shape: the new fields are inside the dispatch record it already
prints, and a record without them (historically, or an agent with `report: false`) prints exactly as
before.

## 3. `claim_accuracy` is a dashboard join, not a launcher write

The launcher records *what was claimed*; the plane records *what it measured*. The comparison is
therefore computed on read, by the KPI screen (task 10) and the sessions drill-down (task 15),
through `claims.accuracy(claim, observation)`, where `observation` is built from the dispatch's own
committed diff and test run:

* `files_changed` - the number of paths in the dispatch's diff against its base;
* `tests_passed` / `tests_failed` - what the dispatch's test run recorded, when it recorded
  anything. A run that recorded nothing leaves the key out of `observation`, and
  `claims.accuracy` answers `match: null` for it: no observation is not a mismatch.

The summary counts only compared keys: `{"compared": n, "matched": n, "mismatched": n}`.
