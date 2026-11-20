"""Time: one ISO-8601 stamp into an aware UTC datetime.

`.opencode/specs/backend-structure/design.md`: `util/timeutil.py`. The body came
over from `_legacy/serve_core.py` unchanged.
"""
import datetime as dt
import re

# The producer writes seven fractional digits (`...00.0000000Z`); `fromisoformat`
# takes six, so the fraction is cut before parsing.
_FRACTION = re.compile(r"\.(\d+)")


def parse_ts(value):
    """ISO-8601 -> aware UTC datetime, or None. Missing timezone is read as UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    text = text.replace("Z", "+00:00")
    text = _FRACTION.sub(lambda m: "." + m.group(1)[:6], text, count=1)
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)
