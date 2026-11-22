#!/usr/bin/env python3
"""harness-telemetry-check.py - the opencode adapter against the store it reads.

`docs/telemetry-plane.md` section 1.4 states the property this script measures:
the adapter's spans must reproduce the store's own work counters, and a
difference is an adapter defect rather than a data one. Section 13 spells the
figures: turn coverage `>= 95 %`, `turn_count`/`tool_calls` equal to the store's,
a `tokenAreement` figure, and a `token-drift` that **exits 1** - a drift that
only printed would be read as a pass.

The arithmetic is `harness/sources/telemetry.py` (one module, unit-tested); this
script is the one caller that reads the store and runs `ccusage`. It is launched
through its PowerShell face (`scripts/harness-telemetry-check.ps1`), which is
what the task's acceptance line names.

What is measured, and what is fatal:

1. **work agreement** - the span count of turns and tool calls against the
   session fact's `turn_count`/`tool_calls`. A mismatch is `token-drift` and
   exits 1, because the adapter and the store have stopped describing one
   session.
2. **turn coverage** - sessions with at least one `turn` span (floor 95 %).
3. **turn token sum** - the sum of a session's `turn` tokens against its own
   cost-bearing turns. Reported as a figure over the sessions it can reach; it
   is not folded into the exit code, because the store's materialised
   `session_v2.tokens_*` is not a sum of per-message `input` counters (see
   `session_facts.per_turn_counters`), and a number forced to match it would be
   invented rather than measured.
4. **rate drift** - the cost implied by the recorded tokens against the model
   tariff, compared with `ccusage` when it answers. Printed, **never fatal**.

Nothing here writes: the store is opened `mode=ro` through the source modules,
and the only output is the report on stdout.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.sources import telemetry  # noqa: E402
from harness.sources.external import ccusage  # noqa: E402
from harness.sources.runtimes import REGISTRY  # noqa: E402
from harness.sources.runtimes.records import RawSession  # noqa: E402
from harness.sources.sessions import read_session_facts  # noqa: E402
from harness.sources.transcript import read_transcript  # noqa: E402


def _spans(instance, session_id):
    """The adapter's spans for one session id, as a real `RawSession`."""
    return instance.spans(RawSession(id=session_id, runtime=telemetry.RUNTIME,
                                     origin="interactive", started_at=""))


def _sessions_by_id(store, state_dir):
    """`{id: fact}` of the session facts the work comparison needs."""
    facts = read_session_facts(store, state_dir)
    return {item["session_id"]: item for item in facts["sessions"]}


def work_rows(instance, transcript, facts):
    """`[(session, agreed, turns, tools)]` - spans against the store's own counters."""
    rows = []
    for session_id in sorted(transcript.get("sessions") or {}):
        fact = facts.get(session_id) or {}
        spans = _spans(instance, session_id)
        turns, tools, _errors = telemetry.work_totals(spans)
        rows.append((session_id, telemetry.compare_work(spans, fact), turns, tools,
                     fact.get("turn_count") or 0, fact.get("tool_calls") or 0))
    return rows


def rate_report(instance, transcript, weights):
    """`(verdict, detail)` of the rate half over the sessions `ccusage` priced."""
    if not isinstance(weights, dict) or not weights.get("available"):
        return (telemetry.RATE_UNAVAILABLE,
                "ccusage did not answer; the rate half is not compared")
    priced = weights.get("costs") or {}
    pairs = []
    for session_id in sorted(transcript.get("sessions") or {}):
        weight = priced.get(session_id)
        if not isinstance(weight, (int, float)) or isinstance(weight, bool) or weight <= 0:
            continue
        implied = sum(span.cost_rub or 0.0 for span in _spans(instance, session_id)
                      if span.kind == "turn")
        pairs.append((session_id, implied, float(weight)))
    return telemetry.rate_verdict(pairs)


def main(argv=None):
    """Run the comparisons; return 1 only on lost work agreement or coverage."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--store", default=os.environ.get("HARNESS_OPENCODE_DB"),
                        help="the store to read (default: $HARNESS_OPENCODE_DB, then the "
                             "board's state dir, then the OpenCode data dir)")
    parser.add_argument("--state-dir", default=None,
                        help="a directory whose opencode.db is the store")
    args = parser.parse_args(argv)

    instance = REGISTRY[telemetry.RUNTIME]
    instance.store = args.store
    instance.state_dir = args.state_dir
    probe = instance.probe()
    if not probe.available:
        print("telemetry-check: FAIL %s" % (probe.reason or "store unavailable"))
        return 1

    transcript = read_transcript(args.store, args.state_dir)
    if transcript.get("warnings"):
        print("telemetry-check: FAIL %s" % ", ".join(transcript["warnings"]))
        return 1

    sessions = transcript.get("sessions") or {}
    work = work_rows(instance, transcript, _sessions_by_id(args.store, args.state_dir))
    agreed = sum(1 for _sid, ok, *_rest in work if ok)
    print("work agreement: %d of %d sessions (turns and tool calls equal the store)"
          % (agreed, len(work)))
    for session_id, ok, turns, tools, expected_turns, expected_tools in work:
        if not ok:
            print("  %s %s: spans %d turns/%d tools, store %d/%d"
                  % (telemetry.TOKEN_DRIFT, session_id, turns, tools,
                     expected_turns, expected_tools))

    cover = [(sid, any(span.kind == "turn" for span in _spans(instance, sid)))
             for sid in sessions]
    coverage_pct, with_turns, total = telemetry.coverage(cover)
    if total:
        print("turn coverage: %.1f %% (%d of %d sessions have a turn span)"
              % (coverage_pct, with_turns, total))
    else:
        print("turn coverage: no session in the store")

    token_pct, compared = telemetry.token_agreement(
        [(sid, _token_verdict(instance, sid)) for sid in sessions])
    if compared:
        print("token agreement: %.1f %% over %d comparable sessions "
              "(turn sum against the session's own token block, tolerance %.0f %%)"
              % (token_pct, compared, telemetry.TOKEN_AGREEMENT_TOLERANCE * 100))
    else:
        print("token agreement: no comparable session (the store keeps no token block)")

    verdict, detail = rate_report(instance, transcript, ccusage.read())
    print("rate drift: %s - %s" % (verdict, detail))

    drift = [sid for sid, ok, *_rest in work if not ok]
    if drift:
        print("telemetry-check: FAIL token-drift in %d session(s): %s"
              % (len(drift), ", ".join(drift[:10])))
        return 1
    if total and coverage_pct < telemetry.COVERAGE_FLOOR_PCT:
        print("telemetry-check: FAIL turn coverage %.1f %% below %.0f %%"
              % (coverage_pct, telemetry.COVERAGE_FLOOR_PCT))
        return 1
    print("telemetry-check: OK")
    return 0


def _token_verdict(instance, session_id):
    """`AGREE`, `TOKEN_DRIFT` or `None` for one session's turn sum."""
    record = read_transcript(instance.store, instance.state_dir,
                             session_id=session_id)["sessions"].get(session_id)
    if record is None:
        return None
    totals = record["session"].get("token_totals")
    verdict = telemetry.compare_tokens(_spans(instance, session_id), totals)
    if verdict is None:
        return None
    return telemetry.AGREE if verdict else telemetry.TOKEN_DRIFT


if __name__ == "__main__":
    sys.exit(main())
