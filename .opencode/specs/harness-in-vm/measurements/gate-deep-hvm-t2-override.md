# Gate record — `hvm-t2` deep gate, conductor override (03.12.2026)

- **Task:** `harness-in-vm` task 2 — `sqlite_snapshot` and its four readers.
- **Head at close:** `d83e7da90855` (base `feature/harness-in-vm` `5dab993`).
- **Kind:** deep (storage read-consistency), routine gate skipped on purpose.
- **Verdict on record:** **APPROVED by conductor override**, not by a gate. Recorded here because a
  verdict that lives only in a chat cannot be audited (rule: «A gate verdict must survive the chat»).

## What happened

1. **Kiro `claude-sonnet-4.5`** — `ServerConnectionResetError` on every attempt. Diagnosed later the
   same day: the installed `kiro` 1.4.178 CLI has no non-interactive mode, so `-Runtime kiro` cannot
   produce a verdict. Not a transient fault; the route is retired for gates.
2. **PlusVibe `plusvibe/claude-sonnet-5.5`** — the first narrowed deep pass *did* answer:
   `CHANGES REQUESTED`, four blockers, all fixed in `d83e7da`:
   - a bad `HARNESS_SQLITE_MODE` escaped as `ValueError` through `sessions.py`/`transcript.py`;
   - the `.partial` copy had a fixed name and one process-wide lock;
   - the `(mtime_ns, size)` stamp could not see a change on a coarse VM filesystem;
   - `hermes_usage.py` kept its own `sqlite3.connect(..., mode=ro)`.
3. The re-gate of the fix had **no verdict from either route**: Kiro as above, and PlusVibe answered
   `Budget has been exceeded! Key=lane-pv-deep` (1.4549 against a 1.4450 ceiling) — a hard stop, not a
   transient error.

## Evidence the conductor checked itself before overriding

- `_resolve_mode`: an explicit bad mode still raises `ValueError`; a bad `MODE_ENV` raises
  `sqlite3.OperationalError`, which the readers already catch and degrade — verified in the source.
- `_copy` writes through `mkstemp(..., suffix=".partial", dir=…)` + `_inside_snapshot(partial)` +
  `os.replace`, with removal in `finally`.
- `_stamp` returns `(st_mtime_ns, st_size, st_ino, st_ctime_ns)`.
- `_inside_snapshot` resolves `realpath` on both the candidate and `snapshot_dir()`.
- `hermes_usage.open_db` opens through `open_readonly`; `rg "sqlite3.connect" harness/sources/`
  leaves only `sqlite_snapshot.py:128` and the known gap `session_rows.py:273` (see below).
- Acceptance re-run: `tests/test_sqlite_snapshot.py` → 13 tests OK; with `test_readonly`,
  `test_layering`, `test_state_parity` → 50 passed / 8 subtests; the contract subset
  (`-k "snapshot or readonly or layering or state_parity or sessions or transcript or journal or hermes"`)
  → 194 passed; `serve.py --selftest` → `SELFTEST ok`; `immutable` grep → exit 1.

## Debt this record carries

`harness/sources/session_rows.py:273` opens the opencode store with its own
`sqlite3.connect("file:…?mode=ro")`. The spec's task-2 file list counted only the two places in
`sessions.py`, so this fourth read path is outside the task — and in the container it is exactly the
cross-boundary WAL read the spec exists to prevent. It is a spec gap to append as a task at converge.
