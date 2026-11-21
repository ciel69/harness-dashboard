"""The module-level fixtures the checks are written against.

Every table here is a constant of the *check*, not of the dashboard: a fixture
path, a command a block prints, the field list a valuation adds, a provider's
billing currency, the journal DDL a throwaway database is built with. They live
in this module so a group imports a name instead of re-spelling a literal, and
so a fixture that moves, moves once.

The bodies are the carrier's, verbatim - `golden/selftest.txt` compares against
what they produce.
"""
import os

from harness.config import BASE_DIR
from harness.domain.currency import PROVIDER_CURRENCY  # noqa: F401  (re-exported)

# The two commands a block prints: the freshness producer's, and the client's
# build step.
FRESHNESS_COMMAND = (
    "powershell -NoProfile -ExecutionPolicy Bypass -File "
    "%USERPROFILE%\\.config\\opencode\\scripts\\harness-ledger.ps1"
)
BUILD_COMMAND = "npm run build"

# `summary.cost` fields the credit valuation adds (Requirements 9.3 and 9.8):
# `totalRub` and `perMergedRub` must keep their measured values exactly, so they
# stay out of that comparison and are covered by their own property instead.
CREDIT_COST_FIELDS = ("creditsRub", "creditsTasksRub", "creditsOverheadRub",
                      "totalWithCreditsRub", "perMergedWithCreditsRub")

# What a provider bills in: the table `estimate_session_rub` compares a session
# row against before it prices it. The map itself is `domain.currency`'s and is
# imported at the top of this module (requirement 1.1, one place); `support.py`
# reads it back from here, so a check and the block it checks read one object.

# The price fixtures the valuation group reads: the sample file, the broken one,
# and the single field the broken file breaks.
PRICING_INVALID_FIELD = "fx.validFrom"
PRICING_FIXTURES = os.path.join(BASE_DIR, "tests", "fixtures", "credits")
PRICING_SAMPLE = "credits.pricing.sample.json"
PRICING_BROKEN = "credits.pricing.invalid.json"

# The spec fixtures the disk-scan group reads: three directories that hold a
# `tasks.md` (one clean, one with tasks, one that cannot be decoded) plus an
# empty one that must not be counted.
SPEC_FIXTURES = os.path.join(BASE_DIR, "tests", "fixtures", "specs")

# The journal's DDL, mirrored from `scripts/harness-db.py` (schema_version 1).
# The server never creates a table: this string is used by `--selftest` to build
# a throwaway database, so a rename in the writer fails here instead of silently
# producing a dashboard full of nulls.
DB_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (
  key TEXT PRIMARY KEY, repo TEXT, task TEXT, spec TEXT, task_num TEXT,
  base TEXT, base_commit TEXT, branch TEXT, parent TEXT, status TEXT,
  created_at TEXT, closed_at TEXT, merged_at TEXT, merge_head TEXT,
  last_commit_at TEXT, last_commit_sha TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dispatches (
  id TEXT PRIMARY KEY, task_key TEXT NOT NULL, role TEXT, agent TEXT,
  runtime TEXT, model TEXT, brief_path TEXT, started_at TEXT, finished_at TEXT,
  exit_code INTEGER, status TEXT, credits REAL, cost_rub REAL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gates (
  id TEXT PRIMARY KEY, task_key TEXT NOT NULL, kind TEXT, model TEXT,
  verdict TEXT, started_at TEXT, finished_at TEXT, credits REAL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spec_items (
  repo TEXT NOT NULL, spec TEXT NOT NULL, num TEXT NOT NULL, marker TEXT NOT NULL,
  updated_at TEXT NOT NULL, PRIMARY KEY (repo, spec, num)
);
CREATE TABLE IF NOT EXISTS costs (
  key TEXT PRIMARY KEY, repo TEXT, spec TEXT, task TEXT, created_at TEXT,
  runtime TEXT, model TEXT, cost_rub REAL, cost_work_rub REAL,
  cost_gate_routine_rub REAL, cost_gate_deep_rub REAL,
  credits REAL, tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER,
  currency TEXT, parts_json TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
  task_key TEXT, payload TEXT
);
"""
