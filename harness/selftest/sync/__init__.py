"""The properties of the journal read path, one line each (group:

    py -3 serve.py --selftest-sync

Every case uses its own temp SQLite file in a throwaway state dir: the owner's
real `harness.db` is never opened by `--selftest`. The schema is created with the
same DDL the writer uses (`harness/selftest/fixtures.py`), so a column renamed in
`harness-db.py` fails this check too.

The group is split where the journal read path already separates its concerns,
and the modules run in the order the pinned output prints them:

* `journal.py` - the throwaway databases and the one reader every case uses;
* `claims.py`  - the claims a `~` marker and a dispatch produce, and the source;
* `running.py` - `sync.state`: is anything running, and is it stalled;
* `money.py`   - the money columns, the model currency and the marker number;
* `markers.py` - spec markers by name, task outcomes and the history borrow.
"""
import sys

from harness.selftest.sync.claims import check_claims
from harness.selftest.sync.journal import CheckJournal
from harness.selftest.sync.markers import check_markers
from harness.selftest.sync.money import check_money
from harness.selftest.sync.running import check_running

__all__ = ["CheckJournal", "check_claims", "check_markers", "check_money",
           "check_running", "sync"]


def sync():
    """The properties of the journal read path, one line each."""
    failures = [0]

    def report(ok, name, text):
        if not ok:
            failures[0] += 1
        print("%s %-12s %-16s %s" % ("[ok]  " if ok else "[fail]", "sync", name, text))

    journal = CheckJournal()
    try:
        check_claims(journal, report)
        check_running(journal, report)
        check_money(journal, report)
        check_markers(journal, report)
    finally:
        journal.cleanup()
    if failures[0]:
        # The banner goes to stderr, where the carrier always printed it.
        print("SELFTEST-SYNC failed: %d propert(ies)" % failures[0], file=sys.stderr)
    return failures[0]
