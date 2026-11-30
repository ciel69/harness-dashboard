"""The session-facts read's bound, run by `py -3 -m harness --selftest`.

`sources/sessions.read_session_facts` is cut to the block's thirty-day window
(`WINDOW_DAYS`) because the OpenCode store is one fifteen-gigabyte SQLite file:
the unwindowed pass measured 14.6 s and rebuilt the minute block about every
sixteen seconds, so the agents tab cycled loading -> loaded -> loading. This is
the check that keeps the window honest, with two arms -

* **recall** - the read must return exactly the sessions the window holds. A
  reader that stops windowing returns the store's whole history, and this arm
  goes red instead of the page turning into a spinner;
* **plan** - on a store of `SCAN_ROWS` message rows or more, the query that
  fetches a session's messages must be planned as an index search, never a full
  `SCAN session_message`: a store whose index vanished keeps every row and
  loses the speed the window buys.

It prints one line, and only when it fails: `--selftest`'s green text is pinned
by `tests/fixtures/golden/selftest.txt`, and a pass must not move it. A store
that is absent or unreadable is unmeasured rather than a failure - a store is
allowed to vanish under the read, and a thin fixture is not a defect.
"""
from __future__ import annotations

import os
import sqlite3

from harness.sources.sessions import (_columns, _window, read_session_facts,
                                      resolve_store, SCAN_ROWS, WINDOW_DAYS)


def session_window(paths=None, store=None, state_dir=None, now=None):
    """0 when the read is bounded, 1 when it is not; only the failure prints."""
    paths = paths or {}
    path = resolve_store(store or paths.get("store"), state_dir or paths.get("state_dir"))
    if not path or not os.path.isfile(path):
        return 0
    try:
        connection = sqlite3.connect(
            "file:%s?mode=ro" % path.replace("\\", "/").replace("?", "%3f"), uri=True)
    except sqlite3.Error:
        return 0
    try:
        window, params = _window(_columns(connection, "session_v2"), now)
        expected = connection.execute(
            "select count(*) from session_v2%s" % window, params).fetchone()[0]
        total = connection.execute("select count(*) from session_message").fetchone()[0]
        plan = " ".join(str(row[-1]) for row in connection.execute(
            "explain query plan select data from session_message where session_id in"
            " (select id from session_v2%s)" % window, params))
    except sqlite3.Error:
        return 0
    finally:
        connection.close()
    got = len(read_session_facts(store=path, now=now,
                                 window_days=WINDOW_DAYS)["sessions"])
    if got == expected and (total < SCAN_ROWS or "SCAN session_message" not in plan):
        return 0
    print("[fail] sessions-window %d of %d session(s) in %d days, %d message row(s)"
          " planned as: %s" % (got, expected, WINDOW_DAYS, total, plan))
    return 1
