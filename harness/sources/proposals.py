"""`sources/proposals.py` - the analyst's proposals: `state/harness-proposals`, read only.

`docs/telemetry-plane.md` section 9.1 and requirement 10.5-10.8: the analyst writes
`harness-proposals/<date>-<agent>.md` and nothing else; every proposal carries an
observation **with numbers**, a cause, the file it would change, the expected
effect and how to measure it, and one that comes without a number is rejected at
acceptance, not discussed. This module only reads them; it never writes one.

The file format is a decision made here, because task 18 (the analyst) has not
fixed one: a proposal is a `## ` section whose body is `Label: text` lines. A
label owns the lines that follow it until the next label (a bullet list is the
usual shape of `Numbers:`). Labels are matched case-insensitively and an
alias is the same field:

    ## reviewer greps outside the diff
    Observation: 34% of 12 reviewer sessions have tool_error_rate above 5%
    Numbers:
      - 34% of 12 sessions
    Cause: the gate brief does not name the files
    File: ~/.config/opencode/agents/reviewer.md
    Change: add the file list to the brief
    Effect: tool_error_rate below 5% on the same window
    Measure: harness-ledger.ps1 -Check on the next 20 sessions
    Window: 2026-11-04 .. 2026-11-18
    Status: proposed

**Window and acceptance.** `Window:` is the two days the numbers were measured over
(`2026-11-04 .. 2026-11-18`, or one day) and becomes `window: {from, to}`; a proposal
that names none has `window: None` and the screen says so - a window is never
guessed from the file's date. A proposal is `proposed` until it is accepted, and
`harness-review.ps1` does **not** write that today (it reads the rules registry and
prints a report; no proposal is touched). So the field is a decision made here:
`Accepted: <YYYY-MM-DD>` is the day of acceptance, and the script that accepts a
proposal appends that one line and may set `Status: active`. A proposal with an
`Accepted:` day is `active` and the payload carries it as `acceptedAt`; one that
declares `Status: active` with no day stays `active` with `acceptedAt: None` (the
screen says the date was not recorded) - nothing is demoted for a missing date.

`Evidence` is `Numbers`, `Proposal` is `Change`, `Probe` is `Measure`: those are
the words the older `harness-proposals.md` (written by `harness-ledger.ps1
-Check`) already uses, and that file is read too - a section heading is its
observation when it has no `Observation:` line. Where the proposal names no file
the field is `None` and the screen prints a dash, never a guess.

**Numbers are the acceptance.** `hasNumbers` is true when the observation or the
numbers carry a standalone figure (`34%`, `12`, `7,8`) - a digit glued to a word
or a hyphen (`rp-12-2e`, `v4`) is an identifier, not evidence. A proposal without
one has `status: "rejected"` and `rejected: "no-numbers"`, whatever it declared:
the screen shows the rejection instead of hiding the row (10.7).

Read-only by construction: it lists a directory and reads text through the cache.
"""
from __future__ import annotations

import os
import re

from harness.sources.base import Problem, SourceResult

PROPOSALS_DIR = "harness-proposals"
PROPOSALS_LEGACY_FILE = "harness-proposals.md"
REJECTED_NO_NUMBERS = "no-numbers"
STATUSES = ("proposed", "active", "rejected")
MAX_PROPOSALS = 50

# Every spelling of a field, and the field it is.
LABELS = {
    "observation": "observation", "numbers": "numbers", "evidence": "numbers",
    "cause": "cause", "file": "file", "files": "file", "change": "change",
    "proposal": "change", "effect": "effect", "measure": "measure",
    "probe": "measure", "status": "status", "window": "window",
    "accepted": "accepted", "activated": "accepted",
}
_LABEL = re.compile(r"^\s*[*_]*([A-Za-z]+)[*_]*\s*:\s*[*_]*\s*(.*)$")
_FIGURE = re.compile(r"(?<![\w.,-])\d+(?:[.,]\d+)?")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATE_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)\.md$")


def has_figure(text):
    """True when `text` carries a standalone number - an identifier does not count."""
    return bool(_FIGURE.search(text or ""))


def parse_sections(text):
    """`[{heading, fields: {field: [line, ...]}}]` for every `## ` section of a file."""
    sections, current, field = [], None, None
    for raw in str(text or "").splitlines():
        if raw.startswith("## "):
            current = {"heading": raw[3:].strip(), "fields": {}}
            sections.append(current)
            field = None
            continue
        if current is None:
            continue
        match = _LABEL.match(raw)
        label = LABELS.get(match.group(1).lower()) if match else None
        if label:
            field = label
            current["fields"].setdefault(field, [])
            if match.group(2).strip():
                current["fields"][field].append(match.group(2).strip())
        elif field and raw.strip():
            current["fields"][field].append(raw.strip().lstrip("-* ").strip())
    return sections


def parse_window(text):
    """`{"from", "to"}` of the days a `Window:` line names, or None when it names none."""
    days = _DAY.findall(text or "")
    return {"from": days[0], "to": days[-1]} if days else None


def _proposal(section, name, index):
    """One proposal row from a parsed section; the rejection is decided here."""
    fields = section["fields"]
    one = lambda key: " ".join(fields.get(key) or ()) or None  # noqa: E731
    observation = one("observation") or section["heading"]
    numbers = list(fields.get("numbers") or ())
    proven = has_figure(observation) or any(has_figure(line) for line in numbers)
    declared = (one("status") or "proposed").lower()
    status = "rejected" if not proven else (declared if declared in STATUSES else "proposed")
    accepted = _DAY.search(one("accepted") or "")
    if accepted and status == "proposed":
        status = "active"
    stamp = _DATE_NAME.match(name)
    return {
        "id": "%s#%d" % (name, index), "source": name,
        "date": stamp.group(1) if stamp else None,
        "agent": stamp.group(2) if stamp else None,
        "title": section["heading"], "observation": observation, "numbers": numbers,
        "cause": one("cause"), "file": one("file"), "change": one("change"),
        "effect": one("effect"), "measure": one("measure"),
        "window": parse_window(one("window")),
        "status": status, "acceptedAt": accepted.group(0) if accepted and status == "active" else None,
        "hasNumbers": proven,
        "rejected": None if proven else REJECTED_NO_NUMBERS,
    }


def _files(state_dir):
    """`[(name, path)]` of every proposal file: the directory's, then the legacy one."""
    found = []
    folder = os.path.join(state_dir, PROPOSALS_DIR)
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        names = []
    found.extend((name, os.path.join(folder, name)) for name in names if name.endswith(".md"))
    legacy = os.path.join(state_dir, PROPOSALS_LEGACY_FILE)
    if os.path.isfile(legacy):
        found.append((PROPOSALS_LEGACY_FILE, legacy))
    return found


def load_proposals(cache, state_dir):
    """`SourceResult(data=[proposal, ...], problems, present)`, newest first.

    Absent directory and absent legacy file is `present=False` and an empty
    list - the analyst has not run yet, which is a state, not an error. A file
    that is there and cannot be read is one `proposals-unreadable` problem.
    """
    files = _files(state_dir or "")
    rows, problems = [], []
    for name, path in files:
        try:
            text = cache.read_text(path)
        except (OSError, UnicodeDecodeError) as exc:
            problems.append(Problem(code="proposals-unreadable", source=path,
                                    detail="proposals-unreadable:%s: %s" % (name, exc)))
            continue
        for index, section in enumerate(parse_sections(text), 1):
            rows.append(_proposal(section, name, index))
    # Newest day first; `reverse=True` keeps the file order of equal days stable.
    rows.sort(key=lambda row: row["date"] or "", reverse=True)
    return SourceResult(data=rows[:MAX_PROPOSALS], problems=problems, present=bool(files))


__all__ = ["PROPOSALS_DIR", "PROPOSALS_LEGACY_FILE", "REJECTED_NO_NUMBERS", "has_figure",
           "load_proposals", "parse_sections", "parse_window"]
