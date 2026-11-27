"""The writer of `state/harness.db`: the journal the dashboard reads.

`.opencode/specs/backend-structure/design.md`, W8: `scripts/harness-db.py` was the
only writer of the journal, one 1 000-line file. The code moved here, split by
concern, and the script stayed as a thin entry point so `py -3
scripts/harness-db.py <command>` and every orchestrator hook that calls it keep
working unchanged.

The package is the write half of the journal; `harness/sources/journal.py` is the
read half, and it opens the same file with `mode=ro`. That split is why
`tests/test_readonly.py` carries one exception for this layer (requirement 3.2):
a writer that cannot write has no reason to exist. The exception names the files.

* `paths.py` - the database path, the state directory, the two exception types;
* `schema.py` - the schema, the table metadata, the connection and the teardown;
* `tables.py` - one upsert per table, plus the append-only event;
* `outbox.py` - the queue of lost writes and the drain-before-write rule;
* `backfill.py` - the translation from ledger/overhead/state files into rows;
* `commands.py` - one handler per command, `--dry-run` included;
* `cli.py` - the parser, the flag scanning, the replay and `main`.

Exit codes are the CLI's contract: 0 written, 2 bad arguments, 3 the database is
unavailable. `main` takes no argument and reads `sys.argv`, so the shim is one
call wide.
"""
from harness.journal_writer.backfill import RECONCILE_SQL, reconcile
from harness.journal_writer.cli import (
    COMMANDS,
    HANDLERS,
    REPLAYABLE,
    build_parser,
    drain_outbox,
    main,
    parse_args,
    replay_outbox,
)
from harness.journal_writer.paths import (
    DB_NAME,
    OUTBOX_NAME,
    BadQuery,
    Unavailable,
    db_path_of,
    default_state_dir,
    outbox_path_of,
    state_dir_of,
)
from harness.journal_writer.schema import (
    COLUMNS,
    CONFLICT_KEYS,
    QUERY_PRESETS,
    SCHEMA_VERSION,
    ensure_schema,
)
from harness.journal_writer.terminals import live_terminal_titles

__all__ = [
    "BadQuery",
    "COLUMNS",
    "COMMANDS",
    "CONFLICT_KEYS",
    "DB_NAME",
    "HANDLERS",
    "OUTBOX_NAME",
    "QUERY_PRESETS",
    "REPLAYABLE",
    "RECONCILE_SQL",
    "SCHEMA_VERSION",
    "Unavailable",
    "build_parser",
    "db_path_of",
    "default_state_dir",
    "drain_outbox",
    "ensure_schema",
    "live_terminal_titles",
    "main",
    "outbox_path_of",
    "parse_args",
    "reconcile",
    "replay_outbox",
    "state_dir_of",
]
