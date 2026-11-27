"""`app/blocks/dump.py` - `--dump-state` in its one, block-based form (live-dashboard 18).

There is no `/api/state` document any more, so a dump is not a reproduction of
one: it is the **union of every block's `data`**, collected once into memory,
plus the two stamps and the warnings the blocks themselves named. The form is
`.opencode/specs/live-dashboard/requirements.md` 8.5, and the named difference
list from the old payload is the same sentence:

* `revision` is gone - the dump is not an answer to a conditional request;
* the paths no block carries (`summary.sessions`, `summary.sync`,
  `summary.freshness`, `summary.tokens`, `summary.warnings`, the top-level
  `overhead`) are gone with their blocks;
* `warnings` is the **set union** of the blocks' own lists, so the order the
  reads happened in cannot leak into the document. It is written sorted, which
  is one spelling of that set and makes two dumps byte-identical.

`generatedAt` and `summary.generatedAt` are the dump clock (`--now`), exactly as
the store stamps them on the client; a block never carries either.

`--blocks a,b` narrows the dump to the named block ids - the replacement for
`--sections`, which named payload keys. An unknown id is refused before any
collector runs, with the ids that do exist, because a dump that silently lost a
block would look like a document.

Read-only by construction: the collectors read the sources; this module only
merges what they return and never opens a file.
"""
from __future__ import annotations

import copy
import datetime as dt

from harness.app.blocks import registry as registry_module
from harness.app.blocks.descriptor import BlockContext
from harness.app.blocks.guarded import GuardedReads
from harness.app.blocks.reads import Reads

# The stamp the store assigns client-side and a dump has to write itself: the
# same key at the root and on `summary`, as the old document had them.
ROOT_STAMP = "generatedAt"


def _moment(now):
    """`now` as an aware UTC datetime; the wall clock when it is `None`.

    A string is read as ISO-8601 (`--now` types it that way), a naive datetime
    is UTC - the board has no local clock in it - and a plain `date` is that
    day's midnight. This is the same reading `SnapshotBuilder` gave a dump
    clock; it lives here because the builder is gone.
    """
    if now is None:
        return dt.datetime.now(dt.timezone.utc)
    if isinstance(now, str):
        text = now[:-1] + "+00:00" if now.endswith(("Z", "z")) else now
        now = dt.datetime.fromisoformat(text)
    if not isinstance(now, dt.datetime):
        return dt.datetime(now.year, now.month, now.day, tzinfo=dt.timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=dt.timezone.utc)
    return now.astimezone(dt.timezone.utc)


def _stamp(moment):
    """The ISO spelling every stamp of the document carries: UTC, `Z`, no `.000`."""
    return moment.isoformat().replace("+00:00", "Z")


def _merge(target, fragment):
    """Merge one block's `data` into `target`: dicts recurse, a leaf is replaced.

    The registry refuses two blocks owning the same path, so a collision here
    cannot be hidden by "last writer wins": the merge only has to nest the
    shared parents (`summary`) and keep every leaf's own block. A list is one
    leaf, copied rather than shared with the collector's result.
    """
    for key, value in fragment.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _merge(target[key], value)
        else:
            target[key] = copy.deepcopy(value)


def _selected(blocks):
    """The block ids a dump collects, in registry order, refusing an unknown one."""
    known = registry_module.ids()
    if blocks is None:
        return known
    if isinstance(blocks, str):
        blocks = blocks.split(",")
    wanted = [str(name).strip() for name in blocks if str(name).strip()]
    unknown = [name for name in wanted if name not in known]
    if unknown:
        raise ValueError("unknown block: %s (blocks: %s)"
                         % (", ".join(unknown), ", ".join(known)))
    return [block_id for block_id in known if block_id in wanted]


def dump_blocks(paths, now=None, blocks=None):
    """The whole document as `{block id: data}` merged, for one state dir.

    `paths` is the resolved path map, `now` the dump clock (`--now`), `blocks`
    the ids `--blocks` named (all of them when it is `None`). Every collector is
    called once, through the same guard a live build uses, so a dump can never
    read a label its block does not declare.
    """
    moment = _moment(now)
    stamp = _stamp(moment)
    reads = Reads(dict(paths), clock=lambda: moment)
    document, warnings = {}, []
    for block_id in _selected(blocks):
        block = registry_module.get(block_id)
        context = BlockContext(reads=GuardedReads(reads, block.needs),
                               now=moment, paths=reads.resolved_paths(),
                               allow_run=False)
        result = block.collector(context)
        _merge(document, result.data)
        for warning in result.warnings:
            if warning not in warnings:
                warnings.append(warning)
    document[ROOT_STAMP] = stamp
    # Both stamps are the dump's, always: the form writes `generatedAt` and
    # `summary.generatedAt`, even when `--blocks` selected no `summary` path.
    summary = document.get("summary")
    if not isinstance(summary, dict):
        summary = document["summary"] = {}
    summary[ROOT_STAMP] = stamp
    document["warnings"] = sorted(warnings)
    return document
