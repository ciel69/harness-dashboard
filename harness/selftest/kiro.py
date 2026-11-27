"""The Kiro credit reconciliation, printed (group: `py -3 serve.py --selftest-kiro`).

`.opencode/specs/metrics-kiro-ingest` task 4, `design.md` «Кредиты» and
Requirements 3.1-3.5. The journal now carries the Kiro sessions the ingest wrote
(`sessions.runtime='kiro'`, `credits`, `attrs_json.credit_source`). This group
answers one question about them, with its numbers named:

* **window** - the last 30 days by `sessions.started_at`, `runtime='kiro'`;
* **left side (`journal`)** - `SUM(credits)` over that window restricted to
  `attrs_json.credit_source = 'creditSplit'`;
* **right side (`anchor`)** - an **independent** recount of the same anchor: the
  last `creditSplit.main` per session, read from `messages.jsonl` by this module's
  own code. It must **not** call `_kiro_events.credits`
  (`Requirement 3.2`): a check that reuses the writer's own function proves
  nothing about the writer. This reader is deliberately a second reading of the
  same corpus, kept small and readable on purpose - it is what a test measures the
  writer against;
* **`delta%`** between the two; the line passes when `delta% <= 1`;
* **`usageSummarySessions`** - sessions whose credits came from `usage_summary`,
  outside the delta and named as a counter;
* **`unpriced`** - `credit_source='none'` sessions, never counted as zero; a
  warning `kiro-credits-unmeasured:<n>` is printed when it is above zero.

The group reads the live state directory (the journal) and the live Kiro store,
exactly as `pricing` and `reconcile` read theirs: both are resolved here, the
journal through the read-only source and `messages.jsonl` with one `open` per
session. A missing journal or store is the documented empty state, not a failure.
"""
import datetime as dt
import json
import os
import sqlite3

from harness.sources.journal import db_available, open_db

# The window of the reconciliation: the last 30 days by `started_at` (3.1).
WINDOW_DAYS = 30

# The pass criterion, in percent (3.1).
TOLERANCE_PCT = 1.0

# The `attrs_json.credit_source` values the two sides are built from (3.2, 3.4).
SPLIT, SUMMARY, NONE = "creditSplit", "usageSummary", "none"

# The metadata key that carries Kiro's own running total, and the event kind the
# store writes it as - `_kiro_events`'s own vocabulary, restated here so the
# reader does not import the writer's function (`Requirement 3.2`).
CREDIT_SPLIT, METADATA = "creditSplit", "session_metadata"


def _rows(conn, sql, params=()):
    """One SELECT as dicts; a broken journal raises and its caller reports it."""
    cursor = conn.execute(sql, params)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _attrs(value):
    """One stored `attrs_json` as a dict; anything unreadable (or nothing) is `{}`."""
    if isinstance(value, dict):
        return dict(value)
    if not isinstance(value, str):
        return {}
    try:
        parsed = json.loads(value)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _sessions(db_path, since):
    """The Kiro sessions of the window, as `{session_id: (credits, source)}`.

    `credits` is the stored `sessions.credits` (`None` when the row has none) and
    `source` the row's `attrs_json.credit_source`. The window is the caller's
    `since`; `started_at` is compared as text, which is the stored ISO-8601 UTC
    form the ingest writes.

    A journal **without a `sessions` table** is the empty state, not a failure: a
    fixture or a pre-ingest journal has tables the writer never created, and "no
    Kiro sessions ingested yet" is a real state (the group reports zero, not an
    error). Any other `sqlite3` error is a genuinely unreadable journal and is
    reported as such by the caller.
    """
    conn = open_db(db_path) if db_path else None
    if conn is None:
        return None
    try:
        rows = _rows(conn, "SELECT session_id, credits, attrs_json FROM sessions "
                           " WHERE runtime = 'kiro' AND started_at >= ?", (since,))
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower():
            return {}
        return None
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    found = {}
    for row in rows:
        credits = row.get("credits")
        if isinstance(credits, bool) or not isinstance(credits, (int, float)):
            credits = None
        else:
            credits = float(credits)
        found[row.get("session_id")] = (credits, _attrs(row.get("attrs_json")).get("credit_source"))
    return found


def _anchor(path, session_id=None):
    """The last `creditSplit.main` of one `messages.jsonl`, or None.

    **This is the independent recount** (`Requirement 3.2`): it opens the file
    itself and walks its lines, keeping the last `session_metadata` `creditSplit`
    whose `main` is a number. It deliberately does not import
    `_kiro_events.credits` - a check that reuses the writer's own reader would
    agree with the writer by construction.
    """
    try:
        handle = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        return None
    last = None
    with handle:
        for line in handle:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            body = record.get("payload")
            if not isinstance(body, dict) or body.get("type") != METADATA:
                continue
            if body.get("key") != CREDIT_SPLIT:
                continue
            value = body.get("value")
            main = value.get("main") if isinstance(value, dict) else None
            if isinstance(main, (int, float)) and not isinstance(main, bool):
                last = float(main)
    return last


def _store_root(root=None):
    """The Kiro sessions root: the argument, else `~/.kiro/sessions`."""
    if root:
        return str(root)
    return os.path.join(os.path.expanduser("~"), ".kiro", "sessions")


def _session_dirs(root):
    """Every session directory holding a `messages.jsonl`, keyed by session id.

    The live store is `<root>/<hash>/<sess_id>/`; a directory that itself holds a
    `messages.jsonl` is a session and is not descended into. The id is
    `session.json`'s `id`, else the folder name - the same identity the ingest
    keys `sessions.session_id` on.
    """
    found = {}
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return found
    for name in names:
        top = os.path.join(root, name)
        if not os.path.isdir(top):
            continue
        candidates = [top]
        if not os.path.isfile(os.path.join(top, "messages.jsonl")):
            try:
                candidates = [os.path.join(top, child) for child in sorted(os.listdir(top))
                              if os.path.isfile(os.path.join(top, child, "messages.jsonl"))]
            except OSError:
                continue
        for directory in candidates:
            if not os.path.isfile(os.path.join(directory, "messages.jsonl")):
                continue
            found[_dir_id(directory)] = os.path.join(directory, "messages.jsonl")
    return found


def _dir_id(directory):
    """A session directory's id: `session.json`'s `id`, else the folder's name."""
    path = os.path.join(directory, "session.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            row = json.load(handle)
    except (OSError, ValueError):
        row = {}
    value = row.get("id") if isinstance(row, dict) else None
    text = value.strip() if isinstance(value, str) else ""
    return text or os.path.basename(str(directory).rstrip("/\\"))


def _delta_pct(left, right):
    """`|left - right| / |right| * 100`, or None when the anchor is the zero total.

    A zero right side with a zero left side is 0%; a zero anchor against a
    non-zero journal cannot be a percentage, and `None` is published for it -
    the line then fails, because an anchor of zero cannot confirm a figure.
    """
    if right == 0:
        return 0.0 if left == 0 else None
    return abs(left - right) / abs(right) * 100.0


def _since(now_iso, days=WINDOW_DAYS):
    """The window's lower bound: `now - days`, in the stored `started_at` form."""
    moment = dt.datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
    return (moment - dt.timedelta(days=days)).isoformat().replace("+00:00", "Z")


def _now(stamp=None):
    """The reference clock as `2026-11-27T12:00:00Z`; the real UTC clock when none."""
    if stamp:
        return stamp
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def kiro(paths, root=None, now=None):
    """The credit reconciliation report, one line per number (`--selftest-kiro`).

    `paths` is the resolved path map (`{"db": ...}`); `root` overrides the Kiro
    sessions root (a fixture or a copy); `now` makes the 30-day window repeatable.
    Returns the number of failing lines - `0` is the pass. A missing journal or
    store is the documented empty state and not a failure; an unreadable journal
    is.
    """
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-9s %-20s %s" % ("[ok]  " if ok else "[fail]", "kiro", name, text))

    paths = paths or {}
    db_path = paths.get("db")
    since = _since(_now(now))

    info = db_available(db_path) if db_path else {"present": False}
    if not info.get("present"):
        report(True, "journal", "absent - empty state allowed (%s)" % (db_path or "no db path"))
        return failures
    sessions = _sessions(db_path, since)
    if sessions is None:
        report(False, "journal", "present but unreadable (%s)" % db_path)
        return failures

    store = _store_root(root)
    if not os.path.isdir(store):
        report(True, "anchor", "store absent - empty state allowed (%s)" % store)
        return failures
    directories = _session_dirs(store)

    journal = 0.0
    anchor = 0.0
    split_sessions = 0
    summary_sessions = 0
    unpriced = 0
    missing_in_store = 0
    for session_id, (credits, source) in sessions.items():
        if source == SPLIT:
            split_sessions += 1
            journal += credits or 0.0
            recount = _anchor(directories[session_id]) if session_id in directories else None
            if recount is None:
                # A `creditSplit` row whose stream is gone cannot be confirmed:
                # the anchor is left short, so the delta exposes the gap instead
                # of the recount agreeing with the journal by construction.
                missing_in_store += 1
            else:
                anchor += recount
        elif source == SUMMARY:
            summary_sessions += 1
        elif source == NONE:
            unpriced += 1

    delta = _delta_pct(journal, anchor)
    report(delta is not None and delta <= TOLERANCE_PCT, "delta%",
           "journal %.4f vs anchor %.4f credit(s) over %d creditSplit session(s): "
           "delta%% %s (tolerance %.0f%%)" % (
               journal, anchor, split_sessions,
               "n/a" if delta is None else "%.4f" % delta, TOLERANCE_PCT))
    report(True, "journal", "%.4f credit(s) from %d session(s) with credit_source='creditSplit'" % (
        journal, split_sessions))
    report(True, "anchor", "%.4f credit(s) recounted as the last creditSplit.main of %d session(s)%s" % (
        anchor, split_sessions - missing_in_store,
        "" if not missing_in_store
        else "; %d stream(s) missing and left out of the anchor" % missing_in_store))
    report(True, "usageSummarySessions",
           "%d session(s) from usage_summary, outside the delta" % summary_sessions)
    report(True, "unpriced",
           "%d session(s) with credit_source='none' (never counted as zero)" % unpriced)
    if unpriced > 0:
        print("       warning: kiro-credits-unmeasured:%d" % unpriced)
    return failures
