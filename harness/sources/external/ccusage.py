"""`sources/external/ccusage.py` - the weight source the plusvibe bill is spread by.

`.opencode/specs/money-truth/design.md` names `ccusage … session --json` as the
weight of a session's share of the provider's bill (rule M8 of
`docs/money-rules.md`). This module is the one place in the package that runs
it: requirement 2.4 admits `subprocess` in `sources/external/` and nowhere else.

What it returns is a **weight**, not money: `cost` of a `ccusage` session is the
tool's own dimensionless total and carries no currency (rule M5), so nothing
here ever enters a ruble sum. It is only ever the numerator and denominator of
`bill * weight / sum(weight)`.

Two paths, one signature - both a pure parse of the text they are given, and
both taking the live run when they are given none. `session_costs()` is the
weight map; `session_ids()` is the exact set of sessions the tool knows about.
`read()` folds the two into one call so a caller that wants both does not run
the CLI twice: it reports the weights, the ids, and whether the CLI answered at
all (`False` means "not installed", which is the live path the token weight
takes; a tool that answered with no sessions is still `True`). `ccusage` was not
installed on the machine the spec was measured on, so the live board always
takes the token path; this file stays for the owner who installs the tool, and
`tests/test_money_alloc.py` holds it against a recorded sample.

The parse accepts both shapes the CLI has printed - `{"sessions": [...]}` and a
bare list of entries - and an entry is a session when it carries an id and a
numeric `cost`. Anything else is skipped, not repaired: a weight invented from a
missing cost would price a session the tool never saw.
"""
from __future__ import annotations

import json
import subprocess

# The command as the design spells it; a list, so no shell ever parses it.
COMMAND = ("ccusage", "session", "--json")

# Seconds the tool may take before it is given up on. `ccusage` walks the local
# session logs, so it is the slow one of the board's reads.
TIMEOUT = 60

# The id field the entries carry; the model/message id is the fallback.
ID_KEYS = ("id", "sessionId", "session_id", "session")

# Warning this module owns: the CLI did not answer, the token weight is used.
UNAVAILABLE = "ccusage-unavailable"


def _number(value):
    """`value` as a float weight when it is a real number, else None.

    A bool is not a weight - `cost: true` in a damaged line is a type error, not
    one unit of somebody's bill - and a numeric string is not accepted either:
    the tool prints numbers, and a string is a shape this module does not know.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _entry_weight(entry):
    """`(session_id, weight)` of one entry, or None when it is not a session row."""
    if not isinstance(entry, dict):
        return None
    weight = _number(entry.get("cost"))
    if weight is None:
        weight = _number(entry.get("totalCost"))
    if weight is None:
        return None
    for key in ID_KEYS:
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip(), weight
    return None


def _entries(text):
    """The entry list of a parsed document: `{"sessions": [...]}` or a bare list."""
    if isinstance(text, dict):
        entries = text.get("sessions")
        return entries if isinstance(entries, list) else []
    return text if isinstance(text, list) else []


def parse(text):
    """`(weights, ids)` of the CLI's JSON text; two empty collections when unusable.

    Malformed, empty or a shape this module does not know gives `({}, [])` and
    never raises: a tool that answers nonsense is a tool that did not answer.
    """
    try:
        document = json.loads(text) if isinstance(text, (str, bytes, bytearray)) else text
    except (TypeError, ValueError):
        return {}, []
    weights, ids = {}, []
    for entry in _entries(document):
        parsed = _entry_weight(entry)
        if parsed is None:
            continue
        session, weight = parsed
        weights[session] = weight
        if session not in ids:
            ids.append(session)
    return weights, ids


def session_ids(text=None):
    """The session ids the CLI reported, or `[]` when it did not report any."""
    return parse(text)[1]


def session_costs(text=None):
    """`{session_id: weight}` from the CLI, or `{}` when it did not answer.

    `text` is the CLI's own output: a recorded sample in a test, the live run
    when it is None. A tool that is absent, exits non-zero or prints nothing
    usable gives `{}`, which is "no weights from the tool", never a zero weight
    for every session.
    """
    if text is None:
        text = _run()
        if text is None:
            return {}
    return parse(text)[0]


def read(text=None):
    """`{"costs", "ids", "available"}`: both answers, and whether they are the tool's.

    One call for a caller that needs the weights and the exact set of sessions
    they cover: running `session_costs()` and `session_ids()` separately would
    shell out twice. `available` is `False` exactly when the CLI did not answer,
    which is what the caller prints as its `weightSource`.
    """
    live = text is None
    if live:
        text = _run()
    if text is None:
        return {"costs": {}, "ids": [], "available": False}
    costs, ids = parse(text)
    return {"costs": costs, "ids": ids, "available": bool(ids) or not live}


def _run():
    """The CLI's stdout, or None when it is not installed or does not answer.

    The failure is swallowed on purpose: `ccusage` is an optional tool, and a
    board that raised because a helper is missing would be worse than a board
    that prints `weightSource: tokens`.
    """
    try:
        done = subprocess.run(list(COMMAND), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=TIMEOUT,
                              check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        return done.stdout.decode("utf-8", "replace")
    except (AttributeError, UnicodeError):
        return None
