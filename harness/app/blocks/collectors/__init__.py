"""`app/blocks/collectors/` - one module per group of blocks.

Each module owns its own `BLOCKS` tuple and the collectors named there. The
registry (`app/blocks/registry.py`) imports every module in `COLLECTOR_MODULES`
and unions the tuples, so a task that fills a block edits one collector module
and never the registry.

A module whose task has not landed yet declares `BLOCKS = ()`: the registry is
partial on purpose until task 18's "exactly fourteen" test.

Read-only by construction: a collector reads through its guarded view only.
"""
