"""`views/volatile.py` - the paths a payload may carry but a golden may not.

One definition behind every reader: `tests/test_state_parity.py` masks these
paths before it compares a dump with its golden, and `build_state` masks them
before it hashes the payload into `revision`. A second copy of the list would let
the two disagree - a field the golden masks but the hash reads would make a
revision depend on the clock or on a file's mtime again, which is the defect this
module exists to prevent.

There are two lists because the **hash** masks more than the golden may: a field
the golden pins (it is frozen by `--now`) can still be derived from the wall
clock on a live server, and `HASH_MASKS` names those. `mask_for_hash` is the one
function that applies both, in that order.

`HASH_MASKS` is built from two spelled-out groups, and the split is what lets the
handler answer "may this answer be given an `ETag` at all": a **clock label** is a
field derived from the request clock inside a block that is state (the weak tag
stays honest), while a **live tail** (`LIVE_TAIL`) is a block that is nothing but
counters over files being appended to right now, so no validator can describe it.
Every mask therefore has to be classified by whoever adds it - there is no third
kind to fall into by accident.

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
the three tables. It imports `copy` from the standard library and nothing from the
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
    "orcaSpaces": "reads the machine's orca-orch.json, not a file of the fixture",
    "evalTasks": "reads the harness-lab tasks.json, not a file of the fixture",
}

# The one string every masked path becomes.
PLACEHOLDER = "<volatile>"

# Paths the **revision** masks that the golden keeps. A field is here when it is
# derived from the request clock rather than from the data: `now` minus a stamp
# in the payload, or a state that flips when `now` crosses a threshold. The
# golden pins such a field (`--now` is frozen, so a dump reproduces it), which is
# why `VOLATILE` cannot carry it - masking it would move the golden. The hash
# cannot keep it: two requests over unchanged files a minute apart would print
# two revisions, `If-None-Match` could never match, and the `304` path would be
# dead code (realtime-4).
#
# * `summary.sync.*` - the block's liveness is "now minus the journal's last
#   write" and "now past the dispatch budget": `lagSeconds`, `stallMinutes`,
#   `runningDispatches`/`runningKeys`, `stalledKeys` and the `state` they set all
#   move on the clock alone. The block's *content* (`lastEventAt`, `tasks`,
#   `openTasks`, `dispatches`, the schema version) stays in the hash.
# * `summary.sessions.detail.items[].liveness_age_minutes` - "now minus the
#   session's own `time_updated`": the drill-down prints it, and it moves every
#   request without a byte of the store changing.
LIVE_TAIL = ("summary.logs",)

HASH_MASKS = (
    # -- clock labels -------------------------------------------------------- #
    # The field is "now minus a stamp in the payload" (or a state the clock
    # flips); the block around it is state. A narrowed answer carrying one of
    # these keeps its weak tag: "nothing but the label moved" is exactly what a
    # weak validator promises, and the panel renders the same content.
    "summary.sync.lagSeconds",
    "summary.sync.stallMinutes",
    "summary.sync.stalledKeys",
    "summary.sync.runningDispatches",
    "summary.sync.runningKeys",
    "summary.sync.state",
    "summary.sessions.detail.items[].liveness_age_minutes",
    # "now minus the dispatch start": every running task of the journal carries a
    # different value a breath apart. The golden keeps the row's value on purpose
    # (the claim is the board's content), so this is hash-only like the rest.
    "ledger[].claim.minutesSinceStart",
) + tuple(
    # -- live tails ---------------------------------------------------------- #
    # Nothing but counters over files other processes append to continuously.
    # There is no state under such a block to compare, so an answer carrying one
    # offers no validator at all (`handlers/state.py::carries_live_tail`): a 304
    # would freeze the panel that asked for it. The mask covers everything
    # inside the block, because every number in it is a count over the same
    # appends.
    #
    # Measured on the live board: two requests a second apart differed in 513
    # paths, every one of them under `summary.logs`, so `If-None-Match` could
    # never match and the `304` path was dead for as long as the machine was
    # busy - which is exactly when the dashboard is open.
    spec + ".*" for spec in LIVE_TAIL
)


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


def _probe(node, steps, found):
    """`_replace`'s walk without the write: append to `found` where it would hit."""
    if not steps:
        found.append(1)
        return
    kind, name = steps[0]
    rest = steps[1:]
    if kind == "element":
        if isinstance(node, list):
            for item in node:
                _probe(item, rest, found)
        return
    if not isinstance(node, dict) or name not in node:
        return
    if name == "*":
        # `a.b.*` names the keys inside `a.b`: the block is present as soon as
        # it is a dict at all, empty or not.
        found.append(1)
        return
    _probe(node[name], rest, found)


def present(state, spec):
    """True when `spec` names something that exists in `state`; mutates nothing.

    The same path grammar as `replace_path`, asked as a question instead of a
    rewrite, so a handler can decide something about a payload it is about to
    serve without deep-copying it: `carries_live_tail` asks this about each
    `LIVE_TAIL` block.
    """
    found = []
    _probe(state, parse_path(spec), found)
    return bool(found)


def normalize(state):
    """Deep copy of `state` with every `VOLATILE` entry replaced by `PLACEHOLDER`.

    A copy, never the argument: the golden comparison must not mutate the
    payload it was handed, and the hash is taken over the copy.
    """
    copy_state = copy.deepcopy(state)
    for spec in VOLATILE:
        replace_path(copy_state, parse_path(spec))
    return copy_state


def mask_for_hash(state):
    """`state` masked for the revision: `VOLATILE` and `HASH_MASKS`, deep-copied.

    One function so the hash's mask is written once and read by the caller that
    computes `revision`; `VOLATILE` is applied first (the golden's own list),
    then the hash-only fields, so a path that appears in both is masked once.
    """
    masked = normalize(state)
    for spec in HASH_MASKS:
        replace_path(masked, parse_path(spec))
    return masked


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
