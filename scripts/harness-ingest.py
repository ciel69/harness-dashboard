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
    --state-dir DIR  where the outbox and the default store live
    --since ISO      ingest everything newer than this instead of the cursor
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.journal_writer.paths import DB_NAME, state_dir_of  # noqa: E402
from harness.telemetry_wiring import backfill_kiro, run  # noqa: E402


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
    # The Kiro half beside the runtime half: `kiro` is a new key, the existing
    # ones keep their meaning, and a failed Kiro pass is a `problems` entry there
    # rather than a second problem list or a non-zero exit.
    summary["kiro"] = backfill_kiro(db_path, state_dir=_state_dir(argv))
    sys.stdout.write(json.dumps(summary, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
