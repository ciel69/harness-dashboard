#!/usr/bin/env python3
"""harness-ingest.py - one ingest pass, for the 15-minute producer to call.

`harness-sync.ps1` runs the producer on a timer and holds a lock; this script is
the one line it adds next to that call:

    py -3 <repo>\\scripts\\harness-ingest.py

It runs one telemetry ingest pass over the session store **and one live pass over
the plugin spool**, and prints both as a single JSON line:

    {"sessions", "spans", "cursor", "problems", "live": {"spans", "read", "bad", "offset", "problems"}}

The transcript pass reconstructs spans from the store; the live pass reads
`<state>/harness-spans.jsonl`, which the OpenCode plugin writes as the tool calls
happen. Two sources, one `spans` table, one writer half - `run` and `run_live` in
`harness/telemetry_wiring.py`, so this script only decides *where*: the same
`--db` / `--state-dir` resolution the rest of the producer uses, so the timer and
a manual run hit one file.

The pass never raises: a missing database, a missing store, a missing spool or an
empty window comes back as a summary with the reason in `problems`, and the exit
code stays 0 - a non-zero exit on a timer is how the plane silently stops.
Everything the caller needs is in the JSON.

Flags, all optional:

    --db PATH        the journal (default: the state dir's `harness.db`)
    --store PATH     the session store (default: `$HARNESS_OPENCODE_DB`, home)
    --state-dir DIR  where the outbox and the default store live
    --since ISO      ingest everything newer than this instead of the cursor
    --no-live        skip the plugin spool (a transcript-only pass)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.journal_writer.paths import DB_NAME, state_dir_of  # noqa: E402
from harness.telemetry_wiring import run, run_live  # noqa: E402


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


def main(argv=None):
    argv = [str(part) for part in (sys.argv[1:] if argv is None else argv)]
    db_arg = _flag(argv, "--db")
    db_path = (os.path.abspath(db_arg) if db_arg
               else os.path.join(_state_dir(argv), DB_NAME))
    summary = run(db_path, store=_flag(argv, "--store"),
                  state_dir=_state_dir(argv), since=_flag(argv, "--since"))
    # The live layer: the plugin's spool, read from its stored offset. One
    # additional key, so every existing consumer of the line keeps working.
    if "--no-live" not in argv:
        live = run_live(db_path, state_dir=_state_dir(argv),
                        since=_flag(argv, "--since"))
        if isinstance(live, dict):
            summary["live"] = live
    sys.stdout.write(json.dumps(summary, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
