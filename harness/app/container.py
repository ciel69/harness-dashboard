"""`app/container.py` - the one place a `StateService` is assembled (W4).

A factory, not a registry: `build_service(paths, now=None, ttl_sec=2.0)` makes
the `SourceCache`, binds a `SnapshotBuilder` to the clock `now` names and hands
both to a fresh `StateService`. Nothing is remembered between calls - the
service owns its own memo, and a caller that wants a second, independent memo
asks for a second service. That is the opposite of a global, and it is why the
handler, the CLI and a test can each hold their own without seeing one another.
The revision is not part of a service: it belongs to the payload `build_state`
assembles, and `harness.app.service.revision_of` hashes that.

`paths` is the resolved path map `resolve_paths` produces (`state_dir`, the
named files, the optional `pricing`/`account`/`db` override). `now` is a
`datetime`, a `date`, an ISO-8601 string, or `None` for the wall clock. A string
is normalised here, once, by `parse_ts` - the same ISO rule the rest of the
package reads every stamp with - so the builder and every source below it
receive a real moment rather than a string one of them would subtract from a
datetime. `parse_ts` lives in `harness.util`, not in `harness.app.cli`, because
the CLI imports `_legacy.serve_core`, which imports this module: reaching for
`cli.parse_now` here would close that cycle. The other two forms are handed
over untouched - the builder already owns what a `datetime` or a `date` means.

Read-only by construction: this module opens no file; the builder it makes does.
"""
from __future__ import annotations

from harness.app.service import StateService
from harness.sources.cache import SourceCache
from harness.util.timeutil import parse_ts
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

    An ISO string `now` (what the CLI's `--now` is typed as) is parsed before it
    reaches the builder, because only the builder's own `_moment` knew how to
    read a string while the journal's `claims` block did not and crashed on
    `str - datetime`. Normalising at this one boundary means both halves see the
    same `datetime`.
    """
    if isinstance(now, str):
        now = parse_ts(now)
    builder = SnapshotBuilder(now)
    return StateService(builder, paths, cache=cache or SourceCache(),
                        ttl_sec=ttl_sec, now=now)
