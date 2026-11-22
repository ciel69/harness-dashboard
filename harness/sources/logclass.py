"""What one log line *means*: its `error_class`, whether it is a retry, where it happened.

`docs/telemetry-plane.md` section 5.5 and `.opencode/specs/telemetry-plane`
requirement 10.1. `sources/logs.py` reads and counts; this module decides. They
are apart because the module budget is 400 lines and because they answer two
different questions: "which bytes did the log hold" and "which of six classes
does this line belong to". A classifier change never touches the reader, and a
reader change never re-decides a class.

Three decisions are encoded here, and the reason each exists:

* **An `ECONNRESET` from an MCP server is `mcp`, not `provider-5xx`.** Measured
  20.11.2026: 50 223 of the resets in the opencode log are SSE streams of the
  `wiki`/`mcp-obsidian` servers. A broken MCP server is not a broken provider,
  and classifying it as one is the whole reason `provider_5xx_per_1k` would lie.
  Only a line the MCP branch claims is `mcp`; a transport error *outside* MCP
  stays `transport`.
* **`429` and `retrying` are counted apart.** A retry is the provider working,
  a 429 is the provider refusing; one number cannot say both (requirement 10.1).
* **A line with no `directory` and no `run` gets no address.** It lands in the
  `without-session` bucket instead of being attributed to a session by
  timestamp proximity: a guess by the minute is worse than an honest label
  (section 5.5, rule 2).

**`status` of a span is never derived here.** The log adds `error_event` rows;
it cannot redecide a status already written (section 5.5, rule 3), which is why
nothing in this module returns a status - only a class.

Read-only by construction: no file, no connection, no import beyond the splitter.
"""
import re

from harness.sources import logfmt

# The six classes `error_class` is allowed to take (`docs/telemetry-plane.md`
# 5.5), plus the honest `unknown` for an error the line names but the table does
# not. `unknown` is a class, not a bucket of guesses: it says "error, and I
# cannot tell which".
ERROR_CLASSES = (
    "provider-5xx",
    "usage-limit",
    "timeout",
    "transport",
    "mcp",
    "catalog",
)
ERROR_CLASS_UNKNOWN = "unknown"

# The bucket a line without `directory` and without `run` lands in. It is never
# a session id and never a made-up one: it is the address "no address".
WITHOUT_SESSION = "without-session"

# The transport codes a network error is spelled with, either bare or as
# `TypeError: ECONNRESET: …` inside a quoted message. The `*error` spellings are
# Kiro's: it names the class (`ServerConnectionResetError: aborted`) where
# Node spells the code, and a reset is the connection either way.
TRANSPORT_CODES = (
    "econnreset",
    "econnrefused",
    "etimedout",
    "epipe",
    "ehostunreach",
    "enetunreach",
    "enotfound",
    "eai_again",
    "socket hang up",
    "socket connection was closed",
    "serverconnectionreseterror",
    "connectionreseterror",
)

# Words that make a line an MCP line even when the runtime forgot `server=`.
# The opencode log names the transport in the *message* (`mcp transport error`,
# `mcp http request failed`, `retrying MCP connect`), the kiro log names the
# client in a `[KiroAgent] Remote MCP client` line.
MCP_MARKERS = ("mcp", "model context protocol")

# Words that make a line a model-catalogue failure (`models.dev`, the model and
# price table) rather than a provider failure: the catalogue is a static list,
# and it being unreachable is not the model's provider refusing.
CATALOG_MARKERS = ("models.dev", "catalog", "catalogue", "model list", "model index")

# Words a quota refusal is spelled with. `Usage limit reached`, `QuotaExceeded`
# and Kiro's `MONTHLY_REQUEST_COUNT` all land here; a 429 is checked separately.
USAGE_LIMIT_MARKERS = (
    "usage limit",
    "usagelimit",
    "quotaexceeded",
    "quota exceeded",
    "too many requests",
    "rate limit",
    "monthly_request_count",
    "request limit",
)

TIMEOUT_MARKERS = ("timeout", "timedout", "timed out")

# The error *name* a timeout is spelled with. Kiro names it in `name` next to a
# `code` of `ECONNRESET`; the code is the connection, the name is why it ended,
# so the name is read on its own and outranks a transport code.
TIMEOUT_NAMES = ("timeouterror", "timeout error")

# Words a retry is spelled with. Counted apart from a 429 (section 5.5): this is
# the provider *working*, not refusing.
RETRY_MARKERS = ("retrying", "retry", "isretry")

# The keys an address is looked for in, in order. `directory` and `run` are the
# two the spec names; `sessionID`/`conversationId` are what the runtimes
# actually carry, and a line with one of them is no longer unaddressed. A session
# id outranks `run` (an OpenCode process id, not a session): a line that names
# its session must land on that session, so the panel can open it.
DIRECTORY_KEYS = ("directory", "workspaceDirectory", "cwd")
RUN_KEYS = ("sessionID", "conversationId", "rootConversationId", "run")

# Keys whose value is prose worth matching on (`message`, `error`, `errors[]`),
# as opposed to an address or a counter.
TEXT_KEYS = ("message", "error", "errors", "cause", "status.error", "name", "code")

# The status keys, strongest first. Only these name an HTTP status; a number
# anywhere else (a span counter, a duration) is not one.
STATUS_KEYS = ("http.status", "status", "statusCode", "status.code", "http_status")

TIMESTAMP_KEYS = ("timestamp", "time", "@timestamp")

# The fields a test or a debug reader wants in full: the splitter's own set plus
# everything the classifier and an address read, so a reader never has to ask
# for every key to see one this module understands.
FULL_KEYS = frozenset(logfmt.FAST_KEYS | set(TEXT_KEYS) | set(DIRECTORY_KEYS)
                      | set(RUN_KEYS) | set(TIMESTAMP_KEYS) | set(STATUS_KEYS))

# A bare 429 or 5xx, read only from a *status* value (see `_status_of`), so a
# span counter that happens to contain the digits is never read as a status.
_DIGITS = re.compile(r'^\d{3}$')
_HTTP_STATUS_IN_TEXT = re.compile(r'"httpStatusCode"\s*:\s*(\d{3})')


def _clean(raw):
    """One raw field as clean text: a quoted logfmt value is unquoted."""
    if raw is None:
        return ""
    if isinstance(raw, str):
        if not raw:
            return ""
        if raw[:1] == '"':
            return logfmt.unquote(raw).strip()
        return raw.strip()
    return str(raw).strip()


def _first(record, keys):
    """The first non-empty field among `keys` as clean text, or ''."""
    for key in keys:
        value = record.get(key)
        if value:
            text = _clean(value)
            if text:
                return text
    return ""


def raw_text_of(record):
    """The prose values of a record, joined: the match surface, not lower-cased.

    Only `TEXT_KEYS` are read, in one pass and without a helper call per key:
    the classifier needs this line once, and on the 48 MB log the per-key
    helper was half the parse time. An address (`directory`) is never read
    here - its path can contain any word, and a directory named `timeout-fix`
    would make every line an error if the whole record were searched.
    """
    parts = []
    for key in TEXT_KEYS:
        raw = record.get(key)
        if not raw:
            continue
        if isinstance(raw, str) and raw[:1] == '"':
            raw = logfmt.unquote(raw)
        parts.append(raw if isinstance(raw, str) else str(raw))
    return " ".join(parts)


def _has(text, markers):
    """True when any marker appears in `text` (lower-cased by the caller)."""
    for marker in markers:
        if marker in text:
            return True
    return False


def _status_of(record, text=None):
    """The HTTP status the record carries, as an int, or None.

    Only a key that names a status counts, so `http.span=429` - a span counter
    that happens to hold the digits - is not a 429. The kiro log hides the code
    inside its message (`"$metadata":{"httpStatusCode":402}`), which is read
    from the prose as the second attempt. `text` is `raw_text_of(record)` when
    the caller already built it, so one line is only joined once.
    """
    for key in STATUS_KEYS:
        raw = record.get(key)
        if raw is None:
            continue
        value = str(raw).strip()
        if value[:1] == '"':
            value = logfmt.unquote(value)
        if value and _DIGITS.match(value):
            return int(value)
    if text is None:
        text = raw_text_of(record)
    found = _HTTP_STATUS_IN_TEXT.search(text)
    return int(found.group(1)) if found else None


def _is_mcp(record, text):
    """True when the line is about an MCP server: its `server` key or its text."""
    if record.get("server"):
        return True
    if "mcp" in str(record.get("component") or "").lower():
        return True
    return _has(text, MCP_MARKERS)


def classify(record, text=None):
    """`error_class` of one parsed line, or None when the line is not an error.

    Order matters and is the contract, one branch per signal, strongest first:

    1. **mcp** - an MCP line, reset or not. This is the rule that keeps an
       `ECONNRESET` from an MCP server out of `provider-5xx`.
    2. **catalog** - `models.dev` or the model list could not be fetched: a
       static table, not the model's provider.
    3. **usage-limit** - a 429, a quota/usage-limit word.
    4. **timeout** - a timeout word, or an error *named* `TimeoutError`. It
       outranks a transport code on purpose: Kiro writes `code: ECONNRESET`
       next to `name: TimeoutError`, and the reason the connection ended is the
       timeout, not a peer reset.
    5. **provider-5xx** - a 5xx status, from a status key or the message's
       `httpStatusCode`.
    6. **transport** - a network code outside MCP (`ECONNRESET`, `ECONNREFUSED`,
       `socket hang up`): the connection, not the provider.
    7. **unknown** - the line said `level=ERROR`/`error` or carried `error=`
       but none of the above recognised the cause. An honest class, not a guess.

    A line that carries none of these is not an error and returns None, so a
    `WARN` about a watcher stays out of the counts. `text` is the prose, passed
    in by the reader so it is built once per line.
    """
    if not isinstance(record, dict):
        return None
    if text is None:
        text = raw_text_of(record)
    prose = text.lower()
    level = str(record.get("level") or "").lower()
    says_error = level in ("error", "fatal", "critical") or bool(record.get("error"))

    if _is_mcp(record, prose):
        return "mcp"
    if _has(prose, CATALOG_MARKERS):
        return "catalog"

    status = _status_of(record, text)
    if status == 429 or _has(prose, USAGE_LIMIT_MARKERS):
        return "usage-limit"
    if _has(prose, TIMEOUT_MARKERS) or _has(
            str(record.get("name") or "").lower(), TIMEOUT_NAMES):
        return "timeout"
    if status is not None and 500 <= status <= 599:
        return "provider-5xx"
    if _has(prose, TRANSPORT_CODES):
        return "transport"
    if says_error:
        return ERROR_CLASS_UNKNOWN
    return None


def is_retry(record, error_class=None, text=None):
    """True when the line is a retry of a provider request (section 5.5 level 3).

    Counted apart from a 429, and it never becomes an `error_class` on its own:
    a retry is the provider working. A 429 line is not counted as a retry - it
    has its own class - so the two numbers cannot double-count one event.
    `error_class` is `classify`'s answer when the caller already has it.
    """
    if not isinstance(record, dict):
        return False
    if error_class is None:
        error_class = classify(record, text)
    if error_class == "usage-limit":
        return False
    prose = text.lower() if text is not None else raw_text_of(record).lower()
    return _has(prose, RETRY_MARKERS)


def address_pair(record):
    """`(directory, run)` of one line: what names the session, or `(None, None)`."""
    return (_first(record, DIRECTORY_KEYS) or None,
            _first(record, RUN_KEYS) or None)


def address_of(record):
    """The session a line can be attributed to, or `WITHOUT_SESSION`.

    Preference is the run id over the directory: a run names one session, a
    directory names every session that ever ran in it. With neither, the answer
    is the honest bucket rather than an address guessed from the timestamp.
    """
    directory, run = address_pair(record)
    return run or directory or WITHOUT_SESSION


def timestamp_of(record):
    """The line's timestamp as text, or None."""
    return _first(record, TIMESTAMP_KEYS) or None
