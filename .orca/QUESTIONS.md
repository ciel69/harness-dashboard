# live-dashboard task 2 — blocking questions

1. **The spec is not in this worktree, and the code it describes is not in the base.**
   Why it blocks: the brief says "read item 2 of `.opencode/specs/live-dashboard/tasks.md`" — that
   file (and `design.md`, `requirements.md` for it) exists only in `E:\my-projects\harness-dashboard`
   (the main checkout), never in any branch (`git log --all -- .opencode/specs/live-dashboard` is
   empty). I read it there together with `.orca/briefs/ld-2.md` so the contract could be followed.
   Recommended answer: commit the spec into the repo base so every worktree carries it.

2. **Task 1's contract does not exist in the base, so there is no way to build a working registry.**
   Why it blocks: task 2 is woken with task 1 (both `[~]` on `ld-1`/`ld-2` from the same base
   `ed10e43`), but `harness/app/blocks/` does not exist at all — no `__init__.py`, no
   `revision.py` (`canonical_bytes`, the 53-bit hash), no `store.py`, no `scheduler.py`, no `hub.py`,
   no `live_protocol.py`. `registry.py` is specified to hold "the union of each module's `BLOCKS`"
   and the tests/consumers of task 1 (`Scheduler`, `Hub`, `BlockStore`) are the only things that
   call `registry.ids()/get()/warm_ids()/inline_ids()`; `inline.py` is specified as reading
   `ctx.blocks.store`. Without task 1 there is no `revision` for a `BlockResult`, no `ctx` that
   carries a registry, and every one of the four suites in this task would be testing a registry
   nothing consumes. Implementing task 1's files here would be exactly the cross-subtree collision
   the spec's Notes forbid ("Волна 0 — три исполнителя на непересекающихся поддеревьях").
   Recommended answer: merge `ld-1` into the base first and re-dispatch `ld-2` from the updated
   base. The rest of this branch is otherwise specified well enough to be done in one pass; I have
   not written any of it yet because `registry.get()` has no legal return path for a context.
