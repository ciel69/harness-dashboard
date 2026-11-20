"""Regenerate the parity golden files (W0b).

    py -3 tests/fixtures/refresh_golden.py

Both files come from the same code the test runs, so a refresh is never a hand
edit: `state.json` is the normalized payload, `selftest.txt` is the `--selftest`
output with the fixture path folded to `<FIXTURE>` plus a `# exit: <code>` line.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import test_state_parity as parity  # noqa: E402


def main():
    if not os.path.isdir(parity.GOLDEN_DIR):
        os.makedirs(parity.GOLDEN_DIR)
    state = parity.normalize(parity.dump_state())
    with open(parity.GOLDEN_STATE, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(state, sort_keys=True, ensure_ascii=False, indent=2) + "\n")
    text, code = parity.selftest_run()
    with open(parity.GOLDEN_SELFTEST, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text.rstrip("\n") + "\n# exit: %d\n" % code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
