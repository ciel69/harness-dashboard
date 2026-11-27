"""The role section's own numbers, printed (group: `py -3 serve.py --selftest-agents`).

`.opencode/specs/metrics-sections/tasks.md` task 2: `summary.agents` is the roles
slice of the metrics, and this group prints what it says about the live journal
instead of leaving the reader to open `--dump-state` and count:

* every role of the window with its profile files, its dispatches, the share that
  failed, the two percentiles of a real finish, its gates and the flags it raised;
* the total the section covers, so a zero-role answer is visible as such;
* `calls[]` pairs - grouped from the same session facts, one row per
  «model × caller» (requirement 1.6; the `roleCalls` file is unimplemented, see
  `views/agents.py`'s note on the deviation).

The group **reports, it does not judge**: every number here is a fact about the
owner's journal, and a role with sixty dispatches and no team is not a defect.
The one line that can fail is "the journal could not be read" - an unreadable
journal is not an empty one, and printing `0 roles` for it would be a guess.

The reads are the section's own: `Reads.read("journal")` for the dispatches and
the gates, the `profiles` read for the profile files, and the session facts of
the store, exactly as `collectors/agents.collect` takes them - the group runs
the section's builder, not a copy of it.
"""
from __future__ import annotations

from harness.app.blocks.reads import Reads
from harness.views import agents as agents_view


def _flags(role):
    """The role's flags as `F,S`, or `-` for a role that raised none."""
    return ",".join(role["flags"]) or "-"


def agents(paths):
    """The section's numbers, one line per role; `1` only an unreadable journal."""
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-9s %-10s %s" % ("[ok]  " if ok else "[fail]", "agents", name, text))

    reads = Reads(dict(paths or {}))
    journal = reads.read("journal")
    if journal.problems:
        report(False, "journal", "; ".join(journal.problems))
        return failures
    state = journal.data or {}
    snapshot = reads.snapshot(["profiles", "sessionFacts", "journalSessions"])
    block = agents_view.build_block(snapshot, state, reads.now())
    roles = block["roles"]

    report(True, "window", "windowDays=%d over %d role(s)" % (block["windowDays"],
                                                              len(roles)))
    if not roles:
        report(True, "roles", "none - the profiles and the journal name no role")
        return failures
    for role in roles:
        report(True, role["name"],
               "%d dispatch(es), %d failed, p50 %s, p90 %s; %d gate(s) %d approved; "
               "flags %s%s" % (
                   role["dispatches"], role["failed"],
                   "n/a" if role["p50Minutes"] is None else "%.1f min" % role["p50Minutes"],
                   "n/a" if role["p90Minutes"] is None else "%.1f min" % role["p90Minutes"],
                   role["gates"]["total"], role["gates"]["approved"], _flags(role),
                   "" if not role["reasons"] else " (%s)" % "; ".join(role["reasons"])))
    calls = sum(len(role["calls"]) for role in roles)
    report(True, "calls", "%d (model, caller) pair(s) across %d role(s), from the "
                          "session facts' caller join" % (calls, len(roles)))
    return failures
