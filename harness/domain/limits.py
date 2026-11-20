"""The limit thresholds and the one function that judges a value against one.

`.opencode/specs/backend-structure/design.md`: `domain/limits.py` - "single
source of the numbers". A constant moves here only because a function here reads
it; the rest of the carrier's thresholds stay where they are until the wave that
moves their owner.

`MIN_SAMPLE` lives in the carrier inside the `limits` block but is read by
`limit_status`'s default argument, so it moves with it. The minutes thresholds
are read by the violation registry in `domain.violations`, not here.
"""
# "below this a percentage is not trustworthy" - also the default sample floor of
# `limit_status`, which is why it travelled with the function.
MIN_SAMPLE = 5


def limit_status(value, limit, sample=None, min_sample=MIN_SAMPLE):
    """red over the limit, yellow near it or on a thin sample, green otherwise."""
    if value is None:
        return "unknown"
    if value > limit:
        return "red"
    if sample is not None and sample < min_sample:
        return "yellow"
    if limit and value >= limit * 0.8:
        return "yellow"
    return "green"
