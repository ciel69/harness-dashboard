"""Where the journal writer puts its file, and what it says while doing it.

`.opencode/specs/backend-structure/design.md`, W8: the writer moved out of
`scripts/harness-db.py` into this package, and the script stayed as the entry
point the orchestrator calls. This module is the leaf of the package: the
database path, the state directory the outbox lives in, the two lines the CLI
prints, and the two exceptions that carry an exit code.

The state directory is resolved here and nowhere else:

* an explicit `--outbox DIR` wins;
* then `$HARNESS_DB_STATE_DIR` (tests point it at a temp dir so they never
  touch the real queue);
* then `~/.config/opencode/state` - the same default the dashboard reads.

`harness/config.py` also names that default, but the writer keeps its own copy
on purpose: config imports a dozen sources, and the writer must stay a script
that runs before the dashboard is importable.
"""
import datetime as _dt
import json
import os
import sys

DB_NAME = "harness.db"
OUTBOX_NAME = "harness-db-outbox.jsonl"

# `db-write-failed:` and `outbox-failed:` are the two markers a wrapper greps for.
DB_WRITE_FAILED = "db-write-failed"
OUTBOX_FAILED = "outbox-failed"


class Unavailable(Exception):
    """The database cannot be opened, created or written (exit code 3)."""


class BadQuery(Exception):
    """The invocation is rejected before touching the database (exit code 2)."""


def now_iso():
    """UTC timestamp with microseconds, the same shape the state file uses."""
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def warn(message):
    """`db-write-failed:` must survive a wrapper that only captured the command's own stderr."""
    sys.stderr.write(message + "\n")
    sys.stderr.flush()


def default_state_dir():
    return os.path.join(os.path.expanduser("~"), ".config", "opencode", "state")


def db_path_of(args):
    """The journal file: explicit `--db`, then the state directory, then its default.

    `$HARNESS_DB_STATE_DIR` moves the whole state directory, the journal included -
    that is what lets a test, a probe or a second machine run the writer without
    touching the real `~/.config/opencode/state/harness.db`. Only `--db` is more
    specific than the directory, and `_persisted_db` remembers where this
    invocation resolved so a queued replay hits the same file.
    """
    path = getattr(args, "db", None)
    if path:
        return os.path.abspath(path)
    fallback = getattr(args, "_persisted_db", None)
    if fallback:
        return os.path.abspath(fallback)
    return os.path.join(state_dir_of(args), DB_NAME)


def persist_db(args):
    """Remember where this invocation wrote, so a queued replay hits the same file.

    The path is resolved from `--db` and the state directory *before* the
    attribute is set, so a value stored by an earlier call never decides it.
    """
    explicit = getattr(args, "db", None)
    path = os.path.abspath(explicit) if explicit else os.path.join(state_dir_of(args), DB_NAME)
    setattr(args, "_persisted_db", path)
    return path


def state_dir_of(args):
    """The state directory: explicit `--outbox`/`HARNESS_DB_STATE_DIR`, else the default.

    Tests point this at a temp dir so they never touch the real
    `~/.config/opencode/state/harness-db-outbox.jsonl`; the journal resolves
    through the same directory (`db_path_of`), so one override moves both.
    """
    explicit = getattr(args, "outbox", None)
    if explicit:
        return os.path.abspath(explicit)
    override = os.environ.get("HARNESS_DB_STATE_DIR")
    if override:
        return os.path.abspath(override)
    return default_state_dir()

def outbox_path_of(args):
    """The queue: `harness-db-outbox.jsonl` in the state directory.

    `--db P` only moves the DB; the queue stays where a later successful call will
    look for it. When the DB's own folder exists the queue lives there instead, so
    a per-test DB stays isolated; but a DB pointing at a folder that does not exist
    - a fresh machine, a moved state dir - must never take the queue with it.
    """
    db_folder = os.path.dirname(db_path_of(args))
    if getattr(args, "db", None) and os.path.isdir(db_folder):
        return os.path.join(db_folder, OUTBOX_NAME)
    return os.path.join(state_dir_of(args), OUTBOX_NAME)


def outbox_paths(args):
    """Every place a queue may have been written: next to the DB, then the state dir."""
    primary = outbox_path_of(args)
    fallback = os.path.join(state_dir_of(args), OUTBOX_NAME)
    return [primary] if fallback == primary else [primary, fallback]
