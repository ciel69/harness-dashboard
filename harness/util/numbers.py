"""Numeric helpers: a numeric value or a missing one, and the two roundings.

`.opencode/specs/backend-structure/design.md`: `util/numbers.py`. The bodies came
over from the old `serve.py` unchanged - W1 moved code, it did not rewrite it, so
a defect that lived in the carrier lives here until the wave that owns the fix
names it.
"""
import math


def as_num(value):
    """Numeric value or None. Null, '' and booleans are missing, never 0."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def round2(value):
    return None if value is None else round(value, 2)


def round4(value):
    return None if value is None else round(value, 4)


def round1(value):
    return None if value is None else round(value, 1)


def percentile(values, q):
    """Linear-interpolation percentile (same method the review harness uses)."""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    k = (len(vals) - 1) * q
    low = math.floor(k)
    high = min(low + 1, len(vals) - 1)
    return vals[low] + (vals[high] - vals[low]) * (k - low)
