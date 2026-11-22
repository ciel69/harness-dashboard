"""`telemetry/claims.py` - the `METRICS:` block as a claim, and how true it was.

`.opencode/specs/telemetry-plane/tasks.md` task 9, requirements 5.4, 5.5, 7.3:
the launcher saves the last 8 KB a worker printed (`reportTail`), this module
turns the `METRICS:` block inside it into a claim, and compares that claim with
what the plane measured for the same dispatch.

Three decisions, and each is why the module is shaped the way it is:

* **Only the block is parsed, never the prose.** A line that looks like a metric
  outside a `METRICS:` block is prose and stays prose - the grammar is a
  `METRICS:` prefix at the start of a line, then whitespace-separated
  `key=value` pairs until a line that does not look like a pair (or a second
  `METRICS:` line). `values` is the block, `prose` is everything else in the tail.
* **An absent block is a claim like any other, not `None`.** A tail with no block
  answers `{"capability": "claimed", "values": {}, "missing": [every key],
  "malformed": []}` - never `None`, never an exception. A `report: false` agent
  answers `no_claim`, and the caller is expected to record no `claim_missing`
  for it: the absence is expected, not a defect.
* **`None` is not a mismatch.** `claim_accuracy` marks a key `match: None` when
  the plane has no observation for it, and the summary counts only the keys that
  were actually compared. A missing observation is a gap in the plane, not a lie
  by the agent.

The tail is cut **from the end** by the launcher, so a block that sits at the very
start of the window may be half-read. The parser never repairs that half-read
block into a claim: a `METRICS:` line the window cuts into is not a block start,
and a block whose first key line is damaged loses that key to `malformed` rather
than silently making up a value.

The layer is `telemetry` (`tests/test_layering.py`): stdlib only, no concrete
runtime named, no store opened.
"""
from __future__ import annotations

import re

# The keys the plane can observe for the same dispatch (task 9, acceptance):
# the committed diff's file count and what the test run recorded. `duration` is
# a claim the plane does not measure, so it stays out of both lists.
OBSERVED_KEYS = ("files_changed", "tests_passed", "tests_failed")

# The claim's whole vocabulary. `duration` is accepted and parsed (the task's
# example block writes `38m`), but it is not a measured key of the plane, and a
# missing duration is never a `claim_missing`.
EXPECTED_KEYS = ("files_changed", "tests_passed", "tests_failed", "duration")

# `files_changed=4 tests_passed=12` - a pair is a bare key, `=`, and a non-empty
# value with no inner whitespace. Anything else on the line is prose.
_PAIR = re.compile(r"(?P<key>[A-Za-z_][A-Za-z0-9_]*)=(?P<value>\S*)")
# A block starts at a line whose first token is `METRICS:`. Reaching *into* the
# line so `x METRICS:` counts would repair a prefix the 8 KB cut may have
# half-eaten, so the match is anchored.
_PREFIX = re.compile(r"^\s*METRICS:[ \t]*(?P<rest>.*)$")
# A number is a plain decimal integer or float; `38m`, `1,200` and `12abc` are
# malformed, not a number with a unit stripped off.
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")

# The launcher's own window (`orca-orch.ps1`, `Sync-DispatchResult`).
TAIL_BYTES = 8192


def parse_claim(tail, report=True):
    """Turn a report tail into a claim; never raises, never answers `None`.

    `report=False` is the agent's `report: false` in `harness-agents.jsonl`: such
    an agent produces no claim at all, so the answer is
    `{"capability": "no_claim", ...}` and the caller records no `claim_missing`.
    """
    if report is False:
        return {"capability": "no_claim", "values": {}, "missing": [], "malformed": []}
    values, malformed, claimed, prose = _read(tail)
    result = {"capability": "claimed", "values": values, "malformed": malformed}
    # A key that was written and rejected is not missing - it is wrong, and
    # `malformed` says how. A key nobody wrote is missing.
    result["missing"] = [key for key in EXPECTED_KEYS if key not in claimed]
    if prose is not None:
        result["prose"] = prose
    return result


def _read(tail):
    """`(values, malformed, claimed, prose)`; `prose` is None for a non-string."""
    if not isinstance(tail, str) or not tail:
        return {}, [], set(), None
    state = {"values": {}, "malformed": [], "claimed": set(), "prose": []}
    seen_block = False
    in_block = False
    for line in tail.splitlines():
        prefix = _PREFIX.match(line)
        if prefix is not None:
            # A second METRICS line closes the first block and opens its own.
            seen_block = in_block = True
            _absorb(prefix.group("rest"), state)
            continue
        if in_block:
            # The block continues over a blank line, so a two-line block is read
            # whole; it ends at the first line that does not start with a pair.
            if _starts_with_pair(line):
                _absorb(line, state)
                continue
            in_block = False
        elif not seen_block:
            state["prose"].append(line)
    if not seen_block:
        # The 8 KB cut takes the end of the tail, so a `METRICS:` prefix it
        # deleted is not a block: with no prefix line at all there is no block
        # and every key is missing, rather than a claim guessed from a stump.
        return {}, [], set(), "\n".join(state["prose"])
    prose = "\n".join(state["prose"]) if state["prose"] else None
    return state["values"], state["malformed"], state["claimed"], prose


def _starts_with_pair(line):
    """True when the line's first token is a `key=value` pair."""
    return _PAIR.match(line.strip()) is not None


def _minor(raw):
    """True for a value that is a number with a short unit: `38m`, `2.5h`, `900ms`.

    `12abc` and `abc` are not minor: the first may be a corrupted number and the
    second is a word where a number belongs. Both are malformed all the same -
    the only difference is whether the entry says the value had a unit glued to
    it - and a rejected key is never moved into `missing`.
    """
    if not re.match(r"^[0-9]", raw):
        return False
    return re.match(r"^[0-9][0-9.,]*\s*(ms|s|m|h|min|sec|hour|day|d)?$", raw) is not None


def _absorb(rest, state):
    """One line of a block: pairs into `values`, junk into `malformed`.

    A key is *claimed* as soon as its name is written, even when its value is
    junk: `tests_passed=lots` is a wrong claim, not a missing one.
    """
    text = rest.strip()
    if not text:
        return
    values, malformed, claimed = state["values"], state["malformed"], state["claimed"]
    cursor = 0
    for match in _PAIR.finditer(text):
        # The gap between two pairs is what says "this line is prose mixed with
        # pairs"; it is kept as one malformed entry, and the pairs around it are
        # still read - one junk value does not discard the rest of the block.
        gap = text[cursor:match.start()].strip()
        if gap:
            malformed.append(gap)
        key, raw = match.group("key"), match.group("value")
        if key in EXPECTED_KEYS:
            claimed.add(key)
        if _NUMBER.match(raw):
            values[key] = _number(raw)
        elif key in EXPECTED_KEYS and _minor(raw):
            malformed.append("%s=%s: unit or padding" % (key, raw))
        else:
            # The value is unusable and is not a number with a unit: either a
            # corrupted figure (`12abc`) or a word where a figure belongs.
            malformed.append("%s=%s" % (key, raw))
        cursor = match.end()
    tail = text[cursor:].strip()
    if tail:
        malformed.append(tail)


def _number(raw):
    """`4` -> 4, `38.5` -> 38.5; a plain integral float stays an int."""
    if "." in raw:
        return float(raw)
    return int(raw)


def accuracy(claim, observation):
    """Per key `{claimed, observed, match}`, plus the counts over the compared.

    `observation` is what the plane measured for the same dispatch:
    `{"files_changed": 4, "tests_passed": 12, "tests_failed": 0}`. A key the
    plane did not observe (absent or `None`) is `match: None` - not compared,
    not a mismatch. The summary counts only `true` and `false`:
    `{"compared": n, "matched": n, "mismatched": n}`.
    """
    values = (claim or {}).get("values") or {}
    observation = observation or {}
    keys = []
    for key in OBSERVED_KEYS:
        if key in values or key in observation:
            keys.append(key)
    per_key = {}
    matched = mismatched = 0
    for key in keys:
        claimed = values.get(key)
        seen = observation.get(key)
        if claimed is None or seen is None:
            # `None` is "no observation on one side", which is not a mismatch.
            match = None
        else:
            match = _same(claimed, seen)
        if match is True:
            matched += 1
        elif match is False:
            mismatched += 1
        per_key[key] = {"claimed": claimed, "observed": seen, "match": match}
    return {"keys": per_key,
            "summary": {"compared": matched + mismatched, "matched": matched,
                        "mismatched": mismatched}}


def _same(claimed, observed):
    """Numbers compare as numbers: `12` and `12.0` are the same claim."""
    return claimed == observed


def tail_window(text, size=TAIL_BYTES):
    """The last `size` bytes of `text`, as the launcher cuts it (from the end)."""
    if not isinstance(text, str):
        return ""
    raw = text.encode("utf-8")
    if len(raw) <= size:
        return text
    return raw[-size:].decode("utf-8", errors="replace")


__all__ = ["EXPECTED_KEYS", "OBSERVED_KEYS", "TAIL_BYTES", "accuracy", "main",
           "parse_claim", "tail_window"]


def main(argv=None):
    """`py -3 claims.py --stdin`: a tail on stdin, the claim as JSON on stdout.

    The launcher (`orca-orch.ps1`, the fragment in
    `.opencode/specs/telemetry-plane/claims-snippet.ps1`) runs exactly this, so
    the JSON the dispatch record carries is the parser's own answer rather than a
    second implementation. `--no-report` is the `report: false` agent: the answer
    is the `no_claim` envelope and the caller records no `claim_missing` for it.
    """
    import json
    import sys

    args = [str(arg) for arg in (sys.argv[1:] if argv is None else argv)]
    if "--stdin" in args:
        text = sys.stdin.read()
    else:
        text = " ".join(arg for arg in args if not arg.startswith("--"))
    claim = parse_claim(text, report="--no-report" not in args)
    sys.stdout.write(json.dumps(claim, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
