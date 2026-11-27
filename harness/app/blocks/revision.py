"""`app/blocks/revision.py` - what a block's content hashes to (live-dashboard 1).

A revision answers one question - "is this the client's copy?" - and it has to
answer it across processes: two servers over the same files must print the same
number, and a restart must not change it. A counter cannot do that (it would
collide with another content after a restart), so the revision is a **hash of
the data**, the rule the retired `/api/state` revision always followed, and the
spec keeps one rule for every block: *a frame goes out only when the revision
changed*.

Two things distinguish a block revision from the old one:

* **It masks first.** `views.volatile.mask_for_hash` is the same mask the old
  revision read: a field computed from the clock (`lagSeconds`,
  `claim.minutesSinceStart`) or read from a file other processes append to
  (`summary.logs.*`) moves without the data moving, so it must not move the
  number. `views.volatile.mask_for_block` adds the paths only a *block* revision
  may ignore (a calendar whose edges are the clock - requirement 9.4) because the
  legacy `/api/state` revision had a golden. Both lists live in
  `views/volatile.py` and nowhere else, so a field masked on one path cannot
  drift out of the other.
  A masked field still travels with the next frame - it simply does not by itself
  make one.
* **It is 53 bits.** `0 <= r < 2^53` is `Number.MAX_SAFE_INTEGER`, so a JS client
  compares it exactly. The retired revision kept its 64-bit form for
  `/api/state`; this module keeps that hash's canonical fold and root fold (they
  moved here with the deletion of `app/service.py`) and narrows the digest.

`revision` and `canonical_bytes` are the two halves of the same sentence: the
store keeps `canonical_bytes(payload)` (so a frame is `<prefix>` + bytes) and
the hash is taken over the masked copy of the same value.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os

from harness.config import DEFAULT_EVALS
from harness.views import volatile

# `Number.MAX_SAFE_INTEGER`: the largest integer a JS client compares exactly.
MAX_REVISION = (1 << 53) - 1

# The one string every folded path becomes, as in the old `revision_of`.
_PLACEHOLDER = "<STATE>"

# The eval file the CLI reads by default. `--evals` is a flag, so this file's path
# is part of the document whenever the caller names it, and a second checkout -
# or a copy of the fixture with `--evals` pointing at the original - would
# otherwise print a different revision for identical data. It is a file of this
# project, so it is folded like a root; `_fold` appends it to the roots it is
# given.
EVALS_PATH = DEFAULT_EVALS


# A *block* revision masks more than `/api/state` may: requirement 9.4 says a
# `day` clock tick may rebuild a block but must frame nothing, and the legacy
# revision's golden pins the calendar that tick moves. That extra list is
# `views.volatile.BLOCK_MASKS` and the call is `views.volatile.mask_for_block` -
# the module that owns every mask, so a path cannot be copied into a second table
# here and drift out of the first.


def _root_forms(root):
    """The ways one directory root is spelled inside a payload, longest first.

    Three spellings, because the hash input is a JSON document and each is a
    different byte sequence in it: the native form (`\\` on Windows), the
    forward-slash form the sources record when they normalise a POSIX path, and
    the JSON-escaped form (`C:\\\\Users\\\\...`) an embedded string carries inside
    the serialized document. `abspath` and `os.path.normcase` are deliberately
    not used: `normcase` lower-cases on Windows and would fold a path that
    differs in case into the same revision, and `abspath` would resolve a
    relative root the payload never contains.
    """
    root = str(root or "")
    if not root:
        return ()
    forms = {
        root,
        root.replace("\\", "/"),
        json.dumps(root)[1:-1],           # the form a JSON string carries
    }
    return tuple(sorted(forms, key=len, reverse=True))


def _canonical(value):
    """`value` with every unordered container turned into an ordered one.

    `json.dumps(..., default=str)` renders a `set` as its `repr`, and a set's
    iteration order depends on the interpreter's hash seed - so two processes
    holding equal content spelled the revision differently. The rule here is
    applied at every depth: the value is rebuilt from its parts, and a
    `set`/`frozenset` becomes a list sorted by the canonical form of its members,
    a `dict` keeps its keys (the encoder sorts them), a `list`/`tuple` keeps its
    order. A dataclass is walked as a `dict` of its fields, so a set stored on
    a value is reached too. Anything else is left for `default=str`, which is
    deterministic for a datetime.
    """
    if isinstance(value, (set, frozenset)):
        items = [_canonical(item) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True, default=str))
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: _canonical(getattr(value, field.name))
                for field in dataclasses.fields(value)}
    return value


def _roots(root):
    """`root` as a list of roots: one path (a `str` or a `Path`), or a sequence."""
    if root is None or isinstance(root, (str, os.PathLike)):
        return [root]
    return [one for one in root if one]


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
    reach it. `root` folds the checkout out of the hash exactly as the retired
    `revision_of` did, so two clones of the same content agree.

    Two calls over unchanged sources answer the same number; a changed
    unmasked value answers a different one. That is property P2 of the
    design document.

    The mask is `views.volatile.mask_for_block`: the socket must not frame a
    calendar tick (requirement 9.4) while the legacy `/api/state` revision keeps
    its golden, and both lists live in `views/volatile.py`.
    """
    text = canonical_bytes(_masked(payload)).decode("utf-8")
    text = _fold(text, payload, root)
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return (int.from_bytes(digest[:8], "big") >> 11) & MAX_REVISION


def _masked(payload):
    """`payload` masked for a block: `views.volatile.mask_for_block`'s answer.

    A supported alias, not a second table: `mask_for_hash` returns a deep copy,
    then `BLOCK_MASKS` rewrites that copy, so neither the caller's payload nor
    the legacy mask is touched.
    """
    return volatile.mask_for_block(payload)


def _fold(text, payload, root):
    """`text` with every root spelling replaced, the way the old revision folded.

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
