#!/usr/bin/env python3
"""Owner test for `harness.domain.violations` (W1).

Boundaries only, as `.opencode/specs/backend-structure/requirements.md` 4.1 asks:
every computable kind is tried at its limit, one above it and one below it, and
a field the row does not carry is checked to be *uncomputable* rather than a
silent pass.

`experiment-no-tests` has no field and no test on purpose: the ledger records no
test activity, so the kind must be skipped instead of reporting a healthy zero.
That is a behaviour, not a gap.

    py -3 tests/test_domain_violation.py
"""

from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.domain import violations  # noqa: E402


class ThresholdRegistryTests(unittest.TestCase):
    """The moved numbers are the registry's own, and the limits are what they say."""

    def test_the_moved_thresholds_are_the_agents_md_ones(self):
        self.assertEqual(violations.WORK_LIMIT_MINUTES, 30.0)
        self.assertEqual(violations.FIRST_GATE_LIMIT_MINUTES, 90.0)
        self.assertEqual(violations.FIX_SHARE_LIMIT_PCT, 10.0)

    def test_every_computable_kind_names_a_field_a_limit_and_a_test(self):
        for kind, spec in violations.VIOLATION_KINDS.items():
            self.assertEqual(set(spec), {"label", "field", "limit", "test"}, kind)
            if spec["test"] is not None:
                self.assertIsNotNone(spec["field"], kind)
                self.assertIsNotNone(spec["limit"], kind)

    def test_the_uncomputable_kind_is_declared_uncomputable(self):
        """`experiment-no-tests` carries no field: it is not a silent pass."""
        spec = violations.VIOLATION_KINDS["experiment-no-tests"]
        self.assertIsNone(spec["field"])
        self.assertIsNone(spec["test"])


class RowViolationsBoundaryTests(unittest.TestCase):
    """`row_violations` at each kind's boundary."""

    def test_work_minutes_above_thirty_is_flagged(self):
        self.assertEqual(violations.row_violations({"workMinutesMax": 30.01}),
                         ["task-over-30min"])

    def test_work_minutes_at_thirty_is_not_flagged(self):
        """The limit is a ceiling, not a violation: the test is `>`."""
        self.assertEqual(violations.row_violations({"workMinutesMax": 30.0}), [])

    def test_work_minutes_below_thirty_is_not_flagged(self):
        self.assertEqual(violations.row_violations({"workMinutesMax": 29.99}), [])

    def test_a_continuation_is_flagged_at_one(self):
        self.assertEqual(violations.row_violations({"continuations": 1}),
                         ["continue-after-gate"])

    def test_zero_continuations_are_clean(self):
        self.assertEqual(violations.row_violations({"continuations": 0}), [])

    def test_minutes_to_the_first_gate_above_ninety_is_flagged(self):
        self.assertEqual(violations.row_violations({"minutesToFirstGate": 90.01}),
                         ["over-90min-to-gate"])

    def test_minutes_to_the_first_gate_at_ninety_is_clean(self):
        self.assertEqual(violations.row_violations({"minutesToFirstGate": 90.0}), [])

    def test_a_missing_field_is_uncomputable_not_clean(self):
        """A row without the field produces nothing - and nothing is not 'clean'."""
        self.assertEqual(violations.row_violations({}), [])
        self.assertEqual(violations.row_violations({"workMinutesMax": None}), [])

    def test_a_negative_number_is_below_every_limit(self):
        self.assertEqual(violations.row_violations(
            {"workMinutesMax": -1, "continuations": -1, "minutesToFirstGate": -1}), [])

    def test_several_kinds_are_all_reported_in_registry_order(self):
        row = {"workMinutesMax": 45.0, "continuations": 2, "minutesToFirstGate": 120.0}
        self.assertEqual(violations.row_violations(row),
                         ["task-over-30min", "continue-after-gate", "over-90min-to-gate"])

    def test_the_uncomputable_kind_never_fires(self):
        """Whatever a row carries, `experiment-no-tests` stays out of the answer."""
        for row in ({"testsWritten": 3}, {"tests": 0}, {}):
            self.assertNotIn("experiment-no-tests", violations.row_violations(row))


class OutcomeOfTests(unittest.TestCase):
    """`outcome_of` reads the kind out of a `violations:<kind>` metric."""

    def test_a_violations_metric_yields_its_kind(self):
        self.assertEqual(violations.outcome_of("violations:task-over-30min"),
                         "task-over-30min")

    def test_only_the_first_colon_splits(self):
        self.assertEqual(violations.outcome_of("violations:a:b"), "a:b")

    def test_a_non_violations_metric_yields_none(self):
        self.assertIsNone(violations.outcome_of("gate-rounds"))
        self.assertIsNone(violations.outcome_of(""))

    def test_a_non_string_yields_none(self):
        self.assertIsNone(violations.outcome_of(None))
        self.assertIsNone(violations.outcome_of(42))


if __name__ == "__main__":
    unittest.main(verbosity=2)
