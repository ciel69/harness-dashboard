"""Sources: every file, directory and database the board reads, one module each.

`.opencode/specs/backend-structure/design.md`: `sources/` is the layer that
touches the disk. It may import `harness.util`, `harness.domain.models` and
itself; it must not import `views`, `app`, the carrier or `subprocess`, and
`sqlite3` appears only in `journal.py`, only with `mode=ro` (the tests hold
this: `test_layering`, `test_readonly`).

Every source returns `base.SourceResult{data, problems, present}` and answers
`fingerprint()` - `(mtime_ns, size)` for a file, `MAX(events.id)` for the
journal, a tuple of per-file fingerprints for a directory, None for a missing
file. An absent source is `present=False` with no problem: it is an empty
state, never an error.
"""
