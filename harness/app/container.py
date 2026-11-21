"""`app/container.py` - the one place a `StateService` is assembled (W4).

A factory, not a registry: `build_service(paths, now=None, ttl_sec=2.0)` makes
the `SourceCache`, binds a `SnapshotBuilder` to the clock `now` names and hands
both to a fresh `StateService`. Nothing is remembered between calls - the
service owns its own memo, and a caller that wants a second, independent memo
asks for a second service. That is the opposite of a global, and it is why the
handler, the CLI and a test can each hold their own without seeing one another.

`paths` is the resolved path map `resolve_paths` produces (`state_dir`, the
named files, the optional `pricing`/`account`/`db` override). `now` is anything
`SnapshotBuilder` accepts - a `datetime`, a `date`, an ISO stamp, or `None` for
the wall clock - and it is handed over untouched, so the builder keeps owning
what a clock argument means.

Read-only by construction: this module opens no file; the builder it makes does.
"""
from __future__ import annotations

from harness.app.service import StateService
from harness.sources.cache import SourceCache
from harness.views.state import SnapshotBuilder

# The TTL the board has always implied: one request may rebuild, and anything
# inside the next two seconds shares its snapshot. It is a keyword default, not
# a module constant, so a caller overrides it per call and no second knob
# silently exists.
DEFAULT_TTL_SEC = 2.0


def build_service(paths, now=None, ttl_sec=DEFAULT_TTL_SEC, cache=None):
    """A fresh `StateService` over `paths`, clocked by `now`.

    `cache` is optional: the caller's `SourceCache` is threaded through when it
    has one (a request or a `--selftest` run already holds it), and a new one is
    made otherwise. Either way the cache is per service, never shared by
    accident.
    """
    builder = SnapshotBuilder(now)
    return StateService(builder, paths, cache=cache or SourceCache(),
                        ttl_sec=ttl_sec, now=now)
