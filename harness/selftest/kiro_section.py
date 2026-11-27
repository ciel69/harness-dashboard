"""The Kiro section's own numbers, printed (group: `py -3 serve.py --selftest-kiro-section`).

`.opencode/specs/metrics-sections/tasks.md` task 4: `summary.kiro` is the Kiro
slice of the metrics, and this group prints what it says about the live journal
instead of leaving the reader to open `--dump-state` and count:

* the window, the session total, the credits and their ruble estimate, and the
  rate the estimate was priced at (`estimated` says whether it is a reading of
  `rateRefs` or the fallback constant);
* every group of the section - one line per `(kind, model)` - with its sessions,
  failures, ungraded rows and credits, so a call kind the ingest never recorded is
  visible as an empty line;
* the empty state: when the journal holds no Kiro session the section answers
  `kiro-empty`, and the group prints that instead of zeros that look like a
  measurement.

The group **reports, it does not judge**: a kind with nine sessions and eight
failures is a fact about the owner's machine, not a defect, so no line has a
ceiling to fail against. The one line that can fail is "the journal could not be
read" - an unreadable journal is not an empty one, and printing `0` for it would
be a guess.

It is its own group and its own flag, never part of `run_all`: one line per kind
of the owner's live journal would pin the `--selftest` golden to this machine,
and the design's 60 s budget belongs to `run_all` alone.

The reads are the section's own: `Reads` for the journal's sessions and
dispatches and the derived `credits` block, exactly as
`collectors/kiro.collect` takes them - the group runs the section's builder, not
a copy of it.
"""
from __future__ import annotations

from harness.app.blocks.reads import Reads
from harness.views import kiro as kiro_view


def _rub(value):
    """A float as `%.2f`, or `n/a` when the section did not measure it."""
    return "n/a" if value is None else "%.2f" % value


def kiro_section(paths):
    """The section's numbers, one line per group; `1` only an unreadable journal."""
    failures = 0

    def report(ok, name, text):
        nonlocal failures
        if not ok:
            failures += 1
        print("%s %-9s %-10s %s" % ("[ok]  " if ok else "[fail]", "kiro-sect",
                                    name, text))

    reads = Reads(dict(paths or {}))
    journal = reads.read("journal")
    if journal.problems:
        report(False, "journal", "; ".join(journal.problems))
        return failures
    snapshot = reads.snapshot(["journalSessions"])
    if snapshot.journal_sessions.get("warnings"):
        report(True, "warnings", "; ".join(snapshot.journal_sessions["warnings"]))
    credits = reads.derived("credits") or {}
    block = kiro_view.build_block(snapshot, journal.data or {}, credits,
                                  reads.now())
    rate, estimated = kiro_view._rate_of(credits)
    report(True, "window",
           "windowDays=%d, %d session(s), %s credit(s), %s RUB (%s at %.4f RUB/credit, "
           "method=%s)" % (
               block["windowDays"], block["totalSessions"],
               "%.2f" % block["totalCredits"], _rub(block["rubEstimated"]),
               "estimated" if block["estimated"] else "measured", rate,
               block["method"]))
    if block.get(kiro_view.EMPTY_MARKER):
        report(True, "groups", "%s - the journal holds no Kiro session"
                               % kiro_view.EMPTY_MARKER)
        return failures
    for group in block["groups"]:
        report(True, "%s/%s" % (group["kind"] or "(no purpose)",
                                group["model"] or "(no model)"),
               "%d session(s), %d failed, %d ungraded, %.2f credit(s), %s RUB" % (
                   group["sessions"], group["failed"], group["ungraded"],
                   group["credits"], _rub(group["rubEstimated"])))
    report(True, "note", block["note"])
    return failures
