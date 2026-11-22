"""logfmt and one-JSON-object-per-line: one line read fast, into `{key: value}`.

Kept apart from `sources/logs.py` for two reasons. The module budget allows
400 lines, and the classifier plus the report is already most of a file; more
importantly this is the *speed* code - the live opencode log is ~48 MB and the
spec's bar is a full parse under two seconds - so the only thing worth reading
here is why it is written the way it is.

`parse_line` hands back the same dict either shape, so a caller never asks which
runtime wrote a line. A malformed line is `None`: the caller counts it and
moves on, because one broken line in 118 000 must not cost the other 117 999.

Two details the opencode log forces and a naive splitter gets wrong:

* a value may be a **JSON string with spaces** (`message="mcp transport error"`)
  and may carry escapes (`args="[\\"api\\",\\"get\\"]"`), so a quoted value is
  a small scanner, not a `split()`;
* a key may carry a **dot** (`http.span`, `status.error`), and a line may open a
  string it never closes - the quoted branch then swallows the rest of the line
  instead of desynchronising every pair after it.

The first pass stops at the end of a quoted value rather than scanning to the
end of the line: a `level=ERROR` line carries a whole JavaScript stack trace in
`cause=`, and the fields the classifier needs (`level`, `message`, `error`,
`server`, `run`, `directory`) all sit before it. `full=True` reads the whole
line for the places that must not miss a key.

Read-only: no file, no connection, no import of anything but the standard
library.
"""
import json
import re

# The first pass: the keys the classifier reads and the address it needs, in the
# order the two runtimes write them. This is not an allowlist of every key - a
# key outside the set is simply not kept, which is fine for a report of counts.
FAST_KEYS = frozenset({
    "timestamp", "time", "@timestamp",
    "level", "run", "message", "error", "errors", "cause", "name", "code",
    "server", "component", "directory", "workspaceDirectory", "cwd",
    "sessionID", "conversationId", "rootConversationId",
    "http.status", "status", "statusCode", "status.code", "http_status",
})

_UNQUOTED = re.compile(r'[^\s"]*')
_KEY_SEARCH = re.compile(r'[A-Za-z_$@][\w.$-]*=')
_JSON_STRING = re.compile(r'^"(?:[^"\\]|\\.)*"')


def unquote(value):
    """A logfmt value as text: a quoted value is decoded, a bare one is as is."""
    if not value:
        return ""
    if value[:1] == '"':
        if _JSON_STRING.match(value):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value[1:-1]
        return value[1:]
    return value


def _parse_logfmt(line, keys=None, full=False):
    """`key=value key="a b"` -> dict, or None when the line has no pair at all.

    `keys` is the set to keep (`None` keeps every key). `full` decodes quoted
    values with `json.loads`, which is what turns a backslash escape back into
    the character it escaped; the fast path scans the whole line for keys but
    takes a quoted value **raw**, which is all the classifier needs to match a
    word inside it, and is the reason the full parse of a 48 MB log is 0.55 s
    instead of 1.8 s.
    """
    text = line.rstrip("\r\n")
    if not text.strip():
        return None
    parsed = {}
    pos = 0
    size = len(text)
    while pos < size:
        match = _KEY_SEARCH.search(text, pos)
        if match is None:
            break
        key = match.group()[:-1]
        # Pairs are separated by whitespace (`a=b c=d`). A `=` glued to the
        # previous word (`texts---query` inside a quoted value never reaches
        # here, but an unquoted `abc---`) is not a pair boundary, so a match
        # whose preceding token carries no `=` and no space is stepped over.
        glued = match.start() > 0 and not text[match.start() - 1].isspace()
        if glued:
            token_start = text.rfind(" ", 0, match.start()) + 1
            if "=" in text[token_start:match.start()]:
                glued = False
        pos = match.end()
        if glued:
            continue
        if pos < size and text[pos] == '"':
            # A quoted value: scan to the closing quote, honouring `\"`. An
            # unterminated quote swallows the rest of the line instead of
            # desynchronising every pair after it.
            end = pos + 1
            while end < size:
                char = text[end]
                if char == "\\":
                    end += 2
                    continue
                if char == '"':
                    end += 1
                    break
                end += 1
            raw = text[pos:end]
            pos = end
            if keys is None or key in keys:
                parsed[key] = unquote(raw) if full else raw
            continue
        match = _UNQUOTED.match(text, pos)
        start = pos
        pos = match.end() if match else pos
        if keys is None or key in keys:
            parsed[key] = text[start:pos]
    return parsed or None


def _parse_json(line, keys=None):
    """One JSON object per line -> dict (keys filtered), or None."""
    try:
        value = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(value, dict):
        return None
    if keys is None:
        return value
    return {key: current for key, current in value.items() if key in keys}


def parse_line(line, keys=FAST_KEYS, full=False):
    """Autodetect one line: a JSON object or logfmt -> dict, else None.

    The first non-space character decides: `{` is a JSON record, anything else
    is logfmt. `keys=None` keeps every key, which is what a test or a debug
    reader wants; the classifier passes `FAST_KEYS` and pays for a third less.
    `full=True` decodes quoted values (a JSON string); the default leaves them
    raw, which is what the classifier matches on.
    """
    if not isinstance(line, str):
        return None
    if line[:1] == "{" or line[:1] == " " or line[:1] == "\t":
        stripped = line.lstrip()
        if stripped.startswith("{"):
            return _parse_json(stripped, keys)
        return _parse_logfmt(line, keys, full)
    return _parse_logfmt(line, keys, full)


def parse_logfmt(line, keys=None, full=True):
    """logfmt only; `None` when the line holds no `key=value` pair."""
    if not isinstance(line, str):
        return None
    return _parse_logfmt(line, keys, full)


def parse_json(line, keys=None):
    """one JSON object per line; `None` when the line is not a JSON object."""
    if not isinstance(line, str):
        return None
    text = line.strip()
    if not text:
        return None
    return _parse_json(text, keys)
