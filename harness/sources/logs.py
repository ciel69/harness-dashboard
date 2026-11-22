"""The log source: what went wrong in the runtime logs, how often, and where.

`docs/telemetry-plane.md` section 5.5 and `.opencode/specs/telemetry-plane`
requirement 10.1/2.3: the logs are the *third* source. A tool error comes from
the transcript, the turn error from the span, and only what neither of them
carries - provider limits, request retries, dropped connections - comes from
the runtime log. The log **adds** `error_event` rows; it never decides the
`status` of a span that has already been written (section 5.5, rule 3).

Two files, one question, two shapes:

* `~/.local/share/opencode/log/opencode.log` - **logfmt**
  (`timestamp=… level=WARN message="mcp transport error" run=… directory=…`),
  where a quoted value is a JSON-escaped string and unquoted values are bare;
* `~/.kiro/logs/*/kiro.log` - one JSON object per line
  (`{"timestamp":…,"level":"error","message":…,"conversationId":…}`).

The reader (this file) counts; what a line *means* lives in
`sources/logclass.py` (the six classes, the retry test, the address) and how a
line is split lives in `sources/logfmt.py`. Three modules, one source, because
the module budget is 400 lines each and the three questions are genuinely
different.

A malformed line is counted (`malformed`) and skipped: one broken line in a
48 MB file must not cost the other 118 000.

Speed. The live opencode log is ~48 MB and the spec's bar is a full parse under
two seconds (measured: 1.3 s for the whole file with the report, 2.2 s before
the prefilter). Two things make that possible, and neither changes a number:
the reader skips a line that cannot be an error (no `level=WARN|ERROR`, no
`error=`) before the splitter touches it, and no parsed record outlives its
line. `events=` keeps the row list the screen of task 19 renders, capped,
because 46 000 stack traces would be a gigabyte for a screen that shows ten.

Read-only by construction: it opens a log for reading, lists a directory and
never writes. It answers no money question (section 5.5, rule 3).
"""
import os

from harness.sources import logfmt
from harness.sources.base import Problem, SourceResult, file_fingerprint
from harness.sources.logclass import (
    ERROR_CLASSES,
    ERROR_CLASS_UNKNOWN,
    FULL_KEYS,
    WITHOUT_SESSION,
    address_of,
    address_pair,
    classify,
    is_retry,
    raw_text_of,
    timestamp_of,
)
from harness.util.timeutil import day_of

# Where the two runtimes keep their logs on this machine. A caller passes its
# own path; these are the defaults `probe()` and `collect()` use.
OPENCODE_LOG = os.path.join(os.path.expanduser("~"), ".local", "share", "opencode", "log")
KIRO_LOGS = os.path.join(os.path.expanduser("~"), ".kiro", "logs")
OPENCODE_LOG_NAME = "opencode.log"
KIRO_LOG_NAME = "kiro.log"
# A caller with a fixture or a second profile points the read at its own log.
LOGS_ENV = "HARNESS_OPENCODE_LOG"

# A ceiling on `events`: the row list is for a screen, and a stack trace per
# error would turn the report into a copy of the log. Counts are never capped.
MAX_EVENTS = 5000

# The key set the classifier and the address reader look at: the splitter keeps
# these and drops the rest, so a 48 MB log never becomes a 48 MB dict list.
KEYS = logfmt.FAST_KEYS

# The prefilter: a line that carries none of these cannot be an error or a
# retry, so it is counted and dropped before the splitter touches it. Measured
# on the 48 MB opencode log: 44 865 of 118 819 lines survive, and the skips are
# `cli starting`, `watcher started/stopped`, `Sent HTTP response`. The two
# spellings per level cover logfmt (`level=WARN`) and JSON (`"level":"warn"`),
# and the spaced form catches a writer that pads the colon.
_CANDIDATE_MARKERS = (
    "level=WARN", "level=ERROR", "level=FATAL", "error=", "retry",
    '"level":"warn"', '"level":"error"', '"level":"fatal"', '"error":',
    '"level": "warn"', '"level": "error"', '"level": "fatal"', '"error": ',
)

# `parse_line`, `parse_json`, `parse_logfmt` and `unquote` are the splitter's,
# re-exported so a caller of this source never has to know it was split in two.
parse_line = logfmt.parse_line
parse_json = logfmt.parse_json
parse_logfmt = logfmt.parse_logfmt
unquote = logfmt.unquote


def fingerprint(path):
    """`(mtime_ns, size)` of one log file, or None when it is absent."""
    return file_fingerprint(path)


def can_be_error(line):
    """True when a raw line may be an error or a retry, before it is parsed.

    An INFO line about a watcher has no `level=WARN` and no `error=`, so parsing
    it is work whose answer is already known. A line this rejects still counts
    in `lines`; only the expensive split is skipped.
    """
    for marker in _CANDIDATE_MARKERS:
        if marker in line:
            return True
    return False


def _empty_report(present):
    """The report of a log: counts, the per-address map, and the row list."""
    return {
        "present": present,
        "lines": 0,
        "malformed": 0,
        "errors": 0,
        "retries": 0,
        "counts": {name: 0 for name in ERROR_CLASSES + (ERROR_CLASS_UNKNOWN,)},
        "without_session": 0,
        "retries_without_session": 0,
        "sessions": {},
        # `{day: {address: {class: n}}}` and `{day: {address: n}}`: the same counts
        # split by the day of the line, uncapped (the event list is not), so a
        # window can be scoped without re-reading the file. `undated` is a line
        # with no timestamp; it belongs to no window but the whole log.
        "days": {},
        "retry_days": {},
        "events": [],
        "events_truncated": False,
    }


def _fold(report, record, keep_events):
    """Count one parsed line into `report`; the inner loop of the parse.

    The prose of the line is built once and handed to both `classify` and
    `is_retry`: measured on the 48 MB log, joining it twice was 0.3 s of the
    parse on its own.
    """
    text = raw_text_of(record)
    error_class = classify(record, text)
    retried = is_retry(record, error_class=error_class, text=text)
    address = address_of(record)
    day = day_of(timestamp_of(record))
    if retried:
        report["retries"] += 1
        row = report["retry_days"].setdefault(day, {})
        row[address] = row.get(address, 0) + 1
        if address == WITHOUT_SESSION:
            report["retries_without_session"] += 1
    if error_class is None:
        return
    report["errors"] += 1
    counts = report["counts"]
    counts[error_class] = counts.get(error_class, 0) + 1
    if address == WITHOUT_SESSION:
        report["without_session"] += 1
    bucket = report["sessions"].get(address)
    if bucket is None:
        bucket = report["sessions"][address] = {}
    bucket[error_class] = bucket.get(error_class, 0) + 1
    by_day = report["days"].setdefault(day, {}).setdefault(address, {})
    by_day[error_class] = by_day.get(error_class, 0) + 1
    if keep_events:
        if len(report["events"]) < MAX_EVENTS:
            directory, run = address_pair(record)
            report["events"].append({
                "session": address,
                "error_class": error_class,
                "timestamp": timestamp_of(record),
                "directory": directory,
                "run": run,
            })
        else:
            report["events_truncated"] = True


def read_log(path, keep_events=True):
    """Parse one log file into a report; a missing file is `present=False`.

    The report is counts and addresses, not messages: `counts` per
    `error_class`, `retries` counted apart, `malformed` for the lines that did
    not parse, and `sessions` - `{address: {class: count}}` - so "what went
    wrong, how often, and where" is answerable without holding the file. The
    address of a line with no `directory` and no `run` is `without-session`,
    never a session guessed from the timestamp.

    `events` keeps one row per error line, capped at `MAX_EVENTS`: that is the
    list row the screen of task 19 renders, and a `drain` error carrying a whole
    stack trace is exactly why the list is not the whole file.
    """
    report = _empty_report(present=False)
    try:
        handle = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        return report
    report["present"] = True
    try:
        with handle:
            for line in handle:
                report["lines"] += 1
                if not can_be_error(line):
                    continue
                record = parse_line(line, keys=KEYS)
                if record is None:
                    if line.strip():
                        report["malformed"] += 1
                    continue
                _fold(report, record, keep_events)
    except OSError:
        # A log rotated away mid-read is the lines read so far, not a crash:
        # what was counted before the file moved is still a fact.
        pass
    return report


def kiro_log_paths(root=KIRO_LOGS):
    """Every `<root>/*/kiro.log`, sorted; an empty list when `root` is absent."""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [
        os.path.join(root, name, KIRO_LOG_NAME)
        for name in names
        if os.path.isfile(os.path.join(root, name, KIRO_LOG_NAME))
    ]


def merge(reports):
    """Sum several reports into one; `present` is True when any input was read."""
    merged = _empty_report(present=False)
    for report in reports:
        if not report:
            continue
        merged["present"] = merged["present"] or bool(report.get("present"))
        for key in ("lines", "malformed", "errors", "retries",
                    "without_session", "retries_without_session"):
            merged[key] += int(report.get(key, 0) or 0)
        for name in ERROR_CLASSES + (ERROR_CLASS_UNKNOWN,):
            merged["counts"][name] += int(report["counts"].get(name, 0) or 0)
        for address, bucket in report.get("sessions", {}).items():
            target = merged["sessions"].setdefault(address, {})
            for error_class, count in bucket.items():
                target[error_class] = target.get(error_class, 0) + count
        for key in ("days", "retry_days"):
            for day, addresses in (report.get(key) or {}).items():
                target = merged[key].setdefault(day, {})
                for address, value in addresses.items():
                    if isinstance(value, dict):
                        slot = target.setdefault(address, {})
                        for error_class, count in value.items():
                            slot[error_class] = slot.get(error_class, 0) + count
                    else:
                        target[address] = target.get(address, 0) + value
        merged["events_truncated"] = (
            merged["events_truncated"] or bool(report.get("events_truncated")))
        room = MAX_EVENTS - len(merged["events"])
        events = report.get("events") or []
        if room > 0:
            merged["events"].extend(events[:room])
        if len(events) > max(room, 0):
            merged["events_truncated"] = True
    return merged


def logs_problem(detail, path=""):
    """One `logs-unreadable` problem: a log that is there and cannot be read."""
    return Problem(code="logs-unreadable", source=path, detail=detail)


def probe(opencode_path=OPENCODE_LOG, kiro_root=KIRO_LOGS):
    """`{available, paths}` - whether the logs are on disk and where.

    An absent log is `available: False` with an empty path list: an empty
    state, never an error (`telemetry-plane.md` 8.3).
    """
    paths = []
    if opencode_path:
        candidate = os.path.join(opencode_path, OPENCODE_LOG_NAME) \
            if os.path.isdir(opencode_path) else opencode_path
        if os.path.isfile(candidate):
            paths.append(candidate)
    if kiro_root:
        paths.extend(kiro_log_paths(kiro_root))
    return {"available": bool(paths), "paths": paths}


def resolve_logs(state_dir=None):
    """`(opencode_path, kiro_root)` one board run reads: env, state dir, then home.

    Mirrors `sessions.resolve_store`: `$HARNESS_OPENCODE_LOG` wins outright, a
    state dir that carries its own `opencode.log` (a fixture, a second profile)
    is read alone, and only then are the owner's real logs taken - so a fixture
    state dir can never pick up the machine's 34 MB of someone else's errors.
    """
    override = os.environ.get(LOGS_ENV)
    if override:
        return override, ""
    own = os.path.join(state_dir, OPENCODE_LOG_NAME) if state_dir else None
    if own and os.path.isfile(own):
        return own, ""
    return OPENCODE_LOG, KIRO_LOGS


def collect(opencode_path=OPENCODE_LOG, kiro_root=KIRO_LOGS, cache=None):
    """Every runtime log on this machine as one `SourceResult`.

    `opencode_path` is a file (its own log) or a directory (where
    `opencode.log` sits); `kiro_root` is the directory of `<id>/kiro.log`
    folders. Anything missing contributes nothing: the report is an empty
    state, `present=False`, and no figure is invented. A problem is emitted
    only for a path that exists and still cannot be read.

    With a `cache` the parse is kept under the files' fingerprints: a board
    request over unchanged logs pays two `stat` calls, not 1.4 s of parsing.
    """
    paths = probe(opencode_path, kiro_root)["paths"]
    if cache is None:
        return _collect(paths)
    return cache.derived(("logs", tuple(paths)),
                         tuple(fingerprint(path) for path in paths),
                         lambda: _collect(paths))


def _collect(paths):
    """Parse every path in `paths` into one merged report."""
    reports, problems = [], []
    for path in paths:
        report = read_log(path, keep_events=True)
        if not report["present"]:
            if os.path.exists(path):
                problems.append(logs_problem("logs unreadable: %s" % path, path))
            continue
        reports.append(report)
    merged = merge(reports)
    return SourceResult(data=merged, problems=problems, present=merged["present"])
