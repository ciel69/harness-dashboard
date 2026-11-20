#!/usr/bin/env python3
"""Owner test for `harness.util.numbers` (W1).

Boundaries only, as `.opencode/specs/backend-structure/requirements.md` 4.1 asks:
a missing field, a negative number, a boolean, and `percentile` on 0, 1 and 2
elements - the three sizes where the interpolation index can go out of bounds.

`as_num`'s "booleans are missing" rule is the one that matters most: `True` is
an `int` in Python, so a careless `isinstance(value, (int, float))` would turn
`tzUnknown: true` into the number 1 and a missing figure into a measurement.

    py -3 tests/test_util_numbers.py
"""

from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness.util import numbers  # noqa: E402


class AsNumMissingTests(unittest.TestCase):
    """Every form of 'no value' answers None, never 0."""

    def test_none_is_missing(self):
        self.assertIsNone(numbers.as_num(None))

    def test_empty_and_blank_strings_are_missing(self):
        self.assertIsNone(numbers.as_num(""))
        self.assertIsNone(numbers.as_num("   "))

    def test_booleans_are_missing_not_one_and_zero(self):
        self.assertIsNone(numbers.as_num(True))
        self.assertIsNone(numbers.as_num(False))

    def test_an_unparseable_string_is_missing(self):
        self.assertIsNone(numbers.as_num("n/a"))
        self.assertIsNone(numbers.as_num("12 rub"))

    def test_other_types_are_missing(self):
        self.assertIsNone(numbers.as_num([]))
        self.assertIsNone(numbers.as_num({}))


class AsNumValueTests(unittest.TestCase):
    """A number stays a float, including zero and a negative."""

    def test_an_int_becomes_a_float(self):
        self.assertEqual(numbers.as_num(3), 3.0)
        self.assertIsInstance(numbers.as_num(3), float)

    def test_a_float_passes_through(self):
        self.assertEqual(numbers.as_num(-1.5), -1.5)

    def test_zero_is_a_value_not_a_missing_one(self):
        """Zero is a measurement of its own; it must not collapse to None."""
        self.assertEqual(numbers.as_num(0), 0.0)

    def test_a_numeric_string_is_parsed_with_surrounding_space(self):
        self.assertEqual(numbers.as_num(" 2.75 "), 2.75)
        self.assertEqual(numbers.as_num("-40"), -40.0)


class RoundingTests(unittest.TestCase):
    """`round2` / `round4` keep None and round to the named step."""

    def test_none_stays_none(self):
        self.assertIsNone(numbers.round2(None))
        self.assertIsNone(numbers.round4(None))

    def test_round2_uses_two_decimals(self):
        self.assertEqual(numbers.round2(1.2345), 1.23)
        self.assertEqual(numbers.round2(1.2351), 1.24)

    def test_round4_uses_four_decimals(self):
        self.assertEqual(numbers.round4(1.234567), 1.2346)
        self.assertEqual(numbers.round4(2.75), 2.75)

    def test_a_negative_keeps_its_half(self):
        """`round()` keeps a float's half here (-2.5 -> -2.5) but not -1.005 -> -1.0,
        whose binary form is just under the half. Both are pinned as they are."""
        self.assertEqual(numbers.round2(-2.5), -2.5)
        self.assertEqual(numbers.round2(2.5), 2.5)
        self.assertEqual(numbers.round2(-1.005), -1.0)


class PercentileTests(unittest.TestCase):
    """0, 1 and 2 elements: the three sizes the interpolation index can trip on."""

    def test_zero_elements_is_none(self):
        self.assertIsNone(numbers.percentile([], 0.5))

    def test_only_none_values_is_none(self):
        self.assertIsNone(numbers.percentile([None, None], 0.5))

    def test_one_element_is_itself_at_every_q(self):
        for q in (0.0, 0.5, 1.0):
            self.assertEqual(numbers.percentile([7.0], q), 7.0)

    def test_two_elements_interpolate(self):
        self.assertEqual(numbers.percentile([0.0, 10.0], 0.0), 0.0)
        self.assertEqual(numbers.percentile([0.0, 10.0], 0.5), 5.0)
        self.assertEqual(numbers.percentile([0.0, 10.0], 1.0), 10.0)
        self.assertEqual(numbers.percentile([0.0, 10.0], 0.25), 2.5)

    def test_the_quartile_of_three_elements(self):
        """[1,2,3] at q=0.25 lands on index 0.5: 1.5."""
        self.assertEqual(numbers.percentile([1.0, 2.0, 3.0], 0.25), 1.5)
        self.assertEqual(numbers.percentile([1.0, 2.0, 3.0], 0.75), 2.5)

    def test_none_entries_are_dropped_before_the_index(self):
        """Two values plus a hole is the two-element case, not the three-element one."""
        self.assertEqual(numbers.percentile([0.0, None, 10.0], 0.5), 5.0)

    def test_input_order_does_not_matter(self):
        self.assertEqual(numbers.percentile([10.0, 0.0], 0.5),
                         numbers.percentile([0.0, 10.0], 0.5))

    def test_q_above_one_is_not_clamped(self):
        """The carrier does not clamp q; above 1 the index walks off the list.

        `low = floor(k)` is not bounded by the caller, so q=2.0 raises
        `IndexError` today. W1 moves the body unchanged and pins that: a wave
        that later clamps q has to change this test on purpose.
        """
        with self.assertRaises(IndexError):
            numbers.percentile([0.0, 10.0], 2.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
