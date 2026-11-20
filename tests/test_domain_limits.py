#!/usr/bin/env python3
"""Owner test for `harness.domain.limits` (W1).

Boundaries only, as `.opencode/specs/backend-structure/requirements.md` 4.1 asks:
a value at the limit, one below it and one above it decide every branch of
`limit_status`, so a refactor that shifts the comparison by one step fails here
instead of on the page.

The thresholds this wave moves are `MIN_SAMPLE` (the default sample floor) and
`limit_status` itself; the minutes limits belong to `domain.violations`.

    py -3 tests/test_domain_limits.py
"""

from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.domain import limits  # noqa: E402


class LimitStatusBoundaryTests(unittest.TestCase):
    """red over the limit, yellow near it, green below the near band."""

    def test_over_the_limit_is_red(self):
        self.assertEqual(limits.limit_status(31.0, 30.0), "red")

    def test_exactly_at_the_limit_is_not_red(self):
        """The comparison is `>`, not `>=`: the limit itself is allowed."""
        self.assertEqual(limits.limit_status(30.0, 30.0), "yellow")

    def test_just_under_the_limit_is_yellow_inside_the_near_band(self):
        """80% of 30 is 24: 29.99 is inside the band, 24.0 is its lower edge."""
        self.assertEqual(limits.limit_status(29.99, 30.0), "yellow")
        self.assertEqual(limits.limit_status(24.0, 30.0), "yellow")

    def test_below_the_near_band_is_green(self):
        self.assertEqual(limits.limit_status(23.99, 30.0), "green")

    def test_a_missing_value_is_unknown_not_green(self):
        """Null is 'no measurement', never a pass."""
        self.assertEqual(limits.limit_status(None, 30.0), "unknown")

    def test_a_negative_value_is_green(self):
        """A negative number is below every positive limit; it is not special-cased."""
        self.assertEqual(limits.limit_status(-1.0, 30.0), "green")

    def test_a_zero_limit_never_fires_the_near_band(self):
        """`if limit and ...` guards the band: a 0 limit has no 80% edge."""
        self.assertEqual(limits.limit_status(0.0, 0.0), "green")
        self.assertEqual(limits.limit_status(0.01, 0.0), "red")

    def test_a_thin_sample_is_yellow_below_the_floor(self):
        self.assertEqual(limits.limit_status(1.0, 30.0, sample=4), "yellow")

    def test_a_sample_at_the_floor_is_judged_on_the_value(self):
        """MIN_SAMPLE is 5; exactly 5 is enough evidence."""
        self.assertEqual(limits.MIN_SAMPLE, 5)
        self.assertEqual(limits.limit_status(1.0, 30.0, sample=5), "green")

    def test_red_outranks_a_thin_sample(self):
        """Over the limit is red whatever the sample size says."""
        self.assertEqual(limits.limit_status(31.0, 30.0, sample=1), "red")

    def test_the_default_sample_floor_matches_the_constant(self):
        """A caller that passes no sample keeps the documented default."""
        for sample in range(limits.MIN_SAMPLE):
            self.assertEqual(
                limits.limit_status(1.0, 30.0, sample=sample),
                limits.limit_status(1.0, 30.0, sample=sample,
                                    min_sample=limits.MIN_SAMPLE))


if __name__ == "__main__":
    unittest.main(verbosity=2)
