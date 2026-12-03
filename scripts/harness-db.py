#!/usr/bin/env python3
"""harness-db.py - the entry point kept for the orchestrator hooks.

The writer itself lives in `harness/journal_writer/` (see its `__init__` for the
module map). This script is on the exact path `orca-orch.ps1` and the hooks call,
so it adds the repository root to `sys.path`, hands the command line to the
package and returns its exit code unchanged: 0 written, 2 bad arguments, 3 the
database is unavailable.

Commands (unchanged):

    harness-db.py init
    harness-db.py task       --key K [--repo --task --spec --task-num --base --base-commit
                                      --branch --parent --status --created-at --closed-at
                                      --merged-at --merge-head --last-commit-at --last-commit-sha]
    harness-db.py dispatch   --id D --task K [--role --agent --runtime --model --brief
                                      --started-at --finished-at --exit-code --status
                                      --credits --cost-rub]
    harness-db.py gate       --id G --task K --kind routine|deep [--model --verdict
                                      --started-at --finished-at --credits]
    harness-db.py spec-item  --repo R --spec S --num N --marker " "|"~"|"x"
    harness-db.py session    --runtime R --session-id S --origin O --capability C [--dispatch-id
                              --task-key --repo --spec --agent --role --models-json --provider
                              --purpose --attribution-json --started-at --ended-at
                              --last-event-at --turns --tool-calls --tool-errors --tokens-in
                              --tokens-out --cache-read --cache-write --reasoning-tokens
                              --cost-rub --cost-kind --credits --credit-kind
                              --parent-session-id --join-kind --join-confidence --liveness
                              --attrs-json]
    harness-db.py span       --span-id K --session-id S --kind session|turn|tool|interaction
                              --capability C [--dispatch-id --task-key --repo --spec --runtime
                              --agent --model --ordinal --parent-span-id --started-at --ended-at
                              --duration-ms --status --error-class --finish-reason --tokens-in
                              --tokens-out --cache-read --cache-write --reasoning-tokens
                              --cost-rub --credits --ttft-ms --ttft-kind --tool-name
                              --tool-call-id --tool-ok --source-path --source-offset
                              --join-kind --join-confidence --attrs-json]
    harness-db.py judgement  --id J [--session-id --span-id --judge-model --rubric
                              --rubric-version --score --verdict --rationale --cost-rub
                              --evidence-path --created-at]
    harness-db.py telemetry-meta --key K --value V
    harness-db.py event      --kind K [--task KEY] [--payload-json JSON | --payload-file PATH]
    harness-db.py backfill   --ledger PATH --overhead PATH --state PATH
    harness-db.py query      --sql SQL | --name tasks-active|dispatching|gates-recent
    harness-db.py <command>  [--db PATH] [--dry-run]

Every writing command prints one line of JSON {"ok": true, "table": ..., "key": ...};
`--dry-run` prints {"ok": true, "dryRun": true, ...} and writes nothing at all.

**`--push` (harness-in-vm R6.1/R6.3) - the VM's write path.** The journal lives
inside the `harness` container, so a host process may not open it. In push mode
nothing here touches the journal: `event` and `dispatch` append one JSON line to
this producer's own `<state>/harness-ingest-spool-harness-db.jsonl` (append-only,
the event id assigned here) and `query --dispatch-id ID` reads
`GET /api/ingest/queries/sessions`. The pusher (`harness-watchdog.ps1`) sends the
spool in batches of 500 and advances its cursor only after a `2xx`, so a repeat of
the same line is harmless - the id is a client-side sha1 and the route is
idempotent on it.

The default is push while `HARNESS_INGEST_TOKEN` is set (the VM's systemd
environment), direct otherwise; the modes differ in environment values only
(R6.6). `--direct` is the explicit direct path for mode A and the tests, and it
is the only path that opens `harness.db`.

A command with no ingest route (`task`, `gate`, `session`, ...) is refused in
push mode rather than silently opening the journal: exit code 2 names `--direct`.
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

# A hook starts this script from anywhere, so the repository root goes first: the
# package it imports lives one level up.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.journal_writer import COMMANDS  # noqa: E402
from harness.journal_writer import main as direct_main  # noqa: E402
from harness.journal_writer import parse_args  # noqa: E402
from harness.journal_writer.paths import (  # noqa: E402
    BadQuery,
    emit,
    now_iso,
    state_dir_of,
)

# One spool file per producer (R5.4/R6.3): this script owns `harness-db` alone.
SOURCE = "harness-db"
SPOOL_NAME = "harness-ingest-spool-%s.jsonl" % SOURCE

PUSH_FLAG = "--push"
DIRECT_FLAG = "--direct"
# The token's presence is the VM's own switch: `provision.sh` installs it in
# `/etc/harness/ingest.env`, and tests or a Windows host never set it. No code
# path branches on a mode *name* -- only on this environment value (R6.6).
MODE_ENV = "HARNESS_INGEST_TOKEN"

# The two commands the ingest channel carries; everything else needs `--direct`.
PUSH_COMMANDS = ("event", "dispatch")
QUERY_COMMAND = "query"
TOKEN_HEADER = "X-Harness-Token"
SESSIONS_ROUTE = "/api/ingest/queries/sessions"

MODE_HELP = """\
modes (harness-in-vm R6.1/R6.3):

  push (the default while HARNESS_INGEST_TOKEN is set, i.e. inside the VM)
        the journal is not opened here. `event` and `dispatch` append one JSON
        line to <state>/harness-ingest-spool-harness-db.jsonl and
        `query --dispatch-id ID` reads GET /api/ingest/queries/sessions.
        Every other command answers exit 2; call it with --direct.

  --push    select push mode explicitly.
  --direct  open `harness.db` and write it as before (mode A and the tests); this
            is the only path that opens the journal file.

"""


class ModeConflict(Exception):
    """Both mode flags on one command line (exit code 2)."""


# -- mode ---------------------------------------------------------------- #


def split_mode(argv):
    """`(mode, argv_without_the_modes)`: an explicit flag wins, else the environment."""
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


def _command_of(argv):
    """The command word in `argv`, or None (the package parser reports the gap)."""
    for part in argv:
        if part in COMMANDS:
            return part
    return None


def _print_help():
    """The mode section first, then the package's own command list."""
    from harness.journal_writer import build_parser

    sys.stdout.write(MODE_HELP)
    sys.stdout.write(build_parser().format_help())


# -- the spool ------------------------------------------------------------ #


def spool_path(state_dir):
    """This producer's one spool file: always the `-<source>` suffix (R12.5)."""
    return os.path.join(os.path.abspath(state_dir), SPOOL_NAME)


def _state_dir(argv):
    """`--outbox DIR`, then `$HARNESS_DB_STATE_DIR`, then the default state dir."""
    outbox = None
    for index, part in enumerate(argv):
        if part == "--outbox" and index + 1 < len(argv):
            outbox = argv[index + 1]
        elif part.startswith("--outbox="):
            outbox = part.split("=", 1)[1]
    return state_dir_of(type("Args", (), {"outbox": outbox})())


def _canonical(value):
    """One canonical JSON text, so the same payload always hashes the same."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _spool_ids(path):
    """Every event id already in the spool; an unreadable line is skipped."""
    ids = set()
    if not os.path.isfile(path):
        return ids
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and isinstance(event.get("id"), str):
                ids.add(event["id"])
    return ids


def append_event(path, event):
    """Append one line, append-only; return False when the id is already there.

    No rewrite ever: the pusher reads with a cursor, and a rewritten file would
    silently drop a line appended between its read and its write (R5.4).
    """
    if event["id"] in _spool_ids(path):
        return False
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return True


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


# -- push: the two commands ------------------------------------------------ #


def _event_payload(args):
    """The event's payload object, or None; `--payload-json`/`--payload-file` as today."""
    payload = args.payload_json
    if payload is not None:
        try:
            value = json.loads(payload)
        except ValueError:
            raise BadQuery("--payload-json is not valid JSON")
    else:
        payload_file = getattr(args, "payload_file", None)
        if payload_file is None:
            return None
        if not os.path.isfile(payload_file):
            raise BadQuery("payload file not found: %s" % payload_file)
        try:
            with open(payload_file, "r", encoding="utf-8-sig") as handle:
                value = json.loads(handle.read())
        except (OSError, UnicodeDecodeError) as exc:
            raise BadQuery("payload file unreadable: %s: %s" % (payload_file, exc))
        except ValueError:
            raise BadQuery("--payload-file %s is not valid JSON" % payload_file)
    if value is not None and not isinstance(value, dict):
        # The ingest route carries an object or nothing (design, «Канал ingest»).
        raise BadQuery("a pushed event payload is a JSON object or absent")
    return value


def push_event(args):
    """One `event` line: the id is sha1(kind|at|task|payload), assigned here."""
    payload = _event_payload(args) or {}
    at = now_iso()
    event = {"id": _digest("event|%s|%s|%s" % (args.kind, at, _canonical(payload))),
             "kind": args.kind, "at": at, "taskKey": args.task_key,
             "payload": payload}
    return event


def push_dispatch(args):
    """One `dispatch` line: the id keys on the dispatch's own `--id` and payload.

    A repeat of the same invocation is the same event (the acceptance's
    "same `--id` does not duplicate"), while a later `--status finished` carries
    a different payload and therefore a different id.
    """
    payload = {"id": args.id, "task": args.task_key}
    for name in ("role", "agent", "runtime", "model", "brief", "started-at",
                 "finished-at", "exit-code", "status", "credits", "cost-rub",
                 "session-id", "join-kind", "capability"):
        value = getattr(args, name.replace("-", "_"), None)
        if value not in (None, ""):
            payload[name.replace("-", "_")] = value
    at = (_valid_iso(getattr(args, "finished_at", None))
          or _valid_iso(getattr(args, "started_at", None)) or now_iso())
    event = {"id": _digest("dispatch|%s|%s" % (args.id, _canonical(payload))),
             "kind": "dispatch", "at": at, "taskKey": args.task_key,
             "payload": payload}
    return event


def _push_write(args, argv):
    """Append the event, or print the plan on `--dry-run`; exit code 0 either way."""
    event = push_event(args) if args.command == "event" else push_dispatch(args)
    path = spool_path(_state_dir(argv))
    if args.dry_run:
        emit({"ok": True, "dryRun": True, "table": "events", "key": "",
              "spool": path, "event": event})
        return 0
    fresh = append_event(path, event)
    emit({"ok": True, "table": "events", "key": event["id"],
          "duplicate": not fresh, "spool": path})
    return 0


# -- push: the one read ---------------------------------------------------- #


def _flag(argv, name):
    """The value after `--name`, or None; `--name=value` is accepted too."""
    for index, part in enumerate(argv):
        if part == name and index + 1 < len(argv):
            return argv[index + 1]
        if part.startswith(name + "="):
            return part.split("=", 1)[1]
    return None


def push_query(argv):
    """`GET /api/ingest/queries/sessions` - the only journal read the host keeps."""
    from harness.config import stack_base

    if _flag(argv, "--sql") is not None or _flag(argv, "--name") is not None:
        sys.stderr.write("push-mode: arbitrary SQL has no ingest route; "
                         "use query --dispatch-id ID (or --direct)\n")
        return 2
    dispatch_id = _flag(argv, "--dispatch-id")
    token = os.environ.get(MODE_ENV) or ""
    if not token:
        sys.stderr.write("query-unavailable: %s is not set\n" % MODE_ENV)
        return 3
    url = stack_base("harness") + SESSIONS_ROUTE
    if dispatch_id:
        url += "?" + urllib.parse.urlencode({"dispatchId": dispatch_id})
    request = urllib.request.Request(url, headers={TOKEN_HEADER: token})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        sys.stderr.write("query-unavailable: %s: %s: %s\n"
                         % (url, type(exc).__name__, exc))
        return 3
    emit({"ok": True, "table": "sessions", "key": dispatch_id or "",
          "rows": body.get("sessions") or []})
    return 0


# -- the entry point ------------------------------------------------------- #


def push_main(argv):
    """Push mode: the two events, the one read, and nothing else."""
    command = _command_of(argv)
    if command == QUERY_COMMAND:
        return push_query(argv)
    try:
        args = parse_args(argv)
    except SystemExit as exc:  # argparse's own exit code (2 for a bad line, 0 for help)
        return int(exc.code or 0)
    except BadQuery as exc:
        sys.stderr.write("bad arguments: %s\n" % exc)
        return 2
    if args.command not in PUSH_COMMANDS:
        sys.stderr.write("push-mode: %r has no ingest route; call it with --direct\n"
                         % args.command)
        return 2
    try:
        return _push_write(args, argv)
    except BadQuery as exc:
        sys.stderr.write("bad arguments: %s\n" % exc)
        return 2


def main(argv=None):
    argv = [str(part) for part in (sys.argv[1:] if argv is None else argv)]
    if any(part in ("-h", "--help") for part in argv):
        _print_help()
        return 0
    try:
        mode, rest = split_mode(argv)
    except ModeConflict as exc:
        sys.stderr.write("bad arguments: %s\n" % exc)
        return 2
    if mode == "direct":
        return direct_main(rest)
    return push_main(rest)


if __name__ == "__main__":
    sys.exit(main())
