#!/usr/bin/env python3
"""harness-telemetry-check.py - the opencode adapter against the store it reads.

`docs/telemetry-plane.md` section 1.4 states the property this script measures and
section 13 (P1) spells the figures: turn coverage `>= 95 %`, `turn_count`/
`tool_calls` equal to the store's, and a `token-drift` that **exits 1** - a drift
that only printed would be read as a pass.

**The token half is two comparisons with two owners** (tp-6 round three). The
arithmetic is `harness/sources/telemetry.py` (one module, unit-tested); this
script is the one caller that reads the store and runs `ccusage`. It is launched
through its PowerShell face (`scripts/harness-telemetry-check.ps1`), which is what
the task's acceptance line names.

What is measured, and what is fatal:

1. **work agreement** - the span count of turns and tool calls against the
   session fact's `turn_count`/`tool_calls`. A mismatch is `token-drift` and exits
   1, because the adapter and the store have stopped describing one session.
2. **turn coverage** - sessions with at least one `turn` span (floor 95 %).
3. **red `token-drift`** - the sum of a session's `turn` spans against the sum of
   that session's own usage rows, both taken from the reader that builds the
   spans. This is the adapter's own consistency and it must be 100 % by
   construction; a session below it is a dropped or duplicated row and **exits
   1**. The 2 % tolerance applies over the row sum.
4. **`store-token-gap`** - where `session_v2.tokens_*` disagrees with the sum of
   its own message rows, the session and both figures are named. Printed, **never
   fatal**: the column is OpenCode's storage, not this adapter, and it is not a
   reproducible oracle (two measurements of the same store minutes apart differed
   by 743 sessions). A column below its rows is not reported; only one ahead is,
   because that is a row the store counted and did not keep.
5. **rate drift** - the cost implied by the recorded tokens against the model
   tariff, compared with `ccusage` when it answers. Printed, **never fatal**.

Nothing here writes: the store is opened `mode=ro` through the source modules, and
the only output is the report on stdout.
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
from harness.sources.transcript import per_turn_counters, read_transcript  # noqa: E402

# The message type whose rows become `turn` spans; the same constant the adapter
# reads (`runtimes/opencode.ASSISTANT`). Repeating the literal here keeps this
# script from importing a runtime module as a name (`test_adapter_contract`).
ASSISTANT = "assistant"

# How many `store-token-gap` sessions are listed before the list is cut.
GAP_LIST = 20


def _spans(instance, session_id):
    """The adapter's spans for one session id, as a real `RawSession`."""
    return instance.spans(RawSession(id=session_id, runtime=telemetry.RUNTIME,
                                     origin="interactive", started_at=""))


def _session_rows(instance, session_id):
    """`(row, entry, counters)` of one session's usage rows, in append order.

    The rows the spans are built from, read through the same transcript reader
    and ordered by the same function, so `telemetry.row_token_sum` and
    `telemetry.turn_sum` cannot disagree about what the store holds.
    """
    record = read_transcript(instance.store, instance.state_dir,
                             session_id=session_id)["sessions"].get(session_id)
    if record is None:
        return []
    return per_turn_counters([row for row in record["messages"] if row[2] == ASSISTANT])


def _sessions_by_id(store, state_dir):
    """`{id: fact}` of the session facts the work comparison needs."""
    facts = read_session_facts(store, state_dir)
    return {item["session_id"]: item for item in facts["sessions"]}


def work_rows(instance, transcript, facts):
    """`[(session, agreed, turns, tools, turns_expected, tools_expected)]`."""
    rows = []
    for session_id in sorted(transcript.get("sessions") or {}):
        fact = facts.get(session_id) or {}
        spans = _spans(instance, session_id)
        turns, tools, _errors = telemetry.work_totals(spans)
        rows.append((session_id, telemetry.compare_work(spans, fact), turns, tools,
                     fact.get("turn_count") or 0, fact.get("tool_calls") or 0))
    return rows


def drift_rows(instance, transcript):
    """`[(session, verdict)]` - the span sum against the session's own rows.

    The one comparison the adapter owns: both sides read the same rows, so a
    `TOKEN_DRIFT` here is the adapter having dropped or duplicated a message. A
    session whose rows carry no counter at all is `None`: nothing to compare.

    The span read and the row read are two reads of a store that is being written
    while it is read - the session doing the work writes a message per tool call -
    so growth is expected and only a shortfall is drift: a row (and so a turn)
    that landed between the two reads makes the rows ahead of the spans. What is
    never expected is the spans summing to **more** than the rows, which is a
    duplicated row, or to less than the rows beyond what a message can add.

    Growth is bounded rather than ignored: `telemetry.row_token_sum` is the row
    side and `telemetry.grew` decides, so the rule is one function the
    `StoreGapTests` and `ReconcileTests` both exercise.
    """
    rows = []
    for session_id in sorted(transcript.get("sessions") or {}):
        got = telemetry.turn_sum(_spans(instance, session_id))
        counters = _session_rows(instance, session_id)
        wanted = telemetry.row_token_sum(counters)
        if not any(wanted[name] for name in telemetry.COUNTERS):
            rows.append((session_id, None))
            continue
        one_turn = telemetry.largest_row(counters)
        agrees = all(telemetry.spans_cover_rows(got[name], wanted[name], one_turn)
                     for name in telemetry.COUNTERS)
        rows.append((session_id, telemetry.AGREE if agrees else telemetry.TOKEN_DRIFT))
    return rows


def gap_rows(instance, transcript):
    """`[(session, span_sum, column_sum_or_None)]` for `telemetry.store_gaps`.

    The column side is the store's own materialised total, carried on the session
    row by `read_transcript`; the span sum is what the adapter read from the rows.
    """
    return [(session_id, telemetry.turn_sum(_spans(instance, session_id)),
             (record["session"] or {}).get("token_totals"))
            for session_id, record in sorted((transcript.get("sessions") or {}).items())]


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


def _print_gaps(store_gap):
    """Name every session the store's column beats its own rows on."""
    if not store_gap:
        print("store-token-gap: none (every column agrees with the sum of its own rows)")
        return
    missing = sum(sum(delta.values()) for _session, delta in store_gap)
    print("store-token-gap: %d session(s) where session_v2 tokens_* exceeds the sum of "
          "its own rows, %d tokens missing in total (a finding about the store, not "
          "the adapter)" % (len(store_gap), missing))
    for session_id, delta in store_gap[:GAP_LIST]:
        print("  %s %s: column - rows = %s"
              % (telemetry.STORE_GAP, session_id,
                 ", ".join("%s -%d" % (name, value) for name, value in delta.items())))
    if len(store_gap) > GAP_LIST:
        print("  ... and %d more" % (len(store_gap) - GAP_LIST))


def main(argv=None):
    """Run the comparisons; return 1 only on lost work agreement, drift or coverage."""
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

    drift = drift_rows(instance, transcript)
    drift_pct, drift_compared = telemetry.token_agreement(drift)
    if drift_compared:
        print("token drift: %.1f %% of %d comparable sessions (turn spans against the "
              "session's own usage rows, tolerance %.0f %%)"
              % (drift_pct, drift_compared, telemetry.TOKEN_AGREEMENT_TOLERANCE * 100))
    else:
        print("token drift: no comparable session (no row carries a token block)")
    for session_id, verdict in drift:
        if verdict == telemetry.TOKEN_DRIFT:
            print("  %s %s: turn spans do not sum to the session's own rows"
                  % (telemetry.TOKEN_DRIFT, session_id))

    _print_gaps(telemetry.store_gaps(gap_rows(instance, transcript)))

    verdict, detail = rate_report(instance, transcript, ccusage.read())
    print("rate drift: %s - %s" % (verdict, detail))

    lost = [sid for sid, ok, *_rest in work if not ok]
    lost += [sid for sid, verdict in drift if verdict == telemetry.TOKEN_DRIFT]
    if lost:
        print("telemetry-check: FAIL token-drift in %d session(s): %s"
              % (len(lost), ", ".join(sorted(set(lost))[:10])))
        return 1
    if total and coverage_pct < telemetry.COVERAGE_FLOOR_PCT:
        print("telemetry-check: FAIL turn coverage %.1f %% below %.0f %%"
              % (coverage_pct, telemetry.COVERAGE_FLOOR_PCT))
        return 1
    print("telemetry-check: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
