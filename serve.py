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
import datetime as dt
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

VERSION = "1.0.0"

DEFAULT_STATE_DIR = os.path.join(os.path.expanduser("~"), ".config", "opencode", "state")
DEFAULT_EVALS = r"E:\my-projects\harness-lab\evals.jsonl"

LEDGER_FILE = "harness-ledger.jsonl"
RULES_FILE = "harness-rules.jsonl"
REVIEWS_DIR = "harness-reviews"
EVAL_SCRIPT = r"E:\my-projects\harness-lab\run_eval.ps1"
ORCA_ORCH = os.path.join(os.path.expanduser("~"), ".config", "opencode", "scripts", "orca-orch.ps1")
ORCA_STATE = os.path.join(os.path.expanduser("~"), ".config", "opencode", "state", "orca-orch.json")
FIXTURE_REPO = "harness-lab-fixture"
EVAL_TIMEOUT_SEC = 600


# Limits are the ones the repo policy states. They live here so the status chips
# and the violation counts cannot drift apart from the numbers the UI prints.
WORK_LIMIT_MINUTES = 30.0        # "no dispatch over 30 minutes"
FIX_SHARE_LIMIT_PCT = 10.0       # fix-round share ceiling
FIRST_GATE_LIMIT_MINUTES = 90.0  # time box to the first gate
MIN_SAMPLE = 5                   # below this a percentage is not trustworthy

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

STATIC_FILES = {
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/README.md": ("README.md", "text/plain; charset=utf-8"),
}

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

RULES_REQUIRED = ("id", "status", "metric", "text")
RULE_STATUSES = ("legacy", "proposed", "active", "reverted")

EVALS_REQUIRED = ("run", "task", "result", "at")
EVAL_RESULTS = ("pass", "fail")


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


def resolve_paths(state_dir, evals_path):
    return {
        "state_dir": state_dir,
        "ledger": os.path.join(state_dir, LEDGER_FILE),
        "rules": os.path.join(state_dir, RULES_FILE),
        "reviews_dir": os.path.join(state_dir, REVIEWS_DIR),
        "evals": evals_path,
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


# --------------------------------------------------------------------------- #
# summary
# --------------------------------------------------------------------------- #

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


def build_specs(rows):
    """Per-spec totals. Rubles and tokens follow the same rules as everywhere:
    only priced rows carry a price, and coverage is reported next to the sum."""
    groups = {}
    for row in rows:
        key, name = spec_name(row.get("spec"))
        bucket_key = f"{row.get('repo') or ''}/{key}"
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
        bucket["perMergedRub"] = (
            round4(bucket["costRub"] / bucket["pricedMerged"])
            if bucket["costRub"] is not None and bucket["pricedMerged"] else None)
        specs.append(bucket)

    specs.sort(key=lambda item: (-(item["costRub"] or 0), -item["tasks"]))
    return specs


def build_projects(rows, specs):
    """Per-repo totals plus the specs that make them up. Same rules as the spec
    table: rubles only from priced rows, coverage next to the sum."""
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

    out = []
    for repo, bucket in projects.items():
        bucket["specs"] = len(by_repo.get(repo, []))
        bucket["costRub"] = round4(bucket["costRub"]) if bucket["priced"] else None
        bucket["workRub"] = round4(bucket["workRub"]) if bucket["priced"] else None
        bucket["gateRub"] = round4(bucket["gateRub"]) if bucket["priced"] else None
        bucket["tokens"] = bucket["tokens"] if bucket["tasksWithTokens"] else None
        bucket["perMergedRub"] = (
            round4(bucket["costRub"] / bucket["pricedMerged"])
            if bucket["costRub"] is not None and bucket["pricedMerged"] else None)
        bucket["specList"] = by_repo.get(repo, [])
        out.append(bucket)

    out.sort(key=lambda item: (-(item["costRub"] or 0), -item["tasks"]))
    return out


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


def build_summary(rows, rules, reviews, evals, warnings):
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

    now = dt.datetime.now(dt.timezone.utc)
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

    return {
        "generatedAt": now.isoformat().replace("+00:00", "Z"),
        "window": window,
        "specs": build_specs(rows),
        "projects": build_projects(rows, build_specs(rows)),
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
        },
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


def build_state(paths, cache=None):
    cache = cache or SourceCache()
    ledger, ledger_problems = load_ledger(cache, paths["ledger"])
    rules, rule_problems = load_rules(cache, paths["rules"])
    reviews, review_problems = load_reviews(cache, paths["reviews_dir"])
    evals, eval_problems = load_evals(cache, paths["evals"])
    warnings = ledger_problems + rule_problems + review_problems + eval_problems
    summary = build_summary(ledger, rules, reviews, evals, ledger_problems)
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
        },
        "ledger": ledger,
        "rules": rules,
        "reviews": reviews,
        "evals": evals,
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

    def _read_static(self, name):
        path = os.path.join(BASE_DIR, name)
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
                body = self._read_static(name)
                if body is None:
                    self._json(404, {"error": "not found: %s" % route})
                    return
                self._send(200, body, content_type)
                return
            self._json(404, {"error": "not found: %s" % route,
                             "routes": ["/", "/api/state", "/health", "/styles.css", "/app.js", "/README.md"]})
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
    parser.add_argument("--no-run", action="store_true",
                        help="disable eval runs from the page (POST /api/eval-run)")
    parser.add_argument("--selftest", action="store_true",
                        help="parse every source, print counts, exit non-zero on a problem")
    args = parser.parse_args(argv)

    paths = resolve_paths(os.path.abspath(args.state_dir), os.path.abspath(args.evals))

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
