"""External probes: the only place in the package that shells out (requirement 2.4).

A module here runs a tool that lives outside the repository - `ccusage` is the
first - reads its JSON and hands the result on as a plain Python value. The
layer is `sources`: it may reach `harness.util`, `harness.domain.models` and
itself, and no reader above it may import `subprocess`.

Every reader here is lenient on purpose: a tool that is not installed, answers
nonsense or fails exits as `{}`, never an exception. A weight source that
vanishes is a state of its own, and the caller falls back to what it has.
"""
