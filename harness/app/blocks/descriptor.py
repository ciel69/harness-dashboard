"""`app/blocks/descriptor.py` - what a block is (live-dashboard 2).

Three frozen shapes and nothing else. A `BlockDescriptor` is the registry's row:
the id the socket keys on, the document paths the block owns, the read labels it
is allowed to touch, its collector, and the four switches the scheduler and the
boot block read (`clock`, `slow`, `inline`, `warm`).

`BlockResult` is what one collector answers: the fragment of the document (the
very paths its descriptor carries) and the read problems it wants on the page.
`BlockContext` is what a collector is handed - the guarded reads of its own
`needs` closure, the request clock, the resolved path map and the process's
`allowRun` decision. Nothing here reads a source or knows the transport; a
descriptor is data and the collector is the only executable part.

Read-only by construction: this module imports nothing from `harness`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class BlockDescriptor:
    """One row of the block registry: identity, ownership, builder, policy."""

    id: str                              # "<area>.<name>", ^[a-z]+\.[a-z][a-z0-9-]*$
    carries: tuple[str, ...]             # document paths, e.g. "summary.counts", "ledger"
    needs: tuple[str, ...]               # read labels of `Reads`
    collector: Callable[["BlockContext"], "BlockResult"]
    clock: str = "none"                  # "none" | "day" | "minute": the clock bucket
    slow: bool = False                   # slow lane; a 120 s deadline instead of 30 s
    inline: bool = False                 # embedded in the boot block
    warm: bool = False                   # built with no subscriber
    deadline: float | None = None        # overrides 30/120


@dataclass(frozen=True)
class BlockResult:
    """One build: the document fragment, and the problems that read produced."""

    data: dict
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class BlockContext:
    """What one collector is handed; the reads are the block's own closure."""

    reads: Any                          # GuardedReads
    now: Any                            # datetime (aware UTC)
    paths: Any                          # Mapping[str, str], the resolved path map
    allow_run: bool
