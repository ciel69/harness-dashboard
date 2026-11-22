"""The command line: `[--db P] [--outbox D] [--dry-run] <command> …` in any order.

`--db` and `--outbox` are accepted on either side of the command word, because the
orchestrator writes `harness-db.py --db P task …` and a human writes
`harness-db.py task … --db P`. argparse keeps the last action per dest and would
let a subcommand's default shadow a root flag, so `parse_args` moves every
pre-command flag behind the command word instead of declaring the flags twice.

`main` is the one place an exit code is decided:

* 0 - written (or the plan printed);
* 2 - bad arguments, including a `sqlite3` command line that degenerated into a
  bare path;
* 3 - the database is unavailable, or the write failed. A dry run never queues
  anything; a real one appends the invocation to the outbox before returning.

Every successful non-`query` command drains the queue first, so a write the last
invocation lost lands before this one.
"""
import argparse
import os
import sqlite3
import sys

from harness.journal_writer.commands import HANDLERS, READ_ONLY_VERBS  # noqa: F401
from harness.journal_writer.outbox import (
    outbox_append,
    outbox_clear,
    outbox_entries,
    outbox_paths,
    rewrite_leftover,
    strip_flags,
)
from harness.journal_writer.paths import (
    DB_WRITE_FAILED,
    BadQuery,
    Unavailable,
    db_path_of,
    emit,
    persist_db,
)
from harness.journal_writer.schema import (
    QUERY_PRESETS,
    connect as open_connection,
    ensure_schema,
    finish,
    shutdown,
)

COMMANDS = ("init", "task", "dispatch", "gate", "spec-item", "session", "span",
            "judgement", "telemetry-meta", "event", "backfill", "query")

# `query` is read-only and `init` is unnecessary: the schema exists by definition
# once a connection succeeds.
REPLAYABLE = {"task", "dispatch", "gate", "spec-item", "session", "span", "judgement",
              "telemetry-meta", "event", "backfill"}

# The optional `session` flags, in the design's column order: every column that is
# not the primary key (`--runtime` + `--session-id` build it) or required
# (`--origin`, `--capability`).
TRACE_FLAGS = ["dispatch-id", "task-key", "repo", "spec", "agent", "role",
               "models-json", "provider", "purpose", "attribution-json",
               "started-at", "ended-at", "last-event-at", "turns", "tool-calls",
               "tool-errors", "tokens-in", "tokens-out", "cache-read",
               "cache-write", "reasoning-tokens", "cost-rub", "cost-kind",
               "credits", "credit-kind", "parent-session-id", "join-kind",
               "join-confidence", "liveness", "attrs-json"]

# The optional `span` flags: identity and `kind`/`capability` are required above.
SPAN_FLAGS = ["dispatch-id", "task-key", "repo", "spec", "runtime", "agent", "model",
              "ordinal", "parent-span-id", "started-at", "ended-at", "duration-ms",
              "status", "error-class", "finish-reason", "tokens-in", "tokens-out",
              "cache-read", "cache-write", "reasoning-tokens", "cost-rub", "credits",
              "ttft-ms", "ttft-kind", "tool-name", "tool-call-id", "tool-ok",
              "source-path", "source-offset", "join-kind", "join-confidence",
              "attrs-json"]


class CleanArgParser(argparse.ArgumentParser):
    """argparse that answers a bad command line with exit code 2, not 1."""

    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: error: %s\n" % (self.prog, message))
        raise SystemExit(2)


def build_parser():
    """The one parser. `--db`/`--outbox`/`--dry-run` are accepted before or after the command."""
    common = CleanArgParser(add_help=False)
    common.add_argument("--db", metavar="PATH", default=None,
                        help="override the database location")
    common.add_argument("--outbox", metavar="DIR", default=None,
                        help="state directory holding harness-db-outbox.jsonl "
                             "(default: ~/.config/opencode/state, or $HARNESS_DB_STATE_DIR)")
    common.add_argument("--dry-run", action="store_true", default=False,
                        help="write nothing")

    parser = CleanArgParser(prog="harness-db.py",
                            description="Write and read state/harness.db (schema_version 2).")
    # A root copy of these flags is rejected on purpose: argparse keeps the last
    # action per dest, so a root `--db` would be overwritten by the subcommand's
    # default. `main` moves the flags behind the command before parsing, so both
    # `--db P task …` and `task … --db P` work without a confusing shadow.
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    sub.required = True

    sub.add_parser("init", parents=[common], help="create the schema (idempotent)")

    # No `--task`/`--task-num` column takes the dest `task`: argparse maps
    # `--task` to `args.task`, and that dest is the subcommand name.
    task = sub.add_parser("task", parents=[common], help="upsert a task row")
    task.add_argument("--key", required=True)
    task.add_argument("--task", dest="task_slug")
    for name in ["repo", "spec", "task-num", "base", "base-commit", "branch", "parent",
                 "status", "created-at", "closed-at", "merged-at", "merge-head",
                 "last-commit-at", "last-commit-sha"]:
        task.add_argument("--" + name)

    dispatch = sub.add_parser("dispatch", parents=[common], help="upsert a dispatch row")
    dispatch.add_argument("--id", required=True)
    dispatch.add_argument("--task", dest="task_key", required=True)
    for name in ["role", "agent", "runtime", "model", "brief", "started-at",
                 "finished-at", "exit-code", "status", "credits", "cost-rub",
                 "session-id", "join-kind", "capability"]:
        dispatch.add_argument("--" + name)

    gate = sub.add_parser("gate", parents=[common], help="upsert a gate row")
    gate.add_argument("--id", required=True)
    gate.add_argument("--task", dest="task_key", required=True)
    gate.add_argument("--kind", required=True, choices=["routine", "deep"])
    for name in ["model", "verdict", "started-at", "finished-at", "credits"]:
        gate.add_argument("--" + name)

    spec_item = sub.add_parser("spec-item", parents=[common], help="upsert a spec item marker")
    spec_item.add_argument("--repo", required=True)
    spec_item.add_argument("--spec", required=True)
    spec_item.add_argument("--num", required=True)
    spec_item.add_argument("--marker", required=True, choices=[" ", "~", "x"])

    # The trace tables of schema v2. One flag per design column that a caller can
    # name; the three `dispatches` additions keep their names (`--session-id`,
    # `--join-kind`, `--capability`) on `dispatch` itself.
    session = sub.add_parser("session", parents=[common], help="upsert a trace session")
    session.add_argument("--runtime", required=True)
    session.add_argument("--session-id", required=True)
    session.add_argument("--origin", required=True)
    session.add_argument("--capability", required=True)
    for name in TRACE_FLAGS:
        session.add_argument("--" + name)

    span = sub.add_parser("span", parents=[common], help="upsert a trace span")
    span.add_argument("--span-id", required=True)
    span.add_argument("--session-id", required=True)
    span.add_argument("--kind", required=True,
                      choices=["session", "turn", "tool", "interaction"])
    span.add_argument("--capability", required=True)
    for name in SPAN_FLAGS:
        span.add_argument("--" + name)

    judgement = sub.add_parser("judgement", parents=[common], help="upsert a judge verdict")
    judgement.add_argument("--id", required=True)
    for name in ["session-id", "span-id", "judge-model", "rubric", "rubric-version",
                 "score", "verdict", "rationale", "cost-rub", "evidence-path",
                 "created-at"]:
        judgement.add_argument("--" + name)

    telemetry_meta = sub.add_parser("telemetry-meta", parents=[common],
                                    help="upsert one ingest watermark row")
    telemetry_meta.add_argument("--key", required=True)
    telemetry_meta.add_argument("--value", required=True)

    event = sub.add_parser("event", parents=[common], help="append one event")
    event.add_argument("--kind", required=True)
    event.add_argument("--task", dest="task_key")
    # A file on purpose: PowerShell 5.1 splits an inline `--payload-json` value on
    # spaces, so `"verdict": "CHANGES REQUESTED"` silently lost the whole event.
    source = event.add_mutually_exclusive_group()
    source.add_argument("--payload-json")
    source.add_argument("--payload-file", metavar="PATH",
                        help="read the JSON payload from PATH (UTF-8, BOM tolerated)")

    backfill = sub.add_parser("backfill", parents=[common],
                              help="import ledger, overhead and state rows")
    backfill.add_argument("--ledger")
    backfill.add_argument("--overhead")
    backfill.add_argument("--state", default=None)

    query = sub.add_parser("query", parents=[common], help="read rows as JSON")
    selector = query.add_mutually_exclusive_group(required=True)
    selector.add_argument("--sql")
    selector.add_argument("--name", choices=sorted(QUERY_PRESETS))
    return parser


def _split_argv(argv):
    """`(flags_before_command, command, rest)` - the command word may sit anywhere."""
    for index, part in enumerate(argv):
        if part in COMMANDS:
            return argv[:index], part, argv[index + 1:]
    return list(argv), None, []


def _scan_flags(parts, parser=None):
    """`(dest, value)` for every global flag in `parts`; raises on anything else."""
    flags, index = [], 0
    while index < len(parts):
        part = parts[index]
        if part == "--dry-run":
            flags.append(("dry_run", True))
        elif part == "--db" and index + 1 < len(parts):
            flags.append(("db", parts[index + 1]))
            index += 1
        elif part.startswith("--db="):
            flags.append(("db", part.split("=", 1)[1]))
        elif part == "--outbox" and index + 1 < len(parts):
            flags.append(("outbox", parts[index + 1]))
            index += 1
        elif part.startswith("--outbox="):
            flags.append(("outbox", part.split("=", 1)[1]))
        elif part in ("-h", "--help"):
            (parser or build_parser()).print_help()
            raise SystemExit(0)
        else:
            raise BadQuery("unrecognized argument before the command: %r" % part)
        index += 1
    return flags


VALUE_FLAGS = ("db", "outbox")


def parse_args(argv):
    """Parse `[--db P] [--outbox D] [--dry-run] <command> …` in any flag order.

    A flag written before the command lands on the root parser, and argparse then
    keeps the *last* action per dest - the subcommand's, already defaulted - so the
    command word moves to the front and the pre-command flags move right after it.
    """
    argv = [str(part) for part in argv]
    before, command, rest = _split_argv(argv)
    if not command:
        return build_parser().parse_args(argv)  # argparse reports the missing command
    moved = []
    for dest, value in _scan_flags(before):
        moved.append("--" + dest.replace("_", "-"))
        if dest in VALUE_FLAGS:
            moved.append(value)
    return build_parser().parse_args([command] + moved + rest)


class _Target:
    """The `args`-shaped carrier `connect` needs: one database path, nothing else."""

    def __init__(self, path):
        self.db = path
        self._persisted_db = path


def replay_outbox(args, only=None):
    """Run every queued invocation, top to bottom; only what is still lost stays.

    The queued argv carries no `--db`: it replays against *this* DB, from *this*
    working directory, for real (a queued line is never a dry run).
    """
    entries = outbox_entries(args, only=only)
    if not entries:
        return 0
    replayed, leftover, touched = 0, [], set()
    for path, entry in entries:
        touched.add(path)
        try:
            parsed = parse_args([part for part in strip_flags(entry)
                                 if part not in ("--dry-run",)])
            command = parsed.command
        except (SystemExit, BadQuery):
            continue  # an unreplayable line never blocks the rest of the queue
        if command not in REPLAYABLE:
            continue
        try:
            # Connect to *this* invocation's DB: the queued argv names its own
            # (possibly unreachable) path, and that path is what failed.
            conn = open_connection(_Target(db_path_of(args)))
            try:
                ensure_schema(conn)
                HANDLERS[command](conn, parsed)
                finish(conn)
            finally:
                shutdown(conn)
        except (Unavailable, BadQuery, sqlite3.Error):
            leftover.append((path, entry))
            continue
        replayed += 1
    outbox_clear(args, sorted(touched))
    rewrite_leftover(leftover)
    return replayed


def drain_outbox(args, command):
    """Drain the queues that existed *before* this call; a broken queue never blocks a write."""
    if command == "query":
        return
    seen = {path for path in outbox_paths(args) if os.path.exists(path)}
    try:
        replay_outbox(args, only=seen)
    except Exception:
        pass


def main(argv=None):
    argv = [str(part) for part in (sys.argv[1:] if argv is None else argv)]
    try:
        # parse_args already moved every pre-command flag behind the command word.
        args = parse_args(argv)
    except BadQuery as exc:
        sys.stderr.write("bad arguments: %s\n" % exc)
        return 2
    command, dry_run = args.command, args.dry_run

    if dry_run:
        # A dry run writes nothing, the outbox included.
        args._persisted_db = db_path_of(args)
    else:
        persist_db(args)
        # Only queues that exist *before* this call are drained: a file this call
        # has to create belongs to a write it lost, for the next call.
        drain_outbox(args, command)
        # The drain targets the same DB this invocation was pointed at.
        persist_db(args)

    try:
        conn = open_connection(args, create=(command != "query"))
    except Unavailable as exc:
        if not dry_run:
            outbox_append(args, argv)  # a dry run writes nothing, the queue included
        sys.stderr.write("%s: %s\n" % (DB_WRITE_FAILED, exc))
        return 3

    try:
        if command != "init" and not dry_run:
            ensure_schema(conn)
        result = HANDLERS[command](conn, args)
        finish(conn)
    except BadQuery as exc:
        sys.stderr.write("bad arguments: %s\n" % exc)
        return 2
    except sqlite3.Error as exc:
        if not dry_run:
            outbox_append(args, argv)
        sys.stderr.write("%s: %s\n" % (DB_WRITE_FAILED, exc))
        return 3
    except Exception as exc:  # a storage surprise must not traceback inside a hook
        if not dry_run:
            outbox_append(args, argv)
        sys.stderr.write("%s: %s: %s\n" % (DB_WRITE_FAILED, type(exc).__name__, exc))
        return 3
    finally:
        shutdown(conn)

    emit(result)
    return 0
