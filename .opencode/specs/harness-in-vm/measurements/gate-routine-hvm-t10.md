# Gate record - `hvm-t10` (routine, two rounds)

- **Task:** `harness-in-vm` task 10 - `terminals.py` becomes a presence reader.
- **Head at close:** `26a6252d6285` (base `fdaada8`). Merged as `6712912`.
- **Round 1:** `CHANGES REQUESTED` at `51ca267` - four blockers.
- **Round 2:** `APPROVED` at `26a6252` (routine, `opencode-go/deepseek-v4.1-flash`).

## Round 1's blockers and what happened to each

1. **`import sqlite3` in `journal_writer/terminals.py`** (violates R6.4, `requirements.md:127`) -
   fixed in `26a6252`: the module reads through the sources helper with an `except Exception`
   degrade. Re-measured: `rg '^import sqlite3|^from sqlite3|subprocess' harness/journal_writer/terminals.py`
   -> exit 1.
2. **`.orca/QUESTIONS.md` committed** while `.gitignore:4` ignores `.orca/` - fixed: not tracked
   any more; `git ls-files .orca` shows only the three files that predate this task.
3. **`tests/test_dispatch_reconcile.py` not in `tasks.md:99`** - conductor-authorised edit
   (a test for retired behaviour cannot outlive `titles_of`). **Spec debt for the architect.**
4. **`tasks.md:101`'s rg over all of `harness` cannot exit 1** - `app/jobs.py` and
   `sources/external/ccusage.py` are the two sanctioned spawners and docstrings name the words.
   The scoped check on the changed module is the meaningful one. **Spec debt for the architect.**

## Final verification (conductor)

- `tests/test_terminals_presence.py` -> 10 tests OK.
- `test_dispatch_reconcile` + `test_layering` + `test_readonly` + `test_reconcile` -> 82
  passed / 4 subtests.
- Enumerating subset -> 253 passed / 11 subtests.
- Behaviour: `None` for "unreadable" and for "no snapshot" (never `[]` from absence); `rows()`
  carries `dispatch_known` and `ageSeconds`; TTL honoured; `test_layering` no longer exempts the
  module for `subprocess`.
