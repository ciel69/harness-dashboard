"""`app/blocks/revision.py` - what a block's content hashes to (live-dashboard 1).

A revision answers one question - "is this the client's copy?" - and it has to
answer it across processes: two servers over the same files must print the same
number, and a restart must not change it. A counter cannot do that (it would
collide with another content after a restart), so the revision is a **hash of
the data**, exactly as `revision_of` in `app/service.py` always was, and the spec
keeps one rule for every block: *a frame goes out only when the revision
changed*.

Two things distinguish a block revision from the old `/api/state` one:

* **It masks first.** `views.volatile.mask_for_hash` is the same mask the old
  revision read: a field computed from the clock (`lagSeconds`,
  `claim.minutesSinceStart`) or read from a file other processes append to
  (`summary.logs.*`) moves without the data moving, so it must not move the
  number. `BLOCK_MASKS` adds the paths only a *block* revision may ignore (a
  calendar whose edges are the clock - requirement 9.4) because the legacy
  `/api/state` revision has a golden. A masked field still travels with the
  next frame - it simply does not by itself make one.
* **It is 53 bits.** `0 <= r < 2^53` is `Number.MAX_SAFE_INTEGER`, so a JS client
  compares it exactly. `service.revision_of` keeps its 64-bit form for
  `/api/state`; `block_revision` reuses its canonical fold and its root fold and
  narrows the digest.

`revision` and `canonical_bytes` are the two halves of the same sentence: the
store keeps `canonical_bytes(payload)` (so a frame is `<prefix>` + bytes) and
the hash is taken over the masked copy of the same value.
"""
from __future__ import annotations

import hashlib
import json
import os

from harness.app.service import EVALS_PATH, _canonical, _roots, _root_forms
from harness.views import volatile

# `Number.MAX_SAFE_INTEGER`: the largest integer a JS client compares exactly.
MAX_REVISION = (1 << 53) - 1

# The one string every folded path becomes, as in `service.revision_of`.
_PLACEHOLDER = "<STATE>"

# Paths a *block* revision masks that `views.volatile` does not, because the
# legacy `/api/state` revision must keep hashing them (its golden pins that
# number). Requirement 9.4: a `day` clock tick may rebuild a block but must
# frame nothing, so every field that moves with the calendar alone is masked
# here, under the one rule "a frame goes out only when the masked data moved".
#
# `summary.activity.year.*` is a calendar whose **edges** are the clock:
# `views.activity.year_window` ends at today (or the last row's day) and snaps
# both ends to whole weeks, so the first rebuild after midnight moves `from`/
# `to`, re-indexes all 371 `days` and can move every aggregate built over that
# date list - with not one byte of a source changed. Masking the block as one
# value, and not field by field, is what `summary.logs.*` does for the same
# reason: the re-indexed list is the moving thing. The activity *window* beside
# it is data-anchored, stays in the hash, and carries the new calendar with the
# next frame a real change produces.
BLOCK_MASKS = (
    "summary.activity.year.*",
)


def canonical_bytes(payload):
    """`payload` as the wire text a frame carries - JSON with sorted keys.

    The same serializer `json.dumps(..., default=str)` the SSE and WS transports
    use, so a frame's `data` is the bytes this returns, spliced into the frame
    rather than re-serialized for every subscriber.
    """
    return json.dumps(_canonical(payload), sort_keys=True,
                      default=str).encode("utf-8")


def block_revision(payload, root=None):
    """The 53-bit revision of one block's `data`, over its masked copy.

    `payload` is the block's fragment (`{"summary": {...}}`) *with the paths it
    carries*, because the masks name whole-document paths (`ledger[].claim...`,
    `summary.logs.*`); masking the fragment applies exactly the masks that
    reach it. `root` folds the checkout out of the hash exactly as
    `service.revision_of` does, so two clones of the same content agree.

    Two calls over unchanged sources answer the same number; a changed
    unmasked value answers a different one. That is property P2 of the
    design document.

    The mask is `views.volatile.mask_for_hash` plus `BLOCK_MASKS`: the socket
    must not frame a calendar tick (requirement 9.4) while the legacy
    `/api/state` revision keeps its golden, so the block-only paths live here.
    """
    text = canonical_bytes(_masked(payload)).decode("utf-8")
    text = _fold(text, payload, root)
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return (int.from_bytes(digest[:8], "big") >> 11) & MAX_REVISION


def _masked(payload):
    """`payload` masked for a block: the shared table, then the block-only paths.

    `mask_for_hash` returns a deep copy, so the block masks rewrite that copy
    and neither the caller's payload nor the legacy path is touched.
    """
    masked = volatile.mask_for_hash(payload)
    for spec in BLOCK_MASKS:
        volatile.replace_path(masked, volatile.parse_path(spec))
    return masked


def _fold(text, payload, root):
    """`text` with every root spelling replaced, the way `revision_of` folds.

    Kept as a function so a reader can see the two folds are one rule: the
    named roots and the eval file (which the payload itself points at), plus the
    parent of each root, all in every spelling a JSON string can carry.
    """
    evals = payload.get("sources", {}).get("evals") if isinstance(payload, dict) else None
    roots = [one for one in _roots(root) if one] + [EVALS_PATH, evals]
    forms = set()
    for one in roots:
        if one:
            forms.update(_root_forms(one))
    for separator in ("/", "\\"):
        for one in roots:
            if not one:
                continue
            typed = str(one).replace("/", separator).replace("\\", separator)
            parent = os.path.dirname(typed)
            if os.path.dirname(parent) != parent:
                forms.update(_root_forms(parent))
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, _PLACEHOLDER)
    return text
