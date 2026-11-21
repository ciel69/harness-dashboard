"""`views/volatile.py` - the paths a payload may carry but a golden may not.

One definition, three readers: `tests/test_state_parity.py` masks these paths
before it compares a dump with its golden, and the carrier's `build_state` masks
them before it hashes the payload into `revision`. A second copy of the list
would let the two disagree - a field the golden masks but the hash reads would
make a revision depend on the clock or on a file's mtime again, which is the
defect this module exists to prevent.

`VOLATILE` maps a JSON path to the reason that field must never reach the
golden. Two wildcards: `*` replaces every value of the object it names (the keys
stay, so a renamed block still shows in a diff), `[]` walks every element of the
list.

What a `revision` therefore describes is **the payload the client is served**,
with the moving fields masked: `journal.info.ledgerAt`/`orcaAt` and
`specsOnDisk.items[].mtime` are stamps a fresh checkout writes anew for the same
bytes, so a hash that read them named the machine instead of the data. The
fields that stay - `summary.generatedAt` among them - are the payload's own
content, and a rebuild under a different clock is a different payload.

Read-only by construction: this module opens no file and holds no state beyond
the two tables. It imports `copy` from the standard library and nothing from the
package, so it sits in `views/` without reaching for `harness.sources`
(requirement 2.7).
"""
from __future__ import annotations

import copy

# JSON path -> why it must never reach the golden.
VOLATILE = {
    "generatedAt": "wall clock of the request",
    "summary.build.*": "block describes dist/: presence, source mtimes, manifest builtAt",
    "summary.freshness.*": "block derived from state-file mtimes",
    "summary.specsOnDisk.items[].mtime": "file mtime in this checkout",
    "summary.specsOnDisk.items[].stale": "that mtime against 'today'",
    "summary.specsOnDisk.stale": "count of the same",
    # W4b: the journal's own lag against the wall clock, to the tenth of a
    # second. It is the same moving value as `generatedAt` - two requests a
    # fiftieth of a second apart disagree on it - and left unmasked it made the
    # `revision` - and with it the `ETag` - flap on every request, so no client
    # could ever be told "you already have this". W3b caught the golden flap
    # here first; the revision reads the same mask.
    "summary.sync.lagSeconds": "now minus the journal's last write, to 0.1 s",
    "orcaSpaces": "reads the machine's orca-orch.json, not a file of the fixture",
    "evalTasks": "reads the harness-lab tasks.json, not a file of the fixture",
}

# The one string every masked path becomes.
PLACEHOLDER = "<volatile>"


def parse_path(spec):
    """`a.b[].c` -> key a, key b, element, key c: the element follows its key."""
    steps = []
    for part in spec.split("."):
        elements = part.count("[]")
        steps.append(("key", part.replace("[]", "")))
        steps.extend([("element", None)] * elements)
    return steps


def _replace(node, steps, count):
    """Walk `steps` into `node`, replacing whatever the path reaches."""
    if not steps:
        count.append(1)
        return
    kind, name = steps[0]
    rest = steps[1:]
    if kind == "element":
        if isinstance(node, list):
            for item in node:
                _replace(item, rest, count)
        return
    if not isinstance(node, dict):
        return
    if name == "*":
        # `summary.build.*` names the keys *inside* `summary.build`, so the
        # wildcard replaces the values of `node` itself: every one moves and
        # the keys stay, so a renamed block still shows in the diff.
        for key in list(node):
            node[key] = PLACEHOLDER
            count.append(1)
        return
    if name not in node:
        return
    if not rest:
        node[name] = PLACEHOLDER
        count.append(1)
        return
    _replace(node[name], rest, count)


def replace_path(state, steps):
    """Replace every node `steps` reaches; return how many were replaced."""
    count = []
    _replace(state, steps, count)
    return len(count)


def normalize(state):
    """Deep copy of `state` with every `VOLATILE` entry replaced by `PLACEHOLDER`.

    A copy, never the argument: the golden comparison must not mutate the
    payload it was handed, and the hash is taken over the copy.
    """
    copy_state = copy.deepcopy(state)
    for spec in VOLATILE:
        replace_path(copy_state, parse_path(spec))
    return copy_state


def replaced_counts(state):
    """{spec: how many nodes that spec replaced} - every count must be non-zero.

    A path that replaces nothing is a mask that has drifted out of the payload:
    the field was renamed and is now silently compared with the golden.
    """
    return {spec: replace_path(copy.deepcopy(state), parse_path(spec))
            for spec in VOLATILE}


# The name `build_state` hashes over. It is the same function as `normalize` -
# one implementation, two call sites - and the alias says which contract each
# call site is holding: the golden comparison masks a dump, the revision masks
# the payload before it hashes it.
normalize_volatile = normalize
