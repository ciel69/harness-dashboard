# Questions — harness-in-vm task 10 (`hvm-t10`)

State: the contract is implemented and committed as `45e84b0` — exactly the three files the brief
names. `py -3 tests/test_terminals_presence.py`, `tests/test_layering.py`, `tests/test_readonly.py`,
`tests/test_reconcile.py` and the negative case are green (`exit 0`). Acceptance 5 is blocked by Q1 and
acceptance 2 by Q2; nothing else is open.

1. Q1 — "Files (exactly these)" and acceptance 5 contradict each other: deleting `titles_of` (required by `tasks.md:100`) fails `tests/test_dispatch_reconcile.py::TerminalPayloadTests` (1 failed + 8 subtest failures, `AttributeError: module 'harness.journal_writer.terminals' has no attribute 'titles_of'`), and that file is run by the `-k "...dispatch..."` selection but is not in the list. Blocks because it is impossible to both delete the function and keep its owner tests green without editing an unlisted file, and editing another spec's owner test with no spec line is out of scope. — Recommend: allow a minimal edit to `tests/test_dispatch_reconcile.py`: delete `TerminalPayloadTests` and the then-unused `_payload` helper, and drop `TerminalTests.test_live_terminal_titles_is_unverifiable_without_orca` (it now passes only because it reads the host journal, so it proves nothing); leave every other case in that file untouched. Alternative if the file list is the hard line: keep `titles_of` as a pure parser — but `tasks.md:100` names it for removal and the task title says "not a caller of orca".
2. Q2 — acceptance 2, `rg -n "subprocess|orca terminal" harness` → exit 1, cannot pass on this tree: `harness/app/jobs.py:29` imports `subprocess`, `harness/sources/external/ccusage.py:32` runs it (the same task keeps those two as the only allowed spawners, `tasks.md:100`), and untouched docstrings name both strings (`backfill.py:16,664,685,780`, `ingest_target.py:18`, `app/blocks/reads.py:10,62`). Blocks because the literal command can never exit 1 without breaking the process runner and rewriting files outside this task. — Recommend: scope the check to the changed module: `rg -n "subprocess|orca terminal" harness/journal_writer/terminals.py` exits 1 (verified: the new module names neither).

Evidence for Q1 (pytest tail, run in this worktree):

    SUBFAILED(payload=...) tests/test_dispatch_reconcile.py::TerminalPayloadTests::test_any_other_shape_is_unverifiable  (8 subfails)
    FAILED tests/test_dispatch_reconcile.py::TerminalPayloadTests::test_titles_are_read_from_result_terminals
    9 failed, 255 passed, 1301 deselected, 11 subtests passed
