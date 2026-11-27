"""Views: what the payload is built from, one module each.

`.opencode/specs/backend-structure/design.md`: `views/` assembles the board out
of the `sources` layer. It may import `harness.util`, `harness.domain` and itself;
it must not import `harness.app`, a source outside `views/state.py` or `sqlite3`
- the tests hold this (`test_layering`, `test_readonly`, `test_module_budget`).

`state.py` is the first module: `Snapshot` is the one typed value the reading
half hands to whoever assembles the final document, and every renderer here
takes one instead of reading a source. The reads themselves live in
`app/blocks/reads.py` now that the REST snapshot is gone.
"""
