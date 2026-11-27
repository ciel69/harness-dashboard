"""`app/blocks/guarded.py` - the boundary a collector may not read across.

Property P9 of the design: a collector reads only the sources its descriptor
declares. The mechanism is this view, not a convention - a block is handed a
`GuardedReads` closed over its own `needs` (plus the labels those needs are
computed from), and every other label raises `UndeclaredRead` instead of
performing a read.

The closure is `needs` plus `DEPENDS` walked to a fixed point: `journal` is
computed over the ledger's rows and Orca's key set, and `specs` is a scan of the
repositories `repos` resolved, so a block that declares `journal` gets `ledger`
without naming it. A derived value is available under the same rule: all of its
`DERIVED[name]["needs"]` must be inside the closure, otherwise the exception
names the labels that are missing - which is exactly what
`error/collector_failed` reports as `undeclared_read`.

Read-only by construction: this module performs no read of its own.
"""
from __future__ import annotations

from harness.app.blocks.reads import DEPENDS, LABELS

# The one code the exception carries; `UndeclaredRead.code == CODE`.
CODE = "undeclared_read"


class UndeclaredRead(Exception):
    """A collector reached outside its `needs`: `.code`, `.labels`, one message."""

    code = CODE

    def __init__(self, labels, detail=None):
        self.labels = tuple(labels or ())
        if detail is None:
            detail = "%s: %s" % (CODE, ", ".join(self.labels) or "(nothing named)")
        super().__init__(detail)


def closure(needs):
    """`needs` plus every label they depend on, in the registry's label order."""
    wanted = set(needs or ())
    pending = list(wanted)
    while pending:
        label = pending.pop()
        for dependency in DEPENDS.get(label, ()):
            if dependency not in wanted:
                wanted.add(dependency)
                pending.append(dependency)
    return tuple(label for label in LABELS if label in wanted)


class GuardedReads:
    """The reads one block is allowed to make: its own closure and nothing else.

    **One build, one read of each label.** The view lives for exactly one
    collector call, so it memoizes each label's `(key, result)` as it is read:
    a collector body, its warnings (`problems`), a snapshot and every derived
    builder over the same labels then share one read and one fingerprint. That
    is not a second cache - `Reads` still owns the value and the key - it is
    what makes one build agree with itself, and it keeps a label whose
    fingerprint costs a database query (`journal`) from being answered again
    and again inside a single build.
    """

    def __init__(self, reads, needs):
        self.reads = reads
        self.needs = tuple(needs or ())
        self.labels = closure(self.needs)
        self._stamped = {}

    def stamped(self, label):
        """`(key, ReadResult)` for `label`, read at most once per build."""
        if label not in self.labels:
            raise UndeclaredRead((label,), "%s: %s is outside this block's needs"
                                 % (CODE, label))
        got = self._stamped.get(label)
        if got is None:
            got = self.reads.stamped(label)
            self._stamped[label] = got
        return got

    def read(self, label):
        """`Reads.read(label)` inside the closure; `UndeclaredRead` outside it."""
        return self.stamped(label)[1]

    def fingerprint(self, label):
        """The label's own fingerprint - what a derived value's key reads.

        No clock bucket: a derived value is a function of the sources, and a
        tick that no source followed must not rebuild it (requirement 9.4).
        """
        return self.stamped(label)[0][0]

    def derived(self, name):
        """`Reads.derived(name)` when every label it needs is declared."""
        entry = _table()[name]
        missing = tuple(label for label in entry["needs"] if label not in self.labels)
        if missing:
            raise UndeclaredRead(missing, "%s: derived %s needs %s"
                                 % (CODE, name, ", ".join(missing)))
        key = tuple(self.fingerprint(label) for label in entry["needs"])
        return self.reads.derived(name, self, key=key)

    def snapshot(self, labels=None):
        """A `Snapshot` over the closure only: a label outside it is never read.

        A derived builder passes its own `needs` here (they are inside the
        closure by construction), so the snapshot it gets is cut no wider than
        the value it is building - and it is filled from this build's own reads.
        """
        return self.reads.snapshot(self.labels if labels is None else labels,
                                   read=self.read)

    def problems(self):
        """Every rendered problem of the closure's reads, each string once.

        A block reports the warnings of the sources it read, so the page's
        warning list is the union of the blocks it is subscribed to - the whole
        point of warnings travelling on a `BlockResult` instead of one snapshot.
        """
        out = []
        for label in self.labels:
            for text in self.read(label).problems:
                if text not in out:
                    out.append(text)
        return tuple(out)

    def now(self):
        """The request clock, as the block's derived builders read it."""
        return self.reads.now()


def _table():
    """`derived.DERIVED`, imported lazily so no module imports another twice."""
    from harness.app.blocks.derived import DERIVED

    return DERIVED
