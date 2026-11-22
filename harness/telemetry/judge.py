"""`telemetry/judge.py` - the judge's budget, its calibration and its refusals.

`.opencode/specs/telemetry-plane/tasks.md` task 14, requirements 6.2-6.5, design
section 9. This module holds the *machinery* of a judgement - what it is allowed
to cost, whether its rubric can be trusted yet, and the cases it must refuse -
and **never calls a model**. The judge agent itself is wired in task 18; a test
here must never spend a rouble, which is why nothing below imports a transport.

Six decisions, and each is why the module is shaped the way it is:

* **Budget is 100 RUB a calendar month, and over budget is loud.** Spend is a
  `telemetry_meta` row (`SPEND_PREFIX + "YYYY-MM"`), written through the
  injected journal half exactly like the ingest cursor, so the judge opens no
  connection and holds no SQL. ``gate`` answers a dict whose ``disabled`` flag
  carries the figure; a fixed message (``DISABLED_MESSAGE``) is what a screen
  and a log print, so the judge never stops silently.
* **A rubric is uncalibrated until it has 30 judgements.** ``calibration``
  answers ``{"calibrated": bool, "count": n, "threshold": 30}``: below the
  threshold a verdict is stored with ``uncalibrated: True``, not refused - the
  early verdicts exist and are labelled, which is what lets the golden set be
  scored against them.
* **The judge never judges itself (P7).** A session produced by the judge's own
  model, or by its own agent, is refused with a reason naming which - an agent
  judging its own work is not a measurement. A missing side of the comparison is
  a refusal too, because "I cannot tell" is not "it is fine".
* **A verdict carries its rubric and its version, and the two files differ.**
  ``judgement_id`` is ``<session>:<rubric>@<version>``, so two verdicts under
  different rubrics are two rows, not one overwriting the other: comparing a v1
  score with a v2 score as if they were the same number stops at the storage
  shape.
* **The pending judgement is a plan, not a cost.** ``prepare`` answers exactly
  what ``harness-db.py judgement`` must receive, with ``cost_rub`` left `null`
  until the model actually answers - the cost is recorded from the run, never
  predicted into the ledger.
* **A month is UTC, and it is the caller's clock.** ``month_of`` reads the ISO
  stamp the caller passes, so a test pins the month instead of the wall clock.

The layer is ``telemetry`` (`tests/test_layering.py`): stdlib only, no runtime
named, no store opened, no HTTP imported - the last rule is the test's own
assertion, not a promise.
"""
from __future__ import annotations

from harness.util.timeutil import parse_ts

# The owner's monthly ceiling (`docs/telemetry-plane.md` 9, requirement 6.3).
MONTHLY_BUDGET_RUB = 100.0
# The rubric needs this many judgements before its verdicts count in a KPI
# (requirement 6.4, design "calibration on 30 sessions").
CALIBRATION_SESSIONS = 30
# The match a calibrated rubric must reach against the golden set; recorded here
# so a screen quotes the same number the judge was tuned to.
CALIBRATION_AGREEMENT = 0.80

# One `telemetry_meta` key per month: `judge.spend.2026-11` -> `"12.4"` rubles.
SPEND_PREFIX = "judge.spend."

# The message a disabled judge prints. It names the figure and the budget, because
# "the judge is off" without the number is the silent stop the design forbids.
DISABLED_MESSAGE = (
    "judge disabled: {spend:.2f} RUB spent in {month}, monthly budget {budget:.0f} RUB"
)

# The refusal reasons. Each names *which* equality held, so a log line is a
# diagnosis and not a shrug.
REFUSED_SAME_MODEL = "refused: the judge may not judge its own model {model!r} (P7)"
REFUSED_SAME_AGENT = "refused: the judge may not judge its own agent {agent!r} (P7)"
REFUSED_UNKNOWN_JUDGE = (
    "refused: the judge's own model and agent are unknown, so self-assessment "
    "cannot be ruled out"
)
REFUSED_OVER_BUDGET = DISABLED_MESSAGE

# The rubric a judgement defaults to; a caller may pass another, but the version
# is mandatory whenever the rubric is named.
DEFAULT_RUBRIC = "session-1-5"
DEFAULT_RUBRIC_VERSION = "v1"
# The four points of the rubric (design section 9): followed the brief, chose the
# right tools, invented no facts, did not overreach.
RUBRIC_POINTS = ("brief", "tools", "facts", "scope")


def month_of(stamp):
    """The UTC ``YYYY-MM`` the ISO ``stamp`` falls in, or ``None``.

    ``parse_ts`` reads the stamp (a missing timezone is UTC), and a stamp it
    cannot read is ``None`` rather than "this month" - a spend recorded against
    the wrong month would disable the judge at the wrong time.
    """
    moment = parse_ts(stamp)
    return None if moment is None else "%04d-%02d" % (moment.year, moment.month)


def spend_key(month):
    """The ``telemetry_meta`` key a month's judge spend lives under."""
    return SPEND_PREFIX + month


def spent(month, context=None):
    """The rubles already spent this month; ``0.0`` when no row exists or unwired.

    The value comes from the injected journal half (``context["journal"]`` and
    ``context["conn"]``) as the ``telemetry_meta`` row. An unwired context spends
    nothing - a test without a journal must not disable itself on a guessed
    number.
    """
    journal = (context or {}).get("journal")
    conn = (context or {}).get("conn")
    if journal is None or conn is None:
        return 0.0
    reader = getattr(journal, "read_cursor", None)
    if reader is None:
        return 0.0
    raw = reader(conn, spend_key(month))
    try:
        return float(raw) if raw is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def gate(month, context=None):
    """Whether the judge may run this month: ``{"disabled", "reason", "spend",
    "budget", "message", "remaining", "month"}``.

    Budget is consumed, not reserved: a spend equal to the budget disables the
    judge (``>=``), because another run would pass the ceiling, and the message
    always names the figure (requirement 6.3). ``remaining`` is never negative.
    """
    total = spent(month, context)
    message = DISABLED_MESSAGE.format(spend=total, month=month,
                                      budget=MONTHLY_BUDGET_RUB)
    disabled = total >= MONTHLY_BUDGET_RUB
    return {
        "disabled": disabled,
        "reason": message if disabled else None,
        "message": message,
        "spend": total,
        "budget": MONTHLY_BUDGET_RUB,
        "remaining": max(0.0, MONTHLY_BUDGET_RUB - total),
        "month": month,
    }


def calibration(count, threshold=CALIBRATION_SESSIONS):
    """``{"calibrated", "count", "threshold"}`` for a rubric with ``count`` judgements.

    Exactly at the threshold the rubric is calibrated: the design's "30 sessions
    of calibration" is the point where the rubric becomes trustworthy, so 29 is
    not and 30 is.
    """
    count = int(count or 0)
    return {"calibrated": count >= threshold, "count": count, "threshold": threshold}


def _norm(value):
    """A stripped, lowercased string, or ``None``."""
    return value.strip().lower() if isinstance(value, str) and value.strip() else None


def _model(value):
    """The model id with its provider prefix and its reasoning suffix removed.

    ``plusvibe/deepseek-v4.1-flash-1017-think`` is the same model as
    ``deepseek-v4.1-flash-1017``: the provider is a route, not the model, and the
    `-think` suffix is a mode of the same weights (design section 3.5, alias
    table). Comparing the raw strings would let the judge rule its own output
    "a different model" by spelling alone.
    """
    text = _norm(value)
    if text is None:
        return None
    text = text.rsplit("/", 1)[-1].split(",")[0].strip()
    return text[:-len("-think")] if text.endswith("-think") else text


def refusal(session, judge_model=None, judge_agent=None):
    """Why the judge must not judge this session, or ``None`` when it may.

    The comparison is on the *normalised* model and agent: a provider prefix or
    a `-think` suffix on the same model is still the same model judging itself.
    Unknown on either side is a refusal - "I cannot tell" is not "it is safe".
    """
    if not _norm(judge_model) or not _norm(judge_agent):
        return REFUSED_UNKNOWN_JUDGE
    session = session or {}
    if _model(session.get("model")) is not None and \
            _model(session.get("model")) == _model(judge_model):
        return REFUSED_SAME_MODEL.format(model=judge_model)
    if _norm(session.get("agent")) is not None and \
            _norm(session.get("agent")) == _norm(judge_agent):
        return REFUSED_SAME_AGENT.format(agent=judge_agent)
    return None


def judgement_id(session_id, rubric=DEFAULT_RUBRIC, version=DEFAULT_RUBRIC_VERSION):
    """`<session>:<rubric>@<version>` - two rubrics never share a row."""
    return "%s:%s@%s" % (session_id, rubric, version)


def prepare(session, verdict, score, rationale, *, rubric=DEFAULT_RUBRIC,
            version=DEFAULT_RUBRIC_VERSION, judge_model=None, judge_agent=None,
            calibrated_count=0, evidence_path=None, created_at=None):
    """The stored shape of one verdict, or a refusal naming why it was not made.

    A refusal is ``{"ok": False, "refused": reason, "session": id}`` and carries
    no judgement - a refused run is not a row. A made judgement is the values
    ``harness-db.py judgement`` takes, with ``calibrated: bool`` and
    ``uncalibrated: bool`` (the same fact, said the way the task's acceptance
    asks for it) and ``cost_rub`` left `None`: the caller records the run's own
    cost once the model answers.
    """
    session = session or {}
    session_id = session.get("id") or session.get("session_id") or "?"
    refused = refusal(session, judge_model, judge_agent)
    if refused is not None:
        return {"ok": False, "refused": refused, "session": session_id}
    state = calibration(calibrated_count)
    return {
        "ok": True,
        "id": judgement_id(session_id, rubric, version),
        "session_id": session_id,
        "judge_model": judge_model,
        "rubric": rubric,
        "rubric_version": version,
        "score": score,
        "verdict": verdict,
        "rationale": rationale,
        "cost_rub": None,
        "evidence_path": evidence_path,
        "created_at": created_at,
        "calibrated": state["calibrated"],
        "uncalibrated": not state["calibrated"],
        "calibration": state,
    }


__all__ = [
    "CALIBRATION_AGREEMENT", "CALIBRATION_SESSIONS", "DEFAULT_RUBRIC",
    "DEFAULT_RUBRIC_VERSION", "DISABLED_MESSAGE", "MONTHLY_BUDGET_RUB",
    "RUBRIC_POINTS", "SPEND_PREFIX", "calibration", "gate",
    "judgement_id", "month_of", "prepare", "refusal", "spend_key", "spent",
]
