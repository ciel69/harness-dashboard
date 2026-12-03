# Gate record - `hvm-t15` (routine, overridden)

- **Task:** `harness-in-vm` task 15 - `scripts/stack-accept.py` and mode parity.
- **Head:** `ad8fb58236b5` (base `24f9acd`). Merged as `ef4be4b`.
- **Routine gate:** two rounds, the second ending `CHANGES REQUESTED` with **every numbered finding
  labelled non-blocker by the gate itself** (4-9), and one substantive point in its summary: the
  `agents.presence` block does not publish `confirmed`/`ageSeconds`, so step 4 cannot assert the
  field - a **spec gap**, not a defect of this task.
- **Verdict on record: APPROVED by conductor override**, under the standing order.

## Conductor's verification

- `py -3 tests/test_stack_accept.py` -> OK (35 tests, stub-driven, the four negatives included).
- `--probe-ingest` -> exit 0: `401, 409, 413 and 202+dispatchKnown:false all held` (one bare
  `serve.py` process, its own store).
- `--probe-dead-prometheus` -> exit 0: `query 502, /health 200`.
- Bare run, nothing up -> exit **2**: `4 ok, 0 failed, 3 not checked` with explicit SKIP lines (no
  token, no built `dist/`, the stack is not up) - and step 5 really proved `revision` moved on
  `os.replace`.
- No container lifecycle action anywhere; the token is never printed.

## Debt this record carries (for the architect)

`tasks.md:140` step 4 expects the `agents.presence` block to answer `confirmed: true` within 5 s,
but the collector does not publish `confirmed`/`ageSeconds`. Task 15's file list does not include
`harness/app/blocks/collectors/presence.py`, so the gap is a spec problem: either the block grows the
fields in a task that owns them, or step 4 is rewritten to read the reader half (`terminals.rows()`).
The script already reports which path it used instead of passing silently.
