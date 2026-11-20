"""The parity gate's golden data: a harness state directory and one repository.

The state directory is a small, hand-written harness: a ledger, rules, one
review, evals, overhead rows, the provider's account line and a price file,
plus the orchestrator's journal in `harness.db`. It is deliberately imperfect
(an unpriced row, a negative residual, an unreadable spec) so the golden
exercises the warnings as well as the numbers.

Two files cannot carry an absolute path in a committed tree:

* `orca-orch.json` keeps `<FIXTURE>/repos/demo-showcase`; `stamp_fixture.py`
  rewrites it in memory for the run that needs a real directory.
* the golden payload folds this checkout's fixture root to `<FIXTURE>`
  (`test_state_parity.folded`), so it compares equal on any machine.

`refresh_golden.py` rewrites the two golden files from the current code; run it
only when a change to the payload is intended, and review the diff.
"""
