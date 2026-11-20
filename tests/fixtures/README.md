"""The parity gate's golden data: a harness state directory and one repository.

The state directory is a small, hand-written harness: a ledger, rules, one
review, evals, overhead rows, the provider's account line and a price file,
plus the orchestrator's journal in `harness.db`. It is deliberately imperfect
(an unpriced row, a negative residual, an unreadable spec) so the golden
exercises the warnings as well as the numbers.

Two files cannot carry an absolute path in a committed tree:

* `orca-orch.json` keeps `<FIXTURE>/repos/demo-showcase`; `stamp_fixture.py`
  rewrites it for the run that needs a real directory.
* the golden payload folds this checkout's fixture root to `<FIXTURE>`
  (`test_state_parity.folded`), so it compares equal on any machine.

## The two tests see the fixture in different states, on purpose

* `test_dump_matches_golden` (and `test_two_dumps_are_json_identical`) runs
  inside `stamped_fixture()`, so `orca-orch.json` carries this checkout's
  absolute repo path: `repo_root` resolves, the demo repository exists, and
  `summary.specsOnDisk` lists its 2 specs. The payload is the real one a board
  would render, and it is the goldens in `golden/state.json` that record it.
* `test_selftest_matches_golden` runs against the fixture exactly as committed,
  with the placeholder still in place: `repo_root` resolves nowhere, so
  `--selftest` prints `repo-missing:demo-showcase` and finds no specs, and
  `golden/selftest.txt` records that state.

The asymmetry is deliberate. The selftest golden must survive a clone on any
machine, so it may only describe a state that needs no local directory; baking
a stamped run into it would freeze one machine's directory listing into a file
meant for every checkout. The dump golden, by contrast, is the board's real
payload, and the fixture's demo repo is the only way to reach the `specsOnDisk`
branch at all - so it is captured stamped, with the path itself folded out.

A run leaves the working tree byte-for-byte as it found it:
`stamped_fixture()` reads `orca-orch.json` before stamping and writes those
exact bytes back in its `finally`, because the round trip through
`json.dump` would otherwise change line endings and leave a tracked file
modified after every run.

`refresh_golden.py` rewrites the two golden files from the current code; run it
only when a change to the payload is intended, and review the diff.
"""
