# `orca-orch.ps1`: the report tail (telemetry-plane task 9)

The launcher is a host script outside this repository, so the change it needs is recorded here as a
fragment. One insertion in `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1`, inside
`Sync-DispatchResult`.

## The insertion

`Sync-DispatchResult` already receives `$TermText` - the text the worker left in its terminal - at
the moment it observes the exit. That is the tail, so no change to the generated runner is needed:

```powershell
    # telemetry-plane task 9: the last 8 KB of what the worker printed. The claim parser
    # reads the METRICS block out of it, so the tail has to be captured here - the terminal
    # is gone by the time anything else looks. A tail that is cut may lose a block at its
    # start, which is why the parser reports a missing block rather than guessing.
    if ($TermText) {
      $tail = [string]$TermText
      if ($tail.Length -gt 8192) { $tail = $tail.Substring($tail.Length - 8192) }
      if ($tail.Trim().Length -gt 0) { $fields.reportTail = $tail }
    }
```

It sits in the same block that writes `status`, `exitCode` and `finishedAt`, so the tail is stored
exactly once, at the exit the caller observed - not by a later producer that may run after the
terminal was closed and the text lost.

## Why the tail and not the whole report

The record lives in `orca-orch.json`, which every command reads and rewrites. A 20 KB report per
dispatch would multiply that file's size by the number of dispatches in flight; 8 KB covers the
`METRICS:` block, which an agent writes last, and the parser treats its absence as a finding rather
than a failure. `orca-orch read` keeps its shape: `reportTail` is one more field, not a new section.
