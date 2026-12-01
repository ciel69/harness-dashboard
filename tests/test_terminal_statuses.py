#!/usr/bin/env python3
"""Owner test for the `timeout` status at its readers and the decision around it
(proxy-budgets task 7).

    py -3 tests/test_terminal_statuses.py

The watchdog kills a dispatch that crosses a threshold and writes the terminal status
`timeout` (requirement 6.4). Three readers decide what such a row means, and this file
is the one place that pins the answer, because a status vocabulary split across a
PowerShell script and two Python views has no compiler to catch a drift:

* **the watchdog's own terminal set**, `$DoneStatuses` in `harness-watchdog.ps1`. The
  live script lives outside this repository, so the bytes under review are read from
  `.opencode/specs/proxy-budgets/producer-watchdog.ps1` - the review copy - and the
  live file is compared too when it is present. The set is frozen exactly: a status
  added to it must be a deliberate, reviewed act, which is why an unknown value is not
  `done` and keeps being watched rather than passing silently.
* **the board's failure reading**, `FAILED_STATUSES` in `harness/views/agents.py` and
  `harness/views/kiro.py`. `timeout` is a failure there: the dispatch spent its money
  and its wall clock and closed no task, so calling it a success would inflate the
  role's completion rate exactly while the harness was burning budget on a loop.
* **the predicates those two sections actually call** - `agents_view._failed`,
  `agents_view._is_finished` and `kiro_view._verdict` - so the literals cannot be right
  while the code path forgot to use them.

The negative cases pin the other half of the choice: a status outside the vocabulary is
not invented as a failure, is not counted as a finished row when it is the `unknown` the
reconcile writes, and its exit code still decides on its own.

Stdlib only: no network, no database, no writes, no PowerShell run - the vocabulary is
read as text and the predicates are called as plain functions.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.views import agents as agents_view  # noqa: E402
from harness.views import kiro as kiro_view  # noqa: E402

WATCHDOG_REVIEW = ROOT / ".opencode" / "specs" / "proxy-budgets" / "producer-watchdog.ps1"
WATCHDOG_LIVE = Path.home() / ".config" / "opencode" / "scripts" / "harness-watchdog.ps1"

# The terminal vocabulary the watchdog owns after task 5, frozen here on purpose: a
# sixth status is a decision about who stops watching a dispatch, not a typo fix.
DONE_STATUSES = frozenset({"merged", "closed", "abandoned", "cancelled", "timeout"})

# The board's failure vocabulary, identical in both views.
FAILED_STATUSES = frozenset({"failed", "crashed", "timeout"})

_ASSIGNMENT = re.compile(r"^\s*\$DoneStatuses\s*=\s*@\((?P<body>[^)]*)\)", re.MULTILINE)
_QUOTED = re.compile(r"'([^']*)'|\"([^\"]*)\"")


def done_statuses(path):
    """`$DoneStatuses` of one `harness-watchdog.ps1`, as a lower-cased set.

    The assignment is read as text rather than executed: the watchdog is a 25 KB
    script whose other statements talk to Orca and to the journal, and a test that
    ran it would need a dispatch to talk about. A missing assignment is `None`, so
    the caller can say which file lost it.
    """
    text = path.read_text(encoding="utf-8")
    match = _ASSIGNMENT.search(text)
    if match is None:
        return None
    body = match.group("body")
    return frozenset((first or second).strip().lower()
                     for first, second in _QUOTED.findall(body))


def row(status, exit_code=0, started="2026-12-01T10:00:00Z",
        finished="2026-12-01T10:41:00Z"):
    """One `dispatches` row as the two views read it."""
    return {"id": "d-20261201100000000-aaaaaa", "status": status,
            "exit_code": exit_code, "started_at": started, "finished_at": finished}


class WatchdogDoneStatusesTests(unittest.TestCase):
    """`timeout` is terminal for the watchdog, and the set stays closed."""

    def test_the_review_copy_carries_timeout(self):
        statuses = done_statuses(WATCHDOG_REVIEW)
        self.assertIsNotNone(statuses, "no $DoneStatuses in %s" % WATCHDOG_REVIEW)
        self.assertIn("timeout", statuses)

    def test_the_live_watchdog_carries_it_too(self):
        if not WATCHDOG_LIVE.exists():
            self.skipTest("no live harness-watchdog.ps1 on this machine")
        statuses = done_statuses(WATCHDOG_LIVE)
        self.assertIsNotNone(statuses, "no $DoneStatuses in %s" % WATCHDOG_LIVE)
        self.assertIn("timeout", statuses)

    def test_the_terminal_vocabulary_is_exactly_the_five(self):
        for path in (WATCHDOG_REVIEW, WATCHDOG_LIVE):
            if path.exists():
                with self.subTest(path=str(path)):
                    self.assertEqual(done_statuses(path), DONE_STATUSES)

    def test_running_and_unknown_are_never_done(self):
        statuses = done_statuses(WATCHDOG_REVIEW)
        self.assertNotIn("running", statuses)
        self.assertNotIn("unknown", statuses)


class BoardFailedStatusesTests(unittest.TestCase):
    """Both views count `timeout` as a failure, and their predicates agree."""

    def test_the_agents_literal_carries_timeout(self):
        self.assertEqual(agents_view.FAILED_STATUSES, FAILED_STATUSES)

    def test_the_kiro_literal_carries_timeout(self):
        self.assertEqual(kiro_view.FAILED_STATUSES, FAILED_STATUSES)

    def test_the_two_readings_do_not_drift(self):
        self.assertEqual(agents_view.FAILED_STATUSES, kiro_view.FAILED_STATUSES)

    def test_a_timeout_row_with_a_clean_exit_is_a_failure_in_agents(self):
        for exit_code in (0, None, ""):
            with self.subTest(exit_code=exit_code):
                self.assertTrue(agents_view._failed(row("timeout", exit_code)),
                                "the status alone must decide")

    def test_a_timeout_row_is_a_failure_in_kiro(self):
        dispatch = row("timeout", 0)
        self.assertEqual(kiro_view._verdict({"dispatch_id": dispatch["id"]},
                                            {dispatch["id"]: dispatch}), "failed")

    def test_case_and_padding_do_not_hide_a_timeout(self):
        self.assertTrue(agents_view._failed(row(" Timeout ")))
        dispatch = row("TIMEOUT", 0)
        self.assertEqual(kiro_view._verdict({"dispatch_id": dispatch["id"]},
                                            {dispatch["id"]: dispatch}), "failed")

    def test_a_timeout_row_is_finished_and_so_not_live(self):
        self.assertTrue(agents_view._is_finished(row("timeout")))
        # No finish stamp: the kill wrote the status but not the moment, so the row is
        # not a measured finish either - it is not quietly reported as one.
        self.assertFalse(agents_view._is_finished(row("timeout", finished=None)))

    def test_a_non_zero_exit_is_still_a_failure_on_its_own(self):
        self.assertTrue(agents_view._failed(row("merged", 137)))


class UnknownStatusIsNoSilentPassTests(unittest.TestCase):
    """A status nobody declared is neither a failure nor silently done."""

    def test_an_unknown_status_is_not_invented_as_a_failure(self):
        self.assertNotIn("zombie", agents_view.FAILED_STATUSES)
        self.assertNotIn("zombie", kiro_view.FAILED_STATUSES)
        self.assertFalse(agents_view._failed(row("zombie", 0)))

    def test_the_watchdog_keeps_watching_an_unknown_status(self):
        self.assertNotIn("zombie", done_statuses(WATCHDOG_REVIEW))

    def test_the_reconcile_unknown_is_not_a_finished_row(self):
        self.assertFalse(agents_view._is_finished(row("unknown", None)))

    def test_the_exit_code_still_decides_for_an_unknown_status(self):
        self.assertTrue(agents_view._failed(row("zombie", 1)))

    def test_kiro_does_not_invent_a_failure_from_an_unknown_status(self):
        dispatch = row("zombie", 0)
        self.assertEqual(kiro_view._verdict({"dispatch_id": dispatch["id"]},
                                            {dispatch["id"]: dispatch}), "ok")


if __name__ == "__main__":
    unittest.main(verbosity=2)
