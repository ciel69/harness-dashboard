#!/usr/bin/env python3
"""harness-ingest.py - one ingest pass, for the 15-minute producer to call.

`harness-sync.ps1` runs the producer on a timer and holds a lock; this script is
the one line it adds next to that call:

    py -3 <repo>\\scripts\\harness-ingest.py

It runs one telemetry ingest pass over the session store and prints the summary
as a single JSON line: `{"sessions", "spans", "cursor", "problems", "kiro"}`. The
`kiro` key is the Kiro half of the journal (`telemetry_wiring.backfill_kiro`):
`{"sessions", "spans", "warnings"}`, or `{"problems": [...]}` when it failed. The
wiring - which writer half, which store reader - is `harness/telemetry_wiring.py`,
so this script only decides *where*: the same `--db` / `--state-dir` resolution the
rest of the producer uses, so the timer and a manual run hit one file.

The pass never raises: a missing database, a missing store or an empty window
comes back as a summary with the reason in `problems` (and, for Kiro, in
`kiro.problems`), and the exit code stays 0 - a non-zero exit on a timer is how the
plane silently stops. Everything the caller needs is in the JSON.

Flags, all optional:

    --db PATH        the journal (default: the state dir's `harness.db`)
    --store PATH     the session store (default: `$HARNESS_OPENCODE_DB`, home)
    --state-dir DIR  where the outbox, the spool and the default store live
    --since ISO      ingest everything newer than this instead of the cursor

**`--push` (harness-in-vm R6.1/R6.3) - the VM's write path.** The journal lives in
the `harness` container, so this script may not open it (`--db` is ignored). The
pass writes the rows it would have written into this producer's own
`<state>/harness-ingest-spool-harness-ingest.jsonl`, one event per session row,
per span row and per cursor step - append-only, the event id assigned here
(sha1 of the kind and the row) so a second pass over the same window appends
nothing. The pusher sends that file to `POST /api/ingest/events`; the spool is the
only artefact this mode creates, and one report line is still printed per tick.
The default is push while `HARNESS_INGEST_TOKEN` is set (the VM's systemd
environment), direct otherwise (R6.6: the modes differ in environment values
only). `--direct` is the explicit direct path for mode A and the tests, and it is
the only path that opens the journal; it is also the only one that carries the
Kiro half, which plans against a live journal.
"""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.journal_writer.paths import (  # noqa: E402
    DB_NAME,
    now_iso,
    state_dir_of,
)

# `harness-ingest` is this producer's own name (R5.4): one file, one producer.
SOURCE = "harness-ingest"
SPOOL_NAME = "harness-ingest-spool-%s.jsonl" % SOURCE

PUSH_FLAG = "--push"
DIRECT_FLAG = "--direct"
# The token's presence is the VM's own switch (see the module docstring).
MODE_ENV = "HARNESS_INGEST_TOKEN"

# The three event kinds this producer writes; the cursor is one of them, so the
# producer needs no file beside its spool.
KIND_SESSION = "session"
KIND_SPAN = "span"
KIND_CURSOR = "ingest-cursor"

MODE_HELP = """\
modes (harness-in-vm R6.1/R6.3):

  push (the default while HARNESS_INGEST_TOKEN is set, i.e. inside the VM)
        the journal is not opened here; the pass appends its session and span
        rows as event lines to <state>/harness-ingest-spool-harness-ingest.jsonl
        and prints the same one-line summary.

  --push    select push mode explicitly.
  --direct  run the pass against the journal as before (mode A and the tests);
            this is the only path that opens the journal file and the only one
            that ingests the Kiro half.

"""


FLAGS_HELP = """\
flags:
  --db PATH        the journal in --direct (default: the state dir's harness.db;
                   ignored in push, where no journal is opened)
  --store PATH     the session store (default: $HARNESS_OPENCODE_DB, then home)
  --state-dir DIR  where the spool and the default store live
  --since ISO      ingest everything newer than this instead of the cursor
  -h, --help       this text
"""


class ModeConflict(Exception):
    """Both mode flags on one command line."""


# -- the command line ------------------------------------------------------ #


def _flag(argv, name):
    """The value after `--name`, or None; `--name=value` is accepted too."""
    for index, part in enumerate(argv):
        if part == name and index + 1 < len(argv):
            return argv[index + 1]
        if part.startswith(name + "="):
            return part.split("=", 1)[1]
    return None


def _state_dir(argv):
    """`--state-dir DIR`, else `state_dir_of` on an args-shaped carrier with `outbox`."""
    named = _flag(argv, "--state-dir")
    if named:
        return os.path.abspath(named)
    return state_dir_of(type("Args", (), {"outbox": None})())


def _without_modes(argv):
    """`(mode, rest)`: an explicit flag wins, else `HARNESS_INGEST_TOKEN` decides."""
    flags = {PUSH_FLAG: "push", DIRECT_FLAG: "direct"}
    seen = set()
    rest = []
    for part in argv:
        if part in flags:
            seen.add(flags[part])
        else:
            rest.append(part)
    if len(seen) > 1:
        raise ModeConflict("%s and %s are mutually exclusive" % (PUSH_FLAG, DIRECT_FLAG))
    if seen:
        return seen.pop(), rest
    return ("push" if os.environ.get(MODE_ENV) else "direct"), rest


def _print_help():
    sys.stdout.write(MODE_HELP)
    sys.stdout.write(FLAGS_HELP)


# -- the spool (push mode) ------------------------------------------------- #


def spool_path(state_dir):
    """This producer's one spool file: always the `-<source>` suffix (R12.5)."""
    return os.path.join(os.path.abspath(state_dir), SPOOL_NAME)


def _canonical(value):
    """One canonical JSON text, so the same row always hashes the same."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      default=str)


def _digest(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _valid_iso(value):
    """`value` when it is an aware ISO-8601 stamp the ingest route accepts, else None."""
    import datetime as dt

    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        moment = dt.datetime.fromisoformat(candidate)
    except ValueError:
        return None
    return text if moment.tzinfo is not None else None


class _Sink:
    """The open spool: the ids already there and the last cursor, read once."""

    def __init__(self, path):
        self.path = path
        self.ids = set()
        self.cursors = {}
        self._load()

    def _load(self):
        if not os.path.isfile(self.path):
            return
        with open(self.path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                if isinstance(event.get("id"), str):
                    self.ids.add(event["id"])
                if event.get("kind") == KIND_CURSOR:
                    payload = event.get("payload") or {}
                    if payload.get("key"):
                        self.cursors[payload["key"]] = payload.get("value")

    def append(self, event):
        """Append one line unless the id is already there; never rewrite (R5.4)."""
        if event["id"] in self.ids:
            return False
        with open(self.path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self.ids.add(event["id"])
        return True


def _row_event(kind, payload):
    """One row as an event line; the id is the kind plus the row, no clock in it."""
    return {"id": _digest("%s|%s" % (kind, _canonical(payload))), "kind": kind,
            "at": now_iso(), "taskKey": payload.get("task_key"), "payload": payload}


class _SpoolJournal:
    """The journal half of the pass, writing event lines instead of table rows.

    `harness/telemetry/ingest.py` takes its write half injected, so the pass runs
    unchanged: `connect` hands back the spool, every `write_*` appends the row it
    was given, and `rollup`/`reconcile` answer zero because neither has table rows
    to read here - the events carry the data, and the container owns the journal.
    """

    SPANS_WRITABLE = True

    def connect(self, db_path, problems):
        folder = os.path.dirname(db_path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        if not os.path.isfile(db_path):
            open(db_path, "a", encoding="utf-8").close()
        return _Sink(db_path)

    def close(self, sink):
        return None

    def read_cursor(self, sink, key):
        return sink.cursors.get(key)

    def write_cursor(self, sink, key, value, problems):
        sink.append(_row_event(KIND_CURSOR, {"key": key, "value": value}))

    def write_facts(self, sink, facts, problems):
        """One event per session fact; its own `spans` key goes to `write_spans`."""
        sessions = 0
        for fact in facts:
            row = {name: value for name, value in fact.items() if name != "spans"}
            sink.append(_row_event(KIND_SESSION, row))
            sessions += 1
        return {"sessions": sessions, "spans": 0}

    def write_spans(self, sink, fact, problems):
        """One event per span, in the same two shapes `ingest_target.write_spans` takes."""
        if fact.get("span_id") and not fact.get("id"):
            sink.append(_row_event(KIND_SPAN, fact))
            return 1
        written = 0
        for span in fact.get("spans") or []:
            sink.append(_row_event(KIND_SPAN, span))
            written += 1
        return written

    def rollup(self, sink, session_ids, problems):
        return 0

    def reconcile(self, sink, now, problems):
        return {"settled": 0, "byReason": {}, "kept": 0, "unverifiable": 0}


_SPOOL_JOURNAL = _SpoolJournal()


# -- the two modes --------------------------------------------------------- #


def direct_main(argv):
    """The pass against the journal, exactly as the timer has always run it."""
    from harness.telemetry_wiring import backfill_kiro, run

    db_arg = _flag(argv, "--db")
    db_path = (os.path.abspath(db_arg) if db_arg
               else os.path.join(_state_dir(argv), DB_NAME))
    state = _state_dir(argv)
    summary = run(db_path, store=_flag(argv, "--store"),
                  state_dir=state, since=_flag(argv, "--since"))
    # The Kiro half beside the runtime half: `kiro` is a new key, the existing
    # ones keep their meaning, and a failed Kiro pass is a `problems` entry there
    # rather than a second problem list or a non-zero exit.
    summary["kiro"] = backfill_kiro(db_path, state_dir=state)
    return _report(summary)


def push_main(argv):
    """The same pass, its rows appended to this producer's own spool."""
    from harness.telemetry.ingest import ingest
    from harness.telemetry_wiring import shipped

    state = _state_dir(argv)
    spool = spool_path(state)
    # The pass refuses a journal path that does not exist; the spool is created
    # empty here so the first tick writes into it rather than reporting `db-missing`.
    os.makedirs(os.path.dirname(spool), exist_ok=True)
    if not os.path.isfile(spool):
        open(spool, "a", encoding="utf-8").close()
    _journal, reader, registry = shipped(store=_flag(argv, "--store"), state_dir=state)
    summary = ingest(spool, store=_flag(argv, "--store"), state_dir=state,
                     since=_flag(argv, "--since"), journal=_SPOOL_JOURNAL,
                     reader=reader, registry=registry)
    summary["kiro"] = {"push": True,
                       "problems": ["the Kiro half plans against a journal: use --direct"]}
    return _report(summary)


def _report(summary):
    """One JSON line per tick, and exit code 0 - a timer's pass never fails it."""
    sys.stdout.write(json.dumps(summary, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


def main(argv=None):
    argv = [str(part) for part in (sys.argv[1:] if argv is None else argv)]
    if any(part in ("-h", "--help") for part in argv):
        _print_help()
        return 0
    try:
        mode, rest = _without_modes(argv)
    except ModeConflict as exc:
        sys.stderr.write("bad arguments: %s\n" % exc)
        return 2
    if mode == "direct":
        return direct_main(rest)
    return push_main(rest)


if __name__ == "__main__":
    sys.exit(main())
