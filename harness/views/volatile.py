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
    # `specs.in-flight`'s clock: `lastEventAt` is the newest stamp of the spec,
    # `mtime` among them, and `idle` is "now minus lastEventAt" with the flag the
    # same age decides at the `GAP_MIN_HOURS` cut. Neither is reproduced by the
    # fixture - it belongs to the checkout, not to the data (R4.4, D-6).
    "summary.specsInFlight.cards[].lastEventAt": "newest stamp, mtime included",
    "summary.specsInFlight.cards[].idle.minutes": "now minus lastEventAt",
    "summary.specsInFlight.cards[].idle.idle": "that age at the idle threshold",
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
# Every entry here is a value that moves **without the data moving**: a field
# computed from the request clock ("now minus a stamp in the payload", a state
# the clock flips) or a counter over a file other processes append to. Two
# consequences, and the handler owns the second:
#
# 1. The revision cannot read them: two requests over unchanged files a minute
#    apart would print two revisions, `If-None-Match` could never match, and the
#    `304` path would be dead code (realtime-4).
# 2. An answer that **carries** one cannot be validated at all, so a narrowed
#    one is served without an `ETag` (`handlers/state.py::carries_masked_field`).
#    The block is not "state plus a label": `summary.sync` exists to show that
#    the journal went quiet, and `summary.logs` to show the tail growing, so a
#    304 would freeze the panel at exactly the moment it is worth watching.
#
# The two groups below are one table because the answer to both questions is the
# same list - a second table would be a second thing to keep in step.
HASH_MASKS = (
    # The journal's liveness: "now minus the last write" and "now past the
    # dispatch budget". `lagSeconds`, `stallMinutes`, `stalledKeys`,
    # `runningDispatches`/`runningKeys` and the `state` they set move on the
    # clock alone. The block's *content* (`lastEventAt`, `tasks`, `openTasks`,
    # `dispatches`, the schema version) stays in the hash.
    "summary.sync.lagSeconds",
    "summary.sync.stallMinutes",
    "summary.sync.stalledKeys",
    "summary.sync.runningDispatches",
    "summary.sync.runningKeys",
    "summary.sync.state",
    # "now minus the session's own `time_updated`": the drill-down prints it, and
    # it moves every request without a byte of the store changing.
    "summary.sessions.detail.items[].liveness_age_minutes",
    # "now minus the dispatch start": every running task of the journal carries a
    # different value a breath apart. The golden keeps the row's value on purpose
    # (the claim is the board's content), so this is hash-only like the rest.
    "ledger[].claim.minutesSinceStart",
    # `agents.presence`: the age of a session's last event, the `active` flag it
    # decides at the threshold, and `matrix[].live` counting those rows - all
    # three move on the clock alone, without a byte of the journal changing. The
    # golden keeps them (it is frozen at `--now`), and `liveness` is not masked:
    # it is the journal's own fact, not a reading of the clock.
    "summary.presence.rows[].ageMinutes",
    "summary.presence.rows[].active",
    "summary.presence.matrix[].live",
    # The same clock reading on the pushed snapshot (`harness-in-vm` R4.3): the
    # block now publishes `summary.presence.terminals[]` from the ingest's
    # `presence` table, and its `ageSeconds` is "now minus `received_at`" - one
    # second older on every build with no push behind it. `confirmed` is *not*
    # masked: it flips once, at the TTL, and that flip is the page's "не
    # подтверждено", a state a dead pusher must be able to move the revision with.
    "summary.presence.terminals[].ageSeconds",
    # `specs.in-flight`'s values over `dispatches.started_at`: the journal keeps
    # the start, so a dump at a frozen `--now` reproduces them - which is why they
    # are hash-only rather than `VOLATILE`. The idle group above is the other
    # half of the answer: it comes from `mtime` and cannot be reproduced.
    # Masked here are exactly the values the collector computes from `now`:
    # the worker's age, and the count and oldest age of the stuck set, whose
    # membership (past `STUCK_HOURS`) flips at the six hour boundary without a
    # byte of data changing - and `worker.others`, the same count over the live
    # dispatches, which flips the same way at the one hour cut. Nothing else in
    # the card moves on the clock alone: the presence of `worker`/`stuck` and the
    # membership of `closedLast24h` are the card's content, so a worker appearing
    # or going silent still moves the revision (R4.4, D-6).
    "summary.specsInFlight.cards[].worker.minutes",
    "summary.specsInFlight.cards[].worker.others",
    # The same age on a per-task mark (`cards[].tasks[]`, `sif-tasks`): "now
    # minus that task's dispatch start", read off the same `dispatches.started_at`
    # and moving on the clock alone. The mark's *content* - its number, state,
    # verdict and whether a worker is on it - stays in the revision.
    "summary.specsInFlight.cards[].tasks[].worker.minutes",
    "summary.specsInFlight.cards[].stuck.count",
    "summary.specsInFlight.cards[].stuck.oldestMinutes",
    # The whole `summary.logs` block: nothing but counters per error class and per
    # scope over runtime log files that unrelated processes append to. Measured on
    # the live board: two requests a second apart differed in 513 paths, every one
    # of them under this block. Masking the block, not one counter at a time,
    # because every number in it is a count over the same appends.
    "summary.logs.*",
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
    if not isinstance(node, dict):
        return
    if name == "*":
        # `a.b.*` names the keys inside `a.b`: the block is present as soon as
        # it is a dict at all, empty or not - which is the one place this walk
        # deliberately differs from `_replace` (that one replaces values, so an
        # empty block replaces nothing). The check must come before the key
        # lookup, as it does in `_replace`: `*` is not a literal key.
        found.append(1)
        return
    if name not in node:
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


# Paths the **block** revision masks that the `/api/state` revision keeps.
#
# A block is rebuilt on a clock bucket (`day`), and requirement 9.4 says such a
# rebuild frames nothing: the block revision is the one that has to ignore a
# field the calendar moved without any source moving. `summary.activity.year` is
# exactly that - `views.activity.year_window` ends at today (or the last row's
# day) and snaps both ends to whole weeks, so the first rebuild after midnight
# re-labels `from`/`to`, re-indexes all 371 `days` and can move every aggregate
# built over that date list (`activeDays`, `totalActions`, `maxActions`,
# `maxSpendRub`) with not one byte of a source changed. Masking the calendar as
# one block, like `summary.logs.*`, is what covers those fields: the re-indexed
# list *is* the moving thing, so a per-field wildcard over `days[]` would leave
# the aggregates and the edges in the hash.
#
# It cannot live in `HASH_MASKS`: that table feeds `service.revision_of` for
# `/api/state`, whose golden pins the calendar, and masking it there would move a
# number the legacy path must keep. The block revision masks the same deep copy
# this module's `mask_for_hash` made, so neither the caller's payload nor the
# legacy mask is touched.
BLOCK_MASKS = (
    "summary.activity.year.*",
)


def mask_for_block(state):
    """`state` masked for a block revision: `mask_for_hash`, then `BLOCK_MASKS`.

    The one function `app/blocks/revision.py` calls, so the two lists are read
    from one module and a field masked for one revision path cannot drift out of
    the other. `mask_for_hash` already deep-copied, so the block masks rewrite
    that copy and the legacy path is untouched.
    """
    masked = mask_for_hash(state)
    for spec in BLOCK_MASKS:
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
