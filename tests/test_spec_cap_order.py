#!/usr/bin/env python3
"""Owner test for proxy-budgets task 9: the `spec` cap guards the resolved id, not the argument.

    py -3 tests/test_spec_cap_order.py

A flat script on purpose: no pytest import, so it runs wherever `py -3` exists. The machine has
pytest 9.2.0, but this file must not depend on it.

It checks the review copy, `.opencode/specs/proxy-budgets/producer-route.ps1`, not the live script:
`orca-orch.ps1` is outside this repository, and a test that read it would fail on any machine but
this one. `tests/test_routing.py` already compares the copy with the live script verbatim, so the
copy is the evidence, and this file reads its `call-site: spec budget guard` block:

  (a) the guard in that block does not receive `[string]$Model`: it takes the resolved `$modelId`;
  (b) the `plusvibe/deepseek-v4.1-flash-1017` default and the `plusvibe/` prefixing sit ABOVE the
      guard, so the id the guard reads is the one the call is actually made with;
  (c) the guard is not below the `$briefFile` write: a cap refusal must leave no brief behind.

The copy before this task - the guard on `[string]$Model` above the branch that resolves it - fails
(a) and (b), and (c) because the block did not extend to the write. Measured 02.12.2026 in the live
script: `Assert-PlusVibeBudget ([string]$Model)` sat at :4161, the opencode branch gave an absent id
`plusvibe/deepseek-v4.1-flash-1017` and a bare one the `plusvibe/` prefix at :4198-4200, and the
guard returns early for anything not `^plusvibe/` (:2049) - so a `spec` call without `-Model`
reached PlusVibe with the daily cap never read, on the most expensive call the harness makes.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCER = ROOT / ".opencode" / "specs" / "proxy-budgets" / "producer-route.ps1"

BLOCK = "call-site: spec budget guard"
RESOLVED_GUARD = "Assert-PlusVibeBudget ([string]$modelId)"
DEFAULT_MODEL = "$modelId = 'plusvibe/deepseek-v4.1-flash-1017'"
PREFIXED_MODEL = "$modelId = 'plusvibe/' + $modelId"

GUARD_RX = re.compile(r"(?<![\w-])Assert-PlusVibeBudget(?![\w-])\s+\S")
# The two statements that create the brief: the path and the write. Prose that merely names
# `$briefFile` (the comment above the guard does) is not a side effect and must not count.
BRIEF_WRITE_RX = re.compile(r"^\$briefFile\s*=\s*Join-Path|^\[IO\.File\]::WriteAllText\(\$briefFile")


def block_lines(text):
    """The body of the named marker-delimited block, stripped line by line."""
    opening = "#=== %s ===" % BLOCK
    closing = "#=== end %s ===" % BLOCK
    start = text.find(opening)
    if start < 0:
        raise SystemExit("%s is missing from the producer copy" % BLOCK)
    body_start = text.find("\n", start) + 1
    end = text.find(closing, body_start)
    if end < 0:
        raise SystemExit("%s has no closing marker in the producer copy" % BLOCK)
    return [line.strip() for line in text[body_start:end].splitlines()]


def index_of(lines, fragment):
    """The first line that contains `fragment`, or -1."""
    for index, line in enumerate(lines):
        if fragment in line:
            return index
    return -1


def check(lines):
    """Every finding against the block; an empty list means the order is the one the task requires."""
    findings = []

    # (a) Exactly one guard, and it receives the resolved id - never the raw argument.
    guard_calls = [line for line in lines if GUARD_RX.search(line)]
    if guard_calls != [RESOLVED_GUARD]:
        findings.append("(a) the block's guard must be exactly %r; found %r"
                        % (RESOLVED_GUARD, guard_calls))
    guard = index_of(lines, RESOLVED_GUARD)

    # (b) Both halves of the resolution are shown, and they sit above the guard.
    for label, fragment in (("the plusvibe default", DEFAULT_MODEL),
                            ("the plusvibe/ prefixing", PREFIXED_MODEL)):
        at = index_of(lines, fragment)
        if at < 0:
            findings.append("(b) the block does not show %s (%r)" % (label, fragment))
        elif guard >= 0 and at > guard:
            findings.append("(b) %s sits below the guard: the guard would check another id"
                            % label)

    # (c) The write the guard has to precede is shown, and the guard is above it.
    writes = [index for index, line in enumerate(lines) if BRIEF_WRITE_RX.search(line)]
    if not writes:
        findings.append("(c) the block does not show the $briefFile write the guard must precede")
    elif guard >= 0 and min(writes) < guard:
        findings.append("(c) the guard sits below the $briefFile write: a refusal would leave "
                        "a brief nobody reads")

    return findings


def main():
    lines = block_lines(PRODUCER.read_text(encoding="utf-8"))
    findings = check(lines)
    if findings:
        for finding in findings:
            print("FAIL " + finding)
        print("%d finding(s) in %s" % (len(findings), PRODUCER.name))
        return 1
    print("OK: the spec cap guards the resolved id above the brief write (%d block lines)"
          % len(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
