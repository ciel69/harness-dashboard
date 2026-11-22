"""`telemetry/bundle_logs.py` - the log's share of the bundle's `numbers`, scoped.

The bundle is about one agent over one window, so the runtime log's counts it
carries have to be the counts of that agent over that window - not the whole
log's, which is what folding `counts` in used to do. The scoping is
`domain/logscope.scope`, the same call the Agents screen's logs panel makes, so
the panel and the bundle show one figure for one (agent, window) pair; a
difference between them would mean the two scoped differently, and that is the
bug `tests/test_bundle.py` pins.

Kept out of `bundle.py`, which sits at the module budget.
"""
from __future__ import annotations

from harness.domain import logscope
from harness.telemetry.bundle_evidence import RETRY_LEVELS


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


def log_numbers(log_report, classes, agent=None, window=None, session_facts=None):
    """`{errors, retries, errorClass, retryLevels}` of the log for one agent and window.

    `classes` is the fixed key list the caller prints, so a class the log never
    named is a zero and not a missing key. `retryLevels` is `{level: n}`: the log
    speaks to the provider level, so a plain count lands there; a report that
    already split its `retries` per level (and is read unscoped) keeps its split.
    """
    data = log_data(log_report)
    since, until = logscope.days_of(window)
    found = logscope.scope(data, logscope.addresses_of(session_facts, agent), since, until)
    split = data.get("retries")
    levels = ({level: int(split.get(level) or 0) for level in RETRY_LEVELS}
              if isinstance(split, dict) and agent is None and not (since or until)
              else {"provider": found["retries"]})
    return {"errors": found["errors"], "retries": found["retries"],
            "errorClass": {name: int(found["counts"].get(name) or 0) for name in classes},
            "retryLevels": levels}


__all__ = ["log_data", "log_numbers"]
