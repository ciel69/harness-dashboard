"""The one dispatch age, in seconds - the number both `views` and the writer read.

`DISPATCH_AGE_SECONDS` is the harness ceiling for a single dispatch and, in the
ingest reconcile, the age past which a `running` row nobody owns is `stale`:
3600 seconds, one hour. `.opencode/specs/metrics-reconcile/design.md`
(«Порог 3600») uses the one number as both the ceiling and the age rule, so it
lives here - a module `harness/views/sync.py` and
`harness/journal_writer/backfill.py` are both allowed to import
(`tests/test_layering.py`: the writer reads `util`, never `views`). The writer
kept a second copy of the number before this module; a test now pins the one
assignment, so a copy has nowhere to appear.
"""

DISPATCH_AGE_SECONDS = 3600
"""The dispatch age in seconds (3600 s = one hour).
`.opencode/specs/metrics-reconcile/design.md`, «Порог 3600»."""
