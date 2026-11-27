"""Time: one ISO-8601 stamp into an aware UTC datetime, and the week's start.

`.opencode/specs/backend-structure/design.md`: `util/timeutil.py`. The bodies came
over from the old `serve.py` unchanged. `parse_ts` arrived with W1; `iso_week_start`
with W5a, which moved it out of the carrier together with the rest of the reading
helpers. `iso` is the write half of `parse_ts`: the ingest reconcile
(`.opencode/specs/metrics-reconcile/design.md`) writes a computed `finished_at`
back into the journal, and the column's shape is a `2026-11-27T09:19:16.334879Z`.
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


def iso(moment):
    """An aware datetime as the journal's stamp shape (`2026-11-27T09:19:16.334879Z`).

    `None` stays `None`: a value the journal does not know is written as an empty
    column, never as the text `None`.
    """
    return None if moment is None else moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def iso_week_start(moment):
    """The Monday of the ISO week `moment` falls in, as a `date`."""
    day = moment.date() if isinstance(moment, dt.datetime) else moment
    return day - dt.timedelta(days=day.weekday())


# The day key of a record that carries no timestamp: it belongs to the whole log and
# to no dated window (domain/logscope.py reads it, sources/logs.py writes it).
UNDATED_DAY = "undated"


def day_of(stamp):
    """The YYYY-MM-DD of an ISO stamp, or UNDATED_DAY when there is none."""
    return str(stamp or "")[:10] or UNDATED_DAY
