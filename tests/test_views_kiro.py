#!/usr/bin/env python3
"""Owner test for the `summary.kiro` section (metrics-sections task 4).

    py -3 tests/test_views_kiro.py

`.opencode/specs/metrics-sections/design.md` «`summary.kiro`» is the contract, and
the design's «Проверка» 3 is the fixture below: a journal whose Kiro sessions span
three call kinds (`purpose`) splits into three groups, the rate is taken from
`credits.valuation.rateRefs` by the rule (most credits, ties by ascending
`rateRef`), and an empty journal answers `kiro-empty`.

Four more rules the section owns, each its own test:

* `failed` is the dispatch's verdict, not the session's - an `exit_code` that is
  not null and not zero, or a `status` of `failed`/`crashed`; a session with no
  `dispatch_id` is `ungraded` and never failed; an empty `exit_code` on a
  reconcile-closed row is not a failure;
* the window is thirty days by `started_at`, and only `runtime='kiro'` rows are
  in it;
* `totalCredits` and each group's `credits` are the session credits, and
  `rubEstimated` is those credits at the section's rate;
* the fallback rate is the constant, and `estimated` says so.

`build_block` takes plain dicts - the snapshot-shaped object, the journal read,
the credits block and the clock - so nothing here opens a store or a file.

Stdlib only, no network, no writes.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.views import kiro as kiro_view  # noqa: E402

NOW = "2026-11-27T12:00:00Z"


def session(session_id, purpose, started, credits, dispatch_id=None,
            models=("claude-opus-5.5",), runtime="kiro"):
    """One journal `sessions` row, shaped as `read_journal_sessions` answers it."""
    return {"id": session_id, "runtime": runtime, "session_id": "s-%s" % session_id,
            "models_json": '["%s"]' % models[0] if models else None,
            "purpose": purpose, "credits": credits, "credit_kind": "measured",
            "started_at": started, "ended_at": started, "dispatch_id": dispatch_id,
            "agent": "backend", "role": "work", "origin": "orca",
            "attrs_json": "{}"}


def dispatch(dispatch_id, status="done", exit_code=0):
    """One journal `dispatches` row: the verdict a session's `dispatch_id` names."""
    return {"id": dispatch_id, "status": status, "exit_code": exit_code}


def snapshot(*rows):
    """A `Snapshot`-shaped object carrying the `journalSessions` read."""
    class Stub:
        journal_sessions = {"sessions": list(rows), "warnings": []}
    return Stub()


def credits_with(refs):
    """A `summary.credits` block carrying a valuation with `refs`."""
    return {"total": 0.0, "valuationStatus": "ok",
            "valuation": {"rateRefs": list(refs)}}


def ref(rate_ref, credit, rub):
    return {"rateRef": rate_ref, "credits": credit, "rub": rub}


def journal(*dispatches):
    return {"dispatches": list(dispatches)}


class UnnamedSessionTests(unittest.TestCase):
    """A session the ingest could not name must not take the block down.

    `_group_key` answers `None` for an empty `purpose` and for an unreadable
    `models_json`; a tuple with `None` in one position cannot be ordered against a
    tuple holding a string there, so `sorted(groups)` raised `TypeError` and the
    whole `summary.kiro` block disappeared (deep-gate round 1).
    """

    def test_an_empty_purpose_and_a_missing_model_sort_beside_the_named_ones(self):
        rows = [session("a", "spec", "2026-11-20T10:00:00Z", 3.0),
                session("b", None, "2026-11-20T11:00:00Z", 2.0),
                session("c", "chat", "2026-11-20T12:00:00Z", 1.0, models=None)]
        block = kiro_view.build_block(snapshot(*rows), journal(), credits_with([]), NOW)

        self.assertEqual(block["totalSessions"], 3)
        printed = [(group["kind"], group["model"]) for group in block["groups"]]
        self.assertIn((None, "claude-opus-5.5"), printed, "no title, a model")
        self.assertIn(("chat", None), printed, "a title, no model")
        self.assertEqual(len(printed), 3, "three sessions, three groups")

    def test_a_rate_reference_with_no_rubles_falls_back_to_the_estimate(self):
        """Credits at no price are no price: 0.0 with `estimated=False` would lie."""
        block = kiro_view.build_block(
            snapshot(session("a", "spec", "2026-11-20T10:00:00Z", 10.0)),
            journal(), credits_with([ref("tier-a", 9.0, 0.0)]), NOW)

        self.assertTrue(block["estimated"], "a zero rate is not a measurement")
        self.assertGreater(block["rubEstimated"], 0.0)


class ThreeGroupsTests(unittest.TestCase):
    """The design's «Проверка» 3: a fixture of three kinds is three groups."""

    def build(self):
        rows = [
            session("a", "spec", "2026-11-20T10:00:00Z", 10.0),
            session("b", "spec", "2026-11-20T11:00:00Z", 5.0),
            session("c", "dispatch", "2026-11-21T10:00:00Z", 2.0),
            session("d", "chat", "2026-11-22T10:00:00Z", 1.0,
                    models=("claude-sonnet-5.5",)),
        ]
        credit = credits_with([ref("tier-a", 9.0, 14.0), ref("tier-b", 18.0, 30.0)])
        return kiro_view.build_block(snapshot(*rows), journal(), credit, NOW)

    def test_three_groups_by_purpose(self):
        block = self.build()
        kinds = [(group["kind"], group["model"]) for group in block["groups"]]
        self.assertEqual(kinds, [("chat", "claude-sonnet-5.5"),
                                 ("dispatch", "claude-opus-5.5"),
                                 ("spec", "claude-opus-5.5")])
        spec = block["groups"][2]
        self.assertEqual(spec["sessions"], 2)
        self.assertEqual(spec["credits"], 15.0)

    def test_the_contract_keys_are_present(self):
        block = self.build()
        self.assertEqual(set(block),
                         {"windowDays", "totalSessions", "totalCredits",
                          "rubEstimated", "estimated", "method", "groups",
                          "days", "note", kiro_view.EMPTY_MARKER})
        self.assertFalse(block[kiro_view.EMPTY_MARKER])
        self.assertEqual(block["method"], "purpose")
        self.assertEqual(block["note"], kiro_view.NOTE)
        self.assertEqual(block["windowDays"], 30)
        self.assertEqual(block["totalSessions"], 4)

    def test_rate_is_the_largest_rate_ref(self):
        """`tier-b` has 18 credits against `tier-a`'s 9: 30/18 is the rate."""
        block = self.build()
        rate = 30.0 / 18.0
        self.assertFalse(block["estimated"])
        self.assertAlmostEqual(block["rubEstimated"], round(18.0 * rate, 2))
        self.assertAlmostEqual(block["groups"][2]["rubEstimated"],
                               round(15.0 * rate, 2))


class RateRuleTests(unittest.TestCase):
    """`rateRef` by most credits, ties by ascending name; no reference -> fallback."""

    def test_a_tie_goes_to_the_ascending_rate_ref(self):
        credit = credits_with([ref("zz", 10.0, 20.0), ref("aa", 10.0, 10.0)])
        block = kiro_view.build_block(
            snapshot(session("a", "spec", "2026-11-20T00:00:00Z", 1.0)),
            journal(), credit, NOW)
        # `aa`: 10/10 = 1.0 per credit; `zz` would have been 2.0.
        self.assertEqual(block["rubEstimated"], 1.0)

    def test_without_rate_refs_the_fallback_is_estimated(self):
        block = kiro_view.build_block(
            snapshot(session("a", "spec", "2026-11-20T00:00:00Z", 2.0)),
            journal(), credits_with([]), NOW)
        self.assertTrue(block["estimated"])
        self.assertAlmostEqual(block["rubEstimated"],
                               round(2.0 * kiro_view.FALLBACK_RATE, 2))

    def test_without_a_valuation_at_all_the_fallback_holds(self):
        block = kiro_view.build_block(
            snapshot(session("a", "spec", "2026-11-20T00:00:00Z", 3.0)),
            journal(), {"valuation": None}, NOW)
        self.assertTrue(block["estimated"])
        self.assertAlmostEqual(block["rubEstimated"],
                               round(3.0 * 1.6446, 2))


class EmptyJournalTests(unittest.TestCase):
    """An empty journal answers its own empty state with the `kiro-empty` marker."""

    def test_empty_journal_carries_the_marker(self):
        block = kiro_view.build_block(snapshot(), journal(), None, NOW)
        self.assertTrue(block["kiro-empty"])
        self.assertEqual(block["totalSessions"], 0)
        self.assertEqual(block["totalCredits"], 0.0)
        self.assertEqual(block["groups"], [])
        self.assertEqual(block["days"], [])
        # No session: the fallback rate is not followed by a misleading `estimated`.
        self.assertFalse(block["estimated"])

    def test_a_non_kiro_runtime_only_is_empty_too(self):
        rows = [session("a", "spec", "2026-11-20T00:00:00Z", 2.0,
                        runtime="opencode")]
        block = kiro_view.build_block(snapshot(*rows), journal(), None, NOW)
        self.assertTrue(block["kiro-empty"])


class VerdictTests(unittest.TestCase):
    """`failed` from the dispatch; no dispatch -> `ungraded`; empty exit code is ok."""

    def test_a_nonzero_exit_code_is_a_failure(self):
        rows = [session("a", "spec", "2026-11-20T00:00:00Z", 1.0, "d1")]
        block = kiro_view.build_block(snapshot(*rows),
                                      journal(dispatch("d1", "done", 2)), None, NOW)
        self.assertEqual(block["groups"][0]["failed"], 1)

    def test_a_failed_status_is_a_failure(self):
        rows = [session("a", "spec", "2026-11-20T00:00:00Z", 1.0, "d1")]
        block = kiro_view.build_block(snapshot(*rows),
                                      journal(dispatch("d1", "crashed", 0)), None, NOW)
        self.assertEqual(block["groups"][0]["failed"], 1)

    def test_no_dispatch_id_is_ungraded_not_failed(self):
        rows = [session("a", "spec", "2026-11-20T00:00:00Z", 1.0)]
        block = kiro_view.build_block(snapshot(*rows),
                                      journal(dispatch("d1", "failed", 9)), None, NOW)
        group = block["groups"][0]
        self.assertEqual((group["failed"], group["ungraded"]), (0, 1))

    def test_an_empty_exit_code_on_a_reconcile_row_is_not_a_failure(self):
        rows = [session("a", "spec", "2026-11-20T00:00:00Z", 1.0, "d1")]
        block = kiro_view.build_block(
            snapshot(*rows), journal(dispatch("d1", "unknown", "")), None, NOW)
        group = block["groups"][0]
        self.assertEqual((group["failed"], group["ungraded"]), (0, 0))

    def test_a_zero_exit_code_is_not_a_failure(self):
        rows = [session("a", "spec", "2026-11-20T00:00:00Z", 1.0, "d1")]
        block = kiro_view.build_block(
            snapshot(*rows), journal(dispatch("d1", "done", 0)), None, NOW)
        self.assertEqual(block["groups"][0]["failed"], 0)


class WindowTests(unittest.TestCase):
    """The window is thirty days by `started_at`; a row outside it is not counted."""

    def test_an_old_session_is_outside_the_window(self):
        rows = [
            session("old", "spec", "2026-10-01T00:00:00Z", 9.0),
            session("new", "spec", "2026-11-20T00:00:00Z", 2.0),
        ]
        block = kiro_view.build_block(snapshot(*rows), journal(), None, NOW)
        self.assertEqual(block["totalSessions"], 1)
        self.assertEqual(block["totalCredits"], 2.0)

    def test_a_row_without_a_start_cannot_be_placed(self):
        rows = [session("a", "spec", None, 1.0)]
        block = kiro_view.build_block(snapshot(*rows), journal(), None, NOW)
        self.assertTrue(block["kiro-empty"])

    def test_days_are_grouped_by_the_start_date(self):
        rows = [
            session("a", "spec", "2026-11-20T01:00:00Z", 1.0),
            session("b", "spec", "2026-11-20T02:00:00Z", 1.0),
            session("c", "chat", "2026-11-21T02:00:00Z", 1.0),
        ]
        block = kiro_view.build_block(snapshot(*rows), journal(), None, NOW)
        self.assertEqual([day["date"] for day in block["days"]],
                         ["2026-11-20", "2026-11-21"])
        self.assertEqual(block["days"][0]["sessions"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
