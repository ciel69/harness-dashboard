"""`views/agents_flags.py` - the flags of one role (`summary.agents`, requirement 1.5).

A flag is a threshold and a sentence: `F` failures over a sample, `S` a slow p90,
`T` tool errors, `G` gates that rarely approve, `H` an oversized prompt, `D` a
profile file with no description, `M` a Kiro profile with no model, `U` a role
nobody used in the window. Each one carries the reason it was raised in words,
because a letter alone leaves the reader to guess the number behind it.

Split out of `views/agents.py` for the 400-line budget (`backend-structure`
5.1): the section's counting and its thresholds are two reasons to change, and
the thresholds are the half a reader acts on.

Nothing here reads: the role's numbers arrive already counted. `D` is the one
rule that needs the profile rows themselves, and it is narrow on purpose - only a
*profile file* (`agents/*.md`, `~/.kiro/agents/*.json`) may carry it, because an
`agent` block entry has no description by definition (design, «`summary.agents`»).
"""
from __future__ import annotations

import re

# Requirement 1.5 - the flag thresholds. Each is the design's own number.
FAILED_SHARE_FLAG = 20.0          # `F`: failed / dispatches, in percent
FAILED_MIN_DISPATCHES = 5         # `F` and `S` need a sample this large
P90_FLAG_MINUTES = 30.0           # `S`: p90 above half an hour
TOOL_ERRORS_FLAG = 0.5            # `T`: tool errors per measured session
APPROVED_SHARE_FLAG = 50.0        # `G`: approved / total gates, in percent
PROMPT_BYTES_FLAG = 24 * 1024     # `H`: a system prompt above 24 KiB
WINDOW_DAYS = 30                  # `U`: "not used in the window" is the section's

# Every flag, in the order the block prints them; `reasons` follows the same order.
FLAGS = ("F", "S", "T", "G", "H", "D", "M", "U")

# A profile path is "<file>:<key>" (`sources/profiles`), so the suffix is read
# from the file half: `.json:` and `.md:` mean a file, `opencode.jsonc:` does not.
_FILE_PATH = re.compile(r"\.(?:md|json):")


def flags_of(section, profiles, moment, window_days):
    """`(flags, reasons)` of one role, in the `FLAGS` order, each reason in words."""
    from harness.util.timeutil import parse_ts

    flags, reasons = [], []
    total = section["dispatches"]
    if total >= FAILED_MIN_DISPATCHES:
        share = 100.0 * section["failed"] / total
        if share >= FAILED_SHARE_FLAG:
            flags.append("F")
            reasons.append("%.1f%% of %d dispatches failed (limit %.0f%%)"
                           % (share, total, FAILED_SHARE_FLAG))
        if section["p90Minutes"] is not None and section["p90Minutes"] > P90_FLAG_MINUTES:
            flags.append("S")
            reasons.append("p90 %.1f min above %.0f min over %d dispatches"
                           % (section["p90Minutes"], P90_FLAG_MINUTES, total))
    if section["toolErrorsPerSession"] is not None \
            and section["toolErrorsPerSession"] >= TOOL_ERRORS_FLAG:
        flags.append("T")
        reasons.append("%.2f tool errors per session (limit %.1f)"
                       % (section["toolErrorsPerSession"], TOOL_ERRORS_FLAG))
    gates = section["gates"]
    if gates["total"] >= 1:
        share = 100.0 * gates["approved"] / gates["total"]
        if share < APPROVED_SHARE_FLAG:
            flags.append("G")
            reasons.append("%.1f%% of %d gates approved (limit %.0f%%)"
                           % (share, gates["total"], APPROVED_SHARE_FLAG))
    if _flag_h(profiles):
        flags.append("H")
        reasons.append("a profile prompt is above %d KiB" % (PROMPT_BYTES_FLAG // 1024))
    if _flag_d(profiles):
        flags.append("D")
        reasons.append("a profile file carries no description")
    if _flag_m(profiles):
        flags.append("M")
        reasons.append("a Kiro profile carries no model")
    if _flag_u(section, moment, parse_ts, window_days):
        flags.append("U")
        reasons.append("last used more than %d days ago" % window_days)
    order = {name: index for index, name in enumerate(FLAGS)}
    paired = sorted(zip(flags, reasons), key=lambda pair: order[pair[0]])
    return [pair[0] for pair in paired], [pair[1] for pair in paired]


def is_profile_file(row):
    """True for `agents/*.md` and `.kiro/agents/*.json`; an `agent` block is not.

    The owner of this rule: `D` (`_flag_d`) asks it, and `test_views_agents`
    pins the three path shapes through it.
    """
    path = row.get("path")
    return isinstance(path, str) and bool(_FILE_PATH.search(path))


def _flag_h(profiles):
    """`H`: a profile whose prompt is above 24 KiB, the config ones and Kiro alike."""
    return any(isinstance(row.get("bytes"), (int, float))
               and not isinstance(row.get("bytes"), bool)
               and row["bytes"] > PROMPT_BYTES_FLAG for row in profiles)


def _flag_d(profiles):
    """`D`: a *profile file* with no description (an `agent` block has none by rule)."""
    return any(is_profile_file(row) and not _text(row.get("description"))
               for row in profiles)


def _flag_m(profiles):
    """`M`: a Kiro profile with no model of its own."""
    return any(row.get("source") == "kiro" and not _text(row.get("model"))
               for row in profiles)


def _flag_u(section, moment, parse_ts, window_days):
    """`U`: the role was not used inside the window (or never)."""
    used = parse_ts(section.get("lastUsed"))
    return used is None or (moment - used).days > window_days


def _text(value):
    """A stripped non-empty string, or `None`."""
    return value.strip() or None if isinstance(value, str) else None
