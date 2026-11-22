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
   that session's own usage rows, **both built from one read of the transcript**
   (`read_transcript` once, then `per_turn_counters` -> spans and rows). This is
   the adapter's **internal consistency**, not a verification of the store
   against anything, and it is an **exact equality per counter** (`input`,
   `output`, `cache_read`, `reasoning`) because one read cannot see two
   snapshots. Any inequality is a dropped or duplicated row and **exits 1**.
4. **`store-token-gap`** - the one comparison where the store is judged against
   itself: where `session_v2.tokens_*` disagrees with the sum of its own message
   rows, both directions are printed as separate counts (the column **ahead** of
   its rows - a row the store counted and did not keep - and **behind** them - a
   total that lagged), with the sessions named. Never fatal: the column is
   OpenCode's storage, not this adapter, and it is not a reproducible oracle
   (two measurements of the same store minutes apart differed by 743 sessions).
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


def _spans(instance, session_id, transcript=None):
    """The adapter's spans for one session id, as a real `RawSession`.

    `transcript` is the one read to build them from. When it is given, the spans
    are built from **that** read's rows, so the span side and the row side of
    `token-drift` can never see two snapshots of the store; when it is not, the
    adapter reads the store itself (the work half and coverage only count spans
    and never compare them with rows, so they do not need the shared read).
    """
    return instance.spans(RawSession(id=session_id, runtime=telemetry.RUNTIME,
                                     origin="interactive", started_at=""),
                          transcript=transcript)


def _session_rows(transcript, session_id):
    """`(row, entry, counters)` of one session's usage rows, from `transcript`.

    The rows the spans are built from - `transcript.per_turn_counters` over the
    same `messages` list the adapter turns into spans - so `telemetry.row_token_sum`
    and `telemetry.turn_sum` cannot disagree about what the store holds.
    """
    record = (transcript.get("sessions") or {}).get(session_id)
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
        spans = _spans(instance, session_id, transcript)
        turns, tools, _errors = telemetry.work_totals(spans)
        rows.append((session_id, telemetry.compare_work(spans, fact), turns, tools,
                     fact.get("turn_count") or 0, fact.get("tool_calls") or 0))
    return rows


def drift_rows(instance, transcript):
    """`[(session, verdict)]` - the span sum against the session's own rows.

    The one comparison the adapter owns: both sides come from the **one**
    `transcript` read the caller already made - the spans from the same
    `messages` list the row sum is taken over - so this is the adapter's
    **internal consistency**, not a verification of the store against anything.

    The comparison is an **exact equality per counter** (`telemetry.spans_cover_rows`):
    with one read there is no second snapshot for a write to land between, so
    there is no tolerance, and a `TOKEN_DRIFT` here is the adapter having dropped
    or duplicated a message. A session whose rows carry no counter at all is
    `None`: nothing to compare.
    """
    rows = []
    for session_id in sorted(transcript.get("sessions") or {}):
        got = telemetry.turn_sum(_spans(instance, session_id, transcript))
        wanted = telemetry.row_token_sum(_session_rows(transcript, session_id))
        if not any(wanted[name] for name in telemetry.COUNTERS):
            rows.append((session_id, None))
            continue
        agrees = all(telemetry.spans_cover_rows(got[name], wanted[name])
                     for name in telemetry.COUNTERS)
        rows.append((session_id, telemetry.AGREE if agrees else telemetry.TOKEN_DRIFT))
    return rows


def gap_rows(instance, transcript):
    """`[(session, span_sum, column_sum_or_None)]` for `telemetry.store_gaps`.

    The column side is the store's own materialised total, carried on the session
    row by `read_transcript`; the span sum is what the adapter read from the rows,
    from the same one read.
    """
    return [(session_id, telemetry.turn_sum(_spans(instance, session_id, transcript)),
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
        implied = sum(span.cost_rub or 0.0
                      for span in _spans(instance, session_id, transcript)
                      if span.kind == "turn")
        pairs.append((session_id, implied, float(weight)))
    return telemetry.rate_verdict(pairs)


def _print_gaps(store_gap):
    """Name the store's column disagreeing with its rows, in **both** directions.

    `store_gap` is `telemetry.store_gaps`' `[(session, ahead, behind)]`. Both
    directions get their own count and their own lines: a column *behind* its rows
    is a lagging total or rows the column never counted, and hiding it was a
    one-sided report.
    """
    ahead = [(session, delta) for session, delta, _behind in store_gap if delta]
    behind = [(session, delta) for session, _ahead, delta in store_gap if delta]
    if not ahead and not behind:
        print("store-token-gap: none (every column agrees with the sum of its own rows)")
        return
    print("store-token-gap: %d session(s) where session_v2 tokens_* exceeds the sum of "
          "its own rows (%d tokens missing in total), %d session(s) where it is below "
          "them (%d tokens unaccounted) - a finding about the store, not the adapter"
          % (len(ahead), sum(sum(delta.values()) for _session, delta in ahead),
             len(behind), sum(sum(delta.values()) for _session, delta in behind)))
    for session_id, delta in ahead[:GAP_LIST]:
        print("  %s %s ahead: column exceeds rows by %s"
              % (telemetry.STORE_GAP, session_id,
                 ", ".join("%s +%d" % (name, value) for name, value in delta.items())))
    if len(ahead) > GAP_LIST:
        print("  ... and %d more ahead" % (len(ahead) - GAP_LIST))
    for session_id, delta in behind[:GAP_LIST]:
        print("  %s %s behind: rows exceed column by %s"
              % (telemetry.STORE_GAP, session_id,
                 ", ".join("%s +%d" % (name, value) for name, value in delta.items())))
    if len(behind) > GAP_LIST:
        print("  ... and %d more behind" % (len(behind) - GAP_LIST))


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
    compared = [verdict for _sid, verdict in drift if verdict is not None]
    if compared:
        print("adapter internal consistency: %d of %d comparable sessions (turn spans "
              "sum exactly to their own rows, per counter, from one read)"
              % (compared.count(telemetry.AGREE), len(compared)))
    else:
        print("adapter internal consistency: no comparable session (no row carries a "
              "token block)")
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
