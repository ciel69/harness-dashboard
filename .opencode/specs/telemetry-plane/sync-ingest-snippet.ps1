# `harness-sync.ps1`: the ingest call (telemetry-plane task 5)

The timer is a host script outside this repository, so the change it needs is recorded here as a
fragment. Two insertions in `C:\Users\alex4\.config\opencode\scripts\harness-sync.ps1`.

## 1. A repo path, because the ingest CLI belongs to the dashboard

```powershell
    [string]$RepoDir = 'E:\my-projects\harness-dashboard',
```

The script's own folder holds the producer and the launcher; the ingest pass lives in the
repository next to the code it drives.

## 2. One line next to the producer, inside the existing `try`

```powershell
    # telemetry-plane task 5: one ingest pass per tick, after the producer has written the
    # dispatches it knows about. The pass is bounded by its own cursor, is idempotent, and
    # swallows every failure into a summary - a timer that dies here stops the plane silently,
    # so a failure is a line in the log and the next tick tries again.
    $ingest = Join-Path $RepoDir 'scripts\harness-ingest.py'
    if (Test-Path $ingest) {
        try {
            $ing = & py -3 $ingest 2>&1 | Out-String
            $iflat = ($ing.Trim() -replace '\s+', ' ')
            if ($iflat.Length -gt 300) { $iflat = $iflat.Substring($iflat.Length - 300) }
            Add-Content -Path $log -Value ("[{0}] ingest {1}" -f $stamp, $iflat) -Encoding UTF8
        } catch {
            Add-Content -Path $log -Value ("[{0}] ingest-failed {1}" -f $stamp, $_.Exception.Message) -Encoding UTF8
        }
    }
```

## Why it looks like this

- **After the producer, inside the same `try` and under the same lock.** The pass reads the store
  and writes the same database the producer just wrote; ordering them any other way means two
  writers on one file.
- **`Test-Path` guard.** The CLI arrives with task 5; a checkout that predates it must not make the
  timer log a failure every fifteen minutes.
- **A failure is a log line, not an exception.** `harness-ingest.py` already returns exit 0 with
  the reason inside its JSON summary - a non-zero exit on a timer is how a plane stops silently.
- **No `--db` / `--state-dir` flags.** The CLI resolves both the way the rest of the producer does,
  so the timer and a manual run hit the same file.
