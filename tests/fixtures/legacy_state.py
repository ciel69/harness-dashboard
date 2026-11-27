"""The frozen pre-block document, and the fold its comparison travels with.

`golden/legacy-state.json` is the `/api/state` document exactly as
`harness.app.payload.build_payload` printed it on `tests/fixtures/state-dir`
with `NOW = 2026-11-20T12:00:00Z`, before that module was deleted
(live-dashboard 18). It is a **fixture, not generated output**: the parity
owners of the block collectors (`tests/test_blocks_*.py`) compare every path a
block carries against it, so the blocks keep proving they reproduce the retired
document on the paths they own.

It is stored with this checkout's root folded to `<ROOT>` and compared through
`portable()`, so the fixture means the same thing in every clone: a path's
directory is the fixture's business, its file name is not - only the prefix is
folded, unlike the golden's whole-path fold, so a `sources.ledger` that named
the wrong file still fails.

The document was built on the **committed** fixture, where `orca-orch.json`
still carries the `<FIXTURE>` placeholder, so it records `repo-missing` and no
resolved repository - the state the parity tests build on.
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
MARK = "<ROOT>"
DOCUMENT = os.path.join(HERE, "golden", "legacy-state.json")


def _forms(root):
    """The ways `root` is spelled inside a JSON document, longest first."""
    root = str(root)
    return tuple(sorted({root, root.replace("\\", "/"), json.dumps(root)[1:-1]},
                        key=len, reverse=True))


def portable(value, root=ROOT):
    """`value` with `root` (this checkout) folded to `<ROOT>`, JSON round-tripped.

    Every field is serialized and re-parsed, so the round trip also turns a
    tuple into a list - both sides of a comparison go through this one function.
    """
    text = json.dumps(value, sort_keys=True, default=str)
    for form in _forms(root):
        text = text.replace(form, MARK)
    return json.loads(text)


def load():
    """The frozen document, root-folded (the file already stores `<ROOT>`)."""
    with open(DOCUMENT, "rb") as handle:
        return json.loads(handle.read().decode("utf-8"))
