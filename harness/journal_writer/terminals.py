"""`journal_writer/terminals.py` - the presence snapshot, read, never called out for.

`.opencode/specs/harness-in-vm/design.md`, «Присутствие агентов push'ем»: the
live-terminal list is no longer taken from the Orca CLI. The sender
(`harness-watchdog.ps1`) pushes a snapshot over `POST /api/ingest/presence`, the
ingest writes it into the `presence` table, and this module is the read half:
`live_terminal_titles()` answers the dispatch reconcile's "which terminals are
alive", and `rows()` hands the block `agents.presence` one row per terminal with
its age. Nothing here starts a process, so `tests/test_layering.py` no longer
lists this file among the places one may be started.

The rule the caller depends on is *unverifiable*, not *empty*: `None` means "the
answer could not be read" - no journal, no snapshot at all, or no snapshot newer
than `HARNESS_PRESENCE_TTL_SECONDS` (default 900) - and then no row is closed by
age. An empty list would be a claim that no worker is alive, which this module is
never allowed to make on the strength of a missing answer. A terminal is
confirmed only while a snapshot keeps naming it: `confirmed` is
`ageSeconds <= TTL` and the database has no "alive" column to invent one from.
Rows are never deleted once stale: their age is data, and `rows()` reports it.

The journal is read through `sources/journal` - `open_db` for the same `mode=ro`,
direct read the dashboard already uses for its own database, and its `db_rows`
helper for the rows - so this module never imports `sqlite3` (R6.4), writes
nothing, and `tests/test_readonly.py` needs no exception for it.
"""
from __future__ import annotations

import datetime as dt
import os

from harness.journal_writer.paths import DB_NAME, db_path_of
from harness.journal_writer.schema import PRESENCE_COLUMNS
from harness.sources.journal import db_rows, open_db
from harness.util.timeutil import parse_ts

# The snapshot's lifetime. The ingest's `IngestConfig.presence_ttl_seconds` reads
# the same variable, so the writer and this reader cannot disagree about "fresh".
TTL_ENV = "HARNESS_PRESENCE_TTL_SECONDS"
DEFAULT_TTL_SECONDS = 900

# The `harness-store` volume the container mounts the journal on (design,
# «Хранилище»; R6.1). When it is present this process *is* the journal's owner, so
# the reader takes the same file `app/cli.py:ingest_config` hands the ingest; on a
# bare host and in every test the volume is absent and the path map decides.
STORE_DIR = "/var/lib/harness"

# `db_path_of` reads `db`, `_persisted_db` and `outbox` off an args-shaped object;
# this reader has no command line, so it passes the empty one.
_ARGS = type("PresenceArgs", (), {"db": None, "_persisted_db": None, "outbox": None})


def _journal_path():
    """The journal this process reads: the mounted store, else the state directory."""
    if os.path.isdir(STORE_DIR):
        return os.path.join(STORE_DIR, DB_NAME)
    return db_path_of(_ARGS())


def _ttl_seconds():
    """`HARNESS_PRESENCE_TTL_SECONDS`, or 900 when unset or unparsable."""
    raw = os.environ.get(TTL_ENV)
    text = "" if raw is None else str(raw).strip()
    if not text:
        return DEFAULT_TTL_SECONDS
    try:
        return int(text)
    except ValueError:
        return DEFAULT_TTL_SECONDS


def _moment(now):
    """The caller's clock as an aware datetime: None is the wall clock, a stamp parses."""
    if now is None:
        return dt.datetime.now(dt.timezone.utc)
    if isinstance(now, dt.datetime):
        return now if now.tzinfo is not None else now.replace(tzinfo=dt.timezone.utc)
    return parse_ts(now)


def _age_seconds(stamp, moment):
    """`moment - stamp` in whole seconds, or None when either cannot be parsed."""
    then = parse_ts(stamp)
    if then is None or moment is None:
        return None
    return int((moment - then).total_seconds())


def _presence_rows(db_path=None):
    """Every row of `presence` as a dict, or None when there is no readable snapshot.

    A missing journal, a locked file and a journal without the table (a version 1
    file) are all `None`: the caller must not read "unreadable" as "nobody alive".
    Rows are ordered by `handle`, so two reads of one snapshot agree. `db_path`
    names the journal explicitly; `None` keeps the module's own resolution.
    """
    conn = open_db(db_path or _journal_path())
    if conn is None:
        return None
    try:
        return db_rows(
            conn,
            "SELECT %s FROM presence ORDER BY handle" % ", ".join(PRESENCE_COLUMNS))
    except Exception:  # noqa: BLE001 - a locked, v1 or half-written file is unreadable
        return None
    finally:
        conn.close()


def live_terminal_titles(now=None):
    """The `title` of every terminal a fresh snapshot names, or `None`.

    Fresh means `now - received_at <= TTL`. With no snapshot, no readable
    journal, or nothing fresh left, the answer is `None` and the caller keeps
    every aged dispatch `running` and reports `terminals-unverifiable` - the
    conservative answer the design picks. The list is never `[]` because a
    snapshot is missing: a snapshot that names terminals names at least one title
    (the column is `NOT NULL`), so an empty answer can only mean "unreadable".
    """
    moment = _moment(now)
    ttl = _ttl_seconds()
    found = _presence_rows()
    if not found:
        return None
    titles = []
    for row in found:
        age = _age_seconds(row.get("received_at"), moment)
        if age is None or age > ttl:
            continue
        titles.append(row["title"])
    return titles or None


def rows(now=None, db_path=None):
    """The block's presence rows: the snapshot columns plus `confirmed`/`ageSeconds`.

    One dict per row, in `handle` order, with the table's own column names and the
    two computed ones the page needs: `ageSeconds` (`now - received_at`, may be
    None for an unparsable stamp) and `confirmed` (`ageSeconds <= TTL`). A stale
    row stays in the list with `confirmed: false` - it is evidence, not noise.

    `db_path` names the journal file explicitly. A caller that owns the store - the
    acceptance probes, each over its own throwaway journal - must pass it, because
    `_journal_path()` prefers the mounted `/var/lib/harness` over the environment
    inside the container and would otherwise read the container's own store.

    `None` when the presence table cannot be read at all; `[]` when it was read
    and holds no snapshot yet. The two are different answers to the page: "not
    configured" and "no terminal named".
    """
    moment = _moment(now)
    ttl = _ttl_seconds()
    found = _presence_rows(db_path)
    if found is None:
        return None
    return [_row(row, moment, ttl) for row in found]


def _row(row, moment, ttl):
    """One presence row as the block takes it."""
    age = _age_seconds(row.get("received_at"), moment)
    return {
        "handle": row.get("handle"),
        "title": row.get("title"),
        "status": row.get("status"),
        "last_output_at": row.get("last_output_at"),
        "dispatch_id": row.get("dispatch_id"),
        "received_at": row.get("received_at"),
        "source": row.get("source"),
        "dispatch_known": bool(row.get("dispatch_known")),
        "confirmed": age is not None and age <= ttl,
        "ageSeconds": age,
    }


__all__ = ["live_terminal_titles", "rows"]
