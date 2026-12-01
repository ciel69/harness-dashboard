"""The session-facts read's bound, run by `py -3 -m harness --selftest`.

`sources/sessions.read_session_facts` is cut to the block's thirty-day window
(`WINDOW_DAYS`) because the OpenCode store is one fifteen-gigabyte SQLite file:
the unwindowed pass measured 14.6 s and rebuilt the minute block about every
sixteen seconds, so the agents tab cycled loading -> loaded -> loading. This is
the check that keeps the window honest, with three arms -

* **recall** - the read must return exactly the sessions the window holds. A
  reader that stops windowing returns the store's whole history, and this arm
  goes red instead of the page turning into a spinner;
* **plan** - on a store of `SCAN_ROWS` message rows or more, the query that
  fetches a session's messages must be planned as an index search, never a full
  `SCAN session_message`: a store whose index vanished keeps every row and
  loses the speed the window buys;
* **materialised** - the block's read must answer from the table the ingest
  already wrote (`harness.db.sessions`) and stay under `MATERIALISED_BOUND`
  at `window_days=WINDOW_DAYS`: 4-5 s of store derivation against 0.030-0.056 s
  of table read on the same facts.

It prints one line, and only when it fails: `--selftest`'s green text is pinned
by `tests/fixtures/golden/selftest.txt`, and a pass must not move it. A store
that is absent or unreadable is unmeasured rather than a failure - a store is
allowed to vanish under the read, and a thin fixture is not a defect. A journal
without the table is unmeasured the same way: that machine falls back. A table
that holds rows of this runtime and answers nothing is a failure, and so is a
`FACT_COLUMNS` name the writer's schema lost: both put the block back on the
4-5 s derivation while every fact still looks right.
"""
from __future__ import annotations

import os
import sqlite3
import time

from harness.journal_writer.schema import COLUMNS as WRITER_COLUMNS
from harness.sources.journal import DB_FILE, open_db
from harness.sources.sessions import (_columns, _window, read_session_facts,
                                      resolve_store, SCAN_ROWS, WINDOW_DAYS)
from harness.sources.session_rows import FACT_COLUMNS, FACTS_RUNTIME
from harness.sources.session_rows import read_facts as materialised_facts

# The bound the block's read must stay under at `WINDOW_DAYS` (0.030-0.056 s
# measured): a 25x margin, so a slow machine is still inside it.
MATERIALISED_BOUND = 1.5

# The store the materialised arm passes to the reader: a path that cannot be a
# store, so an answer that carries rows proves the table served it, not the
# store (`store` is only ever opened on the fallback path).
NO_STORE = "no-store-for-the-materialised-arm.db"

# The columns the writer's `sessions` table has: its own `COLUMNS` view plus the
# two it names outside that list, the primary key and the stamp it refreshes.
WRITER_SESSIONS = frozenset(WRITER_COLUMNS["sessions"]) | {"id", "updated_at"}


def column_drift():
    """The `FACT_COLUMNS` names the writer's `sessions` table does not have.

    A drift here is invisible on the page: the read falls back to the 4-5 s store
    path and answers the same facts at the wrong cost, so nothing a screenshot or
    a shape test sees moves. The writer's own schema is what says so.
    """
    return [name for name in FACT_COLUMNS if name not in WRITER_SESSIONS]


def written_rows(state):
    """How many rows of this runtime the journal's `sessions` holds, or None.

    None is "no journal, or no such table" - unmeasured, the machine falls back.
    Zero is the fresh-journal case: nothing has been written, so there is nothing
    the read could have served.
    """
    path = os.path.join(state, DB_FILE) if state else None
    connection = open_db(path)
    if connection is None:
        return None
    try:
        return connection.execute("select count(*) from sessions where runtime = ?",
                                  (FACTS_RUNTIME,)).fetchone()[0]
    except sqlite3.Error:
        return None
    finally:
        connection.close()


def session_window(paths=None, store=None, state_dir=None, now=None):
    """0 when the read is bounded and served from the table, 1 when it is not."""
    paths = paths or {}
    return (_store_arm(paths, store, state_dir, now)
            or _materialised_arm(paths, state_dir, now))


def _store_arm(paths, store=None, state_dir=None, now=None):
    """0 when the store derivation is windowed and planned, 1 when it is not."""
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


def _materialised_arm(paths, state_dir=None, now=None):
    """0 when the block's read is served by the table inside the bound, else 1.

    The store is a path that cannot hold a store (`NO_STORE`): the reader only
    opens it on its fallback (and for the `session_v2` header, which it cannot
    have here), so facts coming back at all prove the materialised branch
    answered them. A journal without the table is unmeasured; a table that holds
    rows of this runtime and answers nothing is a failure, because the read has
    silently fallen back to the 4-5 s derivation.
    """
    drift = column_drift()
    if drift:
        print("[fail] sessions-materialised FACT_COLUMNS names %s, which the writer's"
              " `sessions` table has not: the block is back on the store derivation"
              % ", ".join(drift))
        return 1
    state = state_dir or paths.get("state_dir")
    served = materialised_facts(state, now=now, window_days=WINDOW_DAYS)
    if served is None:
        written = written_rows(state)
        if written:
            print("[fail] sessions-materialised the `sessions` table holds %d %s row(s)"
                  " and the materialised read answered none" % (written, FACTS_RUNTIME))
            return 1
        return 0
    started = time.perf_counter()
    result = read_session_facts(store=os.path.join(state or "", NO_STORE),
                                state_dir=state, now=now,
                                window_days=WINDOW_DAYS, materialised=True)
    spent = time.perf_counter() - started
    if len(result["sessions"]) != len(served) or spent > MATERIALISED_BOUND:
        print("[fail] sessions-materialised %d of %d row(s) in %.3f s at %d days"
              " (bound %.1f s), warnings: %s"
              % (len(result["sessions"]), len(served), spent, WINDOW_DAYS,
                 MATERIALISED_BOUND, ", ".join(result["warnings"]) or "none"))
        return 1
    return 0
