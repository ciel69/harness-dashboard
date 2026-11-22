"""`telemetry/bundle_logs.py` - the log's share of the bundle's `numbers`, scoped.

The bundle is about one agent over one window, so the runtime log's counts it
carries have to be the counts of that agent over that window - not the whole
log's, which is what folding `counts` in used to do. The scoping is
`domain/logscope.scope`, the one call the Agents screen's logs panel makes too,
so the panel and the bundle show one figure for one (agent, window) pair; a
difference between them would mean the two scoped differently, and that is the
bug `tests/test_bundle.py` pins.

**One reader, one number (tp-19 round three).** Two defects produced two
figures. `build_bundle` accepted the log as `log_report` only, so a caller that
handed the payload's block in as `logs=` had it dropped and the bundle printed
zero beside the panel's seven; `report_from` now takes either key. And the
report `sources/logs.collect` returns carries the day map **and** the flat
`counts`, so a bundle that folded `counts` into a day-scoped count read every
error twice; the counts now come from `logscope.scope` alone, which reads the
day map (`logscope.day_index`).

**One join, one address space (tp-19 round four).** The reader addresses a line
by the id it carried: `sessionID` when the runtime wrote one, and otherwise the
process `run` (`96d2744a`) - on the owner's log 53 159 of 53 190 errors are on
runs. A scope that only knew session ids attributed 31 of them, so the panel
attributed a run by proximity and the bundle asked for an `agent` field the log
does not carry and found none. `log_numbers` now applies `logscope.translate`
with `logscope.run_agent` answer over the same `session_facts` the panel has,
*before* it scopes, so both sides read one translated report.

A window may be worded either way - `{start, end}` or the panel's `{from, to}` -
because the same payload carries the second.

Kept out of `bundle.py`, which sits at the module budget.
"""
from __future__ import annotations

from harness.domain import logscope

# The keys a caller may use to hand the log in without wrapping it.
REPORT_KEYS = ("log_report", "logs", "report")


def log_data(log_report):
    """The report's data block: a `SourceResult`, its dict form, or the bare report."""
    data = getattr(log_report, "data", None)
    if isinstance(data, dict):
        return data
    if not isinstance(log_report, dict):
        return {}
    if isinstance(log_report.get("data"), dict):
        return log_report["data"]
    return log_report


def report_from(inputs):
    """The log report out of any key a caller uses, or `{}` when none was given."""
    for key in REPORT_KEYS:
        value = inputs.get(key)
        if value is not None:
            return value
    return {}


def _class_count(block, name):
    """A class's count from a built panel block's `classes` rows."""
    for row in block.get("classes") or ():
        if isinstance(row, dict) and row.get("class") == name:
            return int(row.get("count") or 0)
    return 0


def log_numbers(log_report, classes, agent=None, window=None, session_facts=None):
    """`{errors, retries, errorClass, retryLevels, unattributed}` of the log for one agent and window.

    `classes` is the fixed key list the caller prints, so a class the log never
    named is a zero and not a missing key. The counts are `logscope.scope` over
    the report **after `logscope.translate`** - the same join the panel's
    `build_logs_block` applies, with the same `session_facts` - so the figure
    here and the figure on the screen are one reading of one joined report
    (tp-19 round four: the panel attributed a run by proximity and the bundle by
    a field the log does not carry, and the two printed 7 and 0). `retryLevels`
    is `{level: n}`: the log speaks to the provider level, so its retries land
    there. `unattributed` is the bucket of lines no session claims - a run the
    facts cannot be held to, or a line with no address at all - carried whole so
    the bundle names it exactly as the panel's `withoutSession` does.
    """
    if isinstance(log_report, dict) and isinstance(log_report.get("filter"), dict):
        # Already a panel block: its own scope is the figure, not a re-count.
        return {"errors": int(log_report.get("errors") or 0),
                "retries": int(log_report.get("retries") or 0),
                "errorClass": {name: _class_count(log_report, name) for name in classes},
                "retryLevels": {"provider": int(log_report.get("retries") or 0)},
                "unattributed": dict(log_report.get("withoutSession") or
                                     {"errors": 0, "retries": 0})}
    data = log_data(log_report)
    data = logscope.translate(data, logscope.run_agent(
        session_facts, logscope.log_addresses(data)))
    since, until = logscope.days_of(window)
    addresses = logscope.addresses_of(session_facts, agent)
    found = logscope.scope(data, addresses, since, until)
    return {"errors": found["errors"], "retries": found["retries"],
            "errorClass": {name: int(found["counts"].get(name) or 0) for name in classes},
            "retryLevels": {"provider": found["retries"]},
            "unattributed": dict(found["withoutSession"])}


__all__ = ["REPORT_KEYS", "log_data", "log_numbers", "report_from"]
