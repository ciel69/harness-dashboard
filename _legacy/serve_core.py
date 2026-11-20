#!/usr/bin/env python3
"""
Harness dashboard - a read-only local server over the harness feedback loop data.

Python 3 standard library only. Nothing in this file writes to a data source:
every source is opened read-only, parsed, and cached by file mtime.

Endpoints
    GET /                 index.html
    GET /styles.css       stylesheet
    GET /app.js           client
    GET /README.md        the readme, served as text
    GET /api/state        ledger + rules + reviews + evals + computed summary
    GET /health           {"ok": true, "rows": <ledger rows>}
"""

from __future__ import annotations

import argparse
import calendar
import datetime as dt
import json
import math
import os
import re
import statistics
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlparse

VERSION = "1.0.0"

DEFAULT_STATE_DIR = os.path.join(os.path.expanduser("~"), ".config", "opencode", "state")
DEFAULT_EVALS = r"E:\my-projects\harness-lab\evals.jsonl"

LEDGER_FILE = "harness-ledger.jsonl"
RULES_FILE = "harness-rules.jsonl"
REVIEWS_DIR = "harness-reviews"
OVERHEAD_FILE = "harness-overhead.jsonl"
ORCA_FILE = "orca-orch.json"
# The provider's own account line - one JSON object per sync run, the newest row
# winning. Written by the sync wrapper, read here and never called for.
ACCOUNT_FILE = "harness-account.jsonl"
# The orchestrator writes this SQLite journal at the moment of each event; the
# server only ever opens it `mode=ro`. Missing is a state (the files fallback),
# never an error - the hooks that create it land independently of this server.
DB_FILE = "harness.db"
DB_SCHEMA_VERSION = 1
DB_TIMEOUT_SEC = 1.0
# Requirement 2.3/2.5: a claim is stuck only past this many minutes of `[~]`
# with no commit of its own. The journal being old is its own block (`sync`).
CLAIM_STALE_MINUTES = 40.0
EVAL_SCRIPT = r"E:\my-projects\harness-lab\run_eval.ps1"
ORCA_ORCH = os.path.join(os.path.expanduser("~"), ".config", "opencode", "scripts", "orca-orch.ps1")
ORCA_STATE = os.path.join(os.path.expanduser("~"), ".config", "opencode", "state", "orca-orch.json")
# The producer of the ledger snapshot. `%USERPROFILE%` stays literal on purpose:
# the string is copied by the owner into a shell, not resolved by the server.
FRESHNESS_COMMAND = (
    "powershell -NoProfile -ExecutionPolicy Bypass -File "
    "%USERPROFILE%\\.config\\opencode\\scripts\\harness-ledger.ps1"
)
FIXTURE_REPO = "harness-lab-fixture"
EVAL_TIMEOUT_SEC = 600


# Limits are the ones the repo policy states. They live here so the status chips
# and the violation counts cannot drift apart from the numbers the UI prints.
WORK_LIMIT_MINUTES = 30.0        # "no dispatch over 30 minutes"
FIX_SHARE_LIMIT_PCT = 10.0       # fix-round share ceiling
FIRST_GATE_LIMIT_MINUTES = 90.0  # time box to the first gate
MIN_SAMPLE = 5                   # below this a percentage is not trustworthy
# Requirement 10.5: a `(provider, model)` pair is checked once it has this many
# usable rows in the window, and a row more than 5x - or less than 1/5 - off the
# pair's median implied price is flagged `costInconsistent`.
MIN_CHECKED_SESSION_ROWS = 5
INCONSISTENT_HIGH = 5.0
INCONSISTENT_LOW = 0.2

# Kept identical to the absolute file path for the relocation into `_legacy/`: as a
# relative path, `abspath` reintroduces the interpreter's current directory, so it is
# still exactly what `dirname(abspath(__file__))` returned in the old `serve.py`.
# Running from another directory therefore behaves as it always did (static files and
# fixtures not found), and the removal of `_legacy/` in W5 will not shift a single one.
BASE_DIR = os.path.dirname(os.path.abspath(os.path.dirname(__file__)))

STATIC_FILES = {
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": (os.path.join("dist", "app.js"), "text/javascript; charset=utf-8"),
    "/app.js.map": (os.path.join("dist", "app.js.map"), "application/json; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/README.md": ("README.md", "text/plain; charset=utf-8"),
}

# The client is a bundle now, so the page has to say when it is absent or older
# than its sources. `dist/` is generated and never committed.
BUILD_DIR = os.path.join(BASE_DIR, "dist")
BUILD_MANIFEST = "build.json"
BUILD_BUNDLE = "app.js"
BUILD_COMMAND = "npm run build"
BUILD_MTIME_TOLERANCE_MS = 2000.0   # file systems round mtimes; 2 s covers it
BUILD_MISSING_BODY = "app.js is not built: run npm run build\n"

LEDGER_REQUIRED = ("key", "repo", "task", "outcome", "createdAt")
LEDGER_NUMERIC = (
    "attempts", "continuations", "workFailed", "workWithExit", "gateRounds",
    "fixRounds", "deepGates", "minutesToFirstGate", "minutesTotal",
    "workMinutesSum", "workMinutesMax", "credits", "creditsWork",
    "creditsGate", "creditCap",
    # Rubles and tokens travel separately from Kiro credits: they are a
    # different unit and are never added together.
    "tokensIn", "tokensOut", "cacheRead",
    "costRub", "costReported", "costWorkRub", "costGateRoutineRub",
    "costGateDeepRub", "costPriced", "costUnpriced", "costForeign", "costUnfiltered",
)
LEDGER_BOOL = ("tzUnknown", "overCap")
OUTCOMES = ("merged", "closed", "active", "open")
# What a journal row borrows from its ledger row until `backfill` prices it in
# `costs` (Requirement 3.1). Money only - the lifecycle stays the journal's.
MONEY_FIELDS = (
    "costRub", "costReported", "costWorkRub", "costGateRoutineRub", "costGateDeepRub",
    "costPriced", "costUnpriced", "costForeign", "costUnfiltered",
    "tokensIn", "tokensOut", "cacheRead", "credits", "creditsWork", "creditsGate",
    "creditCap", "overCap",
)
# What a journal row borrows from its ledger row: the journal owns the
# lifecycle, the producer owns the friction measurements. Money has its own
# list because it is borrowed under its own condition.
HISTORY_FIELDS = (
    "fixRounds", "continuations", "workMinutesMax", "workMinutesSum",
    "minutesToFirstGate", "minutesTotal", "tzUnknown",
)

RULES_REQUIRED = ("id", "status", "metric", "text")
RULE_STATUSES = ("legacy", "proposed", "active", "reverted")

EVALS_REQUIRED = ("run", "task", "result", "at")
EVAL_RESULTS = ("pass", "fail")

# Overhead: the money and credits the account paid outside a task worktree.
OVERHEAD_REQUIRED = ("key", "kind", "at")
OVERHEAD_KINDS = ("session", "residual", "kiro", "account")
OVERHEAD_HOT_RUB = 10.0
OVERHEAD_NUMERIC = (
    "costRub", "tokensIn", "tokensOut", "cacheRead",
    "providerTotalRub", "dispatchesRub", "requests",
    "credits", "turns", "balanceRub",
)
# Reasons that are not defects: the money is measured in the residual bucket,
# the unit is Kiro credits (never rubles), or the row is account metadata.
OVERHEAD_BY_DESIGN = ("covered-by-residual", "credits-are-not-rubles", "informational")

# Kiro credits never become rubles: the price file only lets the summary show
# what those credits would cost, always as an estimate and never inside cost.
PRICING_FILE = "harness-credits-pricing.json"
# No `credits-pricing-missing` code: an absent file is an empty state, reported
# only through `summary.credits.valuationStatus`. Only a broken file warns.
PRICING_INVALID = "credits-pricing-invalid:"
PRICING_REQUIRED = ("tiers", "fx")
# What a provider bills in. The producer writes this next to the price of each
# session row; a row without it is an older producer, and its currency is read
# from the provider name instead (Requirement 1.9). Nothing else is assumed:
# an unknown provider is unpriced, never a ruble.
PROVIDER_CURRENCY = {
    "plusvibe": "RUB",
    "routerai": "RUB",
    "lmstudio": "RUB",
    "deepseek": "USD",
}
# The one provider the account invoice (`kind=residual`) speaks for.
RESIDUAL_PROVIDER = "plusvibe"
# The price file may record a monthly subscription the LLM bill never shows.
SUBSCRIPTIONS_NOT_DECLARED = "subscriptions-not-declared"
# The provider account line could not be read. The block it feeds goes null and
# the request still answers: the money it qualifies is already on the board.
ACCOUNT_UNREADABLE = "account-unreadable: "
# `summary.cost` fields the credit valuation adds (Requirements 9.3 and 9.8):
# `totalRub` and `perMergedRub` must keep their measured values exactly. They stay
# out of that comparison and are covered by their own property instead.
CREDIT_COST_FIELDS = ("creditsRub", "creditsTasksRub", "creditsOverheadRub",
                      "totalWithCreditsRub", "perMergedWithCreditsRub")
# The field the invalid fixture breaks; the selftest expects exactly this one.
PRICING_INVALID_FIELD = "fx.validFrom"
PRICING_FIXTURES = os.path.join(BASE_DIR, "tests", "fixtures", "credits")
PRICING_SAMPLE = "credits.pricing.sample.json"
PRICING_BROKEN = "credits.pricing.invalid.json"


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


class DataError(Exception):
    """A source could not be parsed or violates the documented contract."""


# --------------------------------------------------------------------------- #
# parsing helpers
# --------------------------------------------------------------------------- #

_FRACTION = re.compile(r"\.(\d+)")


def parse_ts(value):
    """ISO-8601 -> aware UTC datetime, or None. Missing timezone is read as UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    text = text.replace("Z", "+00:00")
    text = _FRACTION.sub(lambda m: "." + m.group(1)[:6], text, count=1)
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def as_num(value):
    """Numeric value or None. Null, '' and booleans are missing, never 0."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def as_bool(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return None


def round2(value):
    return None if value is None else round(value, 2)


def round4(value):
    return None if value is None else round(value, 4)


def percentile(values, q):
    """Linear-interpolation percentile (same method the review harness uses)."""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    k = (len(vals) - 1) * q
    low = math.floor(k)
    high = min(low + 1, len(vals) - 1)
    return vals[low] + (vals[high] - vals[low]) * (k - low)


def limit_status(value, limit, sample=None, min_sample=MIN_SAMPLE):
    """red over the limit, yellow near it or on a thin sample, green otherwise."""
    if value is None:
        return "unknown"
    if value > limit:
        return "red"
    if sample is not None and sample < min_sample:
        return "yellow"
    if limit and value >= limit * 0.8:
        return "yellow"
    return "green"


# --------------------------------------------------------------------------- #
# violations
# --------------------------------------------------------------------------- #

# Each registry rule names a metric "violations:<kind>". A kind is computable
# only when the ledger actually carries the field the policy talks about.
VIOLATION_KINDS = {
    "task-over-30min": {
        "label": "work minutes > 30",
        "field": "workMinutesMax",
        "limit": WORK_LIMIT_MINUTES,
        "test": lambda v: v > WORK_LIMIT_MINUTES,
    },
    "continue-after-gate": {
        "label": "continuations > 0",
        "field": "continuations",
        "limit": 0.0,
        "test": lambda v: v > 0,
    },
    "over-90min-to-gate": {
        "label": "minutes to first gate > 90",
        "field": "minutesToFirstGate",
        "limit": FIRST_GATE_LIMIT_MINUTES,
        "test": lambda v: v > FIRST_GATE_LIMIT_MINUTES,
    },
    # The ledger currently records no test activity, so this kind counts as
    # uncomputable instead of silently reporting a healthy zero.
    "experiment-no-tests": {
        "label": "tests written in an experiment spec",
        "field": None,
        "limit": None,
        "test": None,
    },
}


def row_violations(row):
    kinds = []
    for kind, spec in VIOLATION_KINDS.items():
        test = spec["test"]
        if test is None:
            continue
        value = row.get(spec["field"])
        if value is not None and test(value):
            kinds.append(kind)
    return kinds


def outcome_of(metric):
    if not isinstance(metric, str):
        return None
    if metric.startswith("violations:"):
        return metric.split(":", 1)[1].strip()
    return None


# --------------------------------------------------------------------------- #
# source loading
# --------------------------------------------------------------------------- #

class SourceCache:
    """Parsed JSON keyed by (mtime_ns, size). Re-reads only when the file moves."""

    def __init__(self):
        self._lock = threading.Lock()
        self._entries = {}

    def _signature(self, path):
        try:
            stat = os.stat(path)
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def stat(self, path):
        """(mtime_ns, size) for a source, or None when it cannot be read at all.

        Freshness compares exactly what the cache keys on, so a file the cache
        would re-read is a file whose mtime the summary quotes.
        """
        return self._signature(path)

    def read_jsonl(self, path):
        signature = self._signature(path)
        if signature is None:
            return None
        with self._lock:
            hit = self._entries.get(path)
            if hit and hit[0] == signature:
                return hit[1]
        rows = []
        with open(path, "r", encoding="utf-8-sig") as handle:
            for lineno, line in enumerate(handle, 1):
                text = line.strip()
                if not text:
                    continue
                try:
                    value = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise DataError("%s:%d: %s" % (path, lineno, exc)) from exc
                if not isinstance(value, dict):
                    raise DataError("%s:%d: expected a JSON object per line" % (path, lineno))
                rows.append(value)
        with self._lock:
            self._entries[path] = (signature, rows)
        return rows

    def read_json(self, path):
        signature = self._signature(path)
        if signature is None:
            return None
        with self._lock:
            hit = self._entries.get(path)
            if hit and hit[0] == signature:
                return hit[1]
        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                value = json.load(handle)
        except json.JSONDecodeError as exc:
            raise DataError("%s: %s" % (path, exc)) from exc
        with self._lock:
            self._entries[path] = (signature, value)
        return value

    def read_text(self, path):
        signature = self._signature(path)
        if signature is None:
            return None
        with self._lock:
            hit = self._entries.get(("text", path))
            if hit and hit[0] == signature:
                return hit[1]
        with open(path, "r", encoding="utf-8-sig") as handle:
            value = handle.read()
        with self._lock:
            self._entries[("text", path)] = (signature, value)
        return value


def resolve_paths(state_dir, evals_path, pricing_path=None):
    return {
        "state_dir": state_dir,
        "ledger": os.path.join(state_dir, LEDGER_FILE),
        "rules": os.path.join(state_dir, RULES_FILE),
        "reviews_dir": os.path.join(state_dir, REVIEWS_DIR),
        "evals": evals_path,
        # Overhead sits next to the ledger: the producer writes both in one run,
        # and the dispatches it already subtracted come from the same state dir.
        "overhead": os.path.join(state_dir, OVERHEAD_FILE),
        "orca": os.path.join(state_dir, ORCA_FILE),
        # The provider's own account line, rewritten every 15 minutes by the
        # sync wrapper. Read-only and optional: `summary.spend.provider` is null
        # until it exists, and nothing else in the board changes.
        "account": os.path.join(state_dir, ACCOUNT_FILE),
        # The price file is owner-authored and optional: without it the summary
        # says "missing" and prints no ruble estimate at all.
        "pricing": os.path.abspath(pricing_path) if pricing_path
        else os.path.join(state_dir, PRICING_FILE),
        # The orchestrator's journal. Read-only and optional: without it every
        # task row comes from the ledger snapshot, exactly as before.
        "db": os.path.join(state_dir, DB_FILE),
    }


def load_ledger(cache, path, strict=False):
    raw = cache.read_jsonl(path)
    if raw is None:
        if strict:
            raise DataError("missing ledger file: %s" % path)
        return [], ["ledger file not found: %s" % path]
    rows, problems = [], []
    for index, row in enumerate(raw, 1):
        missing = [name for name in LEDGER_REQUIRED if not str(row.get(name) or "").strip()]
        if missing:
            problems.append("ledger row %d: missing %s" % (index, ", ".join(missing)))
        for field in LEDGER_NUMERIC:
            value = row.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                continue
            if isinstance(value, bool) or as_num(value) is None:
                problems.append("ledger row %d: %s is not numeric (%r)" % (index, field, value))
        outcome = row.get("outcome")
        if outcome and outcome not in OUTCOMES:
            problems.append("ledger row %d: unknown outcome %r" % (index, outcome))
        normalized = dict(row)
        for field in LEDGER_NUMERIC:
            normalized[field] = as_num(row.get(field))
        for field in LEDGER_BOOL:
            normalized[field] = as_bool(row.get(field))
        normalized["createdAtParsed"] = None
        stamp = parse_ts(row.get("createdAt"))
        if stamp is None:
            problems.append("ledger row %d: unparsable createdAt %r" % (index, row.get("createdAt")))
        else:
            normalized["createdAtParsed"] = stamp.isoformat()
        normalized["violationKinds"] = row_violations(normalized)
        rows.append(normalized)
    if problems and strict:
        raise DataError("%s:\n  %s" % (path, "\n  ".join(problems[:10])))
    return rows, problems


def load_rules(cache, path, strict=False):
    raw = cache.read_jsonl(path)
    if raw is None:
        if strict:
            raise DataError("missing rules file: %s" % path)
        return [], ["rules file not found: %s" % path]
    rules, problems = [], []
    for index, row in enumerate(raw, 1):
        missing = [name for name in RULES_REQUIRED if not str(row.get(name) or "").strip()]
        if missing:
            problems.append("rule %d: missing %s" % (index, ", ".join(missing)))
        status = row.get("status")
        if status and status not in RULE_STATUSES:
            problems.append("rule %d: unknown status %r" % (index, status))
        thresholds = row.get("thresholds")
        if thresholds is not None and not isinstance(thresholds, dict):
            problems.append("rule %d: thresholds is not an object" % index)
        normalized = dict(row)
        normalized["thresholds"] = thresholds if isinstance(thresholds, dict) else {}
        normalized["costPerTaskMin"] = as_num(row.get("cost_per_task_min"))
        normalized["kind"] = outcome_of(row.get("metric"))
        rules.append(normalized)
    if problems and strict:
        raise DataError("%s:\n  %s" % (path, "\n  ".join(problems[:10])))
    return rules, problems


def parse_review_md(text):
    """Pull the 'Next actions' and legacy lines out of the companion markdown."""
    result = {"historyLine": None, "nextActions": [], "legacyNotes": [], "sections": {}}
    if not text:
        return None
    section = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if line.startswith("History:"):
            result["historyLine"] = line[len("History:"):].strip()
            continue
        if line.startswith("## "):
            section = line[3:].strip().lower()
            result["sections"][section] = []
            continue
        if section == "next actions" and line.strip():
            item = re.sub(r"^\d+[.)]\s*", "", line.strip())
            result["nextActions"].append(item)
        elif section and section.startswith("legacy") and line.strip().startswith("- "):
            result["legacyNotes"].append(line.strip()[2:])
    return result


def load_reviews(cache, directory, strict=False):
    if not os.path.isdir(directory):
        # A harness that never produced a review still gets a working dashboard:
        # the Review view explains how to generate one.
        return [], ["reviews directory not found: %s (empty state)" % directory]
    names = sorted(
        name for name in os.listdir(directory)
        if name.startswith("harness-review-") and name.endswith(".json")
    )
    reviews, problems = [], []
    for name in names:
        path = os.path.join(directory, name)
        data = cache.read_json(path)
        if not isinstance(data, dict):
            problems.append("%s: expected a JSON object" % name)
            continue
        missing = [key for key in ("date", "history", "decide") if key not in data]
        if missing:
            problems.append("%s: missing %s" % (name, ", ".join(missing)))
        review = {
            "file": name,
            "date": str(data.get("date") or ""),
            "history": data.get("history") if isinstance(data.get("history"), dict) else {},
            "propose": data.get("propose") if isinstance(data.get("propose"), list) else [],
            "decide": data.get("decide") if isinstance(data.get("decide"), list) else [],
            "revert": data.get("revert") if isinstance(data.get("revert"), list) else [],
            "regressions": data.get("regressions") if isinstance(data.get("regressions"), list) else [],
            "evals": data.get("evals") if isinstance(data.get("evals"), dict) else {},
            "markdown": None,
        }
        md_path = os.path.join(directory, name[:-5] + ".md")
        md_text = cache.read_text(md_path)
        if md_text:
            review["markdown"] = {"file": os.path.basename(md_path), "text": md_text}
            review["parsed"] = parse_review_md(md_text)
        reviews.append(review)
    reviews.sort(key=lambda item: item["date"])
    if problems and strict:
        raise DataError("%s:\n  %s" % (directory, "\n  ".join(problems[:10])))
    return reviews, problems


def load_evals(cache, path, strict=False):
    if not os.path.exists(path):
        # Documented as optional: the loop starts with an empty matrix.
        return [], []
    raw = cache.read_jsonl(path)
    rows, problems = [], []
    for index, row in enumerate(raw or [], 1):
        missing = [name for name in EVALS_REQUIRED if not str(row.get(name) or "").strip()]
        if missing:
            problems.append("eval row %d: missing %s" % (index, ", ".join(missing)))
        result = row.get("result")
        if result and result not in EVAL_RESULTS:
            problems.append("eval row %d: unknown result %r" % (index, result))
        normalized = dict(row)
        normalized["minutes"] = as_num(row.get("minutes"))
        normalized["credits"] = as_num(row.get("credits"))
        normalized["gateRounds"] = as_num(row.get("gateRounds"))
        stamp = parse_ts(row.get("at"))
        normalized["atParsed"] = stamp.isoformat() if stamp else None
        rows.append(normalized)
    if problems and strict:
        raise DataError("%s:\n  %s" % (path, "\n  ".join(problems[:10])))
    return rows, problems


def load_overhead(cache, path, strict=False):
    """The overhead source: one JSON object per line, read-only.

    A missing file is an empty state, not a problem - the producer has simply
    not run yet. A broken line is a problem, never a crash: --selftest exits 1
    and names the line, the running server skips the row and keeps a warning.
    """
    text = cache.read_text(path)
    if text is None:
        return [], []
    rows, problems = [], []
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            value = json.loads(stripped)
        except json.JSONDecodeError as exc:
            problems.append("overhead row %d: %s" % (lineno, exc))
            continue
        if not isinstance(value, dict):
            problems.append("overhead row %d: expected a JSON object" % lineno)
            continue
        missing = [name for name in OVERHEAD_REQUIRED if not str(value.get(name) or "").strip()]
        if missing:
            problems.append("overhead row %d: missing %s" % (lineno, ", ".join(missing)))
            continue
        kind = value.get("kind")
        if kind not in OVERHEAD_KINDS:
            problems.append("overhead row %d: unknown kind %r" % (lineno, kind))
            continue
        row = dict(value)
        row["key"] = str(value.get("key")).strip()
        row["at"] = str(value.get("at")).strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["at"]):
            problems.append("overhead row %d: at is not YYYY-MM-DD (%r)" % (lineno, row["at"]))
            continue
        row["repo"] = str(value.get("repo") or "")
        row["priced"] = bool(as_bool(value.get("priced")))
        for field in OVERHEAD_NUMERIC:
            row[field] = as_num(value.get(field))
        reason = value.get("unpricedReason")
        row["unpricedReason"] = str(reason).strip() if reason not in (None, "") else None
        # A price that contradicts its own flag would turn "unknown" into a
        # number in one direction and hide a measurement in the other.
        if row["priced"] and row["costRub"] is None:
            problems.append("overhead row %d: priced=true without a cost" % lineno)
        if not row["priced"] and row["costRub"] is not None:
            problems.append("overhead row %d: priced=false with costRub %r" % (lineno, row["costRub"]))
        rows.append(row)
    if problems and strict:
        raise DataError("%s:\n  %s" % (path, "\n  ".join(problems[:10])))
    return rows, problems


def load_dispatches(cache, path):
    """Flatten the dispatches of orca-orch.json: what the overhead residual has
    already attributed to tasks. Missing state is an empty list, not an error."""
    try:
        state = cache.read_json(path)
    except DataError as exc:
        return [], ["orca state unreadable: %s" % exc]
    if not isinstance(state, dict):
        return [], []
    records = list((state.get("tasks") or {}).values())
    archive = state.get("archive")
    if isinstance(archive, list):
        records += archive
    dispatches = []
    for record in records:
        if not isinstance(record, dict):
            continue
        for item in record.get("dispatches") or []:
            if not isinstance(item, dict):
                continue
            stamp = parse_ts(item.get("startedAt"))
            dispatches.append({
                "repo": record.get("repo") or "",
                "task": record.get("task") or "",
                "role": item.get("role") or "",
                "status": item.get("status") or "",
                "startedAt": item.get("startedAt"),
                # A dispatch belongs to the UTC day it started and is never
                # split between days: the ledger's createdAt is a task date.
                "day": stamp.date().isoformat() if stamp else None,
                "costRub": as_num(item.get("costRub")),
                "costSource": str(item.get("costSource") or ""),
            })
    return dispatches, []


# --------------------------------------------------------------------------- #
# Kiro credit valuation
# --------------------------------------------------------------------------- #

def pricing_day(value):
    """`YYYY-MM-DD` from the price file, or None. Days are dates, never instants."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        return None
    return text


def _validate_pricing(raw):
    """(pricing, problems). One broken rule invalidates the whole file: a wrong
    rate would silently turn an estimate into a number that reads as measured."""
    def bad(field):
        return None, [PRICING_INVALID + field]

    if not isinstance(raw, dict):
        return bad("root")
    for name in PRICING_REQUIRED:
        if name not in raw:
            return bad(name)
    if not isinstance(raw.get("tiers"), list):
        return bad("tiers")
    if not isinstance(raw.get("fx"), list):
        return bad("fx")

    tiers, rate_on_day = [], {}
    for entry in raw["tiers"]:
        if not isinstance(entry, dict):
            return bad("tiers")
        # Two sources of truth for the rate would let them disagree.
        if "usdPerCredit" in entry:
            return bad("tiers.usdPerCredit")
        tier_id = str(entry.get("id") or "").strip()
        if not tier_id:
            return bad("tiers.id")
        credits = as_num(entry.get("credits"))
        if credits is None or credits <= 0:
            return bad("tiers.credits")
        usd = as_num(entry.get("usd"))
        if usd is None or usd <= 0:
            return bad("tiers.usd")
        day = pricing_day(entry.get("validFrom"))
        if day is None:
            return bad("tiers.validFrom")
        rate = usd / credits
        # Several packages may start on one day only while they cost the same
        # (1000/$20, 2000/$40, 5000/$100 are all 0.02). Two different rates on
        # one day would make `rateRef` - and the estimate - a lie.
        known = rate_on_day.setdefault(day, rate)
        if abs(known - rate) > 1e-12:
            return bad("tiers.validFrom")
        tiers.append({"id": tier_id, "credits": credits, "usd": usd,
                      "validFrom": day, "usdPerCredit": rate})

    fx, fx_days = [], set()
    for entry in raw["fx"]:
        if not isinstance(entry, dict):
            return bad("fx")
        day = pricing_day(entry.get("validFrom"))
        if day is None:
            return bad("fx.validFrom")
        kind = as_num(entry.get("rubPerUsd"))
        if kind is None or kind <= 0:
            return bad("fx.rubPerUsd")
        if day in fx_days:
            return bad("fx.validFrom")
        fx_days.add(day)
        fx.append({"rubPerUsd": kind, "validFrom": day})

    subscriptions = []
    if "subscriptions" in raw:
        if not isinstance(raw["subscriptions"], list):
            return bad("subscriptions")
        seen = set()
        for entry in raw["subscriptions"]:
            if not isinstance(entry, dict):
                return bad("subscriptions")
            sub_id = str(entry.get("id") or "").strip()
            if not sub_id or sub_id in seen:
                return bad("subscriptions.id")
            seen.add(sub_id)
            usd = as_num(entry.get("usd"))
            if usd is None or usd <= 0:
                return bad("subscriptions.usd")
            if entry.get("period") != "month":
                return bad("subscriptions.period")
            start = pricing_day(entry.get("validFrom"))
            if start is None:
                return bad("subscriptions.validFrom")
            until = None
            if entry.get("activeUntil") not in (None, ""):
                until = pricing_day(entry.get("activeUntil"))
                if until is None:
                    return bad("subscriptions.activeUntil")
            name = entry.get("name")
            subscriptions.append({"id": sub_id,
                                  "name": str(name).strip() if name else sub_id,
                                  "usd": usd, "period": "month",
                                  "validFrom": start, "activeUntil": until})

    return {"tiers": tiers, "fx": fx,
            "overage": raw.get("overage"),
            "subscriptions": subscriptions,
            "currency": raw.get("currency")}, []


def load_pricing(cache, path, strict=False):
    """The owner-authored price file, read-only and cached by (mtime_ns, size).

    An absent file is a state, not a problem: `pricing` stays None, which the
    summary reports as `valuationStatus = "missing"`, and nothing is added to
    `warnings` - a warning is for a broken source, not an optional one. A file
    that is there but doubtful is `credits-pricing-invalid:<field>`.
    """
    pricing, problems = None, None
    try:
        raw = cache.read_json(path)
    except DataError:
        problems = [PRICING_INVALID + "json"]
    else:
        if raw is None:
            problems = []
        else:
            pricing, problems = _validate_pricing(raw)
    if problems and strict:
        raise DataError("%s: %s" % (path, ", ".join(problems)))
    return pricing, problems


def rate_selection(pricing, day):
    """(tier, fx_entry) chosen for a UTC day, or (None, None) before the first period.

    The credit rate and the FX rate are chosen independently: each takes the last
    entry whose `validFrom` is not after the day. A row between two FX dates but
    inside one tier period therefore keeps the tier of the older period while
    taking the newer rate - which is what `rateRef` spells out.

    The two source entries are returned, not just their product: the tooltip has
    to show the rate in USD per credit and the FX rate with their dates, and it
    must show the very entries the rubles were computed from.
    """
    if not pricing or not day:
        return None, None
    tiers = [tier for tier in pricing.get("tiers") or () if tier["validFrom"] <= day]
    fx = [entry for entry in pricing.get("fx") or () if entry["validFrom"] <= day]
    if not tiers or not fx:
        return None, None
    tier_day = max(tier["validFrom"] for tier in tiers)
    # Packages sharing a date cost the same by rule; the reference names the
    # smallest id, so the label never depends on the order of the file.
    tier = min((item for item in tiers if item["validFrom"] == tier_day),
               key=lambda item: item["id"])
    return tier, max(fx, key=lambda item: item["validFrom"])


def rate_ref(tier, fx_entry):
    """The label of one (tier, fx) pair: `tier:<id>@<validFrom>/fx@<validFrom>`."""
    return "tier:%s@%s/fx@%s" % (tier["id"], tier["validFrom"], fx_entry["validFrom"])


def rate_of(tier, fx_entry):
    """RUB per credit: the one formula the estimate and the tooltip both use."""
    return tier["usdPerCredit"] * fx_entry["rubPerUsd"]


def rate_at(pricing, day):
    """(rubPerCredit, rateRef) for a UTC day, or (None, None) before the first period."""
    tier, fx_entry = rate_selection(pricing, day)
    if tier is None:
        return None, None
    return rate_of(tier, fx_entry), rate_ref(tier, fx_entry)


def credit_rows(ledger, overhead_rows, repo_of=None):
    """The rows the estimate covers: ledger `credits` and overhead `kind=kiro`.

    Only the `credits` field is read, never `creditsWork + creditsGate` (its
    parts). A creditless ledger row stays in the list so `rowEstimates` can say
    `no-credits` for it; the aggregate skips it exactly as before.

    `repo_of` is the repository lookup (`credit_repo_index`) that lets every row
    carry a `repo`, so the same list can be cut per project and per spec. It is
    handed in because the ledger rows here may be the raw rows or copies of
    them; neither keeps a lookup table of its own.
    """
    lookup = repo_of or {}
    rows = []
    for row in ledger:
        stamp = parse_ts(row.get("createdAt"))
        key = str(row.get("key") or "")
        rows.append({"source": key, "key": key, "ledger": True,
                     "repo": lookup.get(key, row.get("repo") or ""),
                     "credits": as_num(row.get("credits")) or 0.0,
                     "date": stamp.date().isoformat() if stamp else None})
    for row in overhead_rows or ():
        if row.get("kind") != "kiro":
            continue
        credits = as_num(row.get("credits"))
        if not credits:
            continue
        day = pricing_day(row.get("at"))
        key = str(row.get("key") or "")
        # Overhead rows are the aggregate's own set: they never appear in
        # `rowEstimates`, which exists to be joined onto ledger rows by `key`.
        rows.append({"source": key, "key": key, "ledger": False,
                     "repo": row.get("repo") or "",
                     "credits": credits, "date": day})
    return rows


def credit_repo_index(ledger):
    """`key -> repo` for the credit rows, last row winning as everywhere else.

    A ledger row can arrive with `repo` cleared (the summary copies rows), so the
    credits are joined to their repository by `key` instead of reading the field.
    """
    index = {}
    for row in ledger:
        index[str(row.get("key") or "")] = row.get("repo") or ""
    return index


def row_credit_day(row):
    """The UTC day of a credit line, whichever shape it arrives in.

    `credit_rows` has already turned the ledger `createdAt` into `date`; the raw
    ledger rows that `build_specs` groups keep only the stamp, so both are read
    here, and an overhead row falls back to its own `at`. No date, no estimate.
    """
    day = row.get("date")
    if day:
        return day
    stamp = parse_ts(row.get("createdAt"))
    return stamp.date().isoformat() if stamp else pricing_day(row.get("at"))


def credit_split(rows, pricing):
    """(creditRub, ledgerRub, overheadRub) priced with `rate_at` on each row's date.

    This is the cut behind Requirement 9 and the one place that decides what a
    project's, a spec's and the account's credit part are worth:

    * `creditRub` - the project's tasks **plus** its overhead `kind=kiro` rows;
    * `ledgerRub` - its tasks only, which is what `summary.specs[]` carries;
    * `overheadRub` - its overhead rows only.

    A line of the split is `None` when the pricing has no period covering it, so
    the returned triple is `(None, None, None)` when nothing could be priced.
    Crediting a row is decided by `build_valuation` with the same `rate_at`: a row
    with no date, no credits or no period contributes nothing here either.
    """
    ledger_rub = overhead_rub = 0.0
    priced_ledger = priced_overhead = False
    for row in rows:
        credits = row.get("credits") or 0.0
        day = row_credit_day(row)
        if not credits or not day:
            continue
        rate, _ = rate_at(pricing, day)
        if rate is None:
            continue
        # `credit_rows` marks its overview rows `ledger: False`, and an overhead
        # row is recognisable by its `kind` as well: `build_specs` hands raw
        # ledger rows here, which carry `task`/`spec` or a bare `createdAt`.
        if row.get("ledger") is False or row.get("kind") == "kiro":
            priced_overhead = True
            overhead_rub += credits * rate
        else:
            priced_ledger = True
            ledger_rub += credits * rate
    total = (ledger_rub + overhead_rub) if (priced_ledger or priced_overhead) else None
    return (total, ledger_rub if priced_ledger else None,
            overhead_rub if priced_overhead else None)


def project_credit_index(rows, pricing):
    """`repo -> {creditsRub, creditsRubTasks, creditsRubOverhead}` for every repo.

    Requirement 9.1: a project's `creditsRub` is its tasks plus its overhead
    credits; 9.2 gives a spec only the task half, so both halves are returned.
    A repo missing from the index has no credit line at all, which is not zero.
    """
    grouped = {}
    for row in rows:
        grouped.setdefault(row.get("repo") or "", []).append(row)
    index = {}
    for repo, chunk in grouped.items():
        total, ledger_part, overhead_part = credit_split(chunk, pricing)
        index[repo] = {"creditsRub": total, "creditsRubTasks": ledger_part,
                       "creditsRubOverhead": overhead_part}
    return index


def row_estimates(rows, pricing):
    """One estimate per ledger row, joined onto `/api/state` rows by `key`.

    It reads the very same `rate_at` and the same UTC day as the aggregate, so
    the per-row figure cannot pick a different period than `estimatedRub`. A row
    without credits, without a period, or without a date carries `rub = null`
    and the reason instead of a made-up zero. A duplicate `key` keeps the last
    row, as every other source does.
    """
    out = {}
    for row in rows:
        if row.get("ledger") is False:
            continue
        key = str(row.get("key") or row.get("source") or "")
        credits = row.get("credits") or 0.0
        day = row.get("date")
        entry = {"key": key, "date": day, "credits": round4(credits),
                 "rub": None, "rateRef": None,
                 "estimateConfidence": "estimate", "reason": None}
        if not credits:
            entry["reason"] = "no-credits"
        elif not day:
            entry["reason"] = "no-date"
        else:
            rate, ref = rate_at(pricing, day)
            if rate is None:
                entry["reason"] = "no-pricing-period"
            else:
                entry["rub"] = round2(credits * rate)
                entry["rateRef"] = ref
        # Re-insert so the winner of a duplicate key is also in its row's place.
        out.pop(key, None)
        out[key] = entry
    return list(out.values())


def build_valuation(rows, pricing):
    """`summary.credits.valuation`: a dated estimate that never claims to be a bill.

    Rubles accumulate unrounded and are rounded once on the way out, so a rate
    change cannot move an unrelated row by a rounding step. Each rate group also
    carries the tier price and the FX rate it was priced with, unrounded and with
    their own dates, so the tooltip can show the numbers instead of guessing them
    from `rateRef`.
    """
    if not pricing:
        return None
    total = estimated = rub = 0.0
    estimated_rows = 0
    credited_rows = 0
    refs, unpriced, days = {}, [], []
    for row in rows:
        credits = row.get("credits") or 0.0
        if not credits:
            continue
        credited_rows += 1
        total += credits
        day = row.get("date")
        if not day:
            unpriced.append({"date": None, "source": row["source"], "credits": credits,
                             "unpricedReason": "no-date"})
            continue
        days.append(day)
        tier, fx_entry = rate_selection(pricing, day)
        if tier is None:
            unpriced.append({"date": day, "source": row["source"], "credits": credits,
                             "unpricedReason": "no-pricing-period"})
            continue
        rate = rate_of(tier, fx_entry)
        ref = rate_ref(tier, fx_entry)
        estimated += credits
        estimated_rows += 1
        rub += credits * rate
        bucket = refs.setdefault(ref, {"rateRef": ref, "credits": 0.0, "rub": 0.0,
                                       "estimateConfidence": "estimate",
                                       "usdPerCredit": tier["usdPerCredit"],
                                       "rubPerUsd": fx_entry["rubPerUsd"],
                                       "tierValidFrom": tier["validFrom"],
                                       "fxValidFrom": fx_entry["validFrom"]})
        bucket["credits"] += credits
        bucket["rub"] += credits * rate

    warnings = []
    if not credited_rows:
        warnings.append("no-credit-rows")
    elif total and not estimated:
        # A price file that starts after the first credits prices nothing; the
        # UI shows two numbers, so zero coverage has to be said out loud.
        warnings.append("credits-pricing-zero-coverage")

    rate_refs = sorted(refs.values(), key=lambda item: item["rateRef"])
    for entry in rate_refs:
        entry["credits"] = round4(entry["credits"])
        entry["rub"] = round2(entry["rub"])
    return {
        "estimatedRub": round2(rub) if estimated else None,
        "credits": round4(total),
        "estimatedCredits": round4(estimated),
        "estimatedRows": estimated_rows,
        "rows": credited_rows,
        "coveragePct": round2(100.0 * estimated / total) if total else None,
        "rateRefs": rate_refs,
        # The same estimate cut into ledger rows, joined by `key` onto
        # `/api/state`; the aggregate above is still summed from its own
        # unrounded products.
        "rowEstimates": row_estimates(rows, pricing),
        "unpricedCredits": round4(sum(item["credits"] for item in unpriced)),
        "unpriced": unpriced,
        "estimateConfidence": "estimate",
        # The period of every accounted row, priced or not: a bound that only
        # covered priced rows would shrink when a price file is late.
        "periodStart": min(days) if days else None,
        "periodEnd": max(days) if days else None,
        "warnings": warnings,
    }


# --------------------------------------------------------------------------- #
# spend: one unit on screen, and only what can be proven
# --------------------------------------------------------------------------- #

def currency_for_provider(provider):
    """`RUB`, `USD` or None for a provider name; unknown is unpriced, not guessed."""
    return PROVIDER_CURRENCY.get(str(provider or "").strip().lower())


def is_kiro_model(name):
    """A Kiro model name carries no `provider/` prefix: `claude-*`, `glm-*`, ..."""
    text = str(name or "").strip()
    return bool(text) and "/" not in text


def currency_for_work(model):
    """The currency of the work part of a row, read from its model, by role.

    A composed model (`claude-opus-5.5,deepseek/...`) is split on the comma and
    the first part with a provider prefix decides: the Kiro name in front of it
    belongs to the credit half, and the gates are rubles whatever the model was.
    """
    for part in str(model or "").split(","):
        text = part.strip()
        if not text or is_kiro_model(text):
            continue
        return currency_for_provider(text.split("/", 1)[0])
    return None


def rub_per_usd(pricing, day):
    """The dated FX rate and its `validFrom`, from `rate_selection` - one rate, one place."""
    _tier, fx_entry = rate_selection(pricing, day)
    if fx_entry is None:
        return None, None
    return fx_entry["rubPerUsd"], fx_entry["validFrom"]


def rub_from_usd(amount, day, pricing):
    """Rubles for a USD amount on a day, or None when no rate covers that day."""
    if amount is None or not day:
        return None
    rate, _ref = rub_per_usd(pricing, day)
    return None if rate is None else amount * rate


def subscriptions_for_day(day, pricing):
    """`[{id, usd, rub}]` for the subscriptions active on a day.

    A monthly price is spread over the calendar days of its month, so a 30-day
    month charges `usd * fx / 30` and the whole month adds back `usd * fx`.
    """
    active = (pricing or {}).get("subscriptions") or []
    if not active or not day:
        return []
    moment = dt.date.fromisoformat(day)
    days_in_month = calendar.monthrange(moment.year, moment.month)[1]
    out = []
    for entry in active:
        if entry["validFrom"] > day:
            continue
        if entry.get("activeUntil") and day >= entry["activeUntil"]:
            continue
        rub = rub_from_usd(entry["usd"], day, pricing)
        if rub is None:
            continue
        out.append({"id": entry["id"], "usd": entry["usd"],
                    "rub": rub / days_in_month})
    return out


def session_currency(row):
    """A session row's currency: its own `currency`, else its provider, else None."""
    value = row.get("currency")
    if isinstance(value, str) and value.strip():
        return value.strip().upper()
    return currency_for_provider(row.get("provider"))


def work_breakdown(row):
    """`(rub, usd, credits, unpriced_rows)` for one ledger row, by role.

    The work part takes its currency from the model; the gates always went
    through PlusVibe, so they are rubles - the assumption is counted in
    `gate-currency-defaulted:<n>` and never made silently.
    """
    if not row_is_priced(row):
        return 0.0, 0.0, 0.0, 0
    rub = usd = 0.0
    work = row.get("costWorkRub")
    if work:
        currency = currency_for_work(row.get("model"))
        if currency == "RUB":
            rub += work
        elif currency == "USD":
            usd += work
        else:
            return rub, usd, row.get("credits") or 0.0, 1
    gates = (row.get("costGateRoutineRub") or 0.0) + (row.get("costGateDeepRub") or 0.0)
    rub += gates
    return rub, usd, row.get("credits") or 0.0, 0


def session_parts(row):
    """`(rub, usd, unreconciled)` of a session row split per message, or None.

    The producer writes `parts = {rub, usd}` and the remainder `unreconciled`
    when a session switched providers mid-flight; a row without a well-formed
    `parts` object has no split and returns None. `unreconciled` is a unit-less
    remainder, not money: it never enters either currency part.
    """
    parts = row.get("parts")
    if not isinstance(parts, dict):
        return None
    rub = as_num(parts.get("rub")) or 0.0
    usd = as_num(parts.get("usd")) or 0.0
    remainder = as_num(row.get("unreconciled")) or 0.0
    if remainder < 0:
        remainder = 0.0
    return rub, usd, remainder


def implied_price(row):
    """`costRub / ((tokensIn + cacheRead) / 1e6)`, or None when it has no scale."""
    tokens = (as_num(row.get("tokensIn")) or 0.0) + (as_num(row.get("cacheRead")) or 0.0)
    cost = as_num(row.get("costRub"))
    if tokens <= 0 or not cost or cost <= 0:
        return None
    return cost / (tokens / 1e6)


def median_price_index(overhead):
    """The median implied price per `(provider, model)` over the window.

    Only rows that the split paged could be trusted go in: a row with `parts`
    and nothing left unreconciled. A historical row without `parts` cannot be
    used to judge its own kind, and an empty pair or a row with no price scale
    says nothing about the pair. The list stays a list, so `len` of it is the
    pair's sample count when a `(provider, model)` pair is checked.
    """
    samples = {}
    for row in overhead or ():
        if row.get("kind") != "session":
            continue
        parts = session_parts(row)
        if parts is None or parts[2]:
            continue
        provider = str(row.get("provider") or "").strip()
        model = str(row.get("model") or "").strip()
        if not provider or not model:
            continue
        price = implied_price(row)
        if price is None:
            continue
        samples.setdefault((provider, model), []).append(price)
    return samples


def price_flag(row, medians):
    """`(flag, verdict)` for one session row that has no `parts`.

    `flag` is `"inconsistent"` when the implied price is more than 5x off its
    pair's median or less than a fifth of it, else None. `verdict` explains a
    skip - "unpriced" for a row or pair that cannot be judged at all, "thin"
    for a pair below `MIN_CHECKED_SESSION_ROWS` - and is "clean" otherwise.
    """
    provider = str(row.get("provider") or "").strip()
    model = str(row.get("model") or "").strip()
    if not provider or not model:
        return None, "unpriced"
    samples = medians.get((provider, model))
    if not samples:
        return None, "unpriced"
    if len(samples) < MIN_CHECKED_SESSION_ROWS:
        return None, "thin"
    price = implied_price(row)
    if price is None:
        return None, "clean"
    ratio = price / statistics.median(samples)
    if ratio > INCONSISTENT_HIGH or ratio < INCONSISTENT_LOW:
        return "inconsistent", "clean"
    return None, "clean"


# A model's rate is derived from a priced dispatch only once **at least one** of
# its rows carries this many tokens: a single 100 000+ token dispatch is real
# evidence, while a handful of short rows that merely add up to the same figure
# would let one rounding step set the price. Below it the rate is not guessed.
MIN_RATE_TOKENS = 100000
# The label every derived rate carries. A single priced row cannot separate the
# input, output and cache parts of the bill, so the rate is blended over all
# three - and says so instead of pretending to be three true prices.
BLENDED_CONFIDENCE = "blended"
ESTIMATE_REASON = "rate-from-priced-dispatches"


def session_total_tokens(row):
    """`tokensIn + tokensOut + cacheRead` of a row, or None when it carries none.

    None is the honest answer for a row without tokens: a session of zero
    tokens cannot be priced, and a zero would read as a priced nothing.
    """
    parts = [as_num(row.get(field)) for field in ("tokensIn", "tokensOut", "cacheRead")]
    if all(part is None for part in parts):
        return None
    return sum(part for part in parts if part)


def derive_model_rates(rows):
    """A blended ruble rate per model, from the ledger rows that were priced.

    The evidence is the dispatches whose money is known: a row with
    `costWorkRub > 0`, a `model` and tokens. For each model the rate is the
    ratio of the totals, never the mean of per-row ratios:

        rate = SUM costWorkRub / SUM (tokensIn + tokensOut + cacheRead)

    The rate is **blended** across input, output and cache tokens because a
    single priced row cannot separate them: the provider publishes one figure
    for the whole request, so any three-way split would be invented. The rate
    is therefore labelled `confidence: "blended"` and the estimate built from
    it is an approximation, never a measurement.

    Only a row whose work part is rubles is evidence: a dollar-priced row is
    divided by the same token count and would poison the blended rate, so a row
    with `currency_for_work(row["model"]) != "RUB"` is skipped.

    A model is derived only when at least one of its priced rows carries
    `MIN_RATE_TOKENS` (100 000) tokens or more - the stricter reading, not a
    sum over all rows: a short row's rounding must never set the price. Below
    that its rate is not guessed and the model stays unestimated. Each model
    keeps its row count and token total so the caller can report how strong the
    evidence is. The result maps `model -> {rate, rows, tokens}`.
    """
    sums = {}
    for row in rows or ():
        cost = as_num(row.get("costWorkRub"))
        if cost is None or cost <= 0:
            continue
        model = str(row.get("model") or "").strip()
        if not model:
            continue
        if currency_for_work(model) != "RUB":
            continue
        tokens = session_total_tokens(row)
        if not tokens:
            continue
        bucket = sums.setdefault(model, {"rub": 0.0, "tokens": 0.0, "rows": 0,
                                         "maxTokens": 0.0})
        bucket["rub"] += cost
        bucket["tokens"] += tokens
        bucket["rows"] += 1
        bucket["maxTokens"] = max(bucket["maxTokens"], tokens)
    rates = {}
    for model, bucket in sums.items():
        if bucket["maxTokens"] < MIN_RATE_TOKENS:
            continue
        rates[model] = {"rate": bucket["rub"] / bucket["tokens"],
                        "rows": bucket["rows"],
                        "tokens": int(bucket["tokens"]),
                        "confidence": BLENDED_CONFIDENCE}
    return rates


def estimate_session_rub(row, rates):
    """The blended estimate for one overhead session row, or None.

    An estimate needs all of: `kind == "session"`, `priced == false` (a priced
    row already carries its measured cost), a provider in `PROVIDER_CURRENCY`,
    a model with a derived rate and a token count. Anything missing gives None,
    never 0: an unknown estimate and an estimate of nothing are different facts.
    The session's currency has to be the rate's currency too - a rate learned
    from ruble dispatches says nothing about a dollar session.
    """
    if not isinstance(row, dict):
        return None
    if row.get("kind") != "session" or row.get("priced"):
        return None
    if str(row.get("provider") or "").strip().lower() not in PROVIDER_CURRENCY:
        return None
    if session_currency(row) != "RUB":
        return None
    model = str(row.get("model") or "").strip()
    known = (rates or {}).get(model)
    if not known:
        return None
    tokens = session_total_tokens(row)
    if not tokens:
        return None
    return round4(known["rate"] * tokens)


def estimated_sessions(overhead, rates, dates=None):
    """(block, byDay) for the sessions the account invoice covers only in bulk.

    `block` is `summary.spend.estimated`: the sum of the known estimates only,
    cut per model. `byDay` maps a UTC day to `{rub, sessions}` for the days that
    carry at least one estimate.

    The estimate covers the window, and only the window: a session counts when
    its `pricing_day(row["at"])` is in `dates`, the same list `build_spend` builds
    `summary.days` from. A session from a day outside it is priced for no part of
    this block - otherwise the total would quietly grow with history while
    `byDay` kept listing the window's days, and the two would disagree by
    construction. A `dates` of None means no window was asked for and every
    session counts.

    `estimatedRub`, `estimatedSessions`, `estimatedByModel[].{rub,sessions,rows,
    tokens}` and `estimatedDays` are all computed over that exact set, so the
    invariant holds by construction:

        estimatedRub == sum(estimatedDays[].rub) == sum(estimatedByModel[].rub)

    A model with no derivable rate is still reported, with `rate: null,
    rub: null` and its session count, so a reader sees what could not be
    estimated instead of it silently vanishing. Money is rounded with `round4`,
    the same step the measured fields use.
    """
    window = None if dates is None else set(dates)
    models, per_day = {}, {}
    total_rub, sessions = 0.0, 0
    for row in overhead or ():
        day = pricing_day(row.get("at"))
        if window is not None and day not in window:
            continue
        model = str(row.get("model") or "").strip()
        if not model:
            continue
        estimate = estimate_session_rub(row, rates)
        if estimate is None:
            # A model with no derivable rate is named, never dropped: it enters
            # `byModel` with `rate: null, rub: null` and its session count, so
            # the page can say what could not be estimated. Its money is outside
            # every sum - `null` rub is an unknown, not a zero.
            if row.get("kind") == "session" and not row.get("priced") \
                    and str(row.get("provider") or "").strip().lower() in PROVIDER_CURRENCY:
                models.setdefault(model, {"rub": None, "sessions": 0})
                models[model]["sessions"] += 1
            continue
        bucket = models.setdefault(model, {"rub": 0.0, "sessions": 0})
        bucket["rub"] = (bucket["rub"] or 0.0) + estimate
        bucket["sessions"] += 1
        total_rub += estimate
        sessions += 1
        if day:
            day_bucket = per_day.setdefault(day, {"rub": 0.0, "sessions": 0})
            day_bucket["rub"] += estimate
            day_bucket["sessions"] += 1

    by_model = []
    for model in sorted(models):
        known = rates.get(model) or {}
        entry = models[model]
        by_model.append({
            "model": model,
            "rate": known.get("rate"),
            "rows": known.get("rows"),
            "tokens": known.get("tokens"),
            "rub": round4(entry["rub"]) if entry["rub"] is not None else None,
            "sessions": entry["sessions"],
            "confidence": BLENDED_CONFIDENCE if known else None,
        })
    by_model.sort(key=lambda item: (-(item["rub"] or 0.0), item["model"]))
    by_day = []
    for day in sorted(per_day):
        bucket = per_day[day]
        by_day.append({"date": day, "rub": round4(bucket["rub"]),
                       "sessions": bucket["sessions"]})
    block = {
        "rub": round4(total_rub) if sessions else None,
        # A count of rows and a count of sessions happen to be the same thing
        # today: one estimate per overhead session row. Both are reported so a
        # consumer never has to guess which one it is reading.
        "sessions": sessions,
        "rows": sessions,
        "byModel": by_model,
        "reason": ESTIMATE_REASON,
        "estimateConfidence": BLENDED_CONFIDENCE,
    }
    return block, by_day


def spend_components(rows, overhead, pricing, valuation_ok, dates=None):
    """The parts of every day of the window, unrounded, plus what could not be priced.

    `rows` are the ledger rows; `overhead` is the raw overhead file, which is
    where the residual invoice and the Kiro credit rows live. A day's rubles
    prefer the provider invoice over the PlusVibe rows of that day, and the
    invoice is never added on top of them; other ruble providers (RouterAI) are
    added either way. When the price file did not pass validation there is no
    rate and no tariff, so every estimated part is None and the day keeps only
    the rubles it measured.
    """
    provider_day = {}
    for row in overhead or ():
        if row.get("kind") == "residual" and row.get("providerTotalRub") is not None:
            provider_day[row["at"]] = row["providerTotalRub"]

    # Requirement 10.5: the median implied price is built once, before any row
    # is summed, from the rows that the paged split already reconciled.
    medians = median_price_index(overhead)
    thin_pairs = 0
    unverified_units = 0.0
    unverified_sessions = 0
    unverified_by_day = {}

    def blank():
        return {"rub": 0.0, "plusvibe": 0.0, "usd": 0.0, "rubRows": 0,
                "credits": 0.0, "kiro": 0.0, "unpricedRows": 0}

    def add_rub(bucket, amount):
        """A ruble part exists only when a row actually contributed one.

        `rub` is rounded and reported on the strength of this counter, not of
        the sum: no ruble row and ruble rows that happen to cancel out to zero
        are different answers, and only the first one is `null`.
        """
        bucket["rub"] += amount
        if amount:
            bucket["rubRows"] += 1

    def unverify(day, amount):
        """Count an amount the split could not attribute to a currency."""
        nonlocal unverified_units, unverified_sessions
        unverified_units += amount
        unverified_sessions += 1
        unverified_by_day[day] = unverified_by_day.get(day, 0.0) + amount

    parts, unpriced_rows, defaulted_gates = {}, 0, 0
    for row in rows:
        day = row_credit_day(row)
        if not day:
            continue
        rub, usd, credits, unpriced = work_breakdown(row)
        unpriced_rows += unpriced
        # Requirement 1.2: a priced row's gates are rubles, and a row that does
        # not say so is defaulted - which the warnings count.
        if row_is_priced(row) and (row.get("costGateRoutineRub") or row.get("costGateDeepRub")):
            evidence = row.get("currencyEvidence")
            if not evidence or evidence == "gate-default-rub":
                defaulted_gates += 1
        bucket = parts.setdefault(day, blank())
        add_rub(bucket, rub)
        bucket["usd"] += usd
        bucket["credits"] += credits
        bucket["unpricedRows"] += unpriced

    for row in overhead or ():
        kind = row.get("kind")
        day = pricing_day(row.get("at"))
        if not day:
            continue
        bucket = parts.setdefault(day, blank())
        if kind == "session":
            if not row.get("priced") or row.get("costRub") is None:
                if session_currency(row) is None:
                    bucket["unpricedRows"] += 1
                    unpriced_rows += 1
                continue
            # Requirement 10.4: the per-message split wins over `currency`. The
            # row's remainder is not money and is counted apart from both sums.
            split = session_parts(row)
            if split is not None:
                part_rub, part_usd, remainder = split
                add_rub(bucket, part_rub)
                provider = str(row.get("provider") or "").strip().lower()
                if provider in ("", RESIDUAL_PROVIDER):
                    bucket["plusvibe"] += part_rub
                bucket["usd"] += part_usd
                if remainder:
                    unverify(day, remainder)
                continue
            flag, verdict = price_flag(row, medians)
            if verdict == "thin":
                thin_pairs += 1
            if flag == "inconsistent":
                # Requirement 10.5: a row whose price is off its pair's median
                # is not folded into a currency - its whole cost is unverified.
                unverify(day, row["costRub"])
                continue
            currency = session_currency(row)
            if currency == "USD":
                bucket["usd"] += row["costRub"]
            elif currency == "RUB":
                # A PlusVibe session is the same bill as the account invoice. A
                # row that names no provider is the old producer and is the
                # PlusVibe shape too.
                provider = str(row.get("provider") or "").strip().lower()
                if provider in ("", RESIDUAL_PROVIDER):
                    bucket["plusvibe"] += row["costRub"]
                add_rub(bucket, row["costRub"])
            else:
                bucket["unpricedRows"] += 1
                unpriced_rows += 1
        elif kind == "kiro":
            bucket["kiro"] += row.get("credits") or 0.0

    # Requirement 4.2: the invoice replaces the PlusVibe rows of its own day -
    # it is never added to them, and every other ruble provider stays as is.
    for day, total in provider_day.items():
        bucket = parts.get(day)
        if bucket is None:
            continue
        bucket["rub"] = bucket["rub"] - bucket["plusvibe"] + total
        bucket["basis"] = "provider"

    # A subscription runs on days that carry no rows at all, so the days of the
    # window are made here, not by whatever the rows happened to touch.
    for day in dates or ():
        if day not in parts:
            parts[day] = blank()

    days = {}
    for day, bucket in parts.items():
        credits = max(bucket["kiro"], bucket["credits"])
        # Requirement 10.4: a ruble part exists only when a row contributed a
        # ruble amount. A day whose only money is unverified has `rub: null`,
        # never a rounded 0.0, and `unverified` never makes a day `measured`.
        known_rub = bucket["rubRows"] or bucket.get("basis") == "provider"
        rub = round4(bucket["rub"]) if known_rub else None
        unverified_day = round4(unverified_by_day.get(day, 0.0))
        usd_rub = rub_from_usd(bucket["usd"], day, pricing) if bucket["usd"] else None
        credits_rub = None
        if credits and valuation_ok:
            rate, _ref = rate_at(pricing, day)
            credits_rub = credits * rate if rate is not None else None
        subs = subscriptions_for_day(day, pricing) if valuation_ok else []
        subs_rub = round4(sum(item["rub"] for item in subs)) if subs else None
        days[day] = {
            "rub": rub,
            "usdRub": round4(usd_rub),
            "creditsRub": round4(credits_rub),
            "subscriptionsRub": subs_rub,
            "unverified": unverified_day or None,
            "basis": bucket.get("basis", "rows"),
            "unpricedRows": bucket["unpricedRows"],
            "parts": {"rub": rub, "usd": round4(usd_rub), "credits": round4(credits_rub),
                      "subscriptions": [{"id": item["id"], "usd": item["usd"],
                                         "rub": round4(item["rub"])} for item in subs]},
        }
    return days, {"rows": unpriced_rows, "gateDefaulted": defaulted_gates,
                  "unverified": {"units": round4(unverified_units),
                                 "sessions": unverified_sessions},
                  "thinPairs": thin_pairs}


def load_account(cache, path, today=None, strict=False):
    """The provider's newest account row, or (None, [warning]).

    The file is a JSONL of sync runs and the newest row wins - a row written
    yesterday is still the newest, and it is `build_spend` that refuses to call
    it today's spend. A malformed shape is reported and yields no row: this
    block qualifies the money, it never blocks the request.
    """
    today = today if isinstance(today, dt.date) else dt.datetime.now(dt.timezone.utc).date()
    try:
        rows = cache.read_jsonl(path)
    except (OSError, UnicodeDecodeError, DataError) as exc:
        message = ACCOUNT_UNREADABLE + "%s: %s" % (os.path.basename(path), exc)
        if strict:
            raise DataError(message) from exc
        return None, [message]
    if rows is None:
        return None, ["account-missing"]
    if not rows:
        return None, [ACCOUNT_UNREADABLE + os.path.basename(path) + ": no rows"]

    stamps = [(parse_ts(row.get("at")), row) for row in rows]
    dated = [(stamp, row) for stamp, row in stamps if stamp is not None]
    if not dated:
        message = ACCOUNT_UNREADABLE + os.path.basename(path) + ": no row carries a readable at"
        if strict:
            raise DataError(message)
        return None, [message]
    stamp, row = max(dated, key=lambda item: (item[0], str(item[1].get("at"))))
    problem = _account_row_problem(row)
    if problem:
        message = ACCOUNT_UNREADABLE + problem
        if strict:
            raise DataError(message)
        return None, [message]
    return _account_row(row), []


def _account_plusvibe(row):
    """The PlusVibe part of an account line, flat legacy form included.

    The current producer nests it under `plusvibe`; the flat form carried the
    same five fields at the top level and is still read, because an old file
    must never break the page. A row with neither shape has no PlusVibe entry.
    """
    nested = row.get("plusvibe")
    if isinstance(nested, dict):
        return nested
    if any(name in row for name in ("spendTodayRub", "spendMonthRub", "balanceRub")):
        return row
    return None


def _account_deepseek(row):
    """The DeepSeek part of an account line, or None when it is not there."""
    part = row.get("deepseek")
    return part if isinstance(part, dict) else None


def _account_row_problem(row):
    """Why a line cannot be read, or None. A legacy line must still be whole."""
    plusvibe = _account_plusvibe(row)
    if plusvibe is None:
        return "row %s has neither a plusvibe block nor the flat form" % row.get("at")
    for name in ("spendTodayRub", "spendMonthRub"):
        if name not in plusvibe:
            return "row %s is missing %s" % (row.get("at"), name)
    if as_num(plusvibe.get("spendTodayRub")) is None \
            or as_num(plusvibe.get("spendMonthRub")) is None:
        return "row %s has a non-numeric spend" % row.get("at")
    return None


def _account_currency(row, plusvibe):
    """The one order a line's ruble currency is resolved in, for every reader.

    The nested producer block is the authoritative part; the top-level
    `currency` is the legacy location of the same fact. Both `_account_row` and
    `account_block` resolve it through this function, so a row whose two places
    disagree cannot be read two different ways depending on the caller.
    """
    return (plusvibe or {}).get("currency") or row.get("currency")


def _account_row(row):
    """One normalized account line: every provider that carries data.

    `plusvibe` is always present (the line is rejected without it); `deepseek`
    is present only when the producer wrote a `deepseek` block, and a block
    without `available` or a balance is still an entry - its figures are just
    null, never invented.
    """
    plusvibe = _account_plusvibe(row) or {}
    deepseek = _account_deepseek(row)
    currency = _account_currency(row, plusvibe)
    entry = {
        "at": row.get("at"),
        "plusvibe": {
            "spendTodayRub": as_num(plusvibe.get("spendTodayRub")),
            "spendMonthRub": as_num(plusvibe.get("spendMonthRub")),
            "requestsToday": plusvibe.get("requestsToday"),
            "balanceRub": as_num(plusvibe.get("balanceRub")),
            "currency": currency,
        },
        "deepseek": None,
        # The legacy flattening, kept because callers and the selftest pin the
        # old keys: `spendTodayRub` here is always the PlusVibe figure.
        "spendTodayRub": as_num(plusvibe.get("spendTodayRub")),
        "spendMonthRub": as_num(plusvibe.get("spendMonthRub")),
        "requestsToday": plusvibe.get("requestsToday"),
        "balanceRub": as_num(plusvibe.get("balanceRub")),
        "currency": currency,
        "source": "provider",
    }
    if deepseek is not None:
        entry["deepseek"] = {
            "balanceUsd": as_num(deepseek.get("balanceUsd")),
            "available": deepseek.get("available"),
            "currency": deepseek.get("currency") or "USD",
        }
    return entry


def _today_day(days, now=None, stamp=None):
    """The spend day of *today*, or None when the window does not reach it.

    `now` is the clock: a datetime is read in UTC, a date is taken as is.
    `stamp` is kept only because callers pass it; the day is never read off it -
    it is looked up by `now` in the window and is null when absent, which covers
    both a window that ends yesterday and an account line from another day (the
    latter is `_today_is_account_day`'s verdict, not this function's).
    """
    if now is None:
        today = dt.datetime.now(dt.timezone.utc).date()
    elif isinstance(now, dt.datetime):
        today = now.astimezone(dt.timezone.utc).date()
    else:
        today = now
    for entry in days or ():
        if entry.get("date") == today.isoformat():
            return entry
    return None


def _today_is_account_day(account, now=None):
    """True when the account line was written today (UTC)."""
    stamp = parse_ts(account.get("at")) if isinstance(account, dict) else None
    if stamp is None:
        return False
    if now is None:
        today = dt.datetime.now(dt.timezone.utc).date()
    elif isinstance(now, dt.datetime):
        today = now.astimezone(dt.timezone.utc).date()
    else:
        today = now
    return stamp.date() == today


def _gap(provider_rub, measured_rub):
    """provider - measured, sign kept; null when either side is unknown."""
    if provider_rub is None or measured_rub is None:
        return None
    return round4(provider_rub - measured_rub)


def provider_entries(account, days, now=None):
    """One entry per provider that has data, for `summary.spend.providers`.

    Every measured figure is read off the same day bucket `days[-1].totalRub`
    comes from, so the list can never disagree with the day series: PlusVibe's
    share is the ruble part, DeepSeek's is the dollar part converted at the
    day's rate. A provider whose own API publishes no per-day figure
    (`deepseek`) carries `providerTodayRub: null` and therefore `gapRub: null`
    too - a missing figure never becomes a zero, and a zero gap would be a lie
    of its own. No provider figure below the measured one is clamped: an
    over-estimated day shows a negative gap, which is the honest answer.

    A day with no rows of a provider still lists it with `measuredTodayRub`
    `0.0`, because the absence of a row is a measurement of zero here - the
    provider is present in the account line. A day with no bucket at all (a
    window that does not reach today, or an account line from another day)
    leaves both sides null instead.
    """
    if not isinstance(account, dict) or account.get("source") != "provider":
        return []
    if not _today_is_account_day(account, now):
        return []
    day = _today_day(days, now)
    if day is None:
        return []
    has_rows = day.get("measured") is True or day.get("totalRub") is not None
    plusvibe = account.get("plusvibe") or {}
    entries = [{
        "id": "plusvibe",
        "currency": plusvibe.get("currency") or "RUB",
        "providerTodayRub": as_num(plusvibe.get("spendTodayRub")),
        "measuredTodayRub": (day.get("rub") or 0.0) if has_rows else None,
        "gapRub": _gap(as_num(plusvibe.get("spendTodayRub")),
                       (day.get("rub") or 0.0) if has_rows else None),
        "balanceRub": as_num(plusvibe.get("balanceRub")),
        "balanceUsd": None,
        "requestsToday": plusvibe.get("requestsToday"),
    }]
    deepseek = account.get("deepseek")
    if isinstance(deepseek, dict):
        measured_usd = (day.get("usdRub") or 0.0) if has_rows else None
        entries.append({
            "id": "deepseek",
            "currency": deepseek.get("currency") or "USD",
            # No per-day endpoint on the provider: null, never 0.
            "providerTodayRub": None,
            # Today every USD row in the ledger is the conductor's own DeepSeek
            # session, so the day's converted USD bucket stands in for this
            # vendor's figure. That is an assumption, not a measurement: a
            # second USD provider would be counted here as DeepSeek too.
            "measuredTodayRub": measured_usd,
            # A provider with no figure never produces a gap.
            "gapRub": None,
            "balanceRub": None,
            "balanceUsd": as_num(deepseek.get("balanceUsd")),
            "requestsToday": None,
        })
    return entries


def provider_totals(entries, days, now=None):
    """(totalProviderTodayRub, totalMeasuredTodayRub, totalGapRub).

    `totalMeasuredTodayRub` is the day's `totalRub` minus its subscription
    part: money measured from work and providers, not the flat charge. A day
    without a subscription part is simply `totalRub` - only a present part is
    subtracted, and an absent one is no charge, not a zero to guess at. The gap
    total adds only the measured portions of providers that publish a figure,
    so it is `plusvibe.gapRub` while PlusVibe is the only one reporting - a
    null is left out of a sum, never treated as a number.
    """
    known = _sum_known([entry["providerTodayRub"] for entry in entries])
    total_provider = round4(known) if known is not None else None

    day = _today_day(days, now)
    total_measured = None
    if day is not None:
        total = day.get("totalRub")
        if total is not None:
            # `None` is "this day declares no subscription", not a missing
            # number: only a present part is subtracted.
            subs = day.get("subscriptionsRub")
            total_measured = round4(total - subs) if subs is not None else round4(total)

    gaps = _sum_known([entry["gapRub"] for entry in entries
                       if entry["providerTodayRub"] is not None])
    total_gap = round4(gaps) if gaps is not None else None
    return total_provider, total_measured, total_gap


def account_block(account, days, now=None):
    """(provider, measuredTodayRub, unattributedTodayRub) for `summary.spend`.

    The board can only see what it priced itself; the provider bills every
    request of the day, including a worker still running, a session that
    belongs to no task, and pricing it counts slightly differently. The gap is
    the honest answer and is handed over as a number, not hidden: when the
    provider reports less than the board an over-estimated day, the negative
    value is returned as is. A row from a day other than today is not today's
    spend, so all three keys go null instead of showing yesterday's total.

    `unattributedTodayRub` and `plusvibe.gapRub` are deliberately not the same
    number: this one compares the provider with the *whole* day (`totalRub`),
    the entry's gap compares it with that provider's own measured part
    (`day["rub"]`). The two part company as soon as the day carries dollars,
    credits or a subscription - money the PlusVibe bill cannot include - and
    collapsing them into one figure would hide exactly that difference.
    """
    if not isinstance(account, dict) or account.get("source") != "provider":
        return None, None, None
    stamp = parse_ts(account.get("at"))
    if stamp is None:
        return None, None, None
    if not _today_is_account_day(account, now):
        return None, None, None

    day = _today_day(days, now)
    measured = day.get("totalRub") if day else None
    plusvibe = account.get("plusvibe") or {}
    provider_rub = as_num(plusvibe.get("spendTodayRub"))
    unattributed = round4(provider_rub - measured) \
        if provider_rub is not None and measured is not None else None
    entries = provider_entries(account, days, now)
    plusvibe_entry = entries[0] if entries else None
    provider = {
        "at": account.get("at"),
        "spendTodayRub": provider_rub,
        "spendMonthRub": as_num(plusvibe.get("spendMonthRub")),
        "requestsToday": plusvibe.get("requestsToday"),
        "balanceRub": as_num(plusvibe.get("balanceRub")),
        "currency": _account_currency(account, plusvibe),
        "source": "provider",
        # The same entry the `providers` list carries, so the two can never
        # drift: the scalar block is the PlusVibe one, kept for compatibility.
        "providerTodayRub": plusvibe_entry["providerTodayRub"] if plusvibe_entry else None,
        "measuredTodayRub": plusvibe_entry["measuredTodayRub"] if plusvibe_entry else None,
        "gapRub": plusvibe_entry["gapRub"] if plusvibe_entry else None,
        "balanceUsd": None,
    }
    return provider, measured, unattributed


def build_spend(rows, overhead, pricing, valuation_ok, dates, account=None, now=None):
    """`summary.spend`: the daily row and the account total, in rubles.

    `dates` is the window `summary.days` is built from - the same list, so the
    two day series cannot drift apart and a second window never appears.

    A day is `measured` when a ruble, dollar or credit part is known; a
    subscription alone is background spend, not a measurement of work. Anything
    whose currency could not be proven is kept out of the sums and counted in
    `unpricedCurrency` instead, with a warning that names it.

    `account` is the provider's newest account row (see `load_account`) and
    `now` the clock `today` is read from; together they add the three keys that
    say how much of the provider's own bill the board could not attribute. They
    never change `days[]`: the measured day totals stay exactly as they were.

    `estimatedRub`, `estimatedByModel` and `estimatedDays` are the one block that
    prices the PlusVibe sessions the invoice only covers in bulk. The rate is
    blended from the priced dispatches (`derive_model_rates`) and the estimate is
    built by `estimated_sessions`, which is limited to the same `dates` window as
    the day series - so `estimatedRub == sum(estimatedDays[].rub) ==
    sum(estimatedByModel[].rub)`. Neither reads nor writes a measured field.
    """
    by_day, meta = spend_components(rows, overhead, pricing, valuation_ok, dates)

    # The PlusVibe sessions the invoice covers only in bulk: the provider sells
    # them inside the residual and publishes no per-model price, so their rubles
    # are derived from the priced dispatches. This block is additive and never
    # reaches a measured field - `days[].totalRub`, `days[].measured`, `totalRub`
    # and every provider/gap figure below are computed from the measured parts
    # alone, exactly as they were before this block existed.
    rates = derive_model_rates(rows)
    estimate_block, estimated_by_day = estimated_sessions(overhead, rates, dates)

    days, warnings = [], []
    totals = {"measured": 0, "estimated": 0, "unpriced": 0}
    known_total = None
    for day in dates:
        entry = by_day.get(day) or {"rub": None, "usdRub": None, "creditsRub": None,
                                    "subscriptionsRub": None, "unverified": None,
                                    "basis": "rows",
                                    "unpricedRows": 0,
                                    "parts": {"rub": None, "usd": None, "credits": None,
                                              "subscriptions": []}}
        parts = [entry["rub"], entry["usdRub"], entry["creditsRub"],
                 entry["subscriptionsRub"]]
        total = _sum_known(parts)
        measured = any(entry[name] is not None
                       for name in ("rub", "usdRub", "creditsRub"))
        estimated = any(entry[name] is not None
                        for name in ("usdRub", "creditsRub", "subscriptionsRub"))
        day_entry = {"date": day, "rub": entry["rub"], "usdRub": entry["usdRub"],
                     "creditsRub": entry["creditsRub"],
                     "subscriptionsRub": entry["subscriptionsRub"],
                     "totalRub": round4(total), "measured": measured,
                     "estimated": estimated, "basis": entry["basis"],
                     "unverified": entry.get("unverified"),
                     "unpricedRows": entry["unpricedRows"], "parts": entry["parts"]}
        days.append(day_entry)
        if total is not None:
            known_total = (known_total or 0.0) + total
        totals["measured"] += 1 if measured else 0
        totals["estimated"] += 1 if estimated else 0
        totals["unpriced"] += 1 if entry["unpricedRows"] else 0

    if pricing is None or not pricing.get("subscriptions"):
        warnings.append(SUBSCRIPTIONS_NOT_DECLARED)
    if meta["gateDefaulted"]:
        warnings.append("gate-currency-defaulted:%d" % meta["gateDefaulted"])
    if meta["rows"]:
        warnings.append("currency-unknown:%d rows" % meta["rows"])
    # Requirement 10.4: what the split could not attribute is not money. It is
    # counted apart, with a warning that names how many sessions carry it.
    unverified = meta.get("unverified") or {"units": 0.0, "sessions": 0}
    if unverified["sessions"]:
        warnings.append("mixed-unreconciled:%d" % unverified["sessions"])
    if meta.get("thinPairs"):
        warnings.append("median-thin:%d" % meta["thinPairs"])

    # The provider's own bill next to the board's own: three keys, all null when
    # the account line is missing, unreadable or not from today. `measured` is
    # the rubric of the day that is *today*, never the last day of the window -
    # the two are the same only when the window ends today.
    provider, measured_today, unattributed = account_block(account, days, now)

    # The same numbers, one line per provider: the conductor's own DeepSeek
    # session is real money the PlusVibe bill can never include, so the board
    # has to say it apart from the provider that does publish a daily figure.
    providers = provider_entries(account, days, now)
    total_provider, total_measured, total_gap = provider_totals(providers, days, now)

    return {
        "days": days,
        # `estimatedDays` and `estimatedDayCount` are the same number, kept under
        # both names for compatibility: `src/charts/spend.js` reads
        # `range.estimatedDays` for the caption and the "estimate" mark, and
        # `estimatedDayCount` is the unambiguous name. They must stay equal -
        # property-10.14 asserts the key set so a rename cannot pass silently.
        # This is a count of days, not the top-level `estimatedDays` list, which
        # is a different object (one entry per estimated day) and keeps its name.
        "range": {"from": days[0]["date"] if days else None,
                  "to": days[-1]["date"] if days else None,
                  "days": len(days),
                  "measuredDays": totals["measured"],
                  "estimatedDays": totals["estimated"],
                  "estimatedDayCount": totals["estimated"],
                  "unpricedDays": totals["unpriced"]},
        "totalRub": round4(known_total),
        "estimated": bool(totals["estimated"]),
        # The estimated half of the PlusVibe bill, kept apart from every measured
        # number above: `rub` is a labelled approximation, and `estimatedDays`
        # gives the same figure per day so the page can print "approximately".
        "estimatedRub": estimate_block["rub"],
        "estimatedSessions": estimate_block["sessions"],
        "estimatedByModel": estimate_block["byModel"],
        "estimatedReason": estimate_block["reason"],
        "estimatedConfidence": estimate_block["estimateConfidence"],
        "estimatedDays": estimated_by_day,
        # Requirement 10.4: `units` is a unit-less remainder, not money, and it
        # is deliberately outside `totalRub`.
        "unverified": {"units": round4(unverified["units"]),
                       "sessions": unverified["sessions"]},
        # The field exists so the UI never tries to price it: a sum we could
        # know would already be in rubles.
        "unpricedCurrency": {"rows": meta["rows"], "rubIfKnown": None},
        "provider": provider,
        "measuredTodayRub": measured_today,
        "unattributedTodayRub": unattributed,
        "providers": providers,
        "totalProviderTodayRub": total_provider,
        "totalMeasuredTodayRub": total_measured,
        "totalGapRub": total_gap,
        "warnings": warnings,
    }


def build_activity(rows, overhead, spend, dates):
    """`summary.activity`: what happened on each day of the same window.

    Counters are read off the actual rows - no extrapolation - and a day
    without sessions reports `requests: null`, because the absence of a session
    is not a measurement of zero requests. `spendRub` is copied from the spend
    day and only when that day is `measured`.
    """
    spend_day = {entry["date"]: entry for entry in spend.get("days") or []}

    dispatches, sessions, credits = {}, {}, {}
    for row in rows:
        day = row_credit_day(row)
        if not day:
            continue
        bucket = dispatches.setdefault(day, {"dispatches": 0, "merged": 0, "gates": 0,
                                             "fixRounds": 0, "repos": {}})
        bucket["dispatches"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        bucket["gates"] += int(row.get("gateRounds") or 0) + int(row.get("deepGates") or 0)
        bucket["fixRounds"] += int(row.get("fixRounds") or 0)
        repo = row.get("repo")
        if repo:
            bucket["repos"][repo] = bucket["repos"].get(repo, 0) + 1
        if row.get("credits") is not None:
            credits[day] = credits.get(day, 0.0) + row["credits"]

    for row in overhead or ():
        day = pricing_day(row.get("at"))
        if not day:
            continue
        if row.get("kind") == "session":
            bucket = sessions.setdefault(day, {"sessions": 0, "requests": 0,
                                               "repos": {}})
            bucket["sessions"] += 1
            bucket["requests"] += int(row.get("requests") or 0)
            repo = row.get("repo")
            if repo:
                bucket["repos"][repo] = bucket["repos"].get(repo, 0) + 1
        elif row.get("kind") == "kiro" and row.get("credits"):
            credits[day] = credits.get(day, 0.0) + row["credits"]

    days, max_actions, max_spend = [], 0, None
    for day in dates:
        counts = dispatches.get(day) or {"dispatches": 0, "merged": 0, "gates": 0,
                                         "fixRounds": 0, "repos": {}}
        session = sessions.get(day)
        repos = dict(counts["repos"])
        if session:
            for repo, count in session["repos"].items():
                repos[repo] = repos.get(repo, 0) + count
        top = [repo for repo, _count in sorted(repos.items(), key=lambda item: (-item[1],
                                                                               item[0]))[:3]]
        spend_entry = spend_day.get(day) or {}
        spend_rub = spend_entry.get("totalRub") if spend_entry.get("measured") else None
        actions = counts["dispatches"] + (session["sessions"] if session else 0) + counts["merged"]
        max_actions = max(max_actions, actions)
        if spend_rub is not None:
            max_spend = spend_rub if max_spend is None else max(max_spend, spend_rub)
        days.append({
            "date": day,
            "dispatches": counts["dispatches"],
            "merged": counts["merged"],
            "sessions": session["sessions"] if session else 0,
            "requests": session["requests"] if session else None,
            "gates": counts["gates"],
            "fixRounds": counts["fixRounds"],
            "credits": round4(credits[day]) if day in credits else None,
            "spendRub": spend_rub,
            "topRepos": top,
        })

    return {"days": days,
            "range": {"from": days[0]["date"] if days else None,
                      "to": days[-1]["date"] if days else None,
                      "days": len(days), "maxActions": max_actions,
                      "maxSpendRub": round4(max_spend)}}


YEAR_CELLS = 371  # 53 weeks of 7 days: a year counted as whole calendar weeks


def year_window(today, last_row_day=None):
    """(from, to) of the activity year: whole weeks, ending no earlier than today.

    `to` is today (UTC) or the last row's day when that is newer, so a log the
    clock has run past is never cut short. `from` is the Monday of the week that
    contains `to - 364 days`; since 364 is a whole number of weeks, that Monday
    is also 364 days before the Sunday of `to`'s week, and the two ends always
    span exactly 53 weeks - asserted here instead of padding the tail.
    """
    end = today if isinstance(today, dt.date) else dt.date.fromisoformat(str(today))
    if last_row_day:
        row_day = (last_row_day if isinstance(last_row_day, dt.date)
                   else dt.date.fromisoformat(str(last_row_day)))
        end = max(end, row_day)
    start = end - dt.timedelta(days=364)
    start -= dt.timedelta(days=start.weekday())
    last = end + dt.timedelta(days=6 - end.weekday())
    span = last.toordinal() - start.toordinal() + 1
    assert span == YEAR_CELLS, "activity year must be %d days, got %d" % (YEAR_CELLS, span)
    return start.isoformat(), end.isoformat()


def build_activity_year(rows, overhead, pricing, valuation_ok, today, last_row_day=None):
    """`summary.activity.year`: every day of the year, not only the window's 14.

    Counters come from the same rows `build_activity` reads and money from the
    one `build_spend` call, run over the year's own date list. `build_spend` is a
    pure function of rows and date, so a day's rubles do not depend on the window
    it was computed in: the year and the fortnight agree to the kopeck on the days
    they share. A date with no rows is present with zero actions and no money.
    """
    start, end = year_window(today, last_row_day)
    first = dt.date.fromisoformat(start)
    # 364 is 52 whole weeks, so `from` is the Monday of `to`'s week minus 52 weeks
    # and the Sunday of `to`'s week is exactly `from + 370`: 371 dates, no padding.
    dates = [(first + dt.timedelta(days=offset)).isoformat() for offset in range(YEAR_CELLS)]
    assert len(dates) == YEAR_CELLS and dates[0] == start

    spend = build_spend(rows, overhead, pricing, valuation_ok, dates)
    money = {entry["date"]: entry for entry in spend["days"]}

    dispatches, sessions, credits = {}, {}, {}
    for row in rows or ():
        day = row_credit_day(row)
        if not day:
            continue
        bucket = dispatches.setdefault(day, {"dispatches": 0, "merged": 0, "gates": 0,
                                             "fixRounds": 0, "repos": {}})
        bucket["dispatches"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        bucket["gates"] += int(row.get("gateRounds") or 0) + int(row.get("deepGates") or 0)
        bucket["fixRounds"] += int(row.get("fixRounds") or 0)
        repo = row.get("repo")
        if repo:
            bucket["repos"][repo] = bucket["repos"].get(repo, 0) + 1
        if row.get("credits") is not None:
            credits[day] = credits.get(day, 0.0) + row["credits"]

    for row in overhead or ():
        day = pricing_day(row.get("at"))
        if not day:
            continue
        if row.get("kind") == "session":
            bucket = sessions.setdefault(day, {"sessions": 0, "requests": 0, "repos": {}})
            bucket["sessions"] += 1
            bucket["requests"] += int(row.get("requests") or 0)
            repo = row.get("repo")
            if repo:
                bucket["repos"][repo] = bucket["repos"].get(repo, 0) + 1
        elif row.get("kind") == "kiro" and row.get("credits"):
            credits[day] = credits.get(day, 0.0) + row["credits"]

    days, active_days, total_actions, max_actions, max_spend = [], 0, 0, 0, None
    for day in dates:
        counts = dispatches.get(day) or {"dispatches": 0, "merged": 0, "gates": 0,
                                         "fixRounds": 0, "repos": {}}
        session = sessions.get(day)
        repos = dict(counts["repos"])
        if session:
            for repo, count in session["repos"].items():
                repos[repo] = repos.get(repo, 0) + count
        top = [repo for repo, _count in sorted(repos.items(), key=lambda item: (-item[1],
                                                                               item[0]))[:3]]
        entry = money.get(day) or {}
        spend_rub = entry.get("totalRub") if entry.get("measured") else None
        actions = counts["dispatches"] + (session["sessions"] if session else 0) + counts["merged"]
        active_days += 1 if actions > 0 else 0
        total_actions += actions
        max_actions = max(max_actions, actions)
        if spend_rub is not None:
            max_spend = spend_rub if max_spend is None else max(max_spend, spend_rub)
        days.append({
            "date": day,
            "actions": actions,
            "dispatches": counts["dispatches"],
            "merged": counts["merged"],
            "sessions": session["sessions"] if session else 0,
            "requests": session["requests"] if session else None,
            "gates": counts["gates"],
            "fixRounds": counts["fixRounds"],
            "credits": round4(credits[day]) if day in credits else None,
            "spendRub": spend_rub,
            "measured": bool(entry.get("measured")),
            "topRepos": top,
        })

    return {"from": start, "to": end, "days": days,
            "activeDays": active_days, "totalActions": total_actions,
            "maxActions": max_actions, "maxSpendRub": round4(max_spend)}


# --------------------------------------------------------------------------- #
# summary
# --------------------------------------------------------------------------- #

def attach_credit_estimates(ledger, valuation):
    """Join `valuation.rowEstimates` onto the raw ledger rows by `key`.

    The estimate never becomes part of `costRub`: the row keeps its measured
    rubles and gains a labelled block beside them. Without a valuation (missing
    or invalid price file) a row still says why it has no ruble figure, so the
    field is never absent on a row that carries credits.
    """
    estimates = {}
    for entry in (valuation or {}).get("rowEstimates") or ():
        estimates[entry["key"]] = {"rub": entry["rub"], "rateRef": entry["rateRef"],
                                   "estimateConfidence": entry["estimateConfidence"],
                                   "reason": entry["reason"]}
    for row in ledger:
        estimate = estimates.get(str(row.get("key") or ""))
        if estimate is None:
            estimate = {"rub": None, "rateRef": None, "estimateConfidence": "estimate",
                        "reason": "no-credits" if not (as_num(row.get("credits")) or 0)
                        else "no-pricing-period"}
        row["creditsEstimate"] = dict(estimate)
    return ledger


def add_bucket_tokens(bucket, row):
    """Tokens are recorded independently of the price; a stored zero in input or
    output is the producer's 'not collected' and must not count as a measurement."""
    tokens_in = row.get("tokensIn")
    tokens_out = row.get("tokensOut")
    cache = row.get("cacheRead")
    if tokens_in is None and tokens_out is None and cache is None:
        return
    if not (tokens_in or 0) and not (tokens_out or 0):
        return
    bucket["tokens"] += (tokens_in or 0) + (tokens_out or 0) + (cache or 0)
    if row.get("outcome") == "merged":
        bucket["tokensMerged"] += 1


MIN_WORK_SAMPLE = 5

# How much each friction weighs. Rework leads because one rework costs a whole
# extra dispatch; time is the hours the task ate; the rest are per-row frictions.
EFF_WEIGHTS = {
    "rework": 0.40,
    "time": 0.25,
    "cont": 0.15,
    "viol": 0.10,
    "gate": 0.10,
}


def bucket_efficiency(bucket):
    """Harness efficiency for one bucket, 0..100, over five frictions.

    Each friction is a measured value divided by the level at which the bucket
    scores zero on it, clamped to 1, then combined with EFF_WEIGHTS:

        rework        share of rows that needed rework     / 50%   (x0.40)
        time          mean work minutes per task           / 60 min (x0.25)
        continuations share of rows continued after a gate / 50%   (x0.15)
        violations    share of rows that broke a rule      / 50%   (x0.10)
        gate latency  share of rows waiting > 90 min       / 50%   (x0.10)

    Money and tokens stay out: their coverage is partial, so including them
    would move the score for a reason that has nothing to do with the harness.
    A bucket without a given measurement skips that friction, the weights are
    renormalised over what is left, and the factor list says what counted.
    """
    ratios = {}

    if bucket["total"]:
        ratios["rework"] = ((bucket["fix"] / bucket["total"]) / 0.5, bucket["fix"] / bucket["total"])
    # Work minutes need a sample: a day with two measured rows out of thirty is
    # not a measurement of how long that day took.
    if bucket["workCount"] >= MIN_WORK_SAMPLE:
        mean_minutes = bucket["workSum"] / bucket["workCount"]
        ratios["time"] = (mean_minutes / 60.0, mean_minutes)
    if bucket["total"]:
        ratios["cont"] = ((bucket["contTasks"] / bucket["total"]) / 0.5, bucket["contTasks"] / bucket["total"])
        ratios["viol"] = ((bucket["violationRows"] / bucket["total"]) / 0.5, bucket["violationRows"] / bucket["total"])
        ratios["gate"] = ((bucket["slowGate"] / bucket["total"]) / 0.5, bucket["slowGate"] / bucket["total"])

    if not ratios:
        return None, {}

    weight = sum(EFF_WEIGHTS[key] for key in ratios)
    penalty = sum(min(1.0, raw_penalty) * EFF_WEIGHTS[key]
                  for key, (raw_penalty, _value) in ratios.items()) / weight
    score = round(100.0 * (1.0 - penalty), 1)

    factors = {}
    for key, (raw_penalty, value) in ratios.items():
        factors[key] = {
            "penalty": round(min(1.0, raw_penalty), 3),
            "raw": round(value, 3),
            "weight": EFF_WEIGHTS[key],
        }
    return score, factors


def kill_tree(pid):
    """Kill a process and everything it started.

    subprocess.kill() only reaps the direct child: run_eval.ps1 starts python,
    and -Live starts a worker, so a timeout or a cancel used to leave those
    grandchildren alive holding a worktree and a paid session.
    """
    if not pid:
        return
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, timeout=20)
    except Exception:  # noqa: BLE001 - best effort, the job is already gone
        pass


class EvalJobs:
    """Runs live in a thread and are polled by id: a ten minute -Live must not
    depend on one HTTP connection staying open, and a dropped connection must
    not lose the result."""

    MAX_JOBS = 20

    def __init__(self):
        self._lock = threading.Lock()
        self._jobs = {}

    def start(self, argv, timeout, meta):
        job_id = uuid.uuid4().hex[:12]
        record = {
            "id": job_id,
            "state": "running",
            "argv": argv[3:],
            "mode": meta.get("mode"),
            "task": meta.get("task") or None,
            "writes": meta.get("writes", False),
            "startedAt": time.strftime("%H:%M:%S"),
            "code": None,
            "seconds": None,
            "output": "",
        }
        with self._lock:
            self._jobs[job_id] = record
            while len(self._jobs) > self.MAX_JOBS:
                oldest = next(iter(self._jobs))
                self._jobs.pop(oldest, None)
        thread = threading.Thread(
            target=self._run, args=(job_id, argv, timeout, meta.get("task") or None), daemon=True)
        thread.start()
        return record

    def cancel(self, job_id):
        """Stop the whole tree of a running job. Returns the job or None."""
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return None
            process = record.get("process")
            record["cancelRequested"] = True
        if process is not None and process.poll() is None:
            kill_tree(process.pid)
        with self._lock:
            return dict(self._jobs.get(job_id) or {})

    def cancel_all(self):
        with self._lock:
            processes = [r.get("process") for r in self._jobs.values() if r.get("process")]
        for process in processes:
            if process.poll() is None:
                kill_tree(process.pid)

    def _run(self, job_id, argv, timeout, task=None):
        """Live, then wait for the worker, then judge and record: the human pressed
        one button, so the job owns the whole cycle."""
        if task:
            return self._run_full_cycle(job_id, argv, timeout, task)
        started = time.time()
        flags = 0
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        process = subprocess.Popen(
            argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            cwd=os.path.dirname(EVAL_SCRIPT), creationflags=flags)
        with self._lock:
            record = self._jobs.get(job_id)
            if record is not None:
                record["process"] = process
                record["pid"] = process.pid

        timed_out = False
        try:
            output = process.communicate(timeout=timeout)[0] or ""
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_tree(process.pid)
            try:
                output = process.communicate(timeout=15)[0] or ""
            except subprocess.TimeoutExpired:
                output = ""
        except Exception as exc:  # noqa: BLE001 - a job must fail visibly
            kill_tree(process.pid)
            output = "%s: %s" % (type(exc).__name__, exc)

        with self._lock:
            cancelled = bool((self._jobs.get(job_id) or {}).get("cancelRequested"))
        code = process.returncode
        if timed_out:
            tail = "\n\ntimed out after %d s; the process tree was stopped" % timeout
        elif cancelled:
            tail = "\n\nstopped by hand; the process tree was stopped"
        else:
            tail = ""
        update = {
            "state": "done",
            "ok": (not timed_out) and (not cancelled) and code == 0,
            "code": code,
            "cancelled": cancelled or timed_out,
            "output": (output[-8000:] + tail).strip(),
            "seconds": round(time.time() - started, 1),
            "pid": None,
            "process": None,
        }
        with self._lock:
            record = self._jobs.get(job_id)
            if record is not None:
                record.update(update)

    def _run_full_cycle(self, job_id, argv, timeout, task):
        started = time.time()
        chunks = []

        def emit(text):
            if text:
                chunks.append(text.rstrip())

        def run(args, limit, label):
            emit("$ " + " ".join(args[3:]))
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, cwd=os.path.dirname(EVAL_SCRIPT), creationflags=flags)
            with self._lock:
                record = self._jobs.get(job_id)
                if record is not None:
                    record["process"] = proc
                    record["pid"] = proc.pid
            try:
                out = proc.communicate(timeout=limit)[0] or ""
            except subprocess.TimeoutExpired:
                kill_tree(proc.pid)
                out = "%s timed out after %d s" % (label, limit)
            emit(out)
            return proc.returncode

        live = ["powershell", "-NoProfile", "-File", EVAL_SCRIPT, "-Live", "-Task", task]
        run(live, timeout, "Live")

        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                record = self._jobs.get(job_id)
                if record is not None and record.get("cancelRequested"):
                    emit("stopped by hand")
                    break
            if worker_done(task):
                emit("worker done, judging")
                break
            if self._jobs.get(job_id) is None:
                break
            time.sleep(10)
        else:
            emit("worker did not report in %d s; judging the worktree anyway" % timeout)

        check = ["powershell", "-NoProfile", "-File", EVAL_SCRIPT,
                 "-CheckResult", "-Task", task, "-Record"]
        code = run(check, 900, "CheckResult")

        with self._lock:
            record = self._jobs.get(job_id)
            if record is not None:
                record.update({
                    "state": "done",
                    "ok": code == 0,
                    "code": code,
                    "output": "\n".join(chunks)[-8000:],
                    "seconds": round(time.time() - started, 1),
                    "process": None,
                    "pid": None,
                })

    def get(self, job_id):
        with self._lock:
            record = self._jobs.get(job_id)
            return dict(record) if record else None


EVAL_JOBS = EvalJobs()

EVAL_MODES = {
    # mode: (argv tail for run_eval.ps1, timeout seconds, writes to the harness)
    "control": (["-Control"], 600, False),
    "compare": (["-Compare"], 600, False),
    "check": (["-CheckResult"], 900, False),
    "live": (["-Live"], 1800, True),
    # what the one button uses: dispatch, wait, judge, record
    "run": (["-Live"], 2700, True),
}

# Closing the Orca space a -Live run created: the runner never removes it, and a
# leftover workspace keeps a worktree and a terminal alive behind the page.
CLOSE_TIMEOUT = 300
TASK_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def load_eval_tasks(lab_dir):
    """Task ids the runner knows, for the picker. Missing file is not an error."""
    path = os.path.join(lab_dir, "tasks.json")
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return []
    tasks = data.get("tasks") if isinstance(data, dict) else data
    if not isinstance(tasks, list):
        return []
    out = []
    for item in tasks:
        if isinstance(item, dict):
            task_id = item.get("id") or item.get("task") or item.get("name")
        else:
            task_id = item
        if isinstance(task_id, str) and TASK_ID.match(task_id):
            out.append(task_id)
    return sorted(set(out))


def worker_done(task):
    """Has the worker of this fixture task reported?

    Only the dispatch record is consulted, and only its terminal states count.
    The Orchestration inbox would be the precise signal, but `orca orchestration
    check` consumes the messages it prints, so a dashboard that polls it would
    steal the human's own inbox. Until there is a non-destructive hook, a task
    that never flips shows as "not done" and the cycle falls through to judging
    on its timeout (see .orca/QUESTIONS.md, question 5).
    """
    try:
        with open(ORCA_STATE, "r", encoding="utf-8-sig") as handle:
            state = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return False
    record = (state.get("tasks") or {}).get("%s/%s" % (FIXTURE_REPO, task))
    if not isinstance(record, dict):
        return False
    if (record.get("status") or "") == "closed":
        return True
    dispatches = record.get("dispatches") or []
    last = dispatches[-1] if dispatches else None
    if not isinstance(last, dict):
        return False
    return (last.get("status") or "") in ("done", "exited", "failed")


def eval_argv(mode, task, record=False):
    """Build the argv for one run. Only whitelisted modes and validated ids, so a
    request can never turn into arbitrary command text."""
    if mode == "close":
        if not task or not TASK_ID.match(task):
            raise ValueError("mode close needs a task id")
        argv = ["powershell", "-NoProfile", "-File", ORCA_ORCH,
                "close", "-Repo", FIXTURE_REPO, "-Task", task]
        return argv, CLOSE_TIMEOUT, True
    if mode not in EVAL_MODES:
        raise ValueError("unknown mode: %s" % mode)
    tail, timeout, writes = EVAL_MODES[mode]
    argv = ["powershell", "-NoProfile", "-File", EVAL_SCRIPT] + list(tail)
    if mode in ("live", "check", "run"):
        if not task or not TASK_ID.match(task):
            raise ValueError("mode %s needs a task id" % mode)
        argv += ["-Task", task]
    if record and mode == "check":
        argv.append("-Record")
    return argv, timeout, writes


def load_orca_spaces():
    """Orca tasks of the fixture repo: what a -Live run leaves behind."""
    try:
        with open(ORCA_STATE, "r", encoding="utf-8-sig") as handle:
            state = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return []
    tasks = state.get("tasks") or {}
    spaces = []
    for key, task in tasks.items():
        if not isinstance(task, dict):
            continue
        if (task.get("repo") or "") != FIXTURE_REPO:
            continue
        path = task.get("path") or ""
        spaces.append({
            "key": key,
            "task": task.get("task") or "",
            "status": task.get("status") or "",
            "branch": task.get("branch") or "",
            "path": path,
            "exists": bool(path) and os.path.isdir(path),
            "merged": bool(task.get("merged")),
        })
    spaces.sort(key=lambda item: (item["status"] == "closed", item["key"]))
    return spaces


def spec_name(spec):
    """Turn a spec path into a stable, readable name.

    The ledger stores the same spec as `E:\\...\\specs\\v3-room-pressure\\tasks.md`,
    `e:/.../v3-room-pressure/tasks.md` and `.kiro/specs/v3-room-pressure/tasks.md`,
    so grouping must ignore separators, case and the file name.
    """
    if not spec:
        return "", ""
    parts = [part for part in re.split(r"[\\/]+", str(spec).strip()) if part and part != "."]
    if not parts:
        return "", ""
    if "." in parts[-1]:
        parts = parts[:-1]
    if not parts:
        return "", ""
    name = parts[-1]
    return name.lower(), name


def spec_join_name(spec):
    """The spec's identity for joining a path against a bare name.

    `spec_items.spec` is the spec *name* (`v3-strip-render-perf`), while
    `tasks.spec` is a *path* (`.kiro/specs/v3-strip-render-perf/tasks.md` for
    cinderhold, an absolute `E:\\...\\live-sync\\tasks.md` for this repo), so a
    direct comparison misses and the claim marker comes back null. A value shaped
    like `.../<name>/tasks.md` yields `<name>` - its parent directory - and a
    value that is already a name is returned as is, only trimmed: the marker row
    and the task path must normalise to the same string on both sides. Case is
    kept, because the two sides differ in case (`E:\\...`) and the join is on
    the name, not on the drive letter.
    """
    if spec is None:
        return ""
    text = str(spec).strip().rstrip("/\\")
    if not text:
        return ""
    if not re.search(r"[\\/]", text):
        return text
    parts = [part for part in re.split(r"[\\/]+", text) if part and part != "."]
    if not parts:
        return ""
    if parts[-1].endswith(".md") and len(parts) > 1:
        return parts[-2]
    return parts[-1]


def build_specs(rows, credits=None, pricing=None):
    """Per-spec totals. Rubles and tokens follow the same rules as everywhere:
    only priced rows carry a price, and coverage is reported next to the sum.

    `pricing` is the loaded price file: a spec takes the **task** half of the
    credits of its own rows, priced row by row with `rate_at`, so it never picks
    up overhead that no task of it paid for. `credits` is the per-repo credit
    index from `project_credit_index`, whose task half is the same number cut by
    repository - the owner test compares the two. Without a price file both stay
    `null` and `totalRub` falls back to the measured `costRub` alone.
    """
    rows = list(rows)
    credits = credits or {}
    groups = {}
    # A spec prices its own `credits` rows, not the repo's total: the per-repo
    # index is for projects, its task half would still mix two specs of one repo.
    per_spec = {}
    for row in rows:
        key, name = spec_name(row.get("spec"))
        bucket_key = f"{row.get('repo') or ''}/{key}"
        per_spec.setdefault(bucket_key, []).append(row)
        bucket = groups.get(bucket_key)
        if bucket is None:
            bucket = {
                "key": bucket_key,
                "name": name,
                "repo": row.get("repo") or "",
                "tasks": 0,
                "merged": 0,
                "priced": 0,
                "unpriced": 0,
                "pricedMerged": 0,
                "costRub": 0.0,
                "workRub": 0.0,
                "gateRub": 0.0,
                "tokens": 0,
                "tasksWithTokens": 0,
            }
            groups[bucket_key] = bucket
        bucket["tasks"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        if row_is_priced(row):
            bucket["priced"] += 1
            bucket["costRub"] += row.get("costRub") or 0.0
            bucket["workRub"] += row.get("costWorkRub") or 0.0
            bucket["gateRub"] += (row.get("costGateRoutineRub") or 0.0) + (row.get("costGateDeepRub") or 0.0)
            if row.get("outcome") == "merged":
                bucket["pricedMerged"] += 1
        elif row.get("costReported") is not None:
            bucket["unpriced"] += 1
        if (row.get("tokensIn") or 0) or (row.get("tokensOut") or 0):
            bucket["tokens"] += (row.get("tokensIn") or 0) + (row.get("tokensOut") or 0) + (row.get("cacheRead") or 0)
            bucket["tasksWithTokens"] += 1

    specs = []
    for bucket in groups.values():
        bucket["costRub"] = round4(bucket["costRub"]) if bucket["priced"] else None
        bucket["workRub"] = round4(bucket["workRub"]) if bucket["priced"] else None
        bucket["gateRub"] = round4(bucket["gateRub"]) if bucket["priced"] else None
        bucket["tokens"] = bucket["tokens"] if bucket["tasksWithTokens"] else None
        task_credits = credit_split(per_spec[bucket["key"]], pricing)[1]
        bucket["creditsRub"] = round4(task_credits) if task_credits is not None else None
        bucket["totalRub"] = _total_rub(bucket["costRub"], bucket["creditsRub"])
        # `pricedMerged` keeps its own inputs: a spec with credits but no priced
        # task still has no rubles per merge, exactly as before.
        bucket["perMergedRub"] = (
            round4(bucket["totalRub"] / bucket["pricedMerged"])
            if bucket["totalRub"] is not None and bucket["pricedMerged"] else None)
        specs.append(bucket)

    specs.sort(key=lambda item: (-(item["costRub"] or 0), -item["tasks"]))
    return specs


OVERHEAD_PROJECT_FIELDS = (
    ("overheadRub", "costRub"),
    ("overheadCredits", "credits"),
    ("overheadSessions", "sessions"),
    ("overheadPricedSessions", "pricedSessions"),
)


def overhead_by_repo(overhead):
    """`summary.overhead.perRepo` indexed by repository name.

    The residual is account-level: it carries no repository and stays out of
    this lookup. A repo missing from the index has no overhead rows at all,
    which is not the same as zero, so callers get `None` and never 0.
    """
    per_repo = (overhead or {}).get("perRepo") or []
    return {item.get("repo"): item for item in per_repo if isinstance(item, dict)}


def build_projects(rows, specs, overhead=None, credits=None):
    """Per-repo totals plus the specs that make them up. Same rules as the spec
    table: rubles only from priced rows, coverage next to the sum.

    `overhead` is read for its `perRepo` block only: a project gains the cost
    of the sessions outside its tasks as four separate `overhead*` fields,
    while `costRub`, `tasks`, `merged`, `priced`, `specs` and `tokens` keep the
    values the task bill gives them.

    `credits` is the per-repo credit index (`project_credit_index`). A project
    gains `creditsRub` - its tasks **plus** its overhead `kind=kiro` rows, priced
    row by row - and `totalRub = costRub + overheadRub + creditsRub` over the
    parts that are known. `perMergedRub` is then recomputed from that total and
    stays approximate, as Requirement 9.8 spells out.

    A repo shows up here when it has a ledger row or an overhead session: a
    project page that hides its sessions outside tasks is exactly the blind spot
    this block exists to close. Such a repo has no task row, so `tasks`,
    `merged`, `priced`, `specs` and `tokens` stay 0 and `costRub` stays null,
    and property 2 closes over the live payload.
    """
    credits = credits or {}
    projects = {}
    for row in rows:
        repo = row.get("repo") or ""
        bucket = projects.get(repo)
        if bucket is None:
            bucket = {
                "repo": repo,
                "tasks": 0,
                "merged": 0,
                "priced": 0,
                "unpriced": 0,
                "pricedMerged": 0,
                "costRub": 0.0,
                "workRub": 0.0,
                "gateRub": 0.0,
                "tokens": 0,
                "tasksWithTokens": 0,
                "specs": 0,
            }
            projects[repo] = bucket
        bucket["tasks"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        if row_is_priced(row):
            bucket["priced"] += 1
            bucket["costRub"] += row.get("costRub") or 0.0
            bucket["workRub"] += row.get("costWorkRub") or 0.0
            bucket["gateRub"] += (row.get("costGateRoutineRub") or 0.0) + (row.get("costGateDeepRub") or 0.0)
            if row.get("outcome") == "merged":
                bucket["pricedMerged"] += 1
        elif row.get("costReported") is not None:
            bucket["unpriced"] += 1
        if (row.get("tokensIn") or 0) or (row.get("tokensOut") or 0):
            bucket["tokens"] += (row.get("tokensIn") or 0) + (row.get("tokensOut") or 0) + (row.get("cacheRead") or 0)
            bucket["tasksWithTokens"] += 1

    by_repo = {}
    for spec in specs:
        by_repo.setdefault(spec["repo"], []).append(spec)
        projects[spec["repo"]]["specs"] = projects[spec["repo"]].get("specs", 0)

    repo_overhead = overhead_by_repo(overhead)
    for name in repo_overhead:
        if name in projects:
            continue
        projects[name] = {
            "repo": name,
            "tasks": 0,
            "merged": 0,
            "priced": 0,
            "unpriced": 0,
            "pricedMerged": 0,
            "costRub": 0.0,
            "workRub": 0.0,
            "gateRub": 0.0,
            "tokens": 0,
            "tasksWithTokens": 0,
            "specs": 0,
        }

    out = []
    for repo, bucket in projects.items():
        bucket["specs"] = len(by_repo.get(repo, []))
        bucket["costRub"] = round4(bucket["costRub"]) if bucket["priced"] else None
        bucket["workRub"] = round4(bucket["workRub"]) if bucket["priced"] else None
        bucket["gateRub"] = round4(bucket["gateRub"]) if bucket["priced"] else None
        bucket["tokens"] = bucket["tokens"] if bucket["tasksWithTokens"] else None
        entry = repo_overhead.get(repo) or {}
        for field, source in OVERHEAD_PROJECT_FIELDS:
            bucket[field] = entry.get(source)
        # Both halves come from the same index, so a project's credit part is
        # exactly its tasks plus its overhead: no row is priced twice or lost.
        credit = credits.get(repo) or {}
        task_credits = credit.get("creditsRubTasks")
        overhead_credits = credit.get("creditsRubOverhead")
        # Neither half priced -> no credit line at all, never a fake zero.
        bucket["creditsRub"] = round4(credit.get("creditsRub")) \
            if credit.get("creditsRub") is not None else None
        bucket["totalRub"] = _total_rub(bucket["costRub"], bucket["overheadRub"],
                                        bucket["creditsRub"])
        # Requirement 9.8: the same approximate level, now over the full total.
        # Without a priced merged task there is no denominator, as before.
        bucket["perMergedRub"] = (
            round4(bucket["totalRub"] / bucket["pricedMerged"])
            if bucket["totalRub"] is not None and bucket["pricedMerged"] else None)
        bucket["creditParts"] = {
            "tasks": round4(task_credits) if task_credits is not None else None,
            "overhead": round4(overhead_credits) if overhead_credits is not None else None}
        bucket["specList"] = by_repo.get(repo, [])
        out.append(bucket)

    out.sort(key=lambda item: (-(item["costRub"] or 0), -item["tasks"]))
    return out


# --------------------------------------------------------------------------- #
# spec directories on disk
# --------------------------------------------------------------------------- #

SPEC_TASK_LINE = re.compile(r"^- \[([ x~*])\]")
SPEC_DIRS = (".kiro/specs", ".opencode/specs")
SPEC_MODE_LINES = 40
SPEC_STALE_DAYS = 30
SPEC_FIXTURES = os.path.join(BASE_DIR, "tests", "fixtures", "specs")


def _git_root(path):
    """Repository root of a checkout or a worktree, without running git.

    A worktree carries `.git` as a file pointing at `<repo>/.git/worktrees/<name>`,
    so the real root is read from that pointer; a plain checkout owns a `.git`
    directory and is the root itself.
    """
    if not path:
        return None
    root = os.path.normpath(path)
    if not os.path.isdir(root):
        return None
    git = os.path.join(root, ".git")
    if os.path.isdir(git):
        return root
    if not os.path.isfile(git):
        return None
    try:
        with open(git, "r", encoding="utf-8-sig") as handle:
            line = handle.readline().strip()
    except OSError:
        return None
    if not line.lower().startswith("gitdir:"):
        return None
    target = os.path.normpath(line.split(":", 1)[1].strip().replace("/", os.sep))
    parts = target.split(os.sep)
    lowered = [part.lower() for part in parts]
    if ".git" not in lowered:
        return None
    base = os.sep.join(parts[:lowered.index(".git")])
    return base if base and os.path.isdir(base) else None


def repo_root(path, repo):
    """Repository root of an Orca task path.

    The recorded worktree may already be gone: its parent is then the container
    of this repo's worktrees, and any surviving sibling still points at the root
    where the specs live.
    """
    root = _git_root(path)
    if root:
        return root
    normalised = os.path.normpath(path) if path else ""
    container = os.path.dirname(normalised)
    if not container or os.path.basename(container).lower() != repo.lower():
        return None
    if not os.path.isdir(container):
        return None
    try:
        names = sorted(os.listdir(container))
    except OSError:
        return None
    for name in names:
        root = _git_root(os.path.join(container, name))
        if root:
            return root
    return None


def load_orca_repos(cache, path):
    """Repository roots from `orca-orch.json`: `tasks[].path` → the repo it belongs to.

    Ten worktrees of one project are one repository, so the roots are deduplicated
    by repo name; a repo whose directory is gone is a warning, never a failure.
    """
    try:
        state = cache.read_json(path)
    except DataError as exc:
        return [], ["orca state unreadable: %s" % exc]
    if not isinstance(state, dict):
        return [], []
    paths = {}
    for record in (state.get("tasks") or {}).values():
        if not isinstance(record, dict):
            continue
        repo = str(record.get("repo") or "").strip()
        if not repo:
            continue
        paths.setdefault(repo, []).append(str(record.get("path") or "").strip())
    repos, problems = [], []
    unresolved = []
    for repo in sorted(paths, key=str.lower):
        found = None
        for item in paths[repo]:
            found = repo_root(item, repo)
            if found:
                break
        if found is None:
            unresolved.append(repo)
            continue
        repos.append((repo, found))
    # A project whose worktrees are all gone cannot point at its own root, but Orca
    # keeps repositories side by side. A sibling of a root we did resolve is the
    # second chance; it still has to be a git repository to count.
    for repo in unresolved:
        found = None
        for _, known in repos:
            candidate = os.path.join(os.path.dirname(known), repo)
            if os.path.isdir(candidate) and _git_root(candidate):
                found = candidate
                break
        if found is None:
            problems.append("repo-missing:%s" % repo)
            continue
        repos.append((repo, found))
    repos.sort(key=lambda item: item[0].lower())
    return repos, problems


def spec_stamp(moment):
    """UTC datetime -> the ISO shape the rest of the payload uses."""
    return moment.isoformat().replace("+00:00", "Z")


def scan_spec_dir(cache, repo, root, name):
    """One entry for `<root>/<name>/tasks.md`, plus the warnings it produced.

    The file is read as text and never executed: only lines that start with a
    checkbox are counted. A file that cannot be decoded still gets an entry with
    zeros and a `spec-unreadable` warning instead of an exception, so one broken
    plan never hides the rest of the board.
    """
    path = os.path.join(root, name, "tasks.md")
    if not os.path.isfile(path):
        return None, []
    try:
        mtime = spec_stamp(dt.datetime.fromtimestamp(os.stat(path).st_mtime, dt.timezone.utc))
    except OSError:
        mtime = None
    problems = []
    try:
        text = cache.read_text(path)
    except (OSError, UnicodeDecodeError):
        text = None
    if text is None:
        problems.append("spec-unreadable:%s" % path)
        text = ""
    total = open_tasks = in_progress = done = optional = 0
    mode = None
    mode_seen = False
    for index, line in enumerate(text.splitlines()):
        if not mode_seen and index < SPEC_MODE_LINES and line.startswith("Mode:"):
            mode_seen = True
            mode = line[len("Mode:"):].strip() or None
        match = SPEC_TASK_LINE.match(line)
        if not match:
            continue
        mark = match.group(1)
        total += 1
        if mark == "x":
            done += 1
        elif mark == "~":
            in_progress += 1
        else:
            # ` ` is open; `*` is the same state with the optional flag on it.
            open_tasks += 1
        rest = line[match.end():]
        if mark == "*" or rest.lstrip().startswith("*") or "(optional)" in rest.lower():
            optional += 1
    entry = {
        "repo": repo,
        "spec": name,
        "path": path,
        "mtime": mtime,
        "mode": mode,
        "total": total,
        "open": open_tasks,
        "inProgress": in_progress,
        "done": done,
        "optional": optional,
    }
    return entry, problems


def scan_specs(repos, spec_dirs=SPEC_DIRS, cache=None):
    """Every `<repo>/<spec dir>/*/tasks.md` as (items, warnings).

    A spec is a directory that holds `tasks.md`; a directory without the file is
    not on the board yet. Items are sorted by repo and name so the payload and
    the UI stay stable between requests.
    """
    cache = cache or SourceCache()
    items, warnings = [], []
    for repo, root in repos:
        for relative in spec_dirs:
            base = os.path.join(root, *relative.split("/"))
            if not os.path.isdir(base):
                continue
            try:
                names = sorted(os.listdir(base))
            except OSError:
                warnings.append("spec-unreadable:%s" % base)
                continue
            for name in names:
                if not os.path.isdir(os.path.join(base, name)):
                    continue
                entry, problems = scan_spec_dir(cache, repo, base, name)
                if entry is None:
                    continue
                items.append(entry)
                warnings.extend(problems)
    items.sort(key=lambda item: (item["repo"].lower(), item["spec"].lower()))
    # No `spec-name-collision` warning: a shared name is not a defect. Two
    # repositories are allowed to name their specs alike, and every join into
    # this list is repo-scoped (`(repo, name)`), so the repeat costs nothing.
    return items, warnings


def apply_journal_markers(items, spec_rows):
    """Disk-scanned spec items with the journal's markers folded in.

    `spec_items` holds `repo, spec, num, marker` - one row per task - while the
    scan holds one entry per spec. Each journal row is counted into its owner
    spec (`repo` + `spec_name`), and the scan's `inProgress`/`done` are raised to
    at least that count: the marker is a floor, never a replacement, because the
    file may hold completed items the journal has simply not been told about.
    An item no journal row can be joined to is returned untouched.

    Only top-level rows are folded in: the scan counts top-level checkboxes, so
    a sub-item row (a `num` with a dot, `1.1`, `2.3`) is a different unit and
    would push `done` past `total`. Sub-items stay in `spec_items`, where they
    feed the per-item claim, and never move `total`/`done`/`inProgress`.
    """
    if not spec_rows:
        return items
    counts = {}
    for row in spec_rows:
        num = _spec_item_number(row.get("num"))
        if num is None or "." in num:
            continue
        key = _spec_key(row.get("repo"), row.get("spec"))
        bucket = counts.setdefault(key, {"inProgress": 0, "done": 0})
        marker = row.get("marker")
        if marker == "~":
            bucket["inProgress"] += 1
        elif marker == "x":
            bucket["done"] += 1
    out = []
    for item in items:
        merged = dict(item)
        bucket = counts.get(_scan_spec_key(item.get("repo"), item.get("spec")))
        if bucket:
            merged["inProgress"] = max(int(item.get("inProgress") or 0),
                                       bucket["inProgress"])
            merged["done"] = max(int(item.get("done") or 0), bucket["done"])
        out.append(merged)
    return out


def build_specs_on_disk(items, rows, warnings=None, now=None):
    """`summary.specsOnDisk`: the disk scan joined with the ledger by repository.

    The ledger keeps a spec as a path and a disk entry is a directory name, so
    the name goes through `spec_join_name`: the parent directory of
    `.../<name>/tasks.md`, a bare name as is. The join key is `(repo, name)`,
    the very normalisation `_spec_key` uses for the claim join, both parts
    lowercased and trimmed: a name may repeat across repositories, and a ledger
    row of one repository must never label the same-named spec of another.
    `dispatched` is "the ledger knows this spec in this repository"; a plan
    untouched for 30 days without a dispatch is marked stale.
    """
    counts = {}
    for row in rows:
        key = _spec_key(row.get("repo"), row.get("spec"))
        if key[1]:
            counts[key] = counts.get(key, 0) + 1
    now = now or dt.datetime.now(dt.timezone.utc)
    out = []
    for item in items:
        key = _spec_key(item.get("repo"), item.get("spec") or item.get("path"))
        ledger_rows = counts.get(key, 0)
        dispatched = ledger_rows > 0
        moment = parse_ts(item["mtime"])
        stale = bool(moment and not dispatched
                     and now - moment > dt.timedelta(days=SPEC_STALE_DAYS))
        out.append({
            "repo": item["repo"],
            "spec": item["spec"],
            "path": item["path"],
            "mtime": item["mtime"],
            "mode": item["mode"],
            "total": item["total"],
            "open": item["open"],
            "inProgress": item["inProgress"],
            "done": item["done"],
            "optional": item["optional"],
            "ledgerRows": ledger_rows,
            "dispatched": dispatched,
            "stale": stale,
        })
    return {
        "items": out,
        "count": len(out),
        "undispatched": sum(1 for item in out if not item["dispatched"]),
        "stale": sum(1 for item in out if item["stale"]),
        "warnings": list(warnings or []),
    }


# --------------------------------------------------------------------------- #
# the orchestrator's journal (SQLite, read-only)
# --------------------------------------------------------------------------- #

def db_uri(path):
    """`file:` URI for SQLite. `mode=ro` is the whole read-only contract.

    Every path part is percent-encoded, because a `?` or `#` in a folder name
    would otherwise become a query string and open the wrong file.
    """
    full = os.path.abspath(path).replace(os.sep, "/")
    if re.match(r"^[A-Za-z]:/", full):
        full = "/" + full
    return "file:%s?mode=ro" % quote(full, safe="/:")


def open_db(path):
    """Read-only connection to the journal, or None when there is nothing to read.

    A missing file is a state (`source = "files"`), a locked or half-written
    one is a warning: neither may ever raise into a request. `mode=ro` also
    keeps the open from creating the file or a `-wal`/`-shm` pair next to it.
    """
    if not path or not os.path.isfile(path):
        return None
    try:
        conn = sqlite3.connect(db_uri(path), uri=True, timeout=DB_TIMEOUT_SEC)
        conn.row_factory = sqlite3.Row
        return conn
    except (sqlite3.Error, OSError):
        return None


def db_rows(conn, sql, params=()):
    """One SELECT as dicts; an exception is the caller's to turn into a warning."""
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def db_available(path):
    """`{path, present, schemaVersion, tasks, dispatches}` - is there a journal to read?

    `tasks`/`dispatches` are row counts, so a fresh schema with nothing in it
    reads as "present but empty" and the server keeps the files path.
    """
    info = {"path": path, "present": False, "schemaVersion": None,
            "tasks": 0, "dispatches": 0, "error": None}
    conn = open_db(path)
    if conn is None:
        return info
    info["present"] = True
    try:
        row = conn.execute("SELECT version FROM schema_meta LIMIT 1").fetchone()
        info["schemaVersion"] = int(row[0]) if row is not None else None
        info["tasks"] = int(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])
        info["dispatches"] = int(
            conn.execute("SELECT COUNT(*) FROM dispatches").fetchone()[0])
    except sqlite3.Error as exc:
        info["present"] = False
        info["error"] = str(exc)
    finally:
        conn.close()
    return info


def db_outcome(task):
    """The ledger vocabulary for one `tasks` row.

    The hooks write the lifecycle into `status` (`merged`, `closed`, `active`),
    so that column is the primary source - a `merged` row with an empty
    `merged_at` is still merged, which is exactly how the hooks leave it.
    Timestamps are only the fallback for a row whose `status` is empty: there,
    `merged_at` wins over `closed_at`, because a folded branch is still a merge
    even though closing also stamped the close column.
    """
    status = str(task.get("status") or "").strip().lower()
    if status == "merged":
        return "merged"
    if status == "closed":
        return "closed"
    if status in ("active", "running"):
        return "active"
    if status:
        return "open"
    if task.get("merged_at"):
        return "merged"
    if task.get("closed_at"):
        return "closed"
    return "open"


def _minutes_between(start, end):
    """Whole minutes from `start` to `end`, or None when either is unknown."""
    if start is None or end is None:
        return None
    return round2((end - start).total_seconds() / 60.0)


def _spec_key(repo, spec):
    """Join key for `spec_items`: repository plus the spec's name.

    Both sides may hold a path (`...\\specs\\<name>\\tasks.md`) or a bare name,
    so the value goes through `spec_join_name`: a path yields its parent
    directory, a name stays as is. Keying on a path against a name (or on the
    last segment alone, which is `tasks.md` for every spec) misses everywhere.
    """
    return ((repo or "").strip().lower(), spec_join_name(spec).lower())


def _scan_spec_key(repo, spec):
    """Join key of a scan entry, whose `spec` is already a directory name.

    A disk entry carries the name in `spec`, so the very same normalisation as
    `_spec_key` applies and both sides meet on `(repo, name)`.
    """
    return _spec_key(repo, spec)


def _spec_item_number(value):
    """A task number in the one shape `spec_items.num` uses: trimmed text."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _spec_item_key(repo, spec, num):
    """Primary key of `spec_items`: `(repo, spec, num)`, never a spec alone.

    One spec holds many items, so keying by `(repo, spec)` made every task of a
    spec read the last marker written for that spec. The number is the task's
    own `task_num`; a row without one has no join target.
    """
    number = _spec_item_number(num)
    if number is None:
        return None
    return ((repo or "").strip().lower(), spec_join_name(spec).lower(), number)


def build_claims(tasks, spec_map, starts=None, now=None):
    """`key -> claim` for every task row, from the journal's columns only.

    No git call: `last_commit_at` is written by the hook that takes or closes a
    task (Requirement 1.1), so a page request never shells out. `stale` needs
    all three conditions - `[~]`, more than 40 minutes since the dispatch
    started, and no commit after it (an unknown commit is "no commit").
    `starts` is the latest dispatch start per task; a task without a dispatch
    has no started_at, so its minutes are `null` rather than 0. The marker is
    the task's own `spec_items` row, looked up by `(repo, spec, task_num)`; a
    task without a number or without a row has no marker at all.
    """
    starts = starts or {}
    now = now or dt.datetime.now(dt.timezone.utc)
    claims = {}
    for task in tasks:
        key = task.get("key")
        started = parse_ts(starts.get(key))
        last_commit = parse_ts(task.get("last_commit_at"))
        minutes = _minutes_between(started, now)
        if started is None or last_commit is None:
            has_commit = None
        else:
            has_commit = last_commit > started
        item_key = _spec_item_key(task.get("repo"), task.get("spec"),
                                  task.get("task_num"))
        marker = spec_map.get(item_key) if item_key else None
        stale = bool(marker == "~" and minutes is not None
                     and minutes > CLAIM_STALE_MINUTES and has_commit is not True)
        claims[key] = {
            "specMarker": marker,
            "startedAt": starts.get(key),
            "minutesSinceStart": minutes,
            "hasCommit": has_commit,
            "stale": stale,
            "orphan": False,
        }
    return claims


def build_db_rows(tasks, dispatches, gates, costs, spec_map):
    """Ledger-shaped rows from the journal (Requirement 2.1).

    The field names are the ledger's, because the client and every summary
    function below read them: `key`, `repo`, `task`, `spec`, `taskNum`,
    `outcome`, `costRub`, `credits`, `attempts`, `minutesTotal`, `createdAt`,
    `finalVerdict`. Fields the journal does not hold stay `None`/empty rather
    than a plausible zero - the UI already prints a missing value as missing.
    """
    dispatches_of, gates_of = {}, {}
    for row in dispatches:
        dispatches_of.setdefault(row.get("task_key"), []).append(row)
    for row in gates:
        gates_of.setdefault(row.get("task_key"), []).append(row)
    costs_of = {}
    for row in costs:
        # The journal may keep a cost row per repo or per task; both are keyed
        # by the task key, and the last row wins as everywhere else.
        costs_of[row.get("key")] = row

    rows = []
    for task in tasks:
        key = task.get("key")
        outcome = db_outcome(task)
        mine = dispatches_of.get(key, [])
        my_gates = gates_of.get(key, [])
        cost = costs_of.get(key) or {}

        created = parse_ts(task.get("created_at"))
        finished = parse_ts(task.get("closed_at")) or parse_ts(task.get("merged_at"))
        work_minutes = [m for m in (
            _minutes_between(parse_ts(item.get("started_at")),
                             parse_ts(item.get("finished_at")))
            for item in mine) if m is not None]
        first_gate = [_minutes_between(created, parse_ts(item.get("started_at")))
                      for item in my_gates]
        first_gate = [value for value in first_gate if value is not None]
        verdicts = [str(item.get("verdict") or "").strip()
                    for item in my_gates if str(item.get("verdict") or "").strip()]

        row = {
            "key": key,
            "repo": task.get("repo") or "",
            "task": task.get("task") or "",
            "taskNum": str(task.get("task_num") or ""),
            "spec": task.get("spec") or "",
            "base": task.get("base") or "",
            "baseCommit": task.get("base_commit") or "",
            "mergeHead": task.get("merge_head") or "",
            "parent": task.get("parent") or "",
            # The journal's own "produced something" stamp, read by the stall
            # rule in `summary.sync`. Missing means no commit was ever taken.
            "lastCommitAt": task.get("last_commit_at"),
            "outcome": outcome,
            "attempts": len(mine) or None,
            "continuations": None,
            "workFailed": sum(1 for item in mine
                              if as_num(item.get("exit_code")) not in (None, 0)) or None,
            "workWithExit": sum(1 for item in mine
                                if as_num(item.get("exit_code")) is not None) or None,
            "gateRounds": len(my_gates) or None,
            "fixRounds": None,
            "deepGates": sum(1 for item in my_gates
                             if str(item.get("kind") or "").lower() == "deep") or None,
            "finalVerdict": verdicts[-1] if verdicts else None,
            "minutesToFirstGate": round2(min(first_gate)) if first_gate else None,
            "minutesTotal": _minutes_between(created, finished),
            "workMinutesSum": round2(sum(work_minutes)) if work_minutes else None,
            "workMinutesMax": round2(max(work_minutes)) if work_minutes else None,
            "tzUnknown": None,
            # Money and credits come from `costs` only. A task without that row
            # has no price - `null`, never a made-up zero.
            "costRub": as_num(cost.get("cost_rub")),
            "costReported": (1 if cost.get("cost_rub") is not None else None),
            "costWorkRub": as_num(cost.get("cost_work_rub")),
            "costGateRoutineRub": as_num(cost.get("cost_gate_routine_rub")),
            "costGateDeepRub": as_num(cost.get("cost_gate_deep_rub")),
            "costPriced": (1 if cost.get("cost_rub") is not None else None),
            "costUnpriced": None,
            "costForeign": None,
            "costUnfiltered": None,
            "tokensIn": as_num(cost.get("tokens_in")),
            "tokensOut": as_num(cost.get("tokens_out")),
            "cacheRead": as_num(cost.get("cache_read")),
            "credits": as_num(cost.get("credits")),
            # Who worked and on what: the journal's `costs` table holds both for
            # every priced row, and the money path resolves the work currency
            # from `model` by role (`currency_for_work`). A row with no `costs`
            # entry keeps `None`, which stays unpriced - never a guessed unit.
            "model": cost.get("model"),
            "runtime": cost.get("runtime"),
            "creditsWork": None,
            "creditsGate": None,
            "creditCap": None,
            "overCap": None,
            "createdAt": task.get("created_at") or "",
            "source": "db",
        }
        # The raw ledger-only extras the client can render are absent here: the
        # journal has no run id or effort per task. A copy that carried them
        # would be a lie about where the number came from. `model` and `runtime`
        # are not such an extra: the journal itself has no model, but its
        # `costs` table does, and the money path needs it to resolve the work
        # currency by role instead of counting the whole cost as unexplained.
        normalized = dict(row)
        normalized["createdAtParsed"] = created.isoformat() if created else None
        normalized["violationKinds"] = row_violations(normalized)
        rows.append(normalized)
    return rows


def empty_claim():
    """The claim of a row the journal does not know: every part is unknown."""
    return {"specMarker": None, "startedAt": None, "minutesSinceStart": None,
            "hasCommit": None, "stale": False, "orphan": False}


def add_stale_claims(violations, rows):
    """Requirement 2.4: one `stale-claim` entry per stuck row, in the summary.

    The shape is the one every other kind uses, so the KPI counts it without a
    second code path. A `[~]` marker alone is not a violation: it becomes one
    only with the 40 minutes and the missing commit `claim.stale` already
    decided. A row the journal does not know contributes nothing.
    """
    violations = dict(violations or {})
    stale = [row for row in rows if (row.get("claim") or {}).get("stale")]
    existing = list(violations.get("byKind") or [])
    kinds = {entry.get("kind"): dict(entry) for entry in existing}
    kinds["stale-claim"] = {
        "kind": "stale-claim",
        "label": "[~] over %d min without a commit" % int(CLAIM_STALE_MINUTES),
        "count": len(stale),
        "computable": True,
        "limit": 0,
        "ruleIds": [],
        "registered": False,
        "tasks": [row.get("key") for row in stale],
    }
    # Keep the registry's order and put the journal-only kind after it, so the
    # bar list stays stable between a files request and a db request.
    order = list(VIOLATION_KINDS) + ["stale-claim"]
    by_kind = [kinds[name] for name in order if name in kinds]
    total = sum(entry["count"] for entry in by_kind if entry.get("computable"))
    violations["byKind"] = by_kind
    violations["total"] = total
    violations["status"] = "green" if total == 0 else "red"
    return violations


def load_orca_task_keys(cache, path):
    """Orca's own task keys, for telling a claimed `[~]` from an orphan.

    An absent or unreadable state file gives an empty set: nothing can be
    proven to be missing from a list that was never read.
    """
    try:
        state = cache.read_json(path)
    except DataError:
        return set()
    if not isinstance(state, dict):
        return set()
    keys = set((state.get("tasks") or {}).keys())
    archive = state.get("archive")
    if isinstance(archive, list):
        keys |= {item.get("key") for item in archive if isinstance(item, dict)}
    return {key for key in keys if key}


SYNC_STALE_LAG_SECONDS = 120.0
SYNC_IDLE_LAG_SECONDS = 600.0
SYNC_LIVE_DISPATCH_AGE_SECONDS = 60 * 60.0
# A dispatch stalls only past the harness ceiling for one dispatch: a worker
# still inside its 40-minute budget has produced nothing yet, and that is the
# normal shape of work, not a stall. Same cut as `CLAIM_STALE_MINUTES`.
SYNC_STALL_MINUTES = 40.0
SYNC_FINISHED_OUTCOMES = ("merged", "closed")


def running_dispatch_keys(dispatches, rows, now=None):
    """The task keys of the dispatches that are in flight right now.

    The journal keeps `status='running'` on rows the producer's backfill inserted
    and never updated when the dispatch ended (`harness-db.py` inserts with
    `INSERT OR IGNORE`, and the hook only writes a finished row when the row was
    absent). So `status` alone counts phantom rows, and a dispatch counts only
    when all four hold:

    1. `status` is `running` (a row the hooks never touched is not proven live);
    2. `finished_at` is empty;
    3. `started_at` is within the last `SYNC_LIVE_DISPATCH_AGE_SECONDS` (60 min);
    4. the row's task outcome is neither `merged` nor `closed`.

    A row with no `started_at` is not counted: an unknown start cannot prove the
    work is alive. The resulting list repeats a key once per counted dispatch, so
    its length is `runningDispatches` - a worker and its gate can be live on one
    task at the same time, and that is two dispatches over one task. A caller
    that wants the task names wants `distinct_keys()` below, never this list.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    outcomes = {row.get("key"): row.get("outcome") for row in rows or []}
    keys = []
    for item in dispatches or []:
        if str(item.get("status") or "").strip().lower() != "running":
            continue
        started = parse_ts(item.get("started_at"))
        if started is None or parse_ts(item.get("finished_at")) is not None:
            continue
        if (now - started).total_seconds() > SYNC_LIVE_DISPATCH_AGE_SECONDS:
            continue
        key = item.get("task_key")
        if outcomes.get(key) in SYNC_FINISHED_OUTCOMES:
            continue
        keys.append(key)
    return keys


def count_running_dispatches(dispatches, rows, now=None):
    """How many dispatches are in flight right now: `len(running_dispatch_keys)`."""
    return len(running_dispatch_keys(dispatches, rows, now))


def stalled_dispatch_starts(dispatches, rows, now=None):
    """`task_key -> start` for the dispatches that stalled, oldest start to task.

    Silence is not a stall: a worker writes no journal event between its start
    and its finish, so elapsed lag alone says nothing about its health. A row is
    stalled only when all six hold, and the first four are the very same tests
    `running_dispatch_keys` applies - a row can be stalled only if it would also
    be counted as running:

    1. `status` is `running`;
    2. `finished_at` is empty;
    3. `started_at` is within the last `SYNC_LIVE_DISPATCH_AGE_SECONDS` (60 min),
       so a dispatch already past the live cutoff counts as running nowhere and
       its silence never turns the board red;
    4. the row's task outcome is neither `merged` nor `closed`;
    5. `started_at` is more than `SYNC_STALL_MINUTES` (40 min) ago - the harness
       ceiling for one dispatch;
    6. the task has no commit after that start: `last_commit_at` is empty or not
       newer than `started_at` - the journal's own measure of "produced nothing".

    The four live conditions are tested on the row itself, never through the set
    of keys `running_dispatch_keys` returns: that set only proves *some* dispatch
    on the task is alive. A 61-minute phantom row and a 5-minute live worker on
    one key both land in that set, so testing the key would read the phantom as
    live and paint a healthy task red. A row with no `started_at` proves neither
    elapsed time nor a commit ordering, so it cannot stall. The value is the
    earliest start per task, so `stallMinutes` reads from the dispatch that has
    been silent longest.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    commits = {row.get("key"): parse_ts(row.get("lastCommitAt")
                                        or row.get("last_commit_at"))
               for row in rows or []}
    outcomes = {row.get("key"): row.get("outcome") for row in rows or []}
    oldest = {}
    for item in dispatches or []:
        key = item.get("task_key")
        # Conditions 1-4, verbatim the tests `running_dispatch_keys` applies, but
        # on this row rather than on the task key: a phantom is skipped by its own
        # 61-minute start even while a live worker holds the same key.
        if str(item.get("status") or "").strip().lower() != "running":
            continue
        started = parse_ts(item.get("started_at"))
        if started is None or parse_ts(item.get("finished_at")) is not None:
            continue
        if (now - started).total_seconds() > SYNC_LIVE_DISPATCH_AGE_SECONDS:
            continue
        if outcomes.get(key) in SYNC_FINISHED_OUTCOMES:
            continue
        # Conditions 5-6: past the 40-minute budget with no commit since it began.
        if (now - started).total_seconds() <= SYNC_STALL_MINUTES * 60.0:
            continue
        commit = commits.get(key)
        if commit is not None and commit > started:
            continue
        if key not in oldest or started < oldest[key]:
            oldest[key] = started
    return oldest


def distinct_keys(keys):
    """`keys` without repeats, in order of first appearance.

    Two readings of the same rows, and both are wanted: how many dispatches are
    on the wire (`len(keys)`) and which tasks they belong to (`len(distinct)`).
    A worker plus its gate on one task is four dispatch rows over two names, and
    a board that prints the task names must not print a task twice.
    """
    seen = set()
    ordered = []
    for key in keys or []:
        if key in seen:
            continue
        seen.add(key)
        ordered.append(key)
    return ordered


def build_sync(info, db_rows, rows, now=None, error=None, history_from_files=0,
               dispatches=None):
    """`summary.sync`: where the rows came from and how alive that source is.

    `lastEventAt` is the newest thing the journal knows - its events or a task
    update, whichever is later. On the db path `state` says what the lag means:

    - `stale` - at least one dispatch is stalled (`stalledKeys` is not empty):
      work in flight past its budget that has committed nothing. This is the
      only meaning of red.
    - `idle` - nothing is running and the lag passed `SYNC_IDLE_LAG_SECONDS`
      (600 s): a quiet harness, which is normal and must render quietly, never
      red.
    - `fresh` - anything else, and silence with a live worker is `fresh`:
      a worker writes no journal event between its start and its finish, so
      elapsed silence alone is never a stall.

    `stalledKeys` lists the task keys of the stalled dispatches - distinct, in
    order of first appearance - and `stallMinutes` is the whole minutes since
    the oldest stalled start, `null` when nothing is stalled.
    `stalled_dispatch_starts` owns the rule: a live dispatch whose start is more
    than `SYNC_STALL_MINUTES` (40 min) ago and whose task has no commit after
    that start.

    `runningDispatches` counts only dispatches that are alive by
    `running_dispatch_keys`: `status='running'`, no `finished_at`, a `started_at`
    within the last 60 minutes, and a task outcome still open. `runningKeys`
    lists the same rows' `task_key`s as a set of tasks - distinct, in order of
    first appearance - so one live worker plus its live gate on one task shows
    one name and a count of two. The two numbers answer two questions: how many
    dispatches are on the wire, and which tasks are busy. Neither is derived
    from the other.

    `historyFromFiles` is the honesty flag of the friction numbers: how many rows
    took at least one friction field from the ledger snapshot instead of the
    journal (a row that borrowed three facts still counts once, so the number
    never exceeds `tasks`).
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    source = "db" if db_rows else "files"
    last = parse_ts(info.get("lastEventAt"))
    lag = round2((max((now - last).total_seconds(), 0.0))) if last else None
    state = "fresh"
    running = 0
    running_rows = []
    stalled = {}
    open_tasks = 0
    if source == "db":
        idle_after = SYNC_IDLE_LAG_SECONDS
        running_rows = running_dispatch_keys(dispatches, rows, now)
        open_tasks = sum(1 for row in rows
                         if row.get("outcome") not in ("merged", "closed"))
        running = len(running_rows)
        # Red needs a stalled dispatch, not silence: a quiet journal with a live
        # worker is `fresh`. `idle` is only about a harness with nothing running.
        stalled = stalled_dispatch_starts(dispatches, rows, now)
        quiet = lag is not None and lag >= idle_after
        if stalled:
            state = "stale"
        elif running == 0 and quiet:
            state = "idle"
    stall_minutes = None
    if stalled:
        oldest = min(stalled.values())
        stall_minutes = int((now - oldest).total_seconds() // 60)
    return {
        "source": source,
        # The files path reports its own freshness in `summary.freshness`; here
        # the block only has to name the source honestly.
        "state": state,
        "lastEventAt": info.get("lastEventAt"),
        "lagSeconds": lag,
        # Stalled work: in flight past its budget with nothing committed since it
        # started. The keys are task names, the minutes read from the oldest of
        # them. Empty and null on the files path (no dispatch table there).
        "stalledKeys": distinct_keys(stalled),
        "stallMinutes": stall_minutes,
        # Work in flight, and what `idle` is idle about. On the files path there
        # is no dispatch table to read, so both are 0 there.
        "runningDispatches": running,
        # The keys behind that number, name per task: a task with a worker and a
        # gate in flight appears once here and twice above. Empty on the files
        # path for the same reason.
        "runningKeys": distinct_keys(running_rows),
        "openTasks": open_tasks,
        "tasks": len(db_rows) if source == "db" else len(rows),
        "dispatches": int(info.get("dispatches") or 0),
        "schemaVersion": info.get("schemaVersion"),
        "schemaExpected": DB_SCHEMA_VERSION,
        # Rows whose friction came from the snapshot, not from the journal.
        # On the files path there is nothing to borrow from, so it is 0 there.
        "historyFromFiles": int(history_from_files or 0) if source == "db" else 0,
        "warnings": [error] if error else [],
    }


def load_db_state(path, orca_keys=None, file_rows=None, now=None):
    """Everything `/api/state` needs from the journal, or None when unavailable.

    One call, one connection, one consistent read. `info` always comes back so
    the freshness of the source can be reported even when reading a table
    failed: the rows then fall back to the snapshot instead of disappearing.

    `file_rows` is the ledger snapshot, keyed by `key`. The journal owns the
    lifecycle; the ledger still owns the history and the money, so a task the
    journal does not know yet is added from the file, and a journal row with no
    `costs` entry borrows the file's money fields until `backfill` prices it.
    """
    info = db_available(path)
    if not info.get("present") or not info.get("tasks"):
        return {"info": info, "tasks": [], "rows": [], "dispatches": [],
                "gates": [], "specItems": [], "events": [], "claims": {},
                "warning": None, "historyFromFiles": 0}
    conn = open_db(path)
    if conn is None:  # raced with the writer removing the file
        info["present"] = False
        return {"info": info, "tasks": [], "rows": [], "dispatches": [],
                "gates": [], "specItems": [], "events": [], "claims": {},
                "warning": None, "historyFromFiles": 0}
    try:
        tasks = db_rows(conn, "SELECT * FROM tasks ORDER BY key")
        dispatches = db_rows(
            conn, "SELECT * FROM dispatches ORDER BY COALESCE(started_at, '')")
        gates = db_rows(conn, "SELECT * FROM gates ORDER BY COALESCE(started_at, '')")
        costs = db_rows(conn, "SELECT * FROM costs")
        spec_items = db_rows(conn, "SELECT repo, spec, num, marker, updated_at FROM spec_items")
        stamp = conn.execute(
            "SELECT MAX(at) FROM events").fetchone()
        last_event = stamp[0] if stamp is not None else None
        updated = conn.execute("SELECT MAX(updated_at) FROM tasks").fetchone()
        last_task = updated[0] if updated is not None else None
        events = db_rows(conn, "SELECT id, at, kind, task_key, payload FROM events "
                               "ORDER BY id")
    except sqlite3.Error as exc:
        return {"info": info, "tasks": [], "rows": [], "dispatches": [],
                "gates": [], "specItems": [], "events": [], "claims": {},
                "warning": "db-unreadable: %s" % exc, "historyFromFiles": 0}
    finally:
        conn.close()

    newest = max([stamp for stamp in (parse_ts(last_event), parse_ts(last_task))
                  if stamp is not None], default=None)
    info["lastEventAt"] = spec_stamp(newest) if newest else None
    # One row per task item, so the map is keyed by all three columns of the
    # `spec_items` primary key; a spec alone would hand every task of that spec
    # the last marker written for it.
    spec_map = {}
    for row in spec_items:
        item_key = _spec_item_key(row.get("repo"), row.get("spec"), row.get("num"))
        if item_key is not None:
            spec_map[item_key] = row.get("marker")
    # `claim.startedAt` is the task's latest dispatch (Requirement 2.2): a task
    # without one has no start at all, and its minutes stay null - never 0.
    latest = {}
    for item in dispatches:
        started = parse_ts(item.get("started_at"))
        if started is None:
            continue
        key = item.get("task_key")
        if key not in latest or started > latest[key]:
            latest[key] = started
    starts = {key: spec_stamp(moment) for key, moment in latest.items()}
    claims = build_claims(tasks, spec_map, starts, now=now)
    rows = build_db_rows(tasks, dispatches, gates, costs, spec_map)
    # `orphan` (Requirement 2.2): a task claimed in `spec_items` that Orca does
    # not know at all. `orca_keys` is `orca-orch.json`'s own key set; with no
    # state file every row would look orphaned, so an empty set claims nothing.
    for key, claim in claims.items():
        claim["orphan"] = bool(orca_keys) and claim["specMarker"] == "~" \
            and key not in orca_keys
    if file_rows:
        # One task is one row: journal keys win, the rest of the history is
        # appended from the snapshot with the empty claim (the journal never
        # dispatched them, so there is nothing true to say about them).
        borrowed = 0
        known = {row.get("key") for row in rows}
        journal_by_key = {row.get("key"): row for row in rows}
        for key, file_row in file_rows.items():
            if key not in known:
                carried = dict(file_row)
                carried["source"] = "files"
                carried["claim"] = empty_claim()
                rows.append(carried)
                continue
            row = journal_by_key[key]
            if row.get("costReported") is None:
                for field in MONEY_FIELDS:
                    if row.get(field) is None and file_row.get(field) is not None:
                        row[field] = file_row.get(field)
            # Friction is borrowed under its own condition, outside the money
            # `continue`: a row whose cost the journal already knows still has
            # no rework, continuation or gate latency of its own. A value that
            # is not None wins, and `0` is a value - a measured zero is never
            # replaced by a remembered two.
            took = False
            for field in HISTORY_FIELDS:
                if row.get(field) is None and file_row.get(field) is not None:
                    row[field] = file_row.get(field)
                    took = True
            # One row counts once, however many fields it borrowed: the number
            # is "how many rows came from the snapshot", not a value count.
            if took:
                borrowed += 1
            # `violationKinds` is derived from the row, so it is only true after
            # the borrow: recompute it once the friction fields are in place.
            row["violationKinds"] = row_violations(row)
    else:
        borrowed = 0
    info["historyFromFiles"] = borrowed
    return {"info": info, "tasks": tasks, "rows": rows, "dispatches": dispatches,
            "gates": gates, "costs": costs, "specItems": spec_items,
            "events": events, "claims": claims, "warning": None,
            "historyFromFiles": borrowed}


def iso_week_start(moment):
    day = moment.date() if isinstance(moment, dt.datetime) else moment
    return day - dt.timedelta(days=day.weekday())


def row_is_priced(row):
    """costReported counts the dispatches the billing could price. Zero means
    unknown, and an unknown price is not zero rubles."""
    return (row.get("costReported") or 0) > 0


def add_bucket_cost(bucket, row):
    """Rubles only, and only from rows whose price is known."""
    if not row_is_priced(row):
        return
    bucket["priced"] += 1
    bucket["cost"] += row.get("costRub") or 0.0
    bucket["costWork"] += row.get("costWorkRub") or 0.0
    bucket["costGate"] += (row.get("costGateRoutineRub") or 0.0) + (row.get("costGateDeepRub") or 0.0)
    if row.get("outcome") == "merged":
        bucket["pricedMerged"] += 1


def _sum_known(values):
    """Sum of the measured values, None when nothing was measured. A missing
    number is never coerced to zero: zero is a measurement of its own."""
    known = [value for value in values if value is not None]
    return sum(known) if known else None


def _total_rub(*parts):
    """Requirement 9.4: the total is the sum of the parts that are known.

    An unknown part is left out rather than counted as zero - that is exactly
    what keeps `totalRub` equal to the measured number when no credits exist.
    Rounded once, on the way out, so three round4 parts cannot drift apart.
    """
    total = _sum_known(parts)
    return round4(total) if total is not None else None


def priced_kiro_repo_credits(overhead, pricing):
    """`overhead["perRepo"]` with `creditsRub` (Requirement 9.6), or without it.

    Kept out of `build_overhead` on purpose: a price file that fails validation
    must null every credit part (Requirement 9.7), and only `build_summary` knows
    the `valuationStatus`. A repo whose Kiro rows cannot be priced gets `null`,
    never a zero. The rest of the overhead block is passed through untouched.
    """
    block = overhead if isinstance(overhead, dict) else {}
    per_repo = block.get("perRepo") or []
    if not per_repo:
        return block
    entries = []
    for item in per_repo:
        entry = dict(item) if isinstance(item, dict) else {}
        # Each repo carries its own `kind=kiro` rows privately; they never reach
        # the payload, only the estimate they produce does.
        entry["creditsRub"] = round4(credit_split(entry.pop("_kiro", None) or [], pricing)[2]) \
            if pricing else None
        entries.append(entry)
    return dict(block, perRepo=entries)


def build_overhead(rows, ledger_rows, dispatches, pricing=None):
    """The overhead bucket, exactly the contract in design.md.

    `ledger_rows` is accepted and deliberately not read: property 5 says an
    overhead file must leave the task bill (`costRub`, `perMergedRub`) and every
    existing summary field untouched, so this function cannot see them.

    `pricing` only adds `creditsRub` to `perRepo[]`: the Kiro estimate for that
    repository's `kind=kiro` rows, priced by `rate_at` on each row's own date,
    exactly as the aggregate and the project pages are. No other field moves.

    A duplicate `key` keeps the last row - the producer rewrites `account` in
    place - and says so in a warning. Rubles and Kiro credits are summed apart:
    an account bill in one unit and a subscription bill in another never meet.
    """
    by_key, duplicates = {}, []
    for row in rows:
        key = row.get("key")
        if key in by_key and key not in duplicates:
            duplicates.append(key)
        by_key[key] = row
    unique = list(by_key.values())

    warnings = ["overhead-duplicate-key: %s" % key for key in duplicates]

    def cost(row):
        return row.get("costRub") if row.get("priced") else None

    sessions = [row for row in unique if row.get("kind") == "session"]
    residuals = [row for row in unique if row.get("kind") == "residual"]
    kiro = [row for row in unique if row.get("kind") == "kiro"]
    covered = [row for row in sessions if row.get("unpricedReason") == "covered-by-residual"]
    priced_sessions = [row for row in sessions if row.get("priced")]
    unpriced_sessions = [row for row in sessions
                         if not row.get("priced")
                         and row.get("unpricedReason") != "covered-by-residual"]

    session_rub = _sum_known([cost(row) for row in sessions])
    residual_rub = _sum_known([cost(row) for row in residuals])
    total_rub = _sum_known([session_rub, residual_rub])
    credits = _sum_known([row.get("credits") for row in kiro])

    denominator = len(sessions) - len(covered)
    coverage_pct = round2(100.0 * len(priced_sessions) / denominator) if denominator > 0 else None

    residual_days = sorted({row["at"] for row in residuals})
    priced_days = sorted({row["at"] for row in residuals if row.get("priced")})

    # The period is every date that carries money or credits: a dispatch started
    # on one of those days is already subtracted inside the residual, elsewhere
    # it belongs to another period. The account row is a balance snapshot, not a
    # day, so it neither appears in perDay nor widens the period to today.
    dates = sorted({row["at"] for row in unique if row.get("kind") != "account"})
    period = (dates[0], dates[-1]) if dates else None

    def in_period(dispatch):
        day = dispatch.get("day")
        return bool(period and day and period[0] <= day <= period[1])

    scoped = [dispatch for dispatch in dispatches if in_period(dispatch)]
    window = [dispatch for dispatch in scoped
              if dispatch.get("costSource") == "plusvibe-window"]
    task_rub = _sum_known([dispatch.get("costRub") for dispatch in window])
    task_bill_rub = _sum_known([dispatch.get("costRub") for dispatch in scoped])
    task_priced_rows = sum(1 for dispatch in scoped if dispatch.get("costRub") is not None)

    bill_total_rub = _sum_known([total_rub, task_bill_rub])
    share_of_bill_pct = None
    if total_rub is not None and bill_total_rub is not None and bill_total_rub > 0:
        share_of_bill_pct = round2(100.0 * total_rub / bill_total_rub)

    per_repo = {}
    for row in sessions + kiro:
        repo = row.get("repo") or "(unknown)"
        bucket = per_repo.setdefault(repo, {"repo": repo, "sessions": 0, "pricedSessions": 0,
                                            "cost": [], "credits": [], "kiro": []})
        if row.get("kind") == "session":
            bucket["sessions"] += 1
            if row.get("priced"):
                bucket["pricedSessions"] += 1
            bucket["cost"].append(cost(row))
        else:
            bucket["credits"].append(row.get("credits"))
            bucket["kiro"].append(row)
    per_repo_list = [{
        "repo": bucket["repo"],
        "sessions": bucket["sessions"],
        "pricedSessions": bucket["pricedSessions"],
        "costRub": round4(_sum_known(bucket["cost"])),
        "credits": round2(_sum_known(bucket["credits"])),
        # Requirement 9.6: the Kiro estimate for this repo's `kind=kiro` rows, by
        # the same `rate_at` on each row's own date. It is priced here only when
        # a price file was handed in; `build_summary` re-prices it from these
        # rows, because only it knows whether the file passed validation.
        "creditsRub": round4(credit_split(bucket["kiro"], pricing)[2]),
        "_kiro": bucket["kiro"],
    } for bucket in per_repo.values()]
    per_repo_list.sort(key=lambda item: (-(item["costRub"] or 0.0), -item["sessions"], item["repo"]))

    per_day = []
    for day in dates:
        todays = [row for row in unique if row["at"] == day]
        day_sessions = [row for row in todays if row.get("kind") == "session"]
        day_residuals = [row for row in todays if row.get("kind") == "residual"]
        day_kiro = [row for row in todays if row.get("kind") == "kiro"]
        per_day.append({
            "at": day,
            "sessionRub": round4(_sum_known([cost(row) for row in day_sessions])),
            "residualRub": round4(_sum_known([cost(row) for row in day_residuals])),
            "kiroCredits": round2(_sum_known([row.get("credits") for row in day_kiro])),
            "providerTotalRub": round4(_sum_known([
                row.get("providerTotalRub") for row in day_residuals if row.get("priced")])),
            "taskRub": round4(_sum_known([
                dispatch.get("costRub") for dispatch in window if dispatch.get("day") == day])),
        })

    top = sorted(sessions, key=lambda row: (
        row.get("costRub") is None, -(row.get("costRub") or 0.0)))[:10]
    top_sessions = [{
        "at": row["at"],
        "agent": row.get("agent"),
        "model": row.get("model"),
        "repo": row.get("repo"),
        "title": row.get("title"),
        "costRub": round4(cost(row)),
        "priced": bool(row.get("priced")),
        "tokensIn": row.get("tokensIn"),
        "tokensOut": row.get("tokensOut"),
        "cacheRead": row.get("cacheRead"),
        "hot": bool(cost(row) is not None and cost(row) >= OVERHEAD_HOT_RUB),
        "unpricedReason": row.get("unpricedReason"),
    } for row in top]

    account_rows = [row for row in unique if row.get("kind") == "account"]
    account = None
    if account_rows:
        row = account_rows[-1]
        account = {"at": row["at"], "balanceRub": row.get("balanceRub"),
                   "providerTotalRub": row.get("providerTotalRub")}

    # A gap is a day whose provider total is measured: the difference between
    # the provider and the tasks is exactly the residual, and it is shown as is.
    gaps = [{"at": day["at"], "providerTotalRub": day["providerTotalRub"],
             "taskRub": day["taskRub"], "residualRub": day["residualRub"]}
            for day in per_day if day["providerTotalRub"] is not None]

    for row in residuals:
        if cost(row) is not None and cost(row) < 0:
            warnings.append("overhead-negative-residual: %s" % row["at"])
    reasons = []
    for row in unique:
        reason = row.get("unpricedReason")
        if row.get("priced") or not reason or reason in OVERHEAD_BY_DESIGN:
            continue
        if reason not in reasons:
            reasons.append(reason)
    for reason in reasons:
        count = sum(1 for row in unique
                    if not row.get("priced") and row.get("unpricedReason") == reason)
        warnings.append("overhead-unpriced: %s (%d row(s))" % (reason, count))

    return {
        "totalRub": round4(total_rub),
        "sessionRub": round4(session_rub),
        "residualRub": round4(residual_rub),
        "credits": round2(credits),
        "sessions": len(sessions),
        "pricedSessions": len(priced_sessions),
        "unpricedSessions": len(unpriced_sessions),
        "coveredSessions": len(covered),
        "coveragePct": coverage_pct,
        "days": len(residual_days),
        "pricedDays": len(priced_days),
        "taskBillRub": round4(task_bill_rub),
        "taskRub": round4(task_rub),
        "billTotalRub": round4(bill_total_rub),
        "shareOfBillPct": share_of_bill_pct,
        "taskPricedRows": task_priced_rows,
        "taskRows": len(scoped),
        "perRepo": per_repo_list,
        "perDay": per_day,
        "topSessions": top_sessions,
        "account": account,
        "gaps": gaps,
        "warnings": warnings,
    }


def build_summary(rows, rules, reviews, evals, overhead, warnings,
                  pricing=None, pricing_problems=None, overhead_rows=None,
                  spec_items=None, spec_problems=None, now=None, account=None):
    # The overhead block travels next to the task bill and never inside it: the
    # four money fields below are copies, `perMergedRub` keeps its own inputs.
    # `now` is an injected reference clock (a `datetime` or a `date`) for the
    # 14-day window, so the properties can be proven on a fixed day; absent, the
    # real UTC clock is used exactly as before.
    overhead = overhead if isinstance(overhead, dict) else build_overhead([], [], [])
    warnings = list(warnings or []) + list(spec_problems or [])
    merged = [row for row in rows if row.get("outcome") == "merged"]
    work_values = [row.get("workMinutesMax") for row in rows if row.get("workMinutesMax") is not None]
    work_p90 = percentile(work_values, 0.9)

    fix_merged = [row for row in merged if (row.get("fixRounds") or 0) > 0]
    fix_share = (100.0 * len(fix_merged) / len(merged)) if merged else None

    kinds = {}
    for kind, spec in VIOLATION_KINDS.items():
        if spec["test"] is None:
            kinds[kind] = {"kind": kind, "label": spec["label"], "count": 0,
                           "computable": False, "limit": spec["limit"],
                           "ruleIds": []}
            continue
        count = sum(1 for row in rows if kind in row.get("violationKinds", ()))
        kinds[kind] = {"kind": kind, "label": spec["label"], "count": count,
                       "computable": True, "limit": spec["limit"],
                       "ruleIds": []}

    for rule in rules:
        kind = rule.get("kind")
        if kind and kind in kinds:
            kinds[kind]["ruleIds"].append(rule.get("id"))
    for entry in kinds.values():
        entry["registered"] = bool(entry["ruleIds"])

    by_rule = []
    for rule in rules:
        kind = rule.get("kind")
        if not kind:
            continue
        entry = kinds.get(kind)
        by_rule.append({
            "id": rule.get("id"),
            "kind": kind,
            "metric": rule.get("metric"),
            "count": entry["count"] if entry else 0,
            "computable": entry["computable"] if entry else False,
            "limit": entry["limit"] if entry else None,
        })
    total_violations = sum(entry["count"] for entry in kinds.values() if entry["computable"])

    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    elif isinstance(now, dt.datetime):
        now = now.astimezone(dt.timezone.utc)
    else:
        now = dt.datetime(now.year, now.month, now.day, tzinfo=dt.timezone.utc)
    stamps = [row.get("createdAtParsed") for row in rows if row.get("createdAtParsed")]
    days_seen = sorted({stamp[:10] for stamp in stamps})
    window = {
        "from": days_seen[0] if days_seen else None,
        "to": days_seen[-1] if days_seen else None,
        "days": len(days_seen),
        "rows": len(rows),
    }
    reference = max([now.date()] + [dt.date.fromisoformat(stamp[:10]) for stamp in stamps])

    week_start = iso_week_start(reference)
    week_starts = [week_start - dt.timedelta(weeks=offset) for offset in reversed(range(12))]
    weeks = []
    for start in week_starts:
        weeks.append({
            "key": "W%02d" % start.isocalendar()[1],
            "start": start.isoformat(),
            "end": (start + dt.timedelta(days=6)).isoformat(),
            "merged": 0, "fix": 0, "total": 0,
            "priced": 0, "pricedMerged": 0, "cost": 0.0, "costWork": 0.0, "costGate": 0.0,
            "tokens": 0, "tokensMerged": 0, "over30": 0, "contTasks": 0,
            "violationRows": 0, "workSum": 0.0, "workCount": 0, "slowGate": 0,
        })
    week_index = {dt.date.fromisoformat(bucket["start"]): bucket for bucket in weeks}
    for row in rows:
        stamp = row.get("createdAtParsed")
        if not stamp:
            continue
        day = dt.date.fromisoformat(stamp[:10])
        bucket = week_index.get(iso_week_start(day))
        if bucket is None:
            continue
        bucket["total"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        if (row.get("fixRounds") or 0) > 0:
            bucket["fix"] += 1
        if (row.get("workMinutesMax") or 0) > WORK_LIMIT_MINUTES:
            bucket["over30"] += 1
        if (row.get("continuations") or 0) > 0:
            bucket["contTasks"] += 1
        if row.get("violationKinds"):
            bucket["violationRows"] += 1
        if row.get("workMinutesMax") is not None:
            bucket["workSum"] += row["workMinutesMax"]
            bucket["workCount"] += 1
        if (row.get("minutesToFirstGate") or 0) > FIRST_GATE_LIMIT_MINUTES:
            bucket["slowGate"] += 1
        add_bucket_cost(bucket, row)
        add_bucket_tokens(bucket, row)

    days = []
    for offset in reversed(range(14)):
        day = reference - dt.timedelta(days=offset)
        days.append({"key": day.strftime("%d"), "start": day.isoformat(), "merged": 0, "fix": 0, "total": 0,
                     "priced": 0, "pricedMerged": 0, "cost": 0.0, "costWork": 0.0, "costGate": 0.0,
                     "tokens": 0, "tokensMerged": 0, "over30": 0, "contTasks": 0,
                     "violationRows": 0, "workSum": 0.0, "workCount": 0, "slowGate": 0})
    day_index = {dt.date.fromisoformat(bucket["start"]): bucket for bucket in days}
    for row in rows:
        stamp = row.get("createdAtParsed")
        if not stamp:
            continue
        day = dt.date.fromisoformat(stamp[:10])
        bucket = day_index.get(day)
        if bucket is None:
            continue
        bucket["total"] += 1
        if row.get("outcome") == "merged":
            bucket["merged"] += 1
        if (row.get("fixRounds") or 0) > 0:
            bucket["fix"] += 1
        if (row.get("workMinutesMax") or 0) > WORK_LIMIT_MINUTES:
            bucket["over30"] += 1
        if (row.get("continuations") or 0) > 0:
            bucket["contTasks"] += 1
        if row.get("violationKinds"):
            bucket["violationRows"] += 1
        if row.get("workMinutesMax") is not None:
            bucket["workSum"] += row["workMinutesMax"]
            bucket["workCount"] += 1
        if (row.get("minutesToFirstGate") or 0) > FIRST_GATE_LIMIT_MINUTES:
            bucket["slowGate"] += 1
        add_bucket_cost(bucket, row)
        add_bucket_tokens(bucket, row)

    for bucket in weeks + days:
        for name in ("cost", "costWork", "costGate"):
            bucket[name] = round4(bucket[name])
        score, factors = bucket_efficiency(bucket)
        bucket["eff"] = score
        bucket["effFactors"] = factors

    credits_work = [row.get("creditsWork") for row in rows if row.get("creditsWork") is not None]
    credits_gate = [row.get("creditsGate") for row in rows if row.get("creditsGate") is not None]
    credits_all = [row.get("credits") for row in rows if row.get("credits") is not None]

    # Money. Sums cover priced rows only; the coverage number is reported next
    # to them so a partial total never reads as the whole bill.
    priced = [row for row in rows if row_is_priced(row)]
    cost_rows = [row for row in rows if row.get("costReported") is not None]

    def cost_sum(field):
        values = [row.get(field) for row in priced if row.get(field) is not None]
        return sum(values) if values else None

    cost_total = cost_sum("costRub")
    cost_work = cost_sum("costWorkRub")
    cost_routine = cost_sum("costGateRoutineRub")
    cost_deep = cost_sum("costGateDeepRub")
    foreign_values = [row.get("costForeign") for row in priced if row.get("costForeign") is not None]
    unfiltered_values = [row.get("costUnfiltered") for row in rows if row.get("costUnfiltered") is not None]
    unfiltered_total = sum(unfiltered_values) if unfiltered_values else 0
    priced_merged = [row for row in priced if row.get("outcome") == "merged"]

    # Tokens are recorded independently of the price: an unpriced row can still
    # carry exact token counts.
    def token_sum(field):
        values = [row.get(field) for row in rows if row.get(field) is not None]
        return sum(values) if values else None

    token_rows = [row for row in rows if row.get("tokensIn") is not None or row.get("tokensOut") is not None]
    tokens_in = token_sum("tokensIn")
    tokens_out = token_sum("tokensOut")
    tokens_cache = token_sum("cacheRead")
    tokens_total = None
    if tokens_in is not None or tokens_out is not None:
        tokens_total = (tokens_in or 0) + (tokens_out or 0) + (tokens_cache or 0)
    token_merged = [row for row in token_rows if row.get("outcome") == "merged"]

    run_names = sorted({row.get("run") for row in evals if row.get("run")})
    last_run = None
    last_run_rows = []
    if evals:
        def stamp_of(row):
            return row.get("atParsed") or ""
        last_run_rows = []
        ordered = sorted(evals, key=stamp_of)
        last_run = ordered[-1].get("run")
        last_run_rows = [row for row in ordered if row.get("run") == last_run]
    last_pass = sum(1 for row in last_run_rows if row.get("result") == "pass")

    counts = {name: 0 for name in OUTCOMES}
    for row in rows:
        outcome = row.get("outcome")
        if outcome in counts:
            counts[outcome] += 1
    counts["rows"] = len(rows)

    # The estimate is a separate block: `valuation` never reaches into `cost`,
    # and a missing or invalid price file leaves measured money untouched.
    if pricing is None:
        status = "invalid" if any(
            str(code).startswith(PRICING_INVALID) for code in (pricing_problems or ())) \
            else "missing"
        valuation = None
    else:
        status = "ok"
        valuation = build_valuation(credit_rows(rows, overhead_rows), pricing)

    # Requirement 9.7: without a valuation every credit part is null and each
    # total falls back to the measured sum alone. The broken price file is the
    # only failure that reaches here, so `cost` cannot disagree with the block.
    credit_pricing = pricing if valuation is not None else None
    credit_source = credit_rows(rows, overhead_rows, credit_repo_index(rows))
    project_credits = project_credit_index(credit_source, credit_pricing)
    # Requirement 9.6/9.7: `perRepo[].creditsRub` follows the same status as every
    # other credit part, and the private `_kiro` rows never reach the payload.
    overhead = priced_kiro_repo_credits(overhead, credit_pricing)
    specs = build_specs(rows, pricing=credit_pricing)
    task_credit_rub = credit_split([row for row in credit_source if row.get("ledger")],
                                   credit_pricing)[1]
    overhead_credit_rub = credit_split([row for row in credit_source if not row.get("ledger")],
                                       credit_pricing)[2]
    # The account total adds the measured bill to both halves; `totalRub` itself
    # is left exactly as measured (Requirement 9.3).
    credit_total = credit_split(credit_source, credit_pricing)[0]
    cost_credit_rub = round4(credit_total) if credit_total is not None else None
    total_with_credits = _total_rub(cost_total, cost_credit_rub)

    # The spend row reads the measured fields above and writes none of them.
    # It runs after the valuation (it needs `status`) and after the overhead
    # block (it needs the residual rows), and it takes the day list from the
    # very bucket `summary.days` was built from - one window, one definition.
    spend_ok = status == "ok"
    spend = build_spend(rows, overhead_rows or (), pricing, spend_ok,
                        [bucket["start"] for bucket in days], account=account, now=now)
    activity = build_activity(rows, overhead_rows or (), spend,
                              [bucket["start"] for bucket in days])
    # The calendar reads a year of the same rows while the chart keeps the
    # window; the year owns its own date list and its own `build_spend` call.
    activity["year"] = build_activity_year(rows, overhead_rows or (), pricing, spend_ok,
                                           now.date(), days_seen[-1] if days_seen else None)

    return {
        "generatedAt": now.isoformat().replace("+00:00", "Z"),
        "window": window,
        "specs": specs,
        "projects": build_projects(rows, specs, overhead, project_credits),
        "specsOnDisk": build_specs_on_disk(spec_items or [], rows, spec_problems, now=now),
        "counts": counts,
        "workP90": {
            "value": round2(work_p90),
            "n": len(work_values),
            "missing": len(rows) - len(work_values),
            "limit": WORK_LIMIT_MINUTES,
            "status": limit_status(work_p90, WORK_LIMIT_MINUTES, len(work_values)),
        },
        "fixShare": {
            "value": round2(fix_share),
            "merged": len(merged),
            "withFix": len(fix_merged),
            "limit": FIX_SHARE_LIMIT_PCT,
            "status": limit_status(fix_share, FIX_SHARE_LIMIT_PCT, len(merged)),
        },
        "violations": {
            "total": total_violations,
            "byKind": list(kinds.values()),
            "byRule": by_rule,
            # The registry targets zero violations, so any computable count is
            # above the limit; an unowned kind is red for the same reason.
            "status": "green" if total_violations == 0 else "red",
        },
        "weeks": weeks,
        "days": days,
        "credits": {
            "work": round2(sum(credits_work)),
            "gate": round2(sum(credits_gate)),
            "total": round2(sum(credits_all)),
            "tasksWithCredits": len(credits_all),
            "tasksWithWork": len(credits_work),
            "tasksWithGate": len(credits_gate),
            # What those credits would cost, dated and marked as an estimate.
            # `ok | missing | invalid`; the failure code travels in the top-level
            # warnings, so the two can never disagree.
            "valuationStatus": status,
            "valuation": valuation,
        },
        # Kiro credits and rubles never meet: different unit, different bill.
        "cost": {
            "totalRub": round4(cost_total),
            "workRub": round4(cost_work),
            "gateRoutineRub": round4(cost_routine),
            "gateDeepRub": round4(cost_deep),
            "pricedTasks": len(priced),
            "rows": len(rows),
            "unpricedTasks": sum(
                1 for row in rows
                if row.get("costReported") is not None and not row_is_priced(row)),
            "tasksWithCostField": len(cost_rows),
            "coveragePct": round2(100.0 * len(priced) / len(cost_rows)) if cost_rows else None,
            "deepSharePct": round2(100.0 * (cost_deep or 0) / cost_total) if cost_total else None,
            "foreignRequests": int(sum(foreign_values)) if foreign_values else None,
            # Requests whose model was unknown: their rubles are counted, but the
            # work/gate split is approximate, and the UI says so per task.
            "unfilteredTasks": sum(
                1 for row in rows if (row.get("costUnfiltered") or 0) > 0),
            "unfilteredRequests": int(unfiltered_total) if unfiltered_values else None,
            "pricedMergedTasks": len(priced_merged),
            "perMergedRub": round4(cost_total / len(priced_merged))
            if cost_total is not None and priced_merged else None,
            # Requirement 9.3: the credit side of the same account. `totalRub`
            # above stays the measured number; these two only add the estimate,
            # and both are null when there is no valuation at all.
            "creditsRub": cost_credit_rub,
            "creditsTasksRub": round4(task_credit_rub) if task_credit_rub is not None else None,
            "creditsOverheadRub": round4(overhead_credit_rub)
            if overhead_credit_rub is not None else None,
            "totalWithCreditsRub": total_with_credits,
            # The same level as `perMergedRub`, now over the credit-inclusive
            # total, and approximate for the same reason (Requirement 9.8). It is
            # null whenever the credit part is: no credits, no credit-inclusive
            # level - the measured `perMergedRub` above is the whole story then.
            "perMergedWithCreditsRub": round4(total_with_credits / len(priced_merged))
            if cost_credit_rub is not None and total_with_credits is not None
            and priced_merged else None,
            # The same period, the other half of the bill. Kept apart from the
            # task sums so `rubles per merge` never absorbs the orchestrator.
            "billTotalRub": overhead.get("billTotalRub"),
            "shareOfBillPct": overhead.get("shareOfBillPct"),
            "taskPricedRows": overhead.get("taskPricedRows"),
            "taskRows": overhead.get("taskRows"),
        },
        "overhead": overhead,
        # Requirement 4 and 5: one unit, one window. `spend` is what the
        # account paid in rubles, `activity` is what happened on the same days.
        "spend": spend,
        "activity": activity,
        "tokens": {
            "in": tokens_in,
            "out": tokens_out,
            "cache": tokens_cache,
            "total": tokens_total,
            "tasksWithTokens": len(token_rows),
            "tasksWithTokensMerged": len(token_merged),
            "coveragePct": round2(100.0 * len(token_rows) / len(rows)) if rows else None,
            "perMerged": round(tokens_total / len(token_merged))
            if tokens_total is not None and token_merged else None,
        },
        "evals": {
            "runs": len(run_names),
            "rows": len(evals),
            "tasks": len({row.get("task") for row in evals if row.get("task")}),
            "lastRun": last_run,
            "lastRunPassRate": round2(100.0 * last_pass / len(last_run_rows)) if last_run_rows else None,
            "lastRunRows": len(last_run_rows),
        },
        "limits": {
            "workMinutes": WORK_LIMIT_MINUTES,
            "fixSharePct": FIX_SHARE_LIMIT_PCT,
            "firstGateMinutes": FIRST_GATE_LIMIT_MINUTES,
        },
        "warnings": warnings,
    }


def source_stamp(signature):
    """Cache signature -> the ISO mtime the payload carries, or None."""
    if not signature:
        return None
    return spec_stamp(dt.datetime.fromtimestamp(signature[0] / 1e9, dt.timezone.utc))


def build_status(repo_root=None):
    """`summary.build`: is the client bundle on disk built from these sources?

    `dist/` is generated and never committed, so the page must say out loud
    when the bundle is absent (`missing`) or older than an input (`stale`).
    A manifest that cannot be trusted is `missing`, never `ok`: a quiet "fresh"
    over a broken build.json is the one lie this block exists to prevent.
    """
    root = repo_root or BASE_DIR
    dist = os.path.join(root, "dist")
    bundle = os.path.join(dist, BUILD_BUNDLE)
    manifest_path = os.path.join(dist, BUILD_MANIFEST)

    def result(status, changed, built_at):
        return {
            "status": status,
            "changed": sorted(changed),
            "command": BUILD_COMMAND,
            "builtAt": built_at,
        }

    missing = [name for name, path in (
        (BUILD_MANIFEST, manifest_path), (BUILD_BUNDLE, bundle))
        if not os.path.isfile(path)]
    if missing:
        return result("missing", ["dist/%s" % name for name in missing], None)

    built_at = None
    try:
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return result("missing", ["dist/%s" % BUILD_MANIFEST], None)
    if not isinstance(manifest, dict):
        return result("missing", ["dist/%s" % BUILD_MANIFEST], None)
    built_at = manifest.get("builtAt") if isinstance(manifest.get("builtAt"), str) else None
    files = manifest.get("files")
    if not isinstance(files, list) or not manifest.get("entry"):
        return result("missing", ["dist/%s" % BUILD_MANIFEST], built_at)

    listed = set()
    changed = []
    broken = False
    for entry in files:
        if not isinstance(entry, dict) or not all(
                name in entry for name in ("path", "size", "mtimeMs")):
            broken = True
            break
        rel = str(entry["path"]).replace("\\", "/")
        listed.add(rel)
        source = os.path.join(root, rel)
        try:
            stat = os.stat(source)
        except OSError:
            changed.append(rel)
            continue
        if not isinstance(entry["size"], (int, float)) \
                or not isinstance(entry["mtimeMs"], (int, float)):
            broken = True
            break
        # A file resized after the build, or written after it beyond the mtime
        # rounding tolerance, is a source the bundle does not carry.
        if stat.st_size != entry["size"] \
                or stat.st_mtime * 1000.0 - entry["mtimeMs"] > BUILD_MTIME_TOLERANCE_MS:
            changed.append(rel)
    if broken:
        return result("missing", ["dist/%s" % BUILD_MANIFEST], built_at)

    # A module that was never built is stale too, not absent from the contract:
    # add src/foo.js, forget to rebuild, and the status still says `ok`.
    src_root = os.path.join(root, "src")
    if os.path.isdir(src_root):
        for dirpath, _dirnames, filenames in os.walk(src_root):
            for filename in filenames:
                if not filename.endswith(".js"):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, filename), root)
                rel = rel.replace("\\", "/")
                if rel not in listed:
                    changed.append(rel)

    if changed:
        return result("stale", changed, built_at)
    return result("ok", [], built_at)


def build_freshness(cache, paths, source="files"):
    """`summary.freshness`: does the snapshot still describe the live Orca state?

    Two files and no thresholds: a snapshot older than the task state, or one
    with fewer rows than there are tasks, is already behind - a five-minute
    grace period is exactly the lie the owner complained about. Absent or
    unreadable data is `unknown`, never `fresh`: the numbers on the page would
    otherwise look as if they described today.

    `source` is the row source of the board, and it decides what this block
    claims. In `files` mode the snapshot *is* the lifecycle, so a lagging
    snapshot is stale and the command that rebuilds it is the fix. In `db` mode
    the journal owns the lifecycle and the snapshot is only the producer's
    money-and-history dump: `mode` says `history`, `usedFor` says
    `["money", "history"]`, and `stale` is always `false` - a snapshot that
    lagged cannot make a database-backed board stale. The real numbers
    (`ledgerAt`, `orcaAt`, `ledgerRows`, `orcaTasks`, `behind`, `warnings`) stay
    in place so nothing is hidden, and `command` stays the producer's command
    line, because the history is still worth refreshing.

    The client hides its warning line when `stale` is false
    (`renderFreshnessLine`), and that is intended here: a missing producer run
    now costs money accuracy only, never lifecycle truth.
    """
    db_mode = source == "db"
    ledger_stat = cache.stat(paths["ledger"])
    orca_stat = cache.stat(paths["orca"])
    warnings = []
    rows = None
    tasks = None
    if ledger_stat is not None:
        try:
            rows = cache.read_jsonl(paths["ledger"])
        except (OSError, UnicodeDecodeError, DataError):
            rows = None
        if rows is None:
            warnings.append("ledger-unreadable")
    else:
        warnings.append("ledger-missing")
    if orca_stat is not None:
        try:
            state = cache.read_json(paths["orca"])
        except (OSError, UnicodeDecodeError, DataError):
            state = None
        tasks = len(state.get("tasks") or {}) if isinstance(state, dict) else None
        if tasks is None:
            warnings.append("orca-unreadable")
    else:
        warnings.append("orca-missing")

    ledger_rows = len(rows or [])
    orca_tasks = tasks or 0
    known = rows is not None and tasks is not None
    lagging = True
    behind = None
    if known:
        behind = max(orca_tasks - ledger_rows, 0)
        lagging = ledger_stat[0] < orca_stat[0] or orca_tasks > ledger_rows
        if lagging and behind > 0:
            warnings.append("ledger-stale:%d" % behind)
    # The measured lag is what `warnings` reports in both modes; `stale` is the
    # claim about the board, and on the db path the snapshot cannot make one.
    stale = False if db_mode else lagging
    if known:
        status = "fresh" if db_mode else ("stale" if lagging else "fresh")
    else:
        status = "unknown"
    return {
        "status": status,
        # What the board runs on, and what the snapshot is still good for.
        "mode": "history" if db_mode else "lifecycle",
        "usedFor": ["money", "history"] if db_mode else ["lifecycle"],
        "ledgerAt": source_stamp(ledger_stat),
        "orcaAt": source_stamp(orca_stat),
        "ledgerRows": ledger_rows,
        "orcaTasks": orca_tasks,
        "behind": behind,
        "stale": stale,
        "command": FRESHNESS_COMMAND if lagging else None,
        "warnings": warnings,
    }


def build_state(paths, cache=None, now=None):
    cache = cache or SourceCache()
    ledger, ledger_problems = load_ledger(cache, paths["ledger"])
    rules, rule_problems = load_rules(cache, paths["rules"])
    reviews, review_problems = load_reviews(cache, paths["reviews_dir"])
    evals, eval_problems = load_evals(cache, paths["evals"])
    overhead_rows, overhead_problems = load_overhead(cache, paths["overhead"])
    dispatches, dispatch_problems = load_dispatches(cache, paths["orca"])
    repos, repo_problems = load_orca_repos(cache, paths["orca"])
    spec_items, spec_problems = scan_specs(repos, cache=cache)
    pricing_path = paths.get("pricing") or os.path.join(paths["state_dir"], PRICING_FILE)
    pricing, pricing_problems = load_pricing(cache, pricing_path)
    # The provider's own spend, written by the sync wrapper every 15 minutes.
    # Read here so the warning lands on the board exactly once, next to the
    # file it is about, whether the block ends up built from the journal or
    # from the files.
    account_path = paths.get("account") or os.path.join(paths["state_dir"], ACCOUNT_FILE)
    account, account_problems = load_account(cache, account_path)
    warnings = ledger_problems + rule_problems + review_problems + eval_problems
    warnings += overhead_problems + dispatch_problems + pricing_problems
    warnings += repo_problems + spec_problems + account_problems

    # Requirement 2.1/2.2: the journal is the source of "what is happening
    # now"; the ledger file stays the money and history source and the fallback
    # when the journal is missing or empty. One read, `mode=ro`, never a write.
    db_path = paths.get("db") or os.path.join(paths["state_dir"], DB_FILE)
    orca_keys = load_orca_task_keys(cache, paths["orca"])
    journal = load_db_state(db_path, orca_keys,
                            file_rows={row.get("key"): row for row in ledger},
                            now=now)
    if journal.get("warning"):
        warnings.append(journal["warning"])
    db_rows_by_key = journal["rows"]
    # Every row carries a claim: the journal's for a task it knows, the empty
    # one otherwise. `source` says where the lifecycle came from, so the page
    # can never present a snapshot row as a live one by accident.
    rows = journal["rows"] if db_rows_by_key else [dict(row) for row in ledger]
    for row in rows:
        row["claim"] = journal["claims"].get(row.get("key")) or empty_claim()
        row.setdefault("source", "db" if db_rows_by_key else "files")
    sync = build_sync(journal["info"], db_rows_by_key, rows,
                      now=now,
                      history_from_files=journal.get("historyFromFiles"),
                      dispatches=journal.get("dispatches"))
    # The disk scan stays the source of `specsOnDisk` (it carries `path`,
    # `mtime` and the checkbox totals the journal does not have). Those same
    # scanned items are re-marked from `spec_items` when the journal knows the
    # task: a marker written at `start` beats a file mtime that the owner's
    # editor has not touched yet. An item the journal never saw keeps the file.
    summary_spec_items = apply_journal_markers(spec_items, journal["specItems"])

    overhead = build_overhead(overhead_rows, ledger, dispatches, pricing)
    summary = build_summary(rows, rules, reviews, evals, overhead, ledger_problems,
                            pricing=pricing, pricing_problems=pricing_problems,
                            overhead_rows=overhead_rows,
                            spec_items=summary_spec_items,
                            spec_problems=repo_problems + spec_problems,
                            now=now,
                            account=account)
    # Sits next to the numbers it qualifies: every figure below was computed from
    # the snapshot, and the block says whether that snapshot is still current -
    # and, on the db path, that it is no longer what the lifecycle runs on.
    summary["freshness"] = build_freshness(
        cache, paths, source="db" if db_rows_by_key else "files")
    summary["sync"] = sync
    summary["violations"] = add_stale_claims(summary["violations"], rows)
    summary["build"] = build_status(BASE_DIR)
    # The row keeps its measured rubles; the estimate arrives as a labelled
    # sibling joined by `key`, never folded into `costRub`.
    attach_credit_estimates(rows, (summary.get("credits") or {}).get("valuation"))
    return {
        "generatedAt": summary["generatedAt"],
        # The page can offer a run button only when the server was started
        # with --allow-run; the default stays read-only.
        "allowRun": bool(getattr(DashboardHandler, "allow_run", False)),
        "evalTasks": load_eval_tasks(os.path.dirname(EVAL_SCRIPT)),
        "orcaSpaces": load_orca_spaces(),
        "sources": {
            "ledger": paths["ledger"],
            "rules": paths["rules"],
            "reviews": paths["reviews_dir"],
            "evals": paths["evals"],
            "evalsPresent": os.path.exists(paths["evals"]),
            "overhead": paths["overhead"],
            "overheadPresent": os.path.exists(paths["overhead"]),
            "pricing": pricing_path,
            "pricingPresent": os.path.exists(pricing_path),
            "db": db_path,
            "dbPresent": bool(journal["info"].get("present")),
            "account": account_path,
            "accountPresent": account is not None,
        },
        "ledger": rows,
        "rules": rules,
        "reviews": reviews,
        "evals": evals,
        "overhead": overhead_rows,
        "summary": summary,
        "warnings": warnings,
    }


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "HarnessDashboard/" + VERSION
    cache = SourceCache()
    paths = {}
    started_at = None

    def log_message(self, fmt, *args):  # keep the console readable
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def _send(self, status, body, content_type):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            # The browser closed the tab, navigated, or a long run outlived the
            # request. That is a normal disconnect, not a server fault.
            self.close_connection = True

    def _json(self, status, payload):
        self._send(status, json.dumps(payload, ensure_ascii=False, default=str),
                   "application/json; charset=utf-8")

    def _read_static(self, name, root=None):
        path = os.path.join(root or BASE_DIR, name)
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as handle:
            return handle.read()

    allow_run = False

    def do_POST(self):
        """Run one eval from the page. The owner asked for this: the dashboard is
        the entry point for the harness, not a display case. Everything that can
        become argv is whitelisted - a mode, a validated task id, a boolean - so a
        request can never smuggle command text."""
        route = urlparse(self.path).path
        if route.startswith("/api/eval-job/") and route.endswith("/cancel"):
            job_id = route.split("/")[3]
            job = EVAL_JOBS.cancel(job_id)
            if job is None:
                self._json(404, {"error": "no such job"})
            else:
                self._json(202, {"jobId": job_id, "cancelling": True})
            return
        if route not in ("/api/eval-run", "/api/eval-control"):
            self._json(404, {"error": "not found: %s" % route})
            return
        if not self.allow_run:
            self._json(403, {"error": "runs are disabled; start serve.py without --no-run"})
            return
        if not os.path.isfile(EVAL_SCRIPT):
            self._json(500, {"error": "eval script not found: %s" % EVAL_SCRIPT})
            return

        payload = {}
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._json(400, {"error": "body is not JSON"})
                return
        mode = payload.get("mode") or ("control" if route == "/api/eval-control" else "")
        task = str(payload.get("task") or "")
        record = payload.get("record") is True

        try:
            argv, timeout, writes = eval_argv(mode, task, record)
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return

        record = EVAL_JOBS.start(argv, timeout, {"mode": mode, "task": task, "writes": writes})
        self._json(202, {
            "jobId": record["id"],
            "argv": record["argv"],
            "mode": mode,
            "task": task or None,
            "writes": writes,
        })

    def do_GET(self):
        route = urlparse(self.path).path
        try:
            if route.startswith("/api/eval-job/"):
                job = EVAL_JOBS.get(route.rsplit("/", 1)[-1])
                if job is None:
                    self._json(404, {"error": "no such job"})
                else:
                    self._json(200, {k: v for k, v in job.items() if k != "process"})
                return
            if route == "/api/state":
                self._json(200, build_state(self.paths, self.cache))
                return
            if route == "/health":
                ledger, problems = load_ledger(self.cache, self.paths["ledger"])
                self._json(200, {
                    "ok": True,
                    "rows": len(ledger),
                    "warnings": len(problems),
                    "uptimeSec": round(
                        (dt.datetime.now(dt.timezone.utc) - self.started_at).total_seconds(), 1),
                })
                return
            if route in ("/", "/index.html"):
                body = self._read_static("index.html")
                if body is None:
                    self._json(500, {"error": "index.html is missing next to serve.py"})
                    return
                self._send(200, body, "text/html; charset=utf-8")
                return
            if route in STATIC_FILES:
                name, content_type = STATIC_FILES[route]
                if route == "/app.js" and build_status(BASE_DIR)["status"] == "missing":
                    # The page told the owner to run the build; the bundle
                    # itself answers with the same command instead of a 404.
                    self._send(503, BUILD_MISSING_BODY, "text/plain; charset=utf-8")
                    return
                body = self._read_static(name)
                if body is None:
                    self._json(404, {"error": "not found: %s" % route})
                    return
                self._send(200, body, content_type)
                return
            self._json(404, {"error": "not found: %s" % route,
                             "routes": ["/", "/api/state", "/health", "/styles.css", "/app.js",
                                        "/app.js.map", "/README.md"]})
        except DataError as exc:
            self._json(500, {"error": str(exc), "kind": "data"})
        except Exception as exc:  # noqa: BLE001 - never kill the server on one request
            self._json(500, {"error": "%s: %s" % (type(exc).__name__, exc)})


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# --------------------------------------------------------------------------- #
# selftest / cli
# --------------------------------------------------------------------------- #

def selftest_pricing(paths):
    """Fixture checks for the credit valuation, one line per property.

    The fixtures are the owner test of this contract: a valid file with three
    packages on one day and two FX dates, a broken file that must be refused
    naming its field, and synthetic credit rows that prove the rate and the FX
    rate are chosen independently. The live price file only has to be readable:
    absent is the documented empty state, invalid is a failure.
    """
    cache = SourceCache()
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-15s %-10s %s" % ("[ok]  " if ok else "[fail]", "credits-pricing", name,
                                     text))

    live_path = paths.get("pricing")
    live, live_problems = load_pricing(cache, live_path) if live_path \
        else (None, [])
    live_invalid = any(str(code).startswith(PRICING_INVALID) for code in live_problems or ())
    if live:
        report(True, "live", "%d tier(s), %d fx rate(s) from %s" % (
            len(live["tiers"]), len(live["fx"]), live_path))
    elif live_invalid:
        report(False, "live", "the live price file is invalid: %s (%s)" % (
            (live_problems or ["?"])[0], live_path))
    else:
        report(True, "live", "not found - empty state allowed, valuationStatus=missing (%s)"
               % live_path)

    sample_path = os.path.join(PRICING_FIXTURES, PRICING_SAMPLE)
    sample, sample_problems = load_pricing(cache, sample_path)
    if sample is None:
        report(False, "sample", "fixture unusable: %s (%s)" % (
            (sample_problems or ["?"])[0], sample_path))
        print("SELFTEST-CREDITS-PRICING failed: the sample fixture is unreadable",
              file=sys.stderr)
        return failures
    tier_days = sorted({tier["validFrom"] for tier in sample["tiers"]})
    fx_days = sorted({entry["validFrom"] for entry in sample["fx"]})
    report(len(sample["tiers"]) == 3 and len(tier_days) == 1 and len(fx_days) == 2,
           "sample", "%d tier(s) on %s, %d fx rate(s) %s" % (
               len(sample["tiers"]), ", ".join(tier_days), len(fx_days),
               " -> ".join(fx_days)))

    # Synthetic credit rows: before the first period, between the FX dates, after
    # the later FX date, after a tier appended below, and one without a date.
    rows = [
        {"source": "synthetic/before-period", "date": "2026-09-20", "credits": 100.0},
        {"source": "synthetic/between-fx", "date": "2026-10-05", "credits": 1000.0},
        {"source": "synthetic/after-fx", "date": "2026-10-20", "credits": 500.0},
        {"source": "synthetic/november", "date": "2026-11-05", "credits": 400.0},
        {"source": "synthetic/no-date", "date": None, "credits": 100.0},
    ]
    valuation = build_valuation(rows, sample)
    first_tier = min(sample["tiers"], key=lambda item: item["id"])
    later_fx = max(sample["fx"], key=lambda entry: entry["validFrom"])

    # Property 2: the tier comes from the older period, the FX rate from the
    # newer one - one date would decide both if the selection were not separate.
    rate, ref = rate_at(sample, "2026-10-20")
    expected_ref = "tier:%s@%s/fx@%s" % (
        first_tier["id"], first_tier["validFrom"], later_fx["validFrom"])
    expected_rate = first_tier["usdPerCredit"] * later_fx["rubPerUsd"]
    report(first_tier["validFrom"] != later_fx["validFrom"]
           and ref == expected_ref and rate is not None
           and abs(rate - expected_rate) < 1e-12
           and any(item["rateRef"] == expected_ref for item in valuation["rateRefs"]),
           "select", "2026-10-20 -> %s at %.4f RUB/credit (tier dated %s, fx dated %s)" % (
               ref, rate or 0.0, first_tier["validFrom"], later_fx["validFrom"]))

    reasons = {item["source"]: item["unpricedReason"] for item in valuation["unpriced"]}
    report(reasons.get("synthetic/before-period") == "no-pricing-period"
           and reasons.get("synthetic/no-date") == "no-date"
           and len(valuation["unpriced"]) == 2
           and "synthetic/after-fx" not in reasons,
           "unpriced", "before the first period -> no-pricing-period, no date -> no-date; "
           "%.2f credit(s) stay out of the estimate" % valuation["unpricedCredits"])

    priced_rows = [row for row in rows if row["date"] and rate_at(sample, row["date"])[0]]
    want_credits = round4(sum(row["credits"] for row in rows))
    want_estimated = round4(sum(row["credits"] for row in priced_rows))
    want_rub = round2(sum(row["credits"] * rate_at(sample, row["date"])[0]
                          for row in priced_rows))
    empty = build_valuation([], sample)
    report(valuation["credits"] == want_credits
           and valuation["estimatedCredits"] == want_estimated
           and valuation["estimatedRows"] == len(priced_rows)
           and valuation["rows"] == len(rows)
           and valuation["estimatedRub"] == want_rub
           and valuation["coveragePct"] == round2(100.0 * want_estimated / want_credits)
           and valuation["unpricedCredits"] == round4(want_credits - want_estimated)
           and empty["estimatedRub"] is None and empty["coveragePct"] is None,
           "coverage", "%s of %s credit(s) priced (%.2f%%), %.2f RUB over %d of %d row(s); "
           "nothing priced -> estimatedRub null, coveragePct null" % (
               valuation["estimatedCredits"], valuation["credits"],
               valuation["coveragePct"], valuation["estimatedRub"],
               valuation["estimatedRows"], valuation["rows"]))

    # Property 4: the estimate is labelled everywhere it appears, and the block
    # has exactly the documented keys - no `costRub` alias, no stray field.
    rate_ref_keys = {"rateRef", "credits", "rub", "estimateConfidence",
                     "usdPerCredit", "rubPerUsd", "tierValidFrom", "fxValidFrom"}
    expected_keys = {"estimatedRub", "credits", "estimatedCredits", "estimatedRows", "rows",
                     "coveragePct", "rateRefs", "rowEstimates", "unpricedCredits", "unpriced",
                     "estimateConfidence", "periodStart", "periodEnd", "warnings"}
    refs_ok = all(entry["estimateConfidence"] == "estimate"
                  and set(entry) == rate_ref_keys
                  for entry in valuation["rateRefs"])
    unpriced_ok = all(set(item) == {"date", "source", "credits", "unpricedReason"}
                      for item in valuation["unpriced"])
    report(set(valuation) == expected_keys
           and valuation["estimateConfidence"] == "estimate"
           and refs_ok and unpriced_ok
           and valuation["periodStart"] == "2026-09-20"
           and valuation["periodEnd"] == "2026-11-05",
           "contract", "%d keys, every rateRef and the block are 'estimate', period %s..%s" % (
               len(valuation), valuation["periodStart"], valuation["periodEnd"]))

    # Property 6: the per-row estimate is the aggregate cut into ledger rows -
    # the same rate_at, the same UTC day, and a sum that cannot drift beyond one
    # rounding step per row.
    row_keys = {"key", "date", "credits", "rub", "rateRef", "estimateConfidence",
                "reason"}
    by_key = {item["key"]: item for item in valuation["rowEstimates"]}
    estimate_count = len(valuation["rowEstimates"])
    summed = round2(sum(item["rub"] for item in valuation["rowEstimates"]
                        if item["rub"] is not None))
    drift = abs(summed - (valuation["estimatedRub"] or 0.0))
    between_rate = rate_at(sample, "2026-10-05")[0]
    after_rate = rate_at(sample, "2026-10-20")[0]
    report(set(by_key) == {row["source"] for row in rows}
           and estimate_count == len(rows)
           and all(set(item) == row_keys and item["estimateConfidence"] == "estimate"
                   for item in valuation["rowEstimates"])
           and by_key["synthetic/between-fx"]["rub"] == round2(1000.0 * between_rate)
           and by_key["synthetic/after-fx"]["rub"] == round2(500.0 * after_rate)
           and by_key["synthetic/after-fx"]["rateRef"] == expected_ref
           and by_key["synthetic/before-period"]["reason"] == "no-pricing-period"
           and by_key["synthetic/before-period"]["rub"] is None
           and by_key["synthetic/no-date"]["reason"] == "no-date"
           and by_key["synthetic/no-date"]["rub"] is None
           and drift <= 0.005 * estimate_count,
           "per-row", "%d row estimate(s) sum to %s RUB against estimatedRub %s RUB "
           "(drift %.4f <= %.4f); before-period -> no-pricing-period, no date -> "
           "no-date, both null" % (
               estimate_count, summed, valuation["estimatedRub"], drift,
               0.005 * estimate_count))

    # Property 7: the join onto `/api/state` is by `key`, the last duplicate row
    # wins, and a creditless row says `no-credits` instead of a fake zero.
    join_ledger = [
        {"key": "fixture/t1", "costRub": 5.0, "credits": 4.0,
         "createdAt": "2026-11-17T10:00:00Z"},
        {"key": "fixture/t2", "costRub": 1.0, "credits": None, "createdAt": None},
        {"key": "fixture/t1", "costRub": 5.0, "credits": 6.0,
         "createdAt": "2026-11-17T11:00:00Z"},
    ]
    joined_valuation = build_valuation(credit_rows(join_ledger, []), sample)
    joined_rows = attach_credit_estimates([dict(row) for row in join_ledger],
                                          joined_valuation)
    winner = {item["key"]: item for item in joined_valuation["rowEstimates"]}["fixture/t1"]
    estimate_keys = {"rub", "rateRef", "estimateConfidence", "reason"}
    report(len(joined_valuation["rowEstimates"]) == 2
           and all(set(row["creditsEstimate"]) == estimate_keys for row in joined_rows)
           and joined_rows[0]["creditsEstimate"]["rub"] == round2(6.0 * after_rate)
           and joined_rows[2]["creditsEstimate"] == joined_rows[0]["creditsEstimate"]
           and joined_rows[0]["creditsEstimate"] == {
               "rub": winner["rub"], "rateRef": winner["rateRef"],
               "estimateConfidence": "estimate", "reason": None}
           and joined_rows[1]["creditsEstimate"]["reason"] == "no-credits"
           and joined_rows[1]["creditsEstimate"]["rub"] is None
           and [row["costRub"] for row in joined_rows] == [5.0, 1.0, 5.0],
           "row-join", "ledger rows carry {rub, rateRef, estimateConfidence, reason}; "
           "duplicate key keeps the last row (%s RUB), creditless row -> no-credits, "
           "costRub untouched" % joined_rows[0]["creditsEstimate"]["rub"])

    # Property 5: the tooltip numbers come from the very entries the rubles were
    # computed from, never from the text of `rateRef`. Expected groups are rebuilt
    # from the selections, then compared field by field.
    expected_groups = {}
    for row in rows:
        if not row["date"]:
            continue
        tier, fx_entry = rate_selection(sample, row["date"])
        if tier is None:
            continue
        expected_groups.setdefault(rate_ref(tier, fx_entry), {
            "usdPerCredit": tier["usdPerCredit"], "rubPerUsd": fx_entry["rubPerUsd"],
            "tierValidFrom": tier["validFrom"], "fxValidFrom": fx_entry["validFrom"]})
    numbers_ok = bool(expected_groups) and \
        set(expected_groups) == {entry["rateRef"] for entry in valuation["rateRefs"]} and \
        all(entry[name] == expected_groups[entry["rateRef"]][name]
            for entry in valuation["rateRefs"]
            for name in ("usdPerCredit", "rubPerUsd", "tierValidFrom", "fxValidFrom"))
    report(numbers_ok, "rates", "%d rate group(s) carry the tier price and the FX rate "
           "they were priced with, not a reading of rateRef" % len(valuation["rateRefs"]))
    for entry in valuation["rateRefs"]:
        print("       %s: usdPerCredit=%g, rubPerUsd=%g, tierValidFrom=%s, "
              "fxValidFrom=%s -> %g RUB/credit" % (
                  entry["rateRef"], entry["usdPerCredit"], entry["rubPerUsd"],
                  entry["tierValidFrom"], entry["fxValidFrom"],
                  entry["usdPerCredit"] * entry["rubPerUsd"]))

    # Property 2, the other half: a later tier moves only rows at or after it.
    grown_raw = json.loads(json.dumps(cache.read_json(sample_path)))
    grown_raw["tiers"].append({"id": "sub-20000", "credits": 20000, "usd": 380,
                               "validFrom": "2026-11-01"})
    grown, grown_problems = _validate_pricing(grown_raw)
    if grown is None:
        report(False, "append", "the grown price file was refused: %s"
               % (grown_problems or ["?"])[0])
        grown = sample

    def per_row(pricing):
        out = {}
        for row in rows:
            if not row["date"]:
                continue
            row_rate, row_ref = rate_at(pricing, row["date"])
            out[row["source"]] = [row_ref, None if row_rate is None
                                  else round2(row_rate * row["credits"])]
        return out

    before, after = per_row(sample), per_row(grown)
    untouched = all(before[key] == after[key] for key in before
                    if key != "synthetic/november")
    moved = after["synthetic/november"] != before["synthetic/november"] and \
        after["synthetic/november"][0] == "tier:sub-20000@2026-11-01/fx@%s" % later_fx["validFrom"]
    grown_valuation = build_valuation(rows, grown)
    report(untouched and moved
           and grown_valuation["estimatedRub"] == round2(
               valuation["estimatedRub"] - before["synthetic/november"][1]
               + after["synthetic/november"][1]),
           "append", "tier 2026-11-01 appended: earlier rows unchanged (%s stays %s RUB), "
           "2026-11-05 %s %s RUB -> %s %s RUB, total %s -> %s RUB" % (
               before["synthetic/after-fx"][0], before["synthetic/after-fx"][1],
               before["synthetic/november"][0], before["synthetic/november"][1],
               after["synthetic/november"][0], after["synthetic/november"][1],
               valuation["estimatedRub"], grown_valuation["estimatedRub"]))

    broken_path = os.path.join(PRICING_FIXTURES, PRICING_BROKEN)
    broken, broken_problems = load_pricing(cache, broken_path)
    expected_code = PRICING_INVALID + PRICING_INVALID_FIELD
    report(broken is None and broken_problems == [expected_code], "invalid",
           "expected refusal: %s from %s" % (
               (broken_problems or ["no code"])[0], os.path.basename(broken_path)))

    # Property 1: the price file may not move a single measured ruble. It does
    # add fields of its own now (Requirement 9), so the comparison is over the
    # measured keys: everything else must be byte-identical.
    overhead_path = os.path.join(BASE_DIR, "tests", "fixtures", "overhead",
                                 "overhead.sample.jsonl")
    overhead_rows = []
    if os.path.exists(overhead_path):
        overhead_rows, _ = load_overhead(cache, overhead_path)
    overhead = build_overhead(overhead_rows, [], [])
    ledger = [
        {"key": "fixture/t1", "repo": "fixture", "task": "t1", "outcome": "merged",
         "costReported": 1, "costRub": 5.0, "costWorkRub": 3.0, "credits": 4.0,
         "costGateRoutineRub": 1.0, "costGateDeepRub": 1.0,
         "createdAt": "2026-11-17T10:00:00Z"},
        {"key": "fixture/t2", "repo": "fixture", "task": "t2", "outcome": "merged",
         "costReported": 1, "costRub": 2.5, "costWorkRub": 2.5, "credits": 1.5,
         "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0,
         "createdAt": "2026-11-17T12:00:00Z"},
    ]
    without = build_summary(ledger, [], [], [], overhead, [])
    priced = build_summary(ledger, [], [], [], overhead, [],
                           pricing=sample, overhead_rows=overhead_rows)
    measured_unchanged = all(
        without["cost"].get(name) == priced["cost"].get(name)
        for name in without["cost"]
        if name not in CREDIT_COST_FIELDS)
    report(measured_unchanged
           and without["overhead"]["totalRub"] == priced["overhead"]["totalRub"]
           and "estimatedRub" not in priced["cost"]
           and without["credits"]["valuationStatus"] == "missing"
           and priced["credits"]["valuationStatus"] == "ok"
           and priced["credits"]["valuation"] is not None
           and without["cost"]["creditsRub"] is None
           and without["cost"]["totalWithCreditsRub"] == without["cost"]["totalRub"]
           and priced["cost"]["creditsRub"] is not None
           and priced["cost"]["totalWithCreditsRub"] > priced["cost"]["totalRub"],
           "property-1", "cost %s RUB and overhead %s RUB identical with and without a price "
           "file; valuationStatus missing -> ok, estimatedRub stays outside cost; "
           "creditsRub %s -> %s RUB, totalWithCreditsRub %s -> %s RUB" % (
               priced["cost"]["totalRub"], priced["overhead"]["totalRub"],
               without["cost"]["creditsRub"], priced["cost"]["creditsRub"],
               without["cost"]["totalWithCreditsRub"], priced["cost"]["totalWithCreditsRub"]))

    # The aggregate is ledger + overhead, while `rowEstimates` is the ledger half
    # only: summing it lands on the ledger part, never on the total, so an
    # overhead session can never be counted twice nor lost.
    valuation_rows = priced["credits"]["valuation"]
    split = credit_rows(ledger, overhead_rows)
    ledger_part = round2(sum(row["credits"] * (rate_at(sample, row["date"])[0] or 0.0)
                             for row in split if row["ledger"] and row["date"]))
    row_sum = round2(sum(item["rub"] for item in valuation_rows["rowEstimates"]
                         if item["rub"] is not None))
    overhead_part = round2((valuation_rows["estimatedRub"] or 0.0) - ledger_part)
    report({item["key"] for item in valuation_rows["rowEstimates"]}
           == {row["key"] for row in ledger}
           and len(valuation_rows["rowEstimates"]) == len(ledger)
           and abs(row_sum - ledger_part) <= 0.005 * len(valuation_rows["rowEstimates"])
           and overhead_part > 0
           and round2(ledger_part + overhead_part) == valuation_rows["estimatedRub"],
           "overhead-split", "rowEstimates sums to %s RUB (ledger part), aggregate %s RUB "
           "adds %s RUB of kind=kiro overhead rows that are not duplicated" % (
               row_sum, valuation_rows["estimatedRub"], overhead_part))

    failures += selftest_credit_totals(sample, ledger, overhead_rows)

    if failures:
        print("SELFTEST-CREDITS-PRICING failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures


def selftest_credit_totals(pricing, ledger, overhead_rows):
    """Requirement 9 on a fixture: credits in every total, and nowhere else.

    The fixture is chosen so that every branch is exercised on purpose: one repo
    with a priced task row, a creditless task and an overhead `kind=kiro` row, one
    repo with only an overhead row, and a spec priced from its own task rows only.
    The rates are the sample file's, on the row's own date, so the expected
    numbers are computed here from `rate_at` instead of pasted.
    """
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-15s %-10s %s" % ("[ok]  " if ok else "[fail]", "credits-total", name, text))

    ledger = [
        {"key": "credit/t1", "repo": "credit-repo", "task": "t1", "spec": "credit-spec",
         "outcome": "merged", "costReported": 1, "costRub": 10.0, "costWorkRub": 8.0,
         "costGateRoutineRub": 2.0, "costGateDeepRub": 0.0, "credits": 100.0,
         "creditsWork": 60.0, "creditsGate": 40.0, "createdAt": "2026-10-20T10:00:00Z"},
        # No credits at all: the project keeps a credit line from its task row,
        # this row must simply add nothing to it.
        {"key": "credit/t2", "repo": "credit-repo", "task": "t2", "spec": "credit-spec",
         "outcome": "merged", "costReported": 1, "costRub": 2.0, "costWorkRub": 2.0,
         "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0,
         "createdAt": "2026-10-20T12:00:00Z"},
    ]
    kiro_rows = [
        {"key": "kiro:credit-overhead", "kind": "kiro", "at": "2026-10-20",
         "repo": "credit-repo", "credits": 50.0},
        # Overhead outside any task: the repo exists only because of it, so its
        # `costRub` is null and the total must still be the measured parts.
        {"key": "kiro:overhead-only", "kind": "kiro", "at": "2026-10-20",
         "repo": "kiro-only", "credits": 25.0},
    ]
    overhead_priced = build_overhead(kiro_rows, [], [], pricing)
    task_rate = rate_at(pricing, "2026-10-20")[0]
    want_task = round4(100.0 * task_rate)
    want_overhead = round4(50.0 * task_rate)
    summary = build_summary(ledger, [], [], [], overhead_priced, [],
                            pricing=pricing, overhead_rows=kiro_rows)
    projects = {item["repo"]: item for item in summary["projects"]}
    specs = {item["name"]: item for item in summary["specs"]}
    per_repo = {item["repo"]: item for item in summary["overhead"]["perRepo"]}
    task_project = projects.get("credit-repo") or {}
    only_project = projects.get("kiro-only") or {}
    spec = specs.get("credit-spec") or {}

    report(task_project.get("creditsRub") == round4(want_task + want_overhead)
           and task_project.get("creditParts", {}).get("tasks") == want_task
           and task_project.get("creditParts", {}).get("overhead") == want_overhead
           and task_project.get("totalRub") == round4(10.0 + 2.0 + want_task + want_overhead)
           and task_project.get("costRub") == 12.0
           and task_project.get("perMergedRub") == round4(task_project["totalRub"] / 2),
           "project", "credit-repo: costRub 12.0 + overheadRub null + creditsRub %s = %s RUB "
           "over 2 merged row(s) -> %s RUB each" % (
               task_project.get("creditsRub"), task_project.get("totalRub"),
               task_project.get("perMergedRub")))

    report(only_project.get("costRub") is None
           and only_project.get("overheadRub") is None
           and only_project.get("creditsRub") == round4(25.0 * task_rate)
           and only_project.get("totalRub") == round4(25.0 * task_rate)
           and only_project.get("perMergedRub") is None,
           "overhead-only", "kiro-only: no task and no rubles measured, creditsRub and totalRub "
           "carry the credit estimate alone (%s RUB), perMergedRub null" % (
               only_project.get("totalRub"),))

    report(spec.get("creditsRub") == want_task
           and spec.get("totalRub") == round4(12.0 + want_task)
           and spec.get("perMergedRub") == round4(spec["totalRub"] / 2),
           "spec", "credit-spec: costRub 12.0 + creditsRub %s = %s RUB - the task half only, "
           "no overhead" % (spec.get("creditsRub"), spec.get("totalRub")))

    cost = summary["cost"]
    report(cost["creditsRub"] == round4(want_task + want_overhead + 25.0 * task_rate)
           and cost["creditsTasksRub"] == want_task
           and cost["creditsOverheadRub"] == round4(want_overhead + 25.0 * task_rate)
           and cost["totalRub"] == 12.0
           and cost["totalWithCreditsRub"] == round4(12.0 + cost["creditsRub"])
           and cost["perMergedWithCreditsRub"] == round4(cost["totalWithCreditsRub"] / 2),
           "cost", "totalRub stays 12.0; creditsRub %s = tasks %s + overhead %s; "
           "totalWithCreditsRub %s RUB" % (
               cost["creditsRub"], cost["creditsTasksRub"], cost["creditsOverheadRub"],
               cost["totalWithCreditsRub"]))

    report(per_repo.get("credit-repo", {}).get("creditsRub") == want_overhead
           and per_repo.get("kiro-only", {}).get("creditsRub") == round4(25.0 * task_rate),
           "per-repo", "overhead.perRepo[] carries the Kiro estimate per repo: %s / %s RUB" % (
               per_repo.get("credit-repo", {}).get("creditsRub"),
               per_repo.get("kiro-only", {}).get("creditsRub")))

    # Requirement 9.7: a broken price file nulls every credit part and leaves the
    # totals at the measured sum, never at a partial estimate.
    broken = build_summary(ledger, [], [], [], overhead_priced, [],
                           pricing=None, pricing_problems=[PRICING_INVALID + "fx"],
                           overhead_rows=kiro_rows)
    broken_projects = {item["repo"]: item for item in broken["projects"]}
    broken_specs = {item["name"]: item for item in broken["specs"]}
    broken_cost = broken["cost"]
    report(broken["credits"]["valuationStatus"] == "invalid"
           and all(item.get("creditsRub") is None for item in broken["projects"])
           and all(item.get("creditsRub") is None for item in broken["specs"])
           and all(item.get("creditsRub") is None for item in broken["overhead"]["perRepo"])
           and broken_cost["creditsRub"] is None
           and broken_cost["totalWithCreditsRub"] == broken_cost["totalRub"] == 12.0
           and broken_cost["perMergedWithCreditsRub"] is None
           and broken_projects["credit-repo"]["totalRub"] == 12.0
           and broken_projects["kiro-only"]["totalRub"] is None
           and broken_specs["credit-spec"]["totalRub"] == 12.0,
           "no-valuation", "valuationStatus=invalid -> every creditsRub null, totals are the "
           "measured sum (12.0 RUB), an overhead-only repo totals null")

    # Requirement 9.4: with credits present the total is the sum of the known
    # parts, to a kopeck - the property the live payload is checked against too.
    known = [item for item in summary["projects"]
             if item.get("creditsRub") is not None]
    sums_ok = all(abs(item["totalRub"] - sum(
        part for part in (item.get("costRub"), item.get("overheadRub"), item.get("creditsRub"))
        if part is not None)) <= 0.01 for item in known)
    report(bool(known) and sums_ok,
           "total-sum", "%d project(s) with credits: totalRub == costRub + overheadRub + "
           "creditsRub within 0.01" % len(known))

    if failures:
        print("SELFTEST-CREDITS-TOTAL failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures


def selftest_specs():
    """Fixture checks for the disk source, one line per correctness property.

    The fixtures are the owner test of this contract: `with-tasks` exercises the
    counting rules (three closed, one in progress, three open with two optional,
    a nested bullet, an upper-case marker and a plain bullet that are not tasks),
    `empty` must give zeros without a warning, `broken` must give zeros WITH a
    warning instead of an exception. No fixture carries `Mode:` on purpose, so
    the mode of every entry must be null.
    """
    cache = SourceCache()
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-13s %-9s %s" % ("[ok]  " if ok else "[fail]", "specs-on-disk", name, text))

    fixture_root = os.path.dirname(SPEC_FIXTURES)
    fixture_dir = os.path.basename(SPEC_FIXTURES)
    fixture_repos = [("fixture", fixture_root)]
    items, warnings = scan_specs(fixture_repos, spec_dirs=(fixture_dir,), cache=cache)
    block = build_specs_on_disk(items, [], warnings)

    expected_dirs = len([
        name for name in os.listdir(SPEC_FIXTURES)
        if os.path.isfile(os.path.join(SPEC_FIXTURES, name, "tasks.md"))
    ]) if os.path.isdir(SPEC_FIXTURES) else 0
    unreadable = [code for code in block["warnings"] if str(code).startswith("spec-unreadable:")]
    report(expected_dirs > 0 and len(block["items"]) == expected_dirs and len(unreadable) == 1,
           "fixture", "%d entr(ies) from %d dir(s), %d undispatched; warning: %s" % (
               block["count"], expected_dirs, block["undispatched"],
               unreadable[0] if unreadable else "none"))

    # Property 2: the counters close. The closing total is what the UI prints as
    # `done/total`, so a broken sum is a lie on the board, not a cosmetic bug.
    by_name = {item["spec"]: item for item in block["items"]}
    summed = all(
        item["open"] + item["inProgress"] + item["done"] == item["total"]
        and item["optional"] <= item["total"] for item in block["items"])
    with_tasks = by_name.get("with-tasks") or {}
    empty = by_name.get("empty") or {}
    report(summed and with_tasks.get("total") == 7 and with_tasks.get("open") == 3
           and with_tasks.get("inProgress") == 1 and with_tasks.get("done") == 3
           and with_tasks.get("optional") == 2
           and all(empty.get(key) == 0 for key in
                   ("total", "open", "inProgress", "done", "optional"))
           and all(item["mode"] is None for item in block["items"]),
           "counters", "with-tasks %d/%d done (%d open, %d in progress, %d optional); "
           "empty all zeros; open+inProgress+done == total everywhere; mode null" % (
               with_tasks.get("done", -1), with_tasks.get("total", -1),
               with_tasks.get("open", -1), with_tasks.get("inProgress", -1),
               with_tasks.get("optional", -1)))

    # Property 3: undispatched is exactly "the ledger has no row for this spec in
    # this repository". The ledger stores a path, the scan a bare name: the pair
    # goes through `spec_join_name` and the repository is part of the key.
    ledger = [{"spec": "E:\\fixtures\\specs\\with-tasks\\tasks.md", "repo": " Fixture "}]
    joined = build_specs_on_disk(items, ledger, warnings)
    joined_by_name = {item["spec"]: item for item in joined["items"]}
    mismatched = [item["spec"] for item in joined["items"]
                  if item["dispatched"] != (item["ledgerRows"] > 0)]
    report(block["undispatched"] == len(block["items"])
           and joined_by_name["with-tasks"]["dispatched"] is True
           and joined_by_name["with-tasks"]["ledgerRows"] == 1
           and joined["undispatched"] == block["undispatched"] - 1
           and not mismatched,
           "dispatched", "%d of %d undispatched without a ledger; one ledger row "
           "flips with-tasks to dispatched (%d left)" % (
               block["undispatched"], block["count"], joined["undispatched"]))

    # The join is repo-scoped: two disks items with the same name in different
    # repositories, one ledger row for one of them. The other keeps
    # `dispatched: false` and `ledgerRows: 0` - its counters, not its twin's.
    same_name = [dict(with_tasks, repo="repo-a"), dict(with_tasks, repo="repo-b")]
    scoped = build_specs_on_disk(
        same_name, [{"spec": ".opencode/specs/with-tasks/tasks.md", "repo": "REPO-A"}])
    by_repo = {item["repo"]: item for item in scoped["items"]}
    report(by_repo["repo-a"]["dispatched"] is True
           and by_repo["repo-a"]["ledgerRows"] == 1
           and by_repo["repo-b"]["dispatched"] is False
           and by_repo["repo-b"]["ledgerRows"] == 0
           and scoped["undispatched"] == 1,
           "repo-scoped", "one ledger row for repo-a -> repo-a dispatched (%d row), "
           "repo-b %s with %d row(s)" % (
               by_repo["repo-a"]["ledgerRows"],
               by_repo["repo-b"]["dispatched"], by_repo["repo-b"]["ledgerRows"]))

    # A shared spec name is not a warning: two repositories may name their specs
    # alike, and every join is repo-scoped, so both entries stay on the board
    # with no `spec-name-collision` noise.
    twin_items, twin_warnings = scan_specs(
        [("fixture", fixture_root), ("fixture-twin", fixture_root)],
        spec_dirs=(fixture_dir,), cache=cache)
    collisions = [code for code in twin_warnings if str(code).startswith("spec-name-collision:")]
    twin_repos = {item["repo"] for item in twin_items}
    report(len(twin_items) == 2 * block["count"] and len(twin_repos) == 2 and not collisions,
           "no-collision", "%d entr(ies) for %d repos, no name-collision warning: %s" % (
               len(twin_items), len(twin_repos), ", ".join(twin_warnings) or "none"))

    # Fold-in units: the journal holds top-level rows AND sub-item rows for one
    # spec. The scan counts top-level checkboxes only (`total` 7, 3 done), and
    # the sub-items must not raise `done` past it - `done <= total` is the whole
    # point. A sub-item-only spec leaves the entry untouched, and a journal row
    # of one repository never marks the same-named spec of another.
    journal_rows = [{"repo": "fixture", "spec": "with-tasks", "num": num, "marker": mark}
                    for num, mark in (("1", "x"), ("2", "x"), ("3", "x"), ("4", "~"),
                                      ("5", " "), ("6", " "), ("7", " "),
                                      ("1.1", "x"), ("2.3", "x"), ("2.4", "x"))]
    marked = {item["spec"]: item for item in apply_journal_markers(items, journal_rows)}
    subs_only = [dict(empty, repo="fixture", spec="empty", done=0, inProgress=0, total=0)]
    subs_marked = apply_journal_markers(
        subs_only, [{"repo": "fixture", "spec": "empty", "num": "1.1", "marker": "x"}])
    # The same fold-in on two repos: the file has no markers at all, so the one
    # journal row must raise `done` in its own repo and leave the twin at zero.
    twins = apply_journal_markers(
        [dict(empty, repo="twin-a", spec="with-tasks", total=7),
         dict(empty, repo="twin-b", spec="with-tasks", total=7)],
        [{"repo": " TWIN-A ", "spec": "with-tasks", "num": "1", "marker": "x"}])
    twin_done = {item["repo"]: item["done"] for item in twins}
    report(marked["with-tasks"]["done"] == 3
           and marked["with-tasks"]["total"] == 7
           and marked["with-tasks"]["inProgress"] == 1
           and marked["with-tasks"]["done"] <= marked["with-tasks"]["total"]
           and subs_marked[0]["done"] == 0 and subs_marked[0]["inProgress"] == 0
           and twin_done == {"twin-a": 1, "twin-b": 0},
           "sub-items", "7 top-level rows (3 x, 1 ~) + 3 sub-item x rows -> %d of %d "
           "(total unchanged); a sub-item-only spec stays done 0; a repo's marker "
           "moves its own twin only (%s)" % (
               marked["with-tasks"]["done"], marked["with-tasks"]["total"],
               ", ".join("%s=%d" % pair for pair in sorted(twin_done.items()))))

    # Property 4: a broken plan is data about a plan, never an exception, and the
    # scanner is read-only: the bytes below are not UTF-8 at all.
    broken = by_name.get("broken") or {}
    broken_path = os.path.join(SPEC_FIXTURES, "broken", "tasks.md")
    report(broken.get("total") == 0 and broken.get("done") == 0
           and ("spec-unreadable:%s" % broken_path) in block["warnings"],
           "read-only", "broken tasks.md -> entry with zeros + %s, no exception" % (
               unreadable[0] if unreadable else "no warning"))

    # Error handling: 30 days without a dispatch is stale, and a dispatch clears it.
    aged = build_specs_on_disk([dict(empty, mtime="2020-01-01T00:00:00Z")], [])
    aged_dispatched = build_specs_on_disk([dict(with_tasks, mtime="2020-01-01T00:00:00Z")], ledger)
    report(aged["stale"] == 1 and aged["items"][0]["stale"] is True
           and aged_dispatched["stale"] == 0,
           "stale", "mtime 2020-01-01 without a dispatch -> stale; with one -> not stale")

    if failures:
        print("SELFTEST-SPECS-ON-DISK failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures


def selftest_freshness():
    """Property checks for `summary.freshness`, one line per situation.

    No fixture directory: the block only compares two mtimes and two counts, so
    each case is two tiny files in a throwaway state dir. The cases are the ones
    the owner hit - a rebuilt snapshot is fresh, one task more in Orca is already
    stale, and a missing snapshot is `unknown` rather than a quiet `fresh`.
    """
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-12s %-9s %s" % ("[ok]  " if ok else "[fail]", "freshness", name, text))

    row = ('{"key": "a", "repo": "r", "task": "t", "outcome": "merged", '
           '"createdAt": "2026-11-18T00:00:00Z"}')
    holders = []

    def state_dir(ledger_rows, orca_tasks, ledger_age=0.0, orca_age=0.0, ledger_text=None):
        holder = tempfile.TemporaryDirectory(prefix="freshness-")
        holders.append(holder)
        paths = resolve_paths(holder.name, os.path.join(holder.name, "evals.jsonl"))
        with open(paths["ledger"], "w", encoding="utf-8") as handle:
            if ledger_text is not None:
                handle.write(ledger_text)
            else:
                handle.write("".join("%s\n" % row for _ in range(ledger_rows)))
        with open(paths["orca"], "w", encoding="utf-8") as handle:
            json.dump({"tasks": {str(index): {"repo": "r"} for index in range(orca_tasks)}},
                      handle)
        now = time.time()
        os.utime(paths["ledger"], (now - ledger_age, now - ledger_age))
        os.utime(paths["orca"], (now - orca_age, now - orca_age))
        return paths

    fresh = build_freshness(SourceCache(), state_dir(2, 2, orca_age=60.0))
    report(fresh["status"] == "fresh" and fresh["stale"] is False
           and fresh["behind"] == 0 and fresh["command"] is None
           and fresh["ledgerRows"] == 2 and fresh["orcaTasks"] == 2
           and fresh["mode"] == "lifecycle" and fresh["usedFor"] == ["lifecycle"]
           and not fresh["warnings"],
           "fresh", "ledger newer than orca, 2 rows / 2 tasks -> fresh, behind 0, no command")

    behind = build_freshness(SourceCache(), state_dir(2, 5))
    report(behind["status"] == "stale" and behind["stale"] is True and behind["behind"] == 3
           and "ledger-stale:3" in behind["warnings"]
           and behind["command"] == FRESHNESS_COMMAND
           and behind["mode"] == "lifecycle",
           "behind", "5 tasks / 2 rows -> stale, behind 3, ledger-stale:3, command present")

    aged = build_freshness(SourceCache(), state_dir(2, 2, ledger_age=120.0))
    report(aged["status"] == "stale" and aged["stale"] is True and aged["behind"] == 0
           and not any(str(code).startswith("ledger-stale:") for code in aged["warnings"])
           and aged["command"] == FRESHNESS_COMMAND,
           "mtime", "ledger 2 min older, equal counts -> stale with behind 0 (no grace period)")

    missing_paths = state_dir(2, 2)
    os.remove(missing_paths["ledger"])
    missing = build_freshness(SourceCache(), missing_paths)
    report(missing["status"] == "unknown" and missing["stale"] is True
           and missing["behind"] is None and "ledger-missing" in missing["warnings"]
           and missing["command"] == FRESHNESS_COMMAND,
           "no-ledger", "no harness-ledger.jsonl -> unknown, stale, behind null, ledger-missing")

    broken = build_freshness(SourceCache(), state_dir(0, 2, ledger_text='{"task": \n'))
    report(broken["status"] == "unknown" and broken["stale"] is True
           and broken["behind"] is None and "ledger-unreadable" in broken["warnings"],
           "bad-ledger", "unparsable ledger line -> unknown, stale, ledger-unreadable")

    no_orca_paths = state_dir(2, 2)
    os.remove(no_orca_paths["orca"])
    no_orca = build_freshness(SourceCache(), no_orca_paths)
    report(no_orca["status"] == "unknown" and no_orca["stale"] is True
           and no_orca["ledgerRows"] == 2 and "orca-missing" in no_orca["warnings"],
           "no-orca", "ledger reads, orca state gone -> unknown, stale, orca-missing")

    # 7. `freshness db-history`: on a database-backed board the snapshot is the
    # money-and-history dump, never the lifecycle, so a lagging snapshot may not
    # claim the board is stale. The lag itself stays visible: `behind`, the
    # `ledger-stale:N` warning and the producer's command are all still there,
    # which is what makes "stale is false" a claim about the board and not a
    # cover-up. The files case on the same data is the control: it must still
    # say stale, so a mistake that always forces `stale` false fails here too.
    lagging_paths = state_dir(2, 5)
    db_fresh = build_freshness(SourceCache(), lagging_paths, source="db")
    files_same = build_freshness(SourceCache(), lagging_paths, source="files")
    report(db_fresh["stale"] is False and db_fresh["status"] == "fresh"
           and db_fresh["mode"] == "history"
           and db_fresh["usedFor"] == ["money", "history"]
           and db_fresh["behind"] == 3
           and "ledger-stale:3" in db_fresh["warnings"]
           and db_fresh["command"] == FRESHNESS_COMMAND
           and db_fresh["ledgerRows"] == 2 and db_fresh["orcaTasks"] == 5
           and files_same["stale"] is True and files_same["status"] == "stale"
           and files_same["mode"] == "lifecycle"
           and files_same["usedFor"] == ["lifecycle"],
           "db-history", "5 tasks / 2 rows: db -> stale false, status fresh, behind 3 "
           "still reported, command present; files on the same data -> stale")

    for holder in holders:
        holder.cleanup()
    if failures:
        print("SELFTEST-FRESHNESS failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures


def selftest_sync():
    """The properties of the journal read path, one line each.

    Every case uses its own temp SQLite file in a throwaway state dir: the
    owner's real `harness.db` is never opened by `--selftest`. The schema is
    created here with the same DDL the writer uses, so a column renamed in
    `harness-db.py` fails this check too.
    """
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-12s %-16s %s" % ("[ok]  " if ok else "[fail]", "sync", name, text))

    holders = []

    def make_db(tasks=(), dispatches=(), costs=(), spec_items=(), last_event=None):
        holder = tempfile.TemporaryDirectory(prefix="sync-")
        holders.append(holder)
        paths = resolve_paths(holder.name, os.path.join(holder.name, "evals.jsonl"))
        conn = sqlite3.connect(paths["db"])
        try:
            conn.executescript(DB_SCHEMA_SQL)
            conn.execute("INSERT INTO schema_meta (version) VALUES (1)")
            for task in tasks:
                values = dict({"base": "", "base_commit": "", "branch": "", "parent": "",
                               "status": "active", "created_at": None, "closed_at": None,
                               "merged_at": None, "merge_head": None,
                               "last_commit_at": None, "last_commit_sha": None}, **task)
                conn.execute(
                    "INSERT INTO tasks (key, repo, task, spec, task_num, base, base_commit, "
                    "branch, parent, status, created_at, closed_at, merged_at, merge_head, "
                    "last_commit_at, last_commit_sha, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (values["key"], values.get("repo"), values.get("task"), values.get("spec"),
                     values.get("task_num"), values["base"], values["base_commit"],
                     values["branch"], values["parent"], values["status"],
                     values["created_at"], values["closed_at"], values["merged_at"],
                     values["merge_head"], values["last_commit_at"],
                     values["last_commit_sha"], values.get("updated_at") or "2026-11-19T00:00:00Z"))
            for item in dispatches:
                conn.execute(
                    "INSERT INTO dispatches (id, task_key, role, agent, runtime, model, "
                    "brief_path, started_at, finished_at, exit_code, status, credits, "
                    "cost_rub, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (item["id"], item["task_key"], None, None, None, None, None,
                     item.get("started_at"), item.get("finished_at"), None,
                     item.get("status"), None, None,
                     "2026-11-19T00:00:00Z"))
            for item in costs:
                conn.execute(
                    "INSERT INTO costs (key, repo, spec, task, created_at, runtime, "
                    "model, cost_rub, cost_work_rub, cost_gate_routine_rub, "
                    "cost_gate_deep_rub, credits, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (item["key"], item.get("repo"), item.get("spec"), item.get("task"),
                     None, item.get("runtime"), item.get("model"),
                     item.get("cost_rub"), item.get("cost_work_rub"),
                     item.get("cost_gate_routine_rub"), item.get("cost_gate_deep_rub"),
                     item.get("credits"), "2026-11-19T00:00:00Z"))
            for item in spec_items:
                conn.execute(
                    "INSERT INTO spec_items (repo, spec, num, marker, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (item["repo"], item["spec"], item["num"], item["marker"],
                     "2026-11-19T00:00:00Z"))
            if last_event:
                conn.execute("INSERT INTO events (at, kind, task_key, payload) "
                             "VALUES (?, 'task-created', NULL, NULL)", (last_event,))
            conn.commit()
        finally:
            conn.close()
        return paths

    def ago(minutes):
        moment = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes)
        return moment.isoformat().replace("+00:00", "Z")

    def state_of(paths, file_rows=None):
        journal = load_db_state(paths["db"], set(), file_rows=file_rows)
        rows = journal["rows"] or [dict(row, claim=empty_claim())
                                   for row in load_ledger(SourceCache(), paths["ledger"])[0]]
        for row in rows:
            if "claim" not in row:
                row["claim"] = journal["claims"].get(row.get("key")) or empty_claim()
        return journal, rows, build_sync(journal["info"], journal["rows"], rows,
                                         history_from_files=journal.get("historyFromFiles"),
                                         dispatches=journal.get("dispatches"))

    def claim_of(paths, key):
        return load_db_state(paths["db"], set())["claims"].get(key) or {}

    spec = ".kiro/specs/demo/tasks.md"
    task = lambda key, **kw: dict({"key": key, "repo": "demo", "task": key.split("/")[-1],
                                   "spec": spec, "task_num": key.split("/")[-1]}, **kw)
    marker = lambda num: dict(repo="demo", spec=spec, num=num, marker="~")

    # 1. `~` + > 40 min + no commit -> stale; each of the three alone is not.
    stale_db = make_db(
        tasks=[task("demo/a", last_commit_at=None), task("demo/b", last_commit_at=None),
               task("demo/c", last_commit_at=None)],
        dispatches=[{"id": "d-a", "task_key": "demo/a", "started_at": ago(75)},
                    {"id": "d-b", "task_key": "demo/b", "started_at": ago(10)},
                    {"id": "d-c", "task_key": "demo/c", "started_at": ago(75)}],
        spec_items=[marker("a"), marker("b"), marker("c")])
    # `demo/c` gets a commit *after* its dispatch: not stale.
    conn = sqlite3.connect(stale_db["db"])
    conn.execute("UPDATE tasks SET last_commit_at = ? WHERE key = 'demo/c'", (ago(5),))
    conn.commit()
    conn.close()
    a = claim_of(stale_db, "demo/a")
    b = claim_of(stale_db, "demo/b")
    c = claim_of(stale_db, "demo/c")
    report(a.get("stale") is True and b.get("stale") is False and c.get("stale") is False
           and c.get("hasCommit") is True,
           "claim-stale", "[~] 75 min no commit stale=True; 10 min False; commit after start False")

    # 2. A task with no dispatch has `minutesSinceStart = null`, not 0.
    no_start = make_db(tasks=[task("demo/n")], spec_items=[marker("n")])
    n = claim_of(no_start, "demo/n")
    report(n.get("minutesSinceStart") is None and n.get("startedAt") is None
           and n.get("stale") is False,
           "no-dispatch", "no dispatch row -> startedAt null, minutes null, stale False")

    # 3. source: no DB -> files; a temp DB with one task -> db.
    empty_paths = make_db()
    os.remove(empty_paths["db"])
    _, _, files_sync = state_of(empty_paths)
    one = make_db(tasks=[task("demo/one")])
    _, _, db_sync = state_of(one)
    report(files_sync["source"] == "files" and db_sync["source"] == "db"
           and db_sync["tasks"] == 1,
           "source", "no harness.db -> files; one row -> db with tasks=1")

    # 4. state: an open task alone is not red. A board quiet for more than ten
    # minutes with nothing running is `idle`; one that recorded something a
    # minute ago is fresh. (The stale half of the rule is the case below.)
    idle_paths = make_db(tasks=[task("demo/s", status="active")],
                         last_event=ago(15))
    _, _, idle_sync = state_of(idle_paths)
    fresh_paths = make_db(tasks=[task("demo/s", status="active")],
                          last_event=ago(1))
    _, _, fresh_sync = state_of(fresh_paths)
    report(idle_sync["state"] == "idle" and idle_sync["lagSeconds"] > 600
           and fresh_sync["state"] == "fresh",
           "state", "open task, last event 15 min ago, nothing running -> idle; "
           "1 min ago -> fresh")

    # 4b. `sync idle-vs-stale`: a quiet night is not a dead writer. Red needs a
    # dispatch still in flight, and a dispatch is in flight only when all four
    # hold: `status='running'`, no `finished_at`, a `started_at` within the last
    # hour, and a task that is not finished.
    #
    # These demo tasks carry no `last_commit_at`, so a live row past 40 minutes
    # would be red by the stall rule below. The violators here all start 5
    # minutes ago, so none of them is stalled and the mixed case is fresh; the
    # colour is pinned separately by `over_budget` and by
    # `phantom_next_to_live` (a 61-minute phantom next to a live worker on the
    # same key must stay fresh, because a stalled row must first be a running
    # one).
    #
    # Mutation coverage: one live row plus four rows that each break exactly one
    # condition (and one row with no `started_at`). Dropping any single condition
    # lets its own row through, so the count becomes 2 instead of 1 and this case
    # fails - the expected `1` below is the only thing standing between a dropped
    # filter and a silent regression.
    def sync_for(minutes, dispatches=(), commits=None, tasks=None):
        journal = load_db_state(
            make_db(tasks=tasks or [task("demo/s", status="active", **(commits or {})),
                                    task("demo/m", status="merged")],
                    dispatches=list(dispatches), last_event=ago(minutes))["db"], set())
        rows = journal["rows"]
        for row in rows:
            row["claim"] = journal["claims"].get(row.get("key")) or empty_claim()
        # A snapshot the test controls: `state_of` reads through a cache the live
        # request fills, and this case must judge `build_sync`, not that cache.
        # `now` is passed by keyword: passing `None` positionally would land in
        # it anyway, but keeping the shape explicit stops a future argument from
        # shifting into the clock.
        return build_sync(journal["info"], journal["rows"], rows, now=None,
                          dispatches=journal["dispatches"])

    def live(name, key="demo/s", started=5, **kw):
        """One dispatch row on an open task, live unless `kw` breaks it."""
        item = {"id": "d-" + name, "task_key": key,
                "started_at": ago(started) if started is not None else None,
                "status": "running"}
        item.update(kw)
        return item

    # The one live row.
    live_row = live("live")
    # Condition 1: `status` is not `running` - the row the hooks never touched.
    # Condition 2: `finished_at` is set - the dispatch already ended.
    # Condition 3: started 61 min ago - past the 60-minute cutoff.
    # Condition 4: the task is merged - a finished outcome, never in flight.
    # Plus the row whose start was never written, which proves nothing and so is
    # not counted either.
    violators = [
        live("exited", **{"status": "exited"}),
        live("finished", finished_at=ago(1)),
        live("old", started=61),
        live("merged", key="demo/m"),
        live("nostart", started=None),
    ]
    mixed = sync_for(15, dispatches=[live_row] + violators)
    mixed_keys = mixed["runningKeys"]
    # Each violator on its own, so a condition that stops working names itself
    # instead of hiding inside the mixed journal.
    alone = {"condition 1 (status)": sync_for(15, dispatches=[violators[0]]),
             "condition 2 (finished_at)": sync_for(15, dispatches=[violators[1]]),
             "condition 3 (60 min)": sync_for(15, dispatches=[violators[2]]),
             "condition 4 (task outcome)": sync_for(15, dispatches=[violators[3]]),
             "no started_at": sync_for(15, dispatches=[violators[4]])}

    running_stale = sync_for(5, dispatches=[live("stale")])
    # One task, two dispatches: a worker plus its gate. The names are one, the
    # count is two - the case that showed `runningKeys` as ["k", "k"].
    same_task = sync_for(5, dispatches=[live("worker"), live("gate", role="gate")])
    quiet_idle = sync_for(15)
    fresh_sync2 = sync_for(0.5, dispatches=[live("fresh", started=0.1)])
    crashed = sync_for(15, dispatches=[live("crashed", started=13 * 60)])
    # The stall rule: silence is not a stall, elapsed budget plus no commit is.
    # A task with a commit after the dispatch start is the healthy in-flight
    # worker the owner's board used to turn red on.
    caught_up = [task("demo/s", status="active", last_commit_at=ago(10))]
    stopped = sync_for(15, dispatches=[live("s45", started=45)], tasks=caught_up)
    over_budget = sync_for(15, dispatches=[live("s45", started=45)])
    inside_budget = sync_for(15, dispatches=[live("s20", started=20)])
    # The pathology this stall rule exists to survive: the producer's backfill
    # left a phantom row (INSERT OR IGNORE, status `running`, no `finished_at`)
    # whose start is 61 minutes old, sitting on the SAME key as the live worker
    # started 5 minutes ago. The phantom passes every stall test; the task must
    # stay fresh, because a row can be stalled only if it would count as running,
    # and the 61-minute phantom counts as running nowhere.
    phantom_next_to_live = sync_for(
        5, dispatches=[live("phantom", started=61), live("live", started=5)])
    quiet_700 = sync_for(700 / 60.0)
    keys_ok = (running_stale["runningKeys"] == ["demo/s"]
               and mixed_keys == ["demo/s"]
               and same_task["runningKeys"] == ["demo/s"]
               and same_task["runningDispatches"] == 2
               and quiet_idle["runningKeys"] == []
               and crashed["runningKeys"] == [])
    live_ok = (running_stale["state"] == "fresh"
               and running_stale["runningDispatches"] == 1
               and running_stale["openTasks"] == 1
               and quiet_idle["state"] == "idle" and quiet_idle["runningDispatches"] == 0
               and fresh_sync2["state"] == "fresh"
               and fresh_sync2["runningDispatches"] == 1
               and crashed["state"] == "idle" and crashed["runningDispatches"] == 0
               and crashed["lagSeconds"] > 600)
    # 45 min in flight with no commit: named and red. The same dispatch with a
    # commit after its start: fresh, silence notwithstanding. 20 min in flight
    # with no commit: inside the 40-minute budget, fresh. Nothing running and
    # 700 s of silence: idle, never red.
    stall_ok = (over_budget["state"] == "stale"
                and over_budget["stalledKeys"] == ["demo/s"]
                and over_budget["stallMinutes"] == 45
                and stopped["state"] == "fresh"
                and stopped["stalledKeys"] == []
                and stopped["stallMinutes"] is None
                and inside_budget["state"] == "fresh"
                and inside_budget["stalledKeys"] == []
                and inside_budget["runningDispatches"] == 1
                and quiet_700["state"] == "idle"
                and quiet_700["lagSeconds"] > 600
                and quiet_700["stalledKeys"] == [])
    # A phantom next to a live worker on one key: the phantom is 61 minutes old
    # and commits nothing, but it is not running anywhere, so the healthy task
    # stays fresh. This is the assertion that stops the old key-based rule from
    # coming back: under it this case is `stale` with stalledKeys ['demo/s'].
    phantom_ok = (phantom_next_to_live["state"] == "fresh"
                  and phantom_next_to_live["stalledKeys"] == []
                  and phantom_next_to_live["stallMinutes"] is None
                  and phantom_next_to_live["runningDispatches"] == 1
                  and phantom_next_to_live["runningKeys"] == ["demo/s"])
    # One live row and one row per broken condition: only the live row is
    # counted, so the count stays 1 - drop any condition and its row joins it,
    # the count becomes 2 and this fails. The colour follows the row, not the
    # key: every violator here carries a 5-minute start, so no row is stalled
    # and the state is `fresh` even though the journal's own lag is 15 minutes.
    mixed_ok = (mixed["state"] == "fresh" and mixed["runningDispatches"] == 1
                and mixed["openTasks"] == 1 and mixed["stalledKeys"] == []
                and mixed["stallMinutes"] is None)
    alone_ok = all(case["runningDispatches"] == 0 and case["runningKeys"] == []
                   and case["state"] == "idle" for case in alone.values())
    report(live_ok and mixed_ok and alone_ok and keys_ok and stall_ok and phantom_ok,
           "sync idle-vs-stale", "".join(
               ("running + 300 s lag -> stale; no running -> idle; ",
                "30 s lag -> fresh; started 13 h ago -> not counted; ",
                "1 live + 5 rows breaking status, finished_at, 60 min, task outcome, ",
                "no started_at -> 1, not 6, and fresh not stale; each alone -> 0; ",
                "runningKeys names the live one once, even when a worker and a gate "
                "are both live on it (two dispatches, one name); ",
                "45 min in flight, no commit -> stalledKeys ['demo/s'], 45 min, stale; ",
                "same with a commit after start -> fresh; 20 min in flight -> fresh; ",
                "phantom next to a live worker on the same key -> fresh, no stalled "
                "keys; nothing running + 700 s -> idle")))

    # 5. Money without a `costs` row is null, never 0.
    money_paths = make_db(tasks=[task("demo/m")],
                          costs=[{"key": "demo/p", "cost_rub": 4.5, "credits": 2.0}])
    journal = load_db_state(money_paths["db"], set())
    rows = {row["key"]: row for row in journal["rows"]}
    report(rows["demo/m"]["costRub"] is None and rows["demo/m"]["credits"] is None
           and rows["demo/m"]["costReported"] is None,
           "money-null", "no costs row -> costRub None, credits None (not 0)")
    report(rows["demo/m"]["model"] is None and rows["demo/m"]["runtime"] is None,
           "money-null-model", "no costs row -> model None, runtime None (stays unpriced)")

    # 5b. The money path needs the model: a `costs` row carries it, and without
    # it `work_breakdown` cannot resolve the work currency by role and swallows
    # the whole cost as unpriced. The regression pinned here is the live shape -
    # a PlusVibe work row of 8.16 RUB - which must land 8.16 in that day's `rub`
    # and add no unpriced row. The same row whose `costs` entry has no model
    # stays unpriced, because nothing else may guess the unit.
    model_day = "2026-11-18"
    model_dates = [model_day]
    model_pricing = {"tiers": [], "fx": [{"rubPerUsd": 82.2281, "validFrom": "2026-01-01"}],
                     "subscriptions": []}
    model_db = make_db(
        tasks=[task("demo/pv", created_at="2026-11-18T10:00:00Z"),
               task("demo/nomodel", created_at="2026-11-18T10:00:00Z")],
        costs=[{"key": "demo/pv", "model": "plusvibe/deepseek-v4.1-flash-1017",
                "runtime": "opencode", "cost_rub": 8.16, "cost_work_rub": 8.16,
                "cost_gate_routine_rub": 0.0, "cost_gate_deep_rub": 0.0},
               {"key": "demo/nomodel", "model": None, "cost_rub": 5.0,
                "cost_work_rub": 5.0, "cost_gate_routine_rub": 0.0,
                "cost_gate_deep_rub": 0.0}])
    model_rows = load_db_state(model_db["db"], set())["rows"]
    by_model = {row["key"]: row for row in model_rows}
    model_spend = build_spend(model_rows, [], model_pricing, True, model_dates)
    model_day_row = model_spend["days"][0]
    pv_breakdown = work_breakdown(by_model["demo/pv"])
    no_breakdown = work_breakdown(by_model["demo/nomodel"])
    report(by_model["demo/pv"]["model"] == "plusvibe/deepseek-v4.1-flash-1017"
           and by_model["demo/pv"]["runtime"] == "opencode"
           and model_day_row["rub"] is not None
           and abs(model_day_row["rub"] - 8.16) <= 0.001
           and pv_breakdown[0] == 8.16 and pv_breakdown[3] == 0
           and model_spend["unpricedCurrency"]["rows"] == 1
           and no_breakdown[0] == 0.0 and no_breakdown[3] == 1
           and by_model["demo/nomodel"]["model"] is None,
           "model-currency", "costs.model -> row.model; work 8.16 RUB -> day rub %.2f, "
           "%d unpriced row (the model-less one); breakdown %s" % (
               model_day_row["rub"] or 0.0, model_spend["unpricedCurrency"]["rows"],
               pv_breakdown))

    # 7. Two tasks of one spec each read their OWN `spec_items` row, not the
    # last marker written for the spec; a task without a number gets None.
    split_db = make_db(
        tasks=[task("demo/3"), task("demo/4"), task("demo/x", task_num=None)],
        spec_items=[dict(repo="demo", spec=spec, num="3", marker="x"),
                    dict(repo="demo", spec=spec, num="4", marker="~")])
    split = load_db_state(split_db["db"], set())["claims"]
    report((split.get("demo/3") or {}).get("specMarker") == "x"
           and (split.get("demo/4") or {}).get("specMarker") == "~"
           and (split.get("demo/x") or {}).get("specMarker") is None,
           "marker-per-num", "num 3 -> x, num 4 -> ~, no num -> None")

    # 8. `tasks.spec` is a path while `spec_items.spec` is the spec name: the two
    # sides are normalised to the spec's own name before the join, so a task
    # whose spec is `.kiro/specs/<name>/tasks.md` still reads its marker. The
    # absolute `...\specs\<name>\tasks.md` shape and an already-bare name have to
    # meet the same row too.
    named = "v3-strip-render-perf"
    path_db = make_db(
        tasks=[task("demo/p", spec=".kiro/specs/%s/tasks.md" % named),
               task("demo/abs", spec="E:\\proj\\.kiro\\specs\\%s\\tasks.md" % named),
               task("demo/bare", spec=named)],
        spec_items=[dict(repo="demo", spec=named, num="p", marker="x"),
                    dict(repo="demo", spec=named, num="abs", marker="x"),
                    dict(repo="demo", spec=named, num="bare", marker="x")])
    path_claims = load_db_state(path_db["db"], set())["claims"]
    report(all((path_claims.get(key) or {}).get("specMarker") == "x"
               for key in ("demo/p", "demo/abs", "demo/bare")),
           "marker-by-name", "spec path + spec name -> x for .kiro/, absolute and bare")

    # 8b. The live cinderhold shape, pinned: the marker rows are keyed by the
    # PARENT number (`1`) while the tasks carry the sub-task number (`1.1`), so
    # an exact `(repo, name, num)` join still finds nothing. This is not the
    # spec-path problem case 8 fixes - the path normalises correctly and only
    # the number disagrees - so the marker stays None here until the number
    # fallback is decided. Pinned as a known gap, not as desired behaviour.
    sub = make_db(
        tasks=[task("demo/sub", spec=".kiro/specs/%s/tasks.md" % named, task_num="1.1")],
        spec_items=[dict(repo="demo", spec=named, num="1", marker="x")])
    sub_claim = load_db_state(sub["db"], set())["claims"].get("demo/sub") or {}
    report(sub_claim.get("specMarker") is None,
           "marker-sub-num", "task 1.1 vs marker row 1 -> None (known gap: num shape, "
           "the path half of the join is correct)")

    # 9. `status` is the lifecycle: `merged` with an empty `merged_at` is merged,
    # `closed` is closed, `running` is active, and an empty status falls back to
    # the timestamps.
    status_paths = make_db(tasks=[
        task("demo/m", status="merged"),
        task("demo/c", status="closed"),
        task("demo/r", status="running"),
        task("demo/o", status="something-else"),
        task("demo/t", status="", merged_at=ago(5))])
    by_key = {row["key"]: row for row in load_db_state(status_paths["db"], set())["rows"]}
    report(by_key["demo/m"]["outcome"] == "merged"
           and by_key["demo/c"]["outcome"] == "closed"
           and by_key["demo/r"]["outcome"] == "active"
           and by_key["demo/o"]["outcome"] == "open"
           and by_key["demo/t"]["outcome"] == "merged",
           "outcome-status", "merged -> merged (no merged_at); closed -> closed; "
           "running -> active; other -> open; empty status -> merged_at fallback")

    # 10. The journal has no friction of its own, so a journal row borrows
    # `fixRounds`, `continuations`, the minutes and `tzUnknown` from its ledger
    # row - and only where it has nothing: a measured `0` is a value, not
    # absence, and the borrowed `continuations` must show up as the violation it
    # is (`violationKinds` is derived, so it has to be recomputed after the
    # borrow). `costReported` is set on both file rows: that is the condition the
    # money borrow used to skip, and friction must be borrowed regardless.
    # `historyFromFiles` counts rows, not values: `demo/a` borrows every
    # friction field and `demo/b` takes the minutes (its journal row has no
    # friction of its own), so both count once - 2 rows, not 11 values. The
    # measured `0` on `demo/b` is still proof that a zero is never borrowed over.
    history_db = make_db(tasks=[task("demo/a"), task("demo/b")])
    history_files = {
        "demo/a": dict(task("demo/a"), fixRounds=2, continuations=1,
                       workMinutesMax=45.0, minutesToFirstGate=12.0,
                       minutesTotal=70.0, tzUnknown=True, costReported=1),
        "demo/b": dict(task("demo/b"), fixRounds=0, continuations=None,
                       workMinutesMax=20.0, minutesToFirstGate=5.0,
                       minutesTotal=30.0, tzUnknown=False, costReported=1),
    }
    history_state = load_db_state(history_db["db"], set(), file_rows=history_files)
    history_rows = {row["key"]: row for row in history_state["rows"]}
    a_row = history_rows["demo/a"]
    b_row = history_rows["demo/b"]
    report(a_row["fixRounds"] == 2 and a_row["continuations"] == 1
           and "continue-after-gate" in (a_row.get("violationKinds") or [])
           and b_row["fixRounds"] == 0 and b_row["workMinutesMax"] == 20.0
           and b_row["continuations"] is None
           and not (b_row.get("violationKinds") or [])
           and history_state["historyFromFiles"] == 2,
           "history-borrow", "None fixRounds borrows 2, continuation 1 -> "
           "continue-after-gate; measured 0 stays 0; 2 rows borrowed")
    _, _, history_sync = state_of(history_db, file_rows=history_files)
    _, _, no_files_sync = state_of(history_db)
    report(history_sync["historyFromFiles"] == 2
           and no_files_sync["historyFromFiles"] == 0,
           "history-sync", "borrowed rows -> sync.historyFromFiles=2; no snapshot -> 0")

    for holder in holders:
        holder.cleanup()
    if failures:
        print("SELFTEST-SYNC failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures


def selftest_build_status():
    """Property checks for `summary.build`, one line per situation.

    Three synthetic repositories in temp dirs, so the repo's own `dist/` is
    irrelevant: a manifest that matches its input is `ok`, a source resized
    after the build is `stale` and named, and a directory without `dist/` is
    `missing`. A module in `src/` that the manifest never listed is stale too.
    """
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-12s %-9s %s" % ("[ok]  " if ok else "[fail]", "build-status", name, text))

    holders = []

    def repo(files, manifest=None, built=True):
        holder = tempfile.TemporaryDirectory(prefix="build-status-")
        holders.append(holder)
        root = holder.name
        for rel, body in files.items():
            path = os.path.join(root, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(body)
        if built:
            os.makedirs(os.path.join(root, "dist"), exist_ok=True)
            with open(os.path.join(root, "dist", "app.js"), "w", encoding="utf-8") as handle:
                handle.write("var app = 1;\n")
            entries = []
            for rel in files:
                stat = os.stat(os.path.join(root, rel.replace("/", os.sep)))
                entries.append({"path": rel, "size": stat.st_size,
                                "mtimeMs": stat.st_mtime * 1000.0})
            payload = manifest if manifest is not None else {
                "builtAt": "2026-11-19T10:00:00.000Z",
                "entry": "app.js",
                "esbuild": "0.28.2",
                "files": entries,
            }
            with open(os.path.join(root, "dist", "build.json"), "w", encoding="utf-8") as handle:
                handle.write(payload if isinstance(payload, str) else json.dumps(payload))
        return root

    fresh = build_status(repo({"app.js": "var app = 1;\n"}))
    report(fresh["status"] == "ok" and fresh["changed"] == []
           and fresh["command"] == BUILD_COMMAND
           and fresh["builtAt"] == "2026-11-19T10:00:00.000Z"
           and set(fresh) == {"status", "changed", "command", "builtAt"},
           "fresh", "matched manifest -> ok, no changed paths, command present")

    resized_root = repo({"app.js": "var app = 1;\n"})
    with open(os.path.join(resized_root, "app.js"), "w", encoding="utf-8") as handle:
        handle.write("var app = 1;\nvar later = 2;\n")
    resized = build_status(resized_root)
    report(resized["status"] == "stale" and resized["changed"] == ["app.js"],
           "stale", "source resized after the build -> stale, changed ['app.js']")

    unbuilt = build_status(repo({"src/main.js": "export const a = 1;\n"},
                                manifest={"builtAt": None, "entry": "src/main.js",
                                          "esbuild": "0.28.2", "files": []}))
    report(unbuilt["status"] == "stale" and unbuilt["changed"] == ["src/main.js"],
           "unlisted", "a src module the manifest never listed -> stale")

    missing = build_status(repo({"app.js": "var app = 1;\n"}, built=False))
    report(missing["status"] == "missing" and missing["builtAt"] is None
           and "dist/build.json" in missing["changed"] and "dist/app.js" in missing["changed"],
           "missing", "no dist/ -> missing, both artefacts named, builtAt null")

    broken = build_status(repo({"app.js": "var app = 1;\n"}, manifest='{"files": '))
    report(broken["status"] == "missing" and broken["changed"] == ["dist/build.json"],
           "broken", "unparsable build.json -> missing, never a crash")

    for holder in holders:
        holder.cleanup()
    if failures:
        print("SELFTEST-BUILD-STATUS failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures


def selftest(paths):
    cache = SourceCache()
    failures = 0
    lines = []

    def report(ok, source, text, stream=None):
        nonlocal failures
        prefix = "[ok]  " if ok else "[fail]"
        if not ok:
            failures += 1
        print("%s %-9s %s" % (prefix, source, text), file=stream or sys.stdout)

    try:
        ledger, problems = load_ledger(cache, paths["ledger"], strict=True)
        by_outcome = {}
        for row in ledger:
            by_outcome[row["outcome"]] = by_outcome.get(row["outcome"], 0) + 1
        detail = ", ".join("%s=%d" % (key, by_outcome[key]) for key in sorted(by_outcome))
        report(True, "ledger", "%d rows (%s)" % (len(ledger), detail or "empty"))
    except DataError as exc:
        report(False, "ledger", str(exc), sys.stderr)

    try:
        rules, _ = load_rules(cache, paths["rules"], strict=True)
        by_status = {}
        for rule in rules:
            by_status[rule["status"]] = by_status.get(rule["status"], 0) + 1
        detail = ", ".join("%s=%d" % (key, by_status[key]) for key in sorted(by_status))
        report(True, "rules", "%d rules (%s)" % (len(rules), detail or "empty"))
    except DataError as exc:
        report(False, "rules", str(exc), sys.stderr)

    try:
        reviews, review_problems = load_reviews(cache, paths["reviews_dir"], strict=True)
        latest = reviews[-1]["date"] if reviews else "none"
        absence = "" if os.path.isdir(paths["reviews_dir"]) else " (directory missing, empty state)"
        report(True, "reviews", "%d file(s), latest %s%s" % (len(reviews), latest, absence))
        for review in reviews:
            for index, entry in enumerate(review["decide"], 1):
                if not str(entry.get("id") or "").strip():
                    report(False, "reviews", "%s: decide[%d] has no id" % (review["file"], index))
    except DataError as exc:
        report(False, "reviews", str(exc), sys.stderr)

    try:
        if os.path.exists(paths["evals"]):
            evals, _ = load_evals(cache, paths["evals"], strict=True)
            report(True, "evals", "%d rows" % len(evals))
        else:
            report(True, "evals", "not found - empty state allowed (%s)" % paths["evals"])
    except DataError as exc:
        report(False, "evals", str(exc), sys.stderr)

    try:
        if os.path.exists(paths["overhead"]):
            overhead_rows, _ = load_overhead(cache, paths["overhead"], strict=True)
            overhead = build_overhead(overhead_rows, [], [])
            report(True, "overhead",
                   "%d row(s): %d session(s), %d priced, %d covered, %d unpriced; "
                   "residual %s RUB over %d priced day(s) of %d; credits %s" % (
                       len(overhead_rows), overhead["sessions"], overhead["pricedSessions"],
                       overhead["coveredSessions"], overhead["unpricedSessions"],
                       "n/a" if overhead["residualRub"] is None else "%.2f" % overhead["residualRub"],
                       overhead["pricedDays"], overhead["days"],
                       "n/a" if overhead["credits"] is None else "%.2f" % overhead["credits"]))
            for warning in overhead["warnings"]:
                print("       warning: %s" % warning)
            # Property 2 of design.md, on the live payload: what the project
            # pages show adds up to the account-level session sum, to a kopeck.
            # The residual has no repository dimension and is outside both sides.
            built = build_state(paths, cache)
            projects = built["summary"]["projects"]
            summed = _sum_known([item.get("overheadRub") for item in projects])
            session_rub = built["summary"]["overhead"]["sessionRub"]
            same = (summed is None and session_rub is None) or (
                summed is not None and session_rub is not None
                and abs(summed - session_rub) <= 0.01)
            report(same, "overhead-sum",
                   "sum(projects[].overheadRub) %s == overhead.sessionRub %s over %d project(s)" % (
                       "n/a" if summed is None else "%.4f" % summed,
                       "n/a" if session_rub is None else "%.4f" % session_rub,
                       len(projects)))
            # Requirement 9.4 on the live payload: every project's total is the
            # sum of the parts that are known, to a kopeck. A project with no
            # credit line is checked on the measured parts it does have.
            checked, mismatched = 0, []
            for item in projects:
                parts = [item.get(name) for name in
                         ("costRub", "overheadRub", "creditsRub") if item.get(name) is not None]
                if not parts:
                    continue
                checked += 1
                if item.get("totalRub") is None or abs(item["totalRub"] - sum(parts)) > 0.01:
                    mismatched.append(item.get("repo") or "(no repo)")
            report(checked > 0 and not mismatched, "credits-sum",
                   "%d project(s): totalRub == costRub + overheadRub + creditsRub within "
                   "0.01%s" % (checked, "" if not mismatched else "; broken: " + ", ".join(mismatched)))
        else:
            report(True, "overhead", "not found - empty state allowed (%s)" % paths["overhead"])
    except DataError as exc:
        report(False, "overhead", str(exc), sys.stderr)

    failures += selftest_pricing(paths)
    failures += selftest_specs()
    failures += selftest_freshness()
    failures += selftest_sync()
    failures += selftest_build_status()
    failures += selftest_account()
    failures += selftest_spend(load_pricing(cache, paths["pricing"])[0] if paths.get("pricing")
                               else None)

    try:
        state = build_state(paths, cache)
        summary = state["summary"]
        work = summary["workP90"]
        fix = summary["fixShare"]
        report(True, "summary",
               "merged=%d workP90=%s (n=%d, %s) fixShare=%s (%s) violations=%d credits=%.2f" % (
                   summary["counts"]["merged"],
                   "n/a" if work["value"] is None else "%.1f min" % work["value"],
                   work["n"], work["status"],
                   "n/a" if fix["value"] is None else "%.1f%%" % fix["value"],
                   fix["status"],
                   summary["violations"]["total"],
                   summary["credits"]["total"] or 0.0))
        for warning in state["warnings"][:10]:
            print("       warning: %s" % warning)
        freshness = summary["freshness"]
        report(True, "freshness",
               "ledger %s (%d rows) / orca %s (%d tasks); stale=%s behind=%s warnings=%s" % (
                   freshness["ledgerAt"] or "missing", freshness["ledgerRows"],
                   freshness["orcaAt"] or "missing", freshness["orcaTasks"],
                   freshness["stale"],
                   "n/a" if freshness["behind"] is None else freshness["behind"],
                   ", ".join(freshness["warnings"]) or "none"))
    except DataError as exc:
        report(False, "summary", str(exc), sys.stderr)

    try:
        summary = build_state(paths, cache)["summary"]
        cost = summary["cost"]
        tokens = summary["tokens"]

        def rub(value):
            return "n/a" if value is None else "%.4f" % value

        share = "n/a" if cost["deepSharePct"] is None else "%.1f%%" % cost["deepSharePct"]
        coverage = "n/a" if cost["coveragePct"] is None else "%.1f%%" % cost["coveragePct"]
        report(True, "cost",
               "%d priced row(s), %s RUB (work %s, routine %s, deep %s = %s of the bill); "
               "coverage %s of %d row(s); %s foreign request(s); %d task(s) with %d unfiltered request(s)" % (
                   cost["pricedTasks"], rub(cost["totalRub"]), rub(cost["workRub"]),
                   rub(cost["gateRoutineRub"]), rub(cost["gateDeepRub"]), share,
                   coverage, cost["tasksWithCostField"],
                   "n/a" if cost["foreignRequests"] is None else cost["foreignRequests"],
                   cost["unfilteredTasks"],
                   "n/a" if cost["unfilteredRequests"] is None else cost["unfilteredRequests"]))
        report(True, "tokens",
               "%s in / %s out / %s cache over %d row(s) (coverage %s)" % (
                   "n/a" if tokens["in"] is None else int(tokens["in"]),
                   "n/a" if tokens["out"] is None else int(tokens["out"]),
                   "n/a" if tokens["cache"] is None else int(tokens["cache"]),
                   tokens["tasksWithTokens"],
                   "n/a" if tokens["coveragePct"] is None else "%.1f%%" % tokens["coveragePct"]))
    except DataError as exc:
        report(False, "cost", str(exc), sys.stderr)

    if failures:
        print("SELFTEST failed: %d source(s) with problems" % failures, file=sys.stderr)
        return 1
    print("SELFTEST ok")
    return 0


def selftest_account():
    """The provider block of `summary.spend`, one line per situation.

    No live file: each case is a tiny state dir with one account line, so the
    date rule is proven against a fixed clock instead of whatever the day is.
    The board's own number comes from the same `build_spend` the window uses.
    The `providers` list is proven here too: one entry per provider with data,
    two sums, and a gap only where the provider publishes a figure.
    """
    failures = 0
    holders = []

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-16s %-22s %s" % ("[ok]  " if ok else "[fail]", "account", name, text))

    def close(a, b, tolerance=0.01):
        return (a is None and b is None) or (
            a is not None and b is not None and abs(a - b) <= tolerance)

    today = dt.date(2026, 11, 20)
    dates = ["2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]
    rows = [{"key": "a1/today", "repo": "synthetic", "task": "a1/today", "outcome": "merged",
             "costReported": 1, "costRub": 40.0, "costWorkRub": 40.0,
             "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0, "credits": None,
             "model": "plusvibe/x",
             "createdAt": "2026-11-20T10:00:00Z",
             "createdAtParsed": "2026-11-20T10:00:00+00:00"}]
    # A dollar row of the conductor's own (deepseek) on the same day: it is the
    # measured part of the DeepSeek entry, converted at the day's date.
    usd_rows = [{"key": "a1/usd", "repo": "synthetic", "task": "a1/usd", "outcome": "merged",
                 "costReported": 1, "costRub": 2.0, "costWorkRub": 2.0,
                 "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0, "credits": None,
                 "currency": "USD", "currencyEvidence": "row",
                 "model": "deepseek/deepseek-flash",
                 "createdAt": "2026-11-20T11:00:00Z",
                 "createdAtParsed": "2026-11-20T11:00:00+00:00"}]
    fx = 82.2281
    # The live price file declares exactly this subscription (the Codex CLI at
    # 20 USD a month), so the fixture must too: a day that carries background
    # spend is the only way `totalMeasuredTodayRub` can prove it excludes it.
    pricing = {"tiers": [{"id": "t1", "validFrom": "2026-01-01", "usdPerCredit": 0.004}],
               "fx": [{"rubPerUsd": fx, "validFrom": "2026-01-01"}],
               "subscriptions": [{"id": "codex", "name": "Codex CLI", "usd": 20,
                                  "period": "month", "validFrom": "2026-01-01",
                                  "activeUntil": None}]}
    # 2026-11-20 is one day of a 30-day month: 20 USD * fx / 30, rounded to four
    # places exactly as `subscriptions_for_day` and `spend_components` do.
    subs_day = round(20 * fx / 30, 4)

    def spend_for(account_rows=None, text=None):
        """A throwaway state dir; the account file is absent until a case writes it."""
        holder = tempfile.TemporaryDirectory(prefix="account-")
        holders.append(holder)
        path = os.path.join(holder.name, ACCOUNT_FILE)
        if account_rows is not None or text is not None:
            with open(path, "w", encoding="utf-8") as handle:
                if text is not None:
                    handle.write(text)
                for row in account_rows or ():
                    handle.write(json.dumps(row) + "\n")
        return path

    def block(path, ledger_rows=None):
        account, problems = load_account(SourceCache(), path, today=today)
        spend = build_spend(ledger_rows or rows, [], pricing, True, dates,
                            account=account, now=today)
        return spend, problems

    def entry(spend, ident):
        for item in spend.get("providers") or ():
            if item.get("id") == ident:
                return item
        return None

    live = {"at": "2026-11-20T07:57:27.1995639Z", "spendTodayRub": 508.90749,
            "spendMonthRub": 2150.30525436, "requestsToday": 2165,
            "balanceRub": 949.69, "currency": "RUB"}

    spend, problems = block(spend_for([live]))
    provider = spend["provider"] or {}
    # `measured` is copied from the day the window ends on, which is the one
    # `days[-1].totalRub` of the live board carries - that is what must agree.
    measured = spend["days"][-1]["totalRub"]
    report(not problems and provider.get("source") == "provider"
           and close(provider.get("spendTodayRub"), 508.90749)
           and provider.get("requestsToday") == 2165
           and close(spend["measuredTodayRub"], measured)
           and close(spend["unattributedTodayRub"], 508.90749 - measured)
           and spend["unattributedTodayRub"] > 0, "today",
           "today's row -> provider %.2f, measured %.4f == days[-1] %.4f, gap +%.4f" % (
               provider.get("spendTodayRub") or 0.0, spend["measuredTodayRub"] or 0.0,
               measured or 0.0, spend["unattributedTodayRub"] or 0.0))

    # Legacy flat line: the five fields at the top level, no `deepseek` block.
    flat = block(spend_for([dict(live)]))
    flat_spend = flat[0]
    legacy_entry = entry(flat_spend, "plusvibe")
    # This date declares no subscription, so the measured total is the day total.
    flat_day = flat_spend["days"][-1]
    flat_measured = flat_spend["totalMeasuredTodayRub"]
    report(not flat[1] and len(flat_spend["providers"]) == 1
           and legacy_entry is not None
           and entry(flat_spend, "deepseek") is None
           and close(legacy_entry["providerTodayRub"], 508.90749)
           and close(legacy_entry["balanceRub"], 949.69)
           and close(flat_spend["totalProviderTodayRub"], 508.90749)
           and close(flat_spend["totalGapRub"], 508.90749 - (flat_day.get("rub") or 0.0))
           and close(flat_measured, 40.0),
           "legacy-flat",
           "top-level spendTodayRub -> plusvibe %.2f, deepseek absent, no warning" % (
               (legacy_entry or {}).get("providerTodayRub") or 0.0))

    # Both providers, the current snapshot shape.
    nested = {"at": "2026-11-20T09:44:38Z", "currency": "RUB",
              "plusvibe": {"spendTodayRub": 594.533, "spendMonthRub": 2235.93,
                           "requestsToday": 2520, "balanceRub": 864.07,
                           "currency": "RUB"},
              "deepseek": {"balanceUsd": 0.70, "available": True, "currency": "USD"}}
    spend, problems = block(spend_for([nested]), ledger_rows=rows + usd_rows)
    pv = entry(spend, "plusvibe") or {}
    ds = entry(spend, "deepseek") or {}
    day = spend["days"][-1]
    expected_usd = round4((day.get("usdRub") or 0.0))
    # Three literal numbers, not the expression under test: 40.00 RUB of
    # PlusVibe work and 2.00 USD of DeepSeek work at fx 82.2281 -> 164.4562 RUB
    # are the measured day; this date declares no subscription, so the day total
    # is that measurement unchanged.
    day_work = 40.0 + round(2.0 * fx, 4)
    report(not problems and len(spend["providers"]) == 2
           and close(pv.get("providerTodayRub"), 594.533)
           and close(pv.get("measuredTodayRub"), day.get("rub"))
           and close(pv.get("gapRub"), 594.533 - (day.get("rub") or 0.0))
           and close(pv.get("balanceRub"), 864.07) and pv.get("balanceUsd") is None
           and pv.get("requestsToday") == 2520 and pv.get("currency") == "RUB"
           and ds.get("providerTodayRub") is None and ds.get("gapRub") is None
           and close(ds.get("measuredTodayRub"), expected_usd)
           and close(ds.get("balanceUsd"), 0.70) and ds.get("balanceRub") is None
           and ds.get("requestsToday") is None and ds.get("currency") == "USD"
           and close(spend["totalProviderTodayRub"], 594.533)
           # The day carries the subscription, so its total is work + subs.
           and close(day["totalRub"], day_work + subs_day)
           and close(spend["totalMeasuredTodayRub"], day_work)
           # Only PlusVibe publishes a figure, so the total gap is its own.
           and close(spend["totalGapRub"], pv.get("gapRub"))
           and close(spend["provider"]["gapRub"], pv.get("gapRub")),
           "both",
           "two entries: plusvibe gap %.4f, deepseek %.4f RUB measured, "
           "total provider %.3f / measured %.4f / gap %.4f" % (
               pv.get("gapRub") or 0.0, ds.get("measuredTodayRub") or 0.0,
               spend["totalProviderTodayRub"] or 0.0,
               spend["totalMeasuredTodayRub"] or 0.0, spend["totalGapRub"] or 0.0))

    # The subscription part is real background spend: it sits in the day total,
    # is excluded from the measured total, and from every provider's own
    # measured figure too. Each expected number is a literal expression, so
    # dropping the subtraction in `provider_totals` fails by exactly `subs_day`.
    subs_spend, _ = block(spend_for([nested]), ledger_rows=rows + usd_rows)
    subs_day = round(20 * fx / 30, 4)
    subs_day_total = subs_spend["days"][-1]
    subs_pv = entry(subs_spend, "plusvibe") or {}
    subs_ds = entry(subs_spend, "deepseek") or {}
    report(close(subs_day_total["subscriptionsRub"], subs_day)
           and close(subs_day_total["totalRub"], day_work + subs_day)
           and close(subs_spend["totalMeasuredTodayRub"], day_work)
           and close(subs_pv.get("measuredTodayRub"), 40.0)
           and close(subs_ds.get("measuredTodayRub"), round(2.0 * fx, 4))
           and close(subs_spend["unattributedTodayRub"], 594.533 - (day_work + subs_day))
           and close(subs_pv.get("gapRub"), 594.533 - 40.0)
           # The day's whole bill and the PlusVibe-only shortfall are different
           # questions once the day carries USD and a subscription: a future edit
           # must not quietly collapse them into one number.
           and not close(subs_spend["unattributedTodayRub"], subs_pv.get("gapRub")),
           "subscription-day",
           "day total %.4f = 40.0000 + %.4f + sub %.4f; measured %.4f excludes "
           "it; plusvibe %.2f / deepseek %.4f measured" % (
               subs_day_total["totalRub"] or 0.0, round(2.0 * fx, 4), subs_day,
               subs_spend["totalMeasuredTodayRub"] or 0.0,
               subs_pv.get("measuredTodayRub") or 0.0,
               subs_ds.get("measuredTodayRub") or 0.0))

    # DeepSeek known, but without `available` and without a balance: still an
    # entry, still measured, its balance null - the producer's silence is not 0.
    bare = {"at": "2026-11-20T09:44:38Z", "currency": "RUB",
            "plusvibe": nested["plusvibe"], "deepseek": {"currency": "USD"}}
    spend, problems = block(spend_for([bare]), ledger_rows=rows + usd_rows)
    ds = entry(spend, "deepseek") or {}
    report(not problems and len(spend["providers"]) == 2
           and ds.get("balanceUsd") is None and ds.get("available") is None
           and close(ds.get("measuredTodayRub"), expected_usd)
           and ds.get("gapRub") is None, "deepseek-bare",
           "no available/no balance -> balance null, entry listed, measured %.4f" % (
               ds.get("measuredTodayRub") or 0.0))

    # A day with no DeepSeek rows: measured 0.0 (the provider is there, nothing
    # was spent), and no gap, because a provider with no figure has no gap.
    spend, problems = block(spend_for([nested]), ledger_rows=rows)
    ds = entry(spend, "deepseek") or {}
    pv_without_usd = entry(spend, "plusvibe") or {}
    day_plain = spend["days"][-1]
    report(not problems and len(spend["providers"]) == 2
           and close(ds.get("measuredTodayRub"), 0.0) and ds.get("gapRub") is None
           # No dollar rows, so this day carries no charge to subtract: the
           # measured total is the day's own 40.00 RUB of work, unchanged.
           and close(spend["totalMeasuredTodayRub"], 40.0)
           and close(day_plain["totalRub"], 40.0 + subs_day)
           and close(pv_without_usd.get("gapRub"),
                     594.533 - (day_plain.get("rub") or 0.0)),
           "deepseek-empty-day",
           "no USD rows -> deepseek measured 0.0, gap null, total measured %.4f" % (
               spend["totalMeasuredTodayRub"] or 0.0))

    # The point of the whole block: the conductor's DeepSeek session is money
    # the PlusVibe figure can never include, so the day's measured total is
    # bigger than the PlusVibe gap suggests, and the scalar block keeps its
    # old meaning for compatibility.
    with_usd, _ = block(spend_for([nested]), ledger_rows=rows + usd_rows)
    with_usd_day = with_usd["days"][-1]
    report(close(with_usd["provider"]["gapRub"],
                 594.533 - (with_usd_day.get("rub") or 0.0))
           and close(with_usd["provider"]["spendTodayRub"], 594.533)
           # The scalar `measuredTodayRub` is the whole day minus the
           # subscription; the PlusVibe-only figure lives on the provider entry.
           and close(with_usd["measuredTodayRub"], day_work + subs_day)
           and close(entry(with_usd, "plusvibe")["measuredTodayRub"],
                     with_usd_day.get("rub") or 0.0)
           and (with_usd["totalMeasuredTodayRub"] or 0.0)
           > (with_usd["provider"]["measuredTodayRub"] or 0.0)
           and close(with_usd["totalMeasuredTodayRub"], day_work),
           "provider-scalar",
           "provider block unchanged: gap %.4f; totalMeasured %.4f includes "
           "deepseek %.4f" % (
               with_usd["provider"]["gapRub"] or 0.0,
               with_usd["totalMeasuredTodayRub"] or 0.0,
               entry(with_usd, "deepseek")["measuredTodayRub"] or 0.0))

    # The two orders this block used to read `currency` in - `row.currency or
    # nested` against `nested or row.currency` - must never disagree again: a
    # line whose two places contradict resolves through one function, and the
    # nested producer block wins in both the entry and the scalar block.
    split = dict(nested, currency="USD")
    spend, problems = block(spend_for([split]), ledger_rows=rows + usd_rows)
    split_pv = entry(spend, "plusvibe") or {}
    report(not problems and split_pv.get("currency") == "RUB"
           and (spend["provider"] or {}).get("currency") == "RUB", "currency-order",
           "row USD / plusvibe RUB -> entry %s == scalar %s" % (
               split_pv.get("currency"), (spend["provider"] or {}).get("currency")))

    yesterday = dict(live, at="2026-11-19T23:59:00Z")
    spend, problems = block(spend_for([yesterday]))
    report(spend["provider"] is None and spend["measuredTodayRub"] is None
           and spend["unattributedTodayRub"] is None and not problems
           and spend["providers"] == [], "yesterday",
           "row from 2026-11-19 -> provider null, measuredTodayRub null, "
           "unattributedTodayRub null (yesterday is not today)")

    spend, problems = block(spend_for())
    report(spend["provider"] is None and spend["measuredTodayRub"] is None
           and spend["unattributedTodayRub"] is None and problems == ["account-missing"]
           and spend["providers"] == [] and spend["totalProviderTodayRub"] is None,
           "missing",
           "no file -> all three null, providers [], one warning: %s" % (
               ", ".join(problems) if problems else "none"))

    over = dict(live, spendTodayRub=10.0)
    spend, problems = block(spend_for([over]))
    over_day = spend["days"][-1]["totalRub"]
    report(close(spend["unattributedTodayRub"], 10.0 - over_day)
           and spend["unattributedTodayRub"] < 0
           and close((entry(spend, "plusvibe") or {}).get("gapRub"),
                     10.0 - (spend["days"][-1].get("rub") or 0.0)),
           "over-estimated",
           "provider 10.00 below measured %.4f -> gap %.4f kept, not clamped" % (
               measured or 0.0, spend["unattributedTodayRub"] or 0.0))

    newest = dict(live, at="2026-11-20T09:00:00Z", spendTodayRub=123.0)
    spend, problems = block(spend_for([live, newest,
                                       dict(live, at="2026-11-20T01:00:00Z",
                                            spendTodayRub=999.0)]))
    report(not problems and close((spend["provider"] or {}).get("spendTodayRub"), 123.0)
           and close(spend["unattributedTodayRub"], 123.0 - measured), "newest",
           "three rows -> newest 09:00 wins: provider %.2f, gap %.4f" % (
               (spend["provider"] or {}).get("spendTodayRub") or 0.0,
               spend["unattributedTodayRub"] or 0.0))

    spend, problems = block(spend_for(text='{"at": "2026-11-20T0\n'))
    report(spend["provider"] is None and spend["unattributedTodayRub"] is None
           and len(problems) == 1
           and str(problems[0]).startswith("account-unreadable"), "unreadable",
           "unparsable line -> provider null, warning: %s" % (
               (problems[0] if problems else "none")[:48]))

    if failures:
        print("SELFTEST-ACCOUNT failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures


def selftest_spend(live_pricing=None):
    """The ten properties of `summary.spend` and `summary.activity`, one line each.

    Synthetic rows and a fixed "today" keep the check independent of the live
    log: the arithmetic is what is being tested, not the data of the day. The
    live price file is used when it is readable, because the day rates must be
    the owner's own entries; a fixed price file stands in when it is absent.
    """
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-16s %-22s %s" % ("[ok]  " if ok else "[fail]", "spend", name, text))

    def close(a, b, tolerance=0.01):
        return (a is None and b is None) or (
            a is not None and b is not None and abs(a - b) <= tolerance)

    pricing = live_pricing or {
        "tiers": [{"id": "synthetic", "credits": 1000, "usd": 20,
                   "validFrom": "2026-01-01", "usdPerCredit": 0.02}],
        "fx": [{"rubPerUsd": 82.2281, "validFrom": "2026-01-01"}],
        "subscriptions": [{"id": "codex", "name": "Codex CLI", "usd": 20,
                           "period": "month", "validFrom": "2026-01-01",
                           "activeUntil": None}],
    }
    fx = max(pricing["fx"], key=lambda item: item["validFrom"])["rubPerUsd"]
    no_subs = dict(pricing, subscriptions=[])
    today = "2026-11-19"
    dates = ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19"]

    def task(key, day, work, gates=0.0, credits=None, model="", outcome="active",
             gate_evidence=None):
        row = {"key": key, "repo": "synthetic", "task": key, "outcome": outcome,
               "costReported": 1, "costRub": work + gates, "costWorkRub": work,
               "costGateRoutineRub": gates, "costGateDeepRub": 0.0,
               "credits": credits, "model": model,
               "createdAt": day + "T10:00:00Z",
               "createdAtParsed": day + "T10:00:00+00:00"}
        if gate_evidence:
            row["currencyEvidence"] = gate_evidence
        return row

    def session(key, day, cost, provider, currency, requests=10, repo="synthetic"):
        return {"key": key, "kind": "session", "at": day, "repo": repo, "provider": provider,
                "currency": currency, "priced": True, "costRub": cost,
                "requests": requests}

    def split_session(key, day, cost, provider, currency, parts, unreconciled=0.0):
        row = session(key, day, cost, provider, currency)
        row["parts"] = parts
        row["unreconciled"] = unreconciled
        row["mixed"] = bool(unreconciled)
        return row

    # Property 1: the account total is the sum of the known day totals.
    rows = [task("p1/a", "2026-11-17", 10.0, 1.0, model="plusvibe/x"),
            task("p1/b", "2026-11-18", 0.0, 2.0, credits=5.0, model="claude-sonnet-4.5")]
    overhead = [session("p1/s", "2026-11-18", 3.0, "routerai", "RUB")]
    spend = build_spend(rows, overhead, pricing, True, dates)
    summed = sum(item["totalRub"] for item in spend["days"] if item["totalRub"] is not None)
    report(close(spend["totalRub"], summed) and spend["totalRub"] is not None, "property-01",
           "totalRub %.4f == sum(days[].totalRub) %.4f over %d day(s)" % (
               spend["totalRub"] or 0.0, summed, spend["range"]["measuredDays"]))

    # Property 2: a day with neither rows nor a subscription stays unknown.
    empty = [item for item in build_spend([], [], no_subs, True, dates)["days"]
             if item["date"] == "2026-11-16"][0]
    report(empty["totalRub"] is None and empty["measured"] is False
           and empty["rub"] is None and empty["estimated"] is False, "property-02",
           "no rows, no subscription -> totalRub null, measured false, rub null (never 0)")

    # Property 3: the invoice replaces the PlusVibe rows, RouterAI is added to it.
    rows3 = [task("p3/a", "2026-11-18", 0.0, 40.0, model="plusvibe/x")]
    overhead3 = [{"key": "p3/res", "kind": "residual", "at": "2026-11-18",
                  "providerTotalRub": 100.0},
                 session("p3/pv", "2026-11-18", 300.0, "plusvibe", "RUB"),
                 session("p3/ra", "2026-11-18", 50.0, "routerai", "RUB")]
    day3 = [item for item in build_spend(rows3, overhead3, no_subs, True, dates)["days"]
            if item["date"] == "2026-11-18"][0]
    report(close(day3["rub"], 190.0) and day3["basis"] == "provider", "property-03",
           "residual 100 over PlusVibe rows 300 + RouterAI 50 + task 40 -> rub %.2f, basis %s" % (
               day3["rub"] or 0.0, day3["basis"]))
    rows3b = [task("p3/b", "2026-11-18", 0.0, 40.0, model="plusvibe/x")]
    day3b = [item for item in build_spend(rows3b, overhead3[1:], no_subs, True, dates)["days"]
             if item["date"] == "2026-11-18"][0]
    report(close(day3b["rub"], 390.0) and day3b["basis"] == "rows", "property-03b",
           "no invoice -> rub %.2f = rows 300 + 50 + 40, basis %s" % (
               day3b["rub"] or 0.0, day3b["basis"]))

    # Property 4: a Kiro row's gates are rubles and its credits are counted once.
    rows4 = [task("p4/a", "2026-11-18", 0.0, 3.52, credits=7.258,
                  model="claude-sonnet-4.5")]
    day4 = [item for item in build_spend(rows4, [], no_subs, True, dates)["days"]
            if item["date"] == "2026-11-18"][0]
    rate4, _ref = rate_at(pricing, "2026-11-18")
    report(close(day4["rub"], 3.52) and close(day4["creditsRub"], 7.258 * rate4)
           and close(day4["totalRub"], 3.52 + 7.258 * rate4), "property-04",
           "rub %.2f (gates only), creditsRub %.4f over 7.258 credit(s), total %.4f" % (
               day4["rub"] or 0.0, day4["creditsRub"] or 0.0, day4["totalRub"] or 0.0))

    # Property 5: a dollar row is converted at the dated rate and marked an estimate.
    rows5 = [task("p5/a", "2026-11-18", 1.0, model="deepseek/flash")]
    day5 = [item for item in build_spend(rows5, [], no_subs, True, dates)["days"]
            if item["date"] == "2026-11-18"][0]
    report(close(day5["usdRub"], fx) and day5["estimated"] is True
           and day5["measured"] is True and day5["rub"] is None, "property-05",
           "USD 1.00 -> usdRub %.4f (fx %.4f), estimated true, measured true, rub null" % (
               day5["usdRub"] or 0.0, fx))

    # Property 6: a monthly subscription is spread over the days of its month.
    subs = build_spend([], [], pricing, True, dates)
    day6 = [item for item in subs["days"] if item["date"] == "2026-11-18"][0]
    october = ["2026-10-%02d" % day for day in range(1, 32)]
    whole_month = build_spend([], [], pricing, True, october)
    report(close(day6["subscriptionsRub"], 20 * fx / 30) and day6["measured"] is False
           and len(whole_month["days"]) == 31
           and close(sum(item["subscriptionsRub"] or 0.0 for item in whole_month["days"]),
                     20 * fx / 31 * 31), "property-06",
           "day %.4f = 20 * %.4f / 30; measured false; 31 days -> %.4f = 20 * fx" % (
               day6["subscriptionsRub"] or 0.0, fx,
               sum(item["subscriptionsRub"] or 0.0 for item in whole_month["days"])))

    # Property 7: a row with no provable currency is counted, never summed.
    rows7 = [task("p7/ok", "2026-11-18", 2.0, model="plusvibe/x"),
             task("p7/unknown", "2026-11-18", 7.0, model="")]
    overhead7 = [session("p7/s", "2026-11-18", 3.0, "opencode", None)]
    spend7 = build_spend(rows7, overhead7, no_subs, True, dates)
    day7 = [item for item in spend7["days"] if item["date"] == "2026-11-18"][0]
    report(spend7["unpricedCurrency"]["rows"] == 2
           and spend7["unpricedCurrency"]["rubIfKnown"] is None
           and close(day7["rub"], 2.0) and day7["unpricedRows"] == 2
           and "currency-unknown:2 rows" in spend7["warnings"], "property-07",
           "%d unpriced row(s), rubIfKnown %s, rub %.2f keeps only the priced row" % (
               spend7["unpricedCurrency"]["rows"],
               spend7["unpricedCurrency"]["rubIfKnown"], day7["rub"] or 0.0))

    # Property 8: without a valid price file there is no rate and no tariff.
    rows8 = [task("p8/a", "2026-11-18", 0.0, 3.52, credits=7.258, model="claude-sonnet-4.5"),
             task("p8/b", "2026-11-18", 0.0, 1.0, model="deepseek/flash")]
    broken = build_spend(rows8, [], pricing, False, dates)
    day8 = [item for item in broken["days"] if item["date"] == "2026-11-18"][0]
    report(day8["creditsRub"] is None and day8["usdRub"] is None
           and day8["subscriptionsRub"] is None and day8["estimated"] is False
           and close(day8["totalRub"], 4.52), "property-08",
           "valuation not ok -> credits/usd/subscriptions null, estimated false, "
           "totalRub %.2f = the measured ruble gates only" % (day8["totalRub"] or 0.0))

    # Property 9: the measured fields the rest of the dashboard reads do not move.
    ledger9 = [task("p9/a", "2026-11-18", 10.0, 2.5, credits=4.0,
                    model="plusvibe/x", outcome="merged"),
               task("p9/b", "2026-11-18", 0.0, 1.5, credits=2.0,
                    model="claude-sonnet-4.5", outcome="merged")]
    overhead9 = [session("p9/s", "2026-11-18", 6.0, "routerai", "RUB")]
    snapshot = [(row["key"], row["costRub"], row["costWorkRub"]) for row in ledger9]
    summary9 = build_summary(ledger9, [], [], [], build_overhead(overhead9, ledger9, []),
                             [], pricing=pricing, overhead_rows=overhead9)
    after = [(row["key"], row["costRub"], row["costWorkRub"]) for row in ledger9]
    report(snapshot == after
           and summary9["spend"]["days"]
           and sum(1 for item in summary9["spend"]["days"] if item["totalRub"]) > 0,
           "property-09",
           "cost.totalRub %.4f, overhead.sessionRub %.4f, %d project(s) unchanged after "
           "build_spend; %d row(s) untouched" % (
               summary9["cost"]["totalRub"] or 0.0, summary9["overhead"]["sessionRub"] or 0.0,
               len(summary9["projects"]), len(after)))

    # Property 10: spend, activity and summary carry one list of dates. The
    # window ends at the injected clock, never at the day the check is run, and
    # the same fixture under a far-away clock proves the check is date-free.
    frozen = dt.datetime(2026, 11, 19, 12, tzinfo=dt.timezone.utc)
    summary10 = build_summary(ledger9, [], [], [], build_overhead(overhead9, ledger9, []),
                              [], pricing=pricing, overhead_rows=overhead9, now=frozen)
    summary_dates = [item["start"] for item in summary10["days"]]
    first = summary_dates[0]
    aligned = (len(summary_dates) == 14 and summary_dates[-1] == today
               and [item["date"] for item in summary10["spend"]["days"]] == summary_dates
               and [item["date"] for item in summary10["activity"]["days"]] == summary_dates)
    report(aligned, "property-10",
           "summary.days = spend.days = activity.days: %s..%s, %d date(s)" % (
               first, summary_dates[-1] if summary_dates else "n/a", len(summary_dates)))

    # Property 10b: a clock far from the fixture's rows moves the labels, not the
    # alignment: still one identical list of 14 dates, now ending at that clock.
    far = dt.datetime(2027, 3, 5, 12, tzinfo=dt.timezone.utc)
    summary10b = build_summary(ledger9, [], [], [], build_overhead(overhead9, ledger9, []),
                               [], pricing=pricing, overhead_rows=overhead9, now=far)
    dates10b = [item["start"] for item in summary10b["days"]]
    aligned10b = (len(dates10b) == 14 and dates10b[-1] == "2027-03-05"
                  and [item["date"] for item in summary10b["spend"]["days"]] == dates10b
                  and [item["date"] for item in summary10b["activity"]["days"]] == dates10b)
    report(aligned10b, "property-10b",
           "same fixture at 2027-03-05: %s..%s, %d date(s), all three lists identical" % (
               dates10b[0] if dates10b else "n/a",
               dates10b[-1] if dates10b else "n/a", len(dates10b)))

    # Properties 11-18: the activity year, on the same fixed "today" and
    # synthetic rows. The rows sit inside and on both edges of the year, plus one
    # older than `from` and one newer than `to`.
    rows18 = [task("p11/in", "2026-11-18", 1.0, model="plusvibe/x", outcome="merged"),
              task("p11/old", "2025-01-05", 1.0, model="plusvibe/x", outcome="merged"),
              task("p11/new", "2027-01-05", 1.0, model="plusvibe/x", outcome="merged")]
    overhead18 = [session("p11/s1", "2026-11-18", 4.0, "routerai", "RUB", requests=7),
                  session("p11/s2", "2026-11-16", 2.0, "routerai", "RUB", requests=3)]
    year18 = build_activity_year(rows18, overhead18, pricing, True, today)
    year_dates = [item["date"] for item in year18["days"]]
    by_date = {item["date"]: item for item in year18["days"]}

    # Property 11: every date is exactly one day after the previous one.
    continuous = all(dt.date.fromisoformat(year_dates[index])
                     - dt.date.fromisoformat(year_dates[index - 1]) == dt.timedelta(days=1)
                     for index in range(1, len(year_dates)))
    report(continuous, "property-11",
           "%d dates, each exactly one day after the previous one" % len(year_dates))

    # Property 12: 371 cells and the first date is a Monday.
    monday = dt.date.fromisoformat(year_dates[0]).weekday() == 0
    report(len(year_dates) == 371 and monday, "property-12",
           "days.length %d == 371, first date %s is a Monday: %s" % (
               len(year_dates), year_dates[0], monday))

    # Property 13: activeDays counts days with actions, totalActions sums them.
    expect_active = sum(1 for item in year18["days"] if item["actions"] > 0)
    expect_total = sum(item["actions"] for item in year18["days"])
    report(year18["activeDays"] == expect_active
           and year18["totalActions"] == expect_total and expect_active > 0,
           "property-13",
           "activeDays %d == %d days with actions; totalActions %d == sum %d" % (
               year18["activeDays"], expect_active, year18["totalActions"], expect_total))

    # Property 14: the two maxima are the maxima of their fields.
    expect_max_actions = max(item["actions"] for item in year18["days"])
    measured_spend = [item["spendRub"] for item in year18["days"]
                      if item.get("measured") and item["spendRub"] is not None]
    expect_max_spend = max(measured_spend) if measured_spend else None
    report(year18["maxActions"] == expect_max_actions
           and close(year18["maxSpendRub"], expect_max_spend), "property-14",
           "maxActions %d == max %d; maxSpendRub %s == max measured day %s" % (
               year18["maxActions"], expect_max_actions, year18["maxSpendRub"],
               expect_max_spend))

    # Property 15: a day with no rows is present, with zero actions and no money.
    empty18 = by_date.get("2026-06-01") or {}
    report(bool(empty18) and empty18.get("actions") == 0 and empty18.get("spendRub") is None
           and empty18.get("measured") is False and empty18.get("topRepos") == [],
           "property-15",
           "2026-06-01 present: actions %s, spendRub %s, measured %s" % (
               empty18.get("actions"), empty18.get("spendRub"), empty18.get("measured")))

    # Property 16: a row older than `from` and one newer than `to` are excluded.
    inside = (year18["from"] <= "2026-11-18" <= year18["to"])
    report(inside and "2025-01-05" not in by_date and "2027-01-05" not in by_date
           and "2026-11-18" in by_date, "property-16",
           "year %s..%s keeps 2026-11-18, drops 2025-01-05 and 2027-01-05" % (
               year18["from"], year18["to"]))

    # Property 17: the year prices a day exactly as the 14-day window does. Both
    # are built around the same reference day, so every window day is in the year.
    summary17 = build_summary(rows18, [], [], [], build_overhead(overhead18, rows18, []),
                              [], pricing=pricing, overhead_rows=overhead18)
    window_spend = {item["date"]: item for item in summary17["spend"]["days"]}
    reference17 = summary17["days"][-1]["start"] if summary17["days"] else today
    year17 = build_activity_year(rows18, overhead18, pricing, True, reference17)
    year_by_date = {item["date"]: item for item in year17["days"]}
    shared, mismatched17 = 0, []
    for day, window_entry in window_spend.items():
        year_entry = year_by_date.get(day)
        if year_entry is None:
            continue
        shared += 1
        expect_rub = window_entry["totalRub"] if window_entry["measured"] else None
        if not (close(year_entry["spendRub"], expect_rub)
                and year_entry["measured"] == bool(window_entry["measured"])):
            mismatched17.append(day)
    report(shared == len(window_spend) and not mismatched17, "property-17",
           "%d/%d shared day(s): year spendRub/measured equal the 14-day totalRub within "
           "0.01%s" % (shared, len(window_spend),
                       "" if not mismatched17 else "; differs: " + ", ".join(mismatched17)))

    # Property 18: the window lists stay 14 long after the year is built.
    report(len(summary17["spend"]["days"]) == 14
           and len(summary17["activity"]["days"]) == 14
           and len(summary17["activity"]["year"]["days"]) == 371, "property-18",
           "spend.days %d, activity.days %d, activity.year.days %d" % (
               len(summary17["spend"]["days"]), len(summary17["activity"]["days"]),
               len(summary17["activity"]["year"]["days"])))

    # Property 10.7: a split row's parts win over `currency`, and the remainder
    # is counted in `unverified` instead of either currency.
    mixed_day = "2026-11-17"
    overhead11 = [
        split_session("p11/mixed", mixed_day, 168.4, "deepseek", "USD",
                      {"rub": 167.5, "usd": 0.9}),
        split_session("p11/gap", mixed_day, 168.13, "deepseek", "USD",
                      {"rub": 0.0, "usd": 0.0}, unreconciled=168.13),
    ]
    spend11 = build_spend([], overhead11, no_subs, True, dates)
    day11 = [item for item in spend11["days"] if item["date"] == mixed_day][0]
    report(close(day11["rub"], 167.5) and close(day11["usdRub"], 0.9 * fx)
           and close(spend11["unverified"]["units"], 168.13)
           and spend11["unverified"]["sessions"] == 1
           and "mixed-unreconciled:1" in spend11["warnings"], "property-10.7",
           "parts rub %.2f + usd %.4f -> rub %.2f, usdRub %.4f; unreconciled 168.13 -> "
           "unverified %.2f over %d session(s)" % (
               day11["rub"] or 0.0, day11["usdRub"] or 0.0, day11["rub"] or 0.0,
               day11["usdRub"] or 0.0, spend11["unverified"]["units"],
               spend11["unverified"]["sessions"]))

    # Property 10.9: nothing a session paid disappears between the parts.
    pre_fx = 0.0
    currency_rows = 0
    for row in overhead11:
        parts = session_parts(row)
        pre_fx += parts[0] + parts[1] + parts[2]
        currency_rows += 1
    conserved = (day11["rub"] or 0.0) + (day11["usdRub"] or 0.0) / fx \
        + spend11["unverified"]["units"]
    report(close(conserved, pre_fx) and currency_rows == len(overhead11), "property-10.9",
           "rub %.4f + usd %.4f + unverified %.4f = %.4f == rows' cost %.4f (%d row(s))" % (
               day11["rub"] or 0.0, (day11["usdRub"] or 0.0) / fx,
               spend11["unverified"]["units"], conserved, pre_fx, currency_rows))

    # Property 10.11: unverified money is not a ruble part. One old row priced
    # 50x off its model's median leaves the day with `rub: null` and unmeasured.
    guard_day = "2026-11-18"
    dates12 = dates + ["2026-11-20"]

    def old_split(key, day):
        """A row the paged split figured up cleanly: its `parts` only."""
        row = session(key, day, 0.5, "deepseek", "USD")
        row["model"] = "deepseek/v4"
        row["tokensIn"] = 1000000
        row["parts"] = {"rub": 0.0, "usd": 0.5}
        row["unreconciled"] = 0.0
        return row

    def old_plain(key, day, cost):
        """A row from before the split: priced by its currency, no `parts`."""
        row = session(key, day, cost, "deepseek", "USD")
        row["model"] = "deepseek/v4"
        row["tokensIn"] = 1000000
        return row

    baseline = [old_split("p11/median%d" % index, guard_day) for index in range(6)]
    outlier = old_plain("p11/outlier", guard_day, 25.0)
    # The day carries the six clean 0.50 USD rows and the 50x outlier: the guard
    # is what prices it, and `rub` must start at null the moment it fires.
    spend12 = build_spend([], baseline + [outlier], no_subs, True, dates12)
    day12 = [item for item in spend12["days"] if item["date"] == guard_day][0]
    # The same median, then the outlier alone on a day of its own, where nothing
    # else can price it: `unverified` is its only content and it stays unmeasured.
    only = build_spend([], [old_plain("p11/alone", "2026-11-16", 25.0)]
                       + [old_split("p11/b%d" % index, "2026-11-15")
                          for index in range(6)], no_subs, True, dates12)
    day_only = [item for item in only["days"] if item["date"] == "2026-11-16"][0]
    report(day12["rub"] is None and close(day12["usdRub"], 3.0 * fx)
           and day12["measured"] is True and close(day12["totalRub"], 3.0 * fx)
           and day_only["rub"] is None and day_only["measured"] is False
           and day_only["totalRub"] is None
           and close(spend12["unverified"]["units"], 25.0)
           and close(only["unverified"]["units"], 25.0), "property-10.11",
           "50x outlier 25.00 -> unverified %.2f, rub %s, measured %s, totalRub %.2f "
           "= its six clean rows; alone on its day: rub %s, measured %s, totalRub %s" % (
               spend12["unverified"]["units"], day12["rub"], day12["measured"],
               day12["totalRub"] or 0.0, day_only["rub"], day_only["measured"],
               day_only["totalRub"]))

    # Property 10.12: the estimated block. Two priced dispatches of one model
    # blend into one rate; a session of known tokens is priced by it, and a
    # model with no priced row or a session with no tokens stays null.
    def priced_dispatch(key, model, work, tokens_in, tokens_out, cache=0):
        row = task(key, "2026-11-16", work, model=model)
        row["tokensIn"] = tokens_in
        row["tokensOut"] = tokens_out
        row["cacheRead"] = cache
        return row

    def covered(key, day, model, tokens_in, tokens_out, cache=0, provider="plusvibe"):
        return {"key": key, "kind": "session", "at": day, "repo": "synthetic",
                "provider": provider, "currency": "RUB", "model": model,
                "priced": False, "costRub": None, "requests": 5,
                "tokensIn": tokens_in, "tokensOut": tokens_out, "cacheRead": cache,
                "unpricedReason": "covered-by-residual"}

    # 0.60 RUB over 2 x 100 000 tokens -> 3e-6 RUB/token exactly.
    rates14 = derive_model_rates([priced_dispatch("p10.12/a", "plusvibe/m", 0.40,
                                                  60000, 40000),
                                  priced_dispatch("p10.12/b", "plusvibe/m", 0.20,
                                                  100000, 0) ])
    want_rate = 0.6 / 200000
    # (d) a dollar-priced row is not evidence: `deepseek/` is USD, and its cost
    # would be divided by tokens as if they were rubles, poisoning the blend.
    # (e) `MIN_RATE_TOKENS` is "one row of 100 000+ tokens", not a sum: two
    # 60 000-token rows of one model add up to 120 000 and still derive nothing.
    usd_dispatch = priced_dispatch("p10.12/usd", "deepseek/flash", 5.0, 300000, 0)
    thin_rows = [priced_dispatch("p10.12/t1", "plusvibe/thin", 0.30, 60000, 0),
                 priced_dispatch("p10.12/t2", "plusvibe/thin", 0.30, 60000, 0)]
    rates14c = derive_model_rates([priced_dispatch("p10.12/a", "plusvibe/m", 0.40,
                                                   60000, 40000),
                                   priced_dispatch("p10.12/b", "plusvibe/m", 0.20,
                                                   100000, 0),
                                   usd_dispatch] + thin_rows)
    # (a) a synthetic session of 150 000 tokens -> 0.45 RUB.
    syn = covered("p10.12/s", "2026-11-18", "plusvibe/m", 100000, 50000)
    # (b) a model with no priced row, (c) a session with zero tokens.
    unrated = covered("p10.12/unrated", "2026-11-18", "plusvibe/other", 100000, 50000)
    zero = covered("p10.12/zero", "2026-11-18", "plusvibe/m", 0, 0, 0)
    got_syn = estimate_session_rub(syn, rates14)
    report(close(rates14["plusvibe/m"]["rate"], want_rate, 1e-12)
           and got_syn == 0.45
           and estimate_session_rub(unrated, rates14) is None
           and estimate_session_rub(zero, rates14) is None
           and set(rates14c) == {"plusvibe/m"}
           and close(rates14c["plusvibe/m"]["rate"], want_rate, 1e-12),
           "property-10.12",
           "rate %.3e RUB/token from 2 priced row(s) -> 150 000 tokens = %s RUB; "
           "unrated model %s, zero tokens %s; dollar row and 2 x 60 000 tokens "
           "derive nothing: %s" % (
               rates14["plusvibe/m"]["rate"], got_syn,
               estimate_session_rub(unrated, rates14),
               estimate_session_rub(zero, rates14), sorted(rates14c)))

    # Property 10.13: the estimate never enters a measured number, and it covers
    # the window and nothing else. The same window with and without the covered
    # session keeps days[].totalRub, days[].measured and totalRub identical; the
    # block reports the estimate; two unpriced sessions of a priced model - one
    # inside the window, one a year before it - leave only the inside one; and
    # estimatedRub == sum(estimatedDays[].rub) == sum(estimatedByModel[].rub).
    base14_rows = [priced_dispatch("p10.13/a", "plusvibe/m", 0.40, 60000, 40000),
                   priced_dispatch("p10.13/b", "plusvibe/m", 0.20, 100000, 0)]
    base14_overhead = [session("p10.13/meas", "2026-11-18", 2.0, "routerai", "RUB")]
    without = build_spend(base14_rows, base14_overhead, no_subs, True, dates)
    with_text = build_spend(base14_rows, base14_overhead + [syn], no_subs, True, dates)
    unchanged = (without["totalRub"] == with_text["totalRub"]
                 and [(item["totalRub"], item["measured"]) for item in without["days"]]
                 == [(item["totalRub"], item["measured"]) for item in with_text["days"]]
                 and without["measuredTodayRub"] == with_text["measuredTodayRub"]
                 and without["totalMeasuredTodayRub"] == with_text["totalMeasuredTodayRub"]
                 and without["providers"] == with_text["providers"])
    report(unchanged and with_text["estimatedRub"] == 0.45
           and with_text["estimatedSessions"] == 1
           and without["estimatedRub"] is None
           and [item["date"] for item in with_text["estimatedDays"]] == ["2026-11-18"],
           "property-10.13",
           "totalRub %s unchanged by the estimate; estimatedRub %s over %d session(s), "
           "%d day(s)" % (
               with_text["totalRub"], with_text["estimatedRub"],
               with_text["estimatedSessions"], len(with_text["estimatedDays"])))

    # Property 10.13b: the estimate is limited to the window. `syn` (2026-11-18,
    # 150 000 tokens, 0.45 RUB) is inside `dates`; the same model a year before
    # it is outside. Only the inside one may be counted - Blocker 1's fixture.
    old_session = covered("p10.13/old", "2025-11-18", "plusvibe/m", 100000, 50000)
    windowed = build_spend(base14_rows, base14_overhead + [syn, old_session],
                           no_subs, True, dates)
    windowed_models = [item["model"] for item in windowed["estimatedByModel"]]
    report(windowed["estimatedRub"] == 0.45
           and windowed["estimatedSessions"] == 1
           and [item["date"] for item in windowed["estimatedDays"]] == ["2026-11-18"]
           and sum(item["rub"] for item in windowed["estimatedDays"]) == 0.45
           and "p10.13/old" not in json.dumps(windowed["estimatedDays"])
           and windowed["estimatedDays"] == [{"date": "2026-11-18", "rub": 0.45,
                                              "sessions": 1}]
           and windowed_models == ["plusvibe/m"],
           "property-10.13b",
           "window 2026-11-16..19 + a session a year before: estimatedRub %s, "
           "%d session(s), %d day(s) %s, models %s" % (
               windowed["estimatedRub"], windowed["estimatedSessions"],
               len(windowed["estimatedDays"]),
               [item["date"] for item in windowed["estimatedDays"]], windowed_models))

    # Property 10.13c: estimatedRub == sum(estimatedDays[].rub) ==
    # sum(estimatedByModel[].rub) on a live-shaped fixture: several models over
    # several days of the window, one of them with no derivable rate.
    live_rows = [priced_dispatch("p10.13c/m1", "plusvibe/m", 0.40, 60000, 40000),
                 priced_dispatch("p10.13c/m2", "plusvibe/n", 0.90, 200000, 0)]
    live_overhead = [covered("p10.13c/a", "2026-11-16", "plusvibe/m", 100000, 50000),
                     covered("p10.13c/b", "2026-11-18", "plusvibe/m", 60000, 0),
                     covered("p10.13c/c", "2026-11-17", "plusvibe/n", 100000, 0),
                     covered("p10.13c/d", "2026-11-19", "plusvibe/z", 100000, 0)]
    live_shaped = build_spend(live_rows, live_overhead, no_subs, True, dates)
    sum_days = sum(item["rub"] for item in live_shaped["estimatedDays"])
    sum_models = sum(item["rub"] or 0.0 for item in live_shaped["estimatedByModel"])
    unrated_model = [item for item in live_shaped["estimatedByModel"]
                     if item["model"] == "plusvibe/z"]
    report(close(live_shaped["estimatedRub"], sum_days)
           and close(live_shaped["estimatedRub"], sum_models)
           and live_shaped["estimatedSessions"] == 3
           and len(live_shaped["estimatedDays"]) == 3
           and unrated_model == [{"model": "plusvibe/z", "rate": None, "rows": None,
                                  "tokens": None, "rub": None, "sessions": 1,
                                  "confidence": None}],
           "property-10.13c",
           "estimatedRub %.4f == sum(days) %.4f == sum(models) %.4f over %d "
           "session(s); unrated model kept as %s" % (
               live_shaped["estimatedRub"] or 0.0, sum_days, sum_models,
               live_shaped["estimatedSessions"],
               [(item["model"], item["rate"], item["rub"], item["sessions"])
                for item in live_shaped["estimatedByModel"]]))

    # Property 10.14: `spend.range` carries `estimatedDays` and
    # `estimatedDayCount`, the same integer under both names. The chart
    # caption reads `range.estimatedDays`; a rename that kept only the new
    # name left that read undefined and the caption silently printed 0. The
    # key set is asserted explicitly so a future rename fails here rather
    # than in the browser.
    range_keys = set(with_text["range"])
    range_est = with_text["range"].get("estimatedDays")
    range_count = with_text["range"].get("estimatedDayCount")
    report("estimatedDays" in range_keys
           and "estimatedDayCount" in range_keys
           and type(range_est) is int and type(range_count) is int
           and range_est == range_count,
           "property-10.14",
           "range keys %s; estimatedDays %r == estimatedDayCount %r (%s)" % (
               sorted(range_keys), range_est, range_count,
               type(range_est).__name__))

    if failures:
        print("SELFTEST-SPEND failed: %d propert(ies)" % failures, file=sys.stderr)
    return failures


def selftest_overhead(path):
    """Fixture checks for the overhead contract, one line per property.

    The fixture is the owner test of tasks 1 and 2: it exercises the counting
    rules the producer and the UI rely on, and any failing property exits 1.
    """
    cache = SourceCache()
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-12s %s" % ("[ok]  " if ok else "[fail]", name, text))

    try:
        rows, _ = load_overhead(cache, path, strict=True)
    except DataError as exc:
        report(False, "load", str(exc))
        print("SELFTEST-OVERHEAD failed", file=sys.stderr)
        return 1
    report(True, "load", "%d row(s) from %s" % (len(rows), os.path.basename(path)))

    overhead = build_overhead(rows, [], [])

    # Property 3: an unknown price stays unknown, and money measured inside the
    # residual is covered, not missing. Kiro rows are credits, not sessions.
    unpriced_honest = all(row.get("costRub") is None for row in rows if not row.get("priced"))
    unique_sessions = {row["key"] for row in rows if row.get("kind") == "session"}
    denominator = overhead["sessions"] - overhead["coveredSessions"]
    expected_coverage = round(100.0 * overhead["pricedSessions"] / denominator, 2) \
        if denominator > 0 else None
    counts_close = (overhead["unpricedSessions"] + overhead["coveredSessions"]
                    + overhead["pricedSessions"] == overhead["sessions"])
    report(unpriced_honest and counts_close
           and overhead["sessions"] == len(unique_sessions)
           and overhead["coveragePct"] == expected_coverage, "property-3",
           "priced=false => costRub null; unpriced %d + covered %d + priced %d == sessions %d; "
           "coverage %s; kiro rows add no session" % (
               overhead["unpricedSessions"], overhead["coveredSessions"],
               overhead["pricedSessions"], overhead["sessions"],
               "n/a" if overhead["coveragePct"] is None else "%.2f%%" % overhead["coveragePct"]))

    # Property 6: a truncated page is not a sum, and its reason is visible.
    paged = [row for row in rows if row.get("unpricedReason") == "paged-out"]
    warnings_text = " | ".join(overhead["warnings"])
    report(bool(paged) and all(row.get("costRub") is None for row in paged)
           and "paged-out" in warnings_text, "property-6",
           "%d paged-out row(s): costRub null and the reason is in warnings" % len(paged))

    # Property 2 (row level): a priced residual closes its own day.
    checked, identity_ok = [], True
    for row in rows:
        if row.get("kind") != "residual" or not row.get("priced"):
            continue
        cost_rub = row.get("costRub")
        dispatches_rub = row.get("dispatchesRub")
        provider_total = row.get("providerTotalRub")
        if cost_rub is None or dispatches_rub is None or provider_total is None:
            identity_ok = False
            continue
        checked.append(row["at"])
        if abs(cost_rub + dispatches_rub - provider_total) > 0.01:
            identity_ok = False
    report(bool(checked) and identity_ok, "property-2",
           "%d priced day(s): costRub + dispatchesRub == providerTotalRub within 0.01 (%s)" % (
               len(checked), ", ".join(checked) or "none"))

    # Property 5: passing the overhead block changes neither perMergedRub nor the
    # task cost of a single ledger row.
    ledger = [
        {"key": "fixture/t1", "repo": "fixture", "task": "t1", "outcome": "merged",
         "costReported": 1, "costRub": 5.0, "costWorkRub": 3.0,
         "costGateRoutineRub": 1.0, "costGateDeepRub": 1.0,
         "createdAt": "2026-11-17T10:00:00Z", "createdAtParsed": "2026-11-17T10:00:00+00:00"},
        {"key": "fixture/t2", "repo": "fixture", "task": "t2", "outcome": "merged",
         "costReported": 1, "costRub": 2.5, "costWorkRub": 2.5,
         "costGateRoutineRub": 0.0, "costGateDeepRub": 0.0,
         "createdAt": "2026-11-17T12:00:00Z", "createdAtParsed": "2026-11-17T12:00:00+00:00"},
    ]
    before = [(row["key"], row["costRub"]) for row in ledger]
    without = build_summary(ledger, [], [], [], build_overhead([], [], []), [])
    with_overhead = build_summary(ledger, [], [], [], overhead, [])
    report(without["cost"]["perMergedRub"] == with_overhead["cost"]["perMergedRub"]
           and without["cost"]["totalRub"] == with_overhead["cost"]["totalRub"]
           and before == [(row["key"], row["costRub"]) for row in ledger], "property-5",
           "perMergedRub stays %s and task costRub stays untouched" % (
               with_overhead["cost"]["perMergedRub"],))

    # Requirement 2.8/2.9: only plusvibe-window dispatches make taskRub, the
    # bill takes every source, and the day comes from startedAt.
    dispatches = [
        {"repo": "fixture", "role": "work", "startedAt": "2026-11-17T08:00:00Z",
         "day": "2026-11-17", "costRub": 10.0, "costSource": "plusvibe-window"},
        {"repo": "fixture", "role": "work", "startedAt": "2026-11-16T23:55:00Z",
         "day": "2026-11-16", "costRub": 2.5, "costSource": "direct"},
        # Outside the overhead period: must not leak into the task bill.
        {"repo": "fixture", "role": "work", "startedAt": "2026-11-10T09:00:00Z",
         "day": "2026-11-10", "costRub": 99.0, "costSource": "plusvibe-window"},
        {"repo": "fixture", "role": "gate:routine", "startedAt": "2026-11-17T09:00:00Z",
         "day": "2026-11-17", "costRub": None, "costSource": "plusvibe-window"},
    ]
    priced = build_overhead(rows, ledger, dispatches)
    day17 = [day for day in priced["perDay"] if day["at"] == "2026-11-17"]
    report(priced["taskRub"] == 10.0 and priced["taskBillRub"] == 12.5
           and priced["taskRows"] == 3 and priced["taskPricedRows"] == 2
           and bool(day17) and day17[0]["taskRub"] == 10.0
           and priced["billTotalRub"] is not None, "task-attribution",
           "taskRub %s (plusvibe-window only), taskBillRub %s (all sources), %d/%d priced row(s), "
           "perDay taskRub %s, bill %s, share %s" % (
               priced["taskRub"], priced["taskBillRub"], priced["taskPricedRows"],
               priced["taskRows"], day17[0]["taskRub"] if day17 else "n/a",
               priced["billTotalRub"], priced["shareOfBillPct"]))

    # The duplicate key case: the last row wins and the file says so.
    keys = [row["key"] for row in rows]
    duplicate_keys = sorted({key for key in keys if keys.count(key) > 1})
    report(bool(duplicate_keys)
           and all("overhead-duplicate-key: %s" % key in overhead["warnings"]
                   for key in duplicate_keys)
           and len(set(keys)) < len(rows), "duplicate-key",
           "%d repeated key(s) kept the last row and are reported" % len(duplicate_keys))

    # Requirement 2.1/2.3/2.4: per-project overhead comes from perRepo, a repo
    # absent from it gets null and never 0, credits stay their own unit, and the
    # account residual is not spread over repos. The sum identity is checked on
    # the live payload in selftest(); here the arithmetic is pinned to a fixture.
    repo_projects = build_projects(ledger, [], priced)
    by_name = {item["repo"]: item for item in repo_projects}
    with_sessions = by_name.get("cinderhold") or {}
    orbital = by_name.get("orbital") or {}
    ledger_only = by_name.get("fixture") or {}
    summed = _sum_known([item["overheadRub"] for item in repo_projects])
    identity_ok = (summed is None and priced["sessionRub"] is None) or (
        summed is not None and priced["sessionRub"] is not None
        and abs(summed - priced["sessionRub"]) <= 0.01)
    no_rows = build_projects(
        [{"repo": "no-sessions-at-all", "outcome": "merged", "costReported": 1,
          "costRub": 1.0}], [], priced)[0]
    report(with_sessions.get("overheadRub") == 16.75
           and with_sessions.get("overheadSessions") == 3
           and with_sessions.get("overheadPricedSessions") == 2
           and with_sessions.get("overheadCredits") is None
           and orbital.get("overheadCredits") == 1.2
           and orbital.get("overheadRub") is None
           and orbital.get("overheadSessions") == 1
           and ledger_only.get("costRub") == 7.5
           and all(ledger_only.get(field) is None for field, _ in OVERHEAD_PROJECT_FIELDS)
           and identity_ok
           and all(no_rows.get(field) is None for field, _ in OVERHEAD_PROJECT_FIELDS),
           "property-2.1", "cinderhold %s RUB / %s sessions, orbital %s cr; "
           "sum overheadRub %s == sessionRub %s; a repo without overhead rows gets null, not 0" % (
               with_sessions.get("overheadRub"), with_sessions.get("overheadSessions"),
               orbital.get("overheadCredits"),
               summed, priced["sessionRub"]))

    if failures:
        print("SELFTEST-OVERHEAD failed: %d propert(ies)" % failures, file=sys.stderr)
        return 1
    print("SELFTEST-OVERHEAD ok")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Read-only dashboard for the harness feedback loop (stdlib only).")
    parser.add_argument("--port", type=int, default=8787, help="port (default 8787)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument("--state-dir", default=DEFAULT_STATE_DIR,
                        help="directory holding harness-ledger.jsonl, harness-rules.jsonl "
                             "and harness-reviews/ (default %s)" % DEFAULT_STATE_DIR)
    parser.add_argument("--evals", default=DEFAULT_EVALS,
                        help="eval runs JSONL (default %s)" % DEFAULT_EVALS)
    parser.add_argument("--credits-pricing", metavar="PATH",
                        help="Kiro price file to value credits with "
                             "(default <state-dir>/%s)" % PRICING_FILE)
    parser.add_argument("--no-run", action="store_true",
                        help="disable eval runs from the page (POST /api/eval-run)")
    parser.add_argument("--selftest", action="store_true",
                        help="parse every source, print counts, exit non-zero on a problem")
    parser.add_argument("--selftest-overhead", metavar="FIXTURE",
                        help="check the overhead contract against a JSONL fixture "
                             "(one line per property, exit non-zero on a failure)")
    args = parser.parse_args(argv)

    if args.selftest_overhead:
        return selftest_overhead(os.path.abspath(args.selftest_overhead))

    paths = resolve_paths(os.path.abspath(args.state_dir), os.path.abspath(args.evals),
                          args.credits_pricing)

    if args.selftest:
        return selftest(paths)

    DashboardHandler.paths = paths
    loopback = args.host in ("127.0.0.1", "localhost", "::1")
    DashboardHandler.allow_run = (not args.no_run) and loopback
    DashboardHandler.started_at = dt.datetime.now(dt.timezone.utc)
    try:
        server = DashboardServer((args.host, args.port), DashboardHandler)
    except OSError as exc:
        print("cannot bind %s:%d - %s" % (args.host, args.port, exc), file=sys.stderr)
        return 2

    print("harness-dashboard %s  read-only" % VERSION)
    print("  url     http://%s:%d" % (args.host, args.port))
    print("  ledger  %s" % paths["ledger"])
    print("  rules   %s" % paths["rules"])
    print("  reviews %s" % paths["reviews_dir"])
    print("  evals   %s%s" % (paths["evals"], "" if os.path.exists(paths["evals"]) else "  (missing, empty state)"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        # A killed dashboard must not leave an eval process tree behind.
        EVAL_JOBS.cancel_all()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
