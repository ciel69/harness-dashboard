"""The queue of writes the database refused, and the drain-before-write rule.

When `connect` fails - a missing folder, a read-only home, a locked file - the
invocation is appended to `harness-db-outbox.jsonl` and the command exits 3 with
`db-write-failed:` on stderr. Every later successful command drains that queue
first, so a lost write lands out of order but never disappears.

The queue is a plain JSONL file: one `{"at", "argv", "db"}` per line. It is read
tolerantly (a line that is not a JSON object with a non-empty `argv` list is
skipped, never fatal) and truncated only for the files the drain actually read,
so a queue a concurrent hook is writing to keeps its new lines.
"""
import json
import os

from harness.journal_writer.paths import (
    OUTBOX_FAILED,
    OUTBOX_NAME,
    db_path_of,
    now_iso,
    outbox_path_of,
    outbox_paths,
    state_dir_of,
    warn,
)


def outbox_append(args, argv):
    """Record an invocation whose database was unavailable. Never raises.

    The queue is written to `outbox_path_of`; when that file cannot be created
    (a read-only home, a missing volume) the state directory is tried next, and if
    that also fails `outbox-failed:` goes to stderr. The call still exits 3 either
    way - a lost write is reported, never hidden.
    """
    line = json.dumps({"at": now_iso(), "argv": argv, "db": db_path_of(args)},
                      ensure_ascii=False)
    candidates = [outbox_path_of(args)]
    fallback = os.path.join(state_dir_of(args), OUTBOX_NAME)
    if fallback not in candidates:
        candidates.append(fallback)
    for target in candidates:
        try:
            with open(target, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            return True
        except OSError:
            continue
    warn("%s: could not queue %r in %s"
         % (OUTBOX_FAILED, argv[:1], " or ".join(candidates)))
    return False


def outbox_entries(args, only=None):
    """Every queued line as `(path, entry)`; `only` restricts it to files seen earlier."""
    entries = []
    for path in outbox_paths(args):
        if only is not None and path not in only:
            continue
        for entry in _read_outbox_file(path):
            entries.append((path, entry))
    return entries


def _read_outbox_file(path):
    if not os.path.exists(path):
        return []
    entries = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw in handle:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    entry = json.loads(raw)
                except ValueError:
                    continue
                argv = entry.get("argv") if isinstance(entry, dict) else None
                if isinstance(argv, list) and argv:
                    entries.append([str(part) for part in argv])
    except OSError:
        return []
    return entries


def outbox_clear(args, paths=None):
    """Empty the queue files; a file that cannot be truncated is left for the next run."""
    for path in (paths if paths is not None else [outbox_path_of(args)]):
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            pass


def strip_flags(argv):
    """An outbox argv minus the global flags: it replays against this DB, for real."""
    out, skip = [], False
    for part in argv:
        if skip:
            skip = False
            continue
        if part == "--dry-run":
            continue
        if part in ("--db", "--outbox"):
            skip = True
            continue
        if part.startswith("--db=") or part.startswith("--outbox="):
            continue
        out.append(part)
    return out


def rewrite_leftover(paths_entries):
    """Put back the lines a drain could not replay, one file at a time.

    `outbox_clear` already truncated every file the drain touched, so a leftover
    is re-appended with a fresh `at` stamp - the queue is a list of invocations,
    not an audit log.
    """
    for path, entry in paths_entries:
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"at": now_iso(), "argv": entry},
                                        ensure_ascii=False) + "\n")
        except OSError:
            pass
