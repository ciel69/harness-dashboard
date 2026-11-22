#!/usr/bin/env python3
"""Owner test for efficiency v2: its version, its weights and the trend break (tp-13).

    py -3 tests/test_efficiency_v2.py

`.opencode/specs/telemetry-plane` task 13 and `docs/telemetry-plane.md` 5.6.1.
v1 scores the five frictions the ledger can see (`views/efficiency.py`); v2 keeps
them and adds the six the telemetry plane makes visible, out of the spans and the
log. The four rules that decide whether a v2 number means anything are the four
groups below:

* **No source, no score.** A window with no span is `null` with a stated reason,
  never zeros - v2 did not exist before the plane, and the live store has spans
  only from today, so a v2 over an older window must be `null` across the board.
* **Both versions, each labelled.** A window with spans scores v1 and v2, and
  every block names its version. Neither is merged into the other.
* **The trend carries the boundary and the break label**, and no line is drawn
  across it.
* **v1 against v2 is refused, not computed**: a comparison returns a refusal
  object, never a number.

The last group is the process rule 5.6.1 rule 3 makes: the weights were recorded
in `harness-rules.jsonl` **before** the first score, and `validFrom` predates it.

Every case is hermetic: the facts, rows, spans and the log report are dicts built
here, and the rules file is read, never written. Stdlib only.
"""

from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.views import efficiency_v2 as eff_v2  # noqa: E402
from harness.views import efficiency_rubric as rubric  # noqa: E402
from harness.views.efficiency import _fill, build_efficiency_block  # noqa: E402

# The registry the weights were written to, as a **fixture**: the test reads a
# resolved row that predates this run and never the machine's own registry
# (`~/.config/opencode/state/harness-rules.jsonl`), which made the case fail on a
# clean checkout and pass on the owner's box. The fixture row is `eff_v2.rule_entry()`
# with `evidence` added, so the recorded weights and the rubric are one table.
RULES_FILE = ROOT / "tests" / "fixtures" / "eff-v2" / "harness-rules.jsonl"

# A window whose every day is before the boundary: no span can exist there.
PAST = {"from": "2026-10-01", "to": "2026-10-14"}
# A window on and around the switch, where the live store's spans start.
SWITCHING = {"from": "2026-11-19", "to": "2026-11-22"}


def fact(session, day="2026-11-22", agent="backend", origin="dispatch",
         dispatch="d-1", join_kind="session-id", confidence=1.0, outcome="merged",
         cost=10.0, cost_kind="measured", fixed=0, continuations=0, violations=(),
         work_minutes=10.0, gate_minutes=10.0, gate_self_calls=0):
    """One session fact plus the frictions v1's bucket reads (`efficiency._fill`).

    The shape is `sources/sessions.read_session_facts`'s own, with the journal's
    friction columns where a case wants them - built the way the real snapshot
    builds a row, instead of one invented shape per test.
    """
    return {
        "id": "opencode:%s" % session, "session_id": session, "runtime": "opencode",
        "repo": "alpha", "agent": agent, "origin": origin,
        "dispatch_id": dispatch if origin == "dispatch" else None,
        "join_kind": join_kind, "join_confidence": confidence,
        "outcome": outcome, "cost_rub": cost, "cost_kind": cost_kind,
        "fixRounds": fixed, "continuations": continuations,
        "violationKinds": list(violations), "workMinutesMax": work_minutes,
        "minutesToFirstGate": gate_minutes, "gate_self_calls": gate_self_calls,
        "started_at": "%sT10:00:00Z" % day,
    }


def span(session, kind="tool", ordinal=1, tool_ok=1, status="ok", error_class=None,
         self_gate=0):
    """One journal span row, `kind` one of `turn`, `tool`, `interaction`.

    `session` is the bare name; the row's id is `opencode:<name>`, the same id a
    fact carries, so a span joins its session by one spelling of the id.
    """
    return {"span_id": "%s-%s-%d" % (session, kind, ordinal),
            "session_id": "opencode:%s" % session, "kind": kind,
            "ordinal": ordinal, "status": status, "error_class": error_class,
            "tool_ok": tool_ok, "tool_name": "bash", "self_gate": self_gate,
            "started_at": "2026-11-22T10:00:00Z"}


def spans_of(*sessions):
    """A tree per session: ten turns, a tool call per turn, one interaction.

    Each name is prefixed `opencode:` when it is not already, so a caller passes
    a fact id (`opencode:s3`) or a bare name (`s3`) and the id is spelled one way.
    """
    out = []
    for session in sessions:
        name = session[len("opencode:"):] if session.startswith("opencode:") \
            else session
        for ordinal in range(1, 11):
            out.append(span(name, "turn", ordinal))
            out.append(span(name, "tool", ordinal))
        out.append(span(name, "interaction", 1))
    return out


def sample(sessions, day="2026-11-22"):
    """The `sample_of(day)` shape `eff_v2.daily` reads for one ledger day."""
    facts = [fact("%s-%d" % (sessions, index), day=day) for index in range(5)]
    return {"sessions": facts, "rows": [],
            "spans": spans_of(*[f["session_id"] for f in facts]),
            "log": {"retries": 2}}


def read_rules(path=RULES_FILE):
    """The registry rows as dicts; an absent file is an empty list."""
    try:
        with io.open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]
    except OSError:
        return []


def day(date, value):
    """One point of the block's own `v1.days`: `{date, version, value, tasks}`.

    The trend consumes this series, never the summary's 14-day buckets: a bucket
    prints `eff: null` for any day under `MIN_WORK_SAMPLE` measured rows, and
    reading that field is how a window full of scored days drew "no point".
    """
    return {"date": date, "version": "v1", "value": value, "tasks": 1}


class NoSourceTests(unittest.TestCase):
    """Rule 2: no source, no score - a window with no spans is null with a reason."""

    def test_a_past_window_is_null_v2_with_a_reason(self):
        """The live store has spans only from today: a pre-span window is null."""
        block = build_efficiency_block(
            {"sessions": [fact("a", day="2026-10-05"), fact("b", day="2026-10-06")],
             "warnings": []},
            rows=[], window=PAST, spans=[], log_report=None)
        reading = block["effV2"]["v2"]
        self.assertIsNone(reading["value"], "a v2 score was invented without a span")
        self.assertTrue(reading["reason"], "a null v2 must say why")
        self.assertIn("no spans", reading["reason"])
        self.assertEqual(reading["sample"]["spans"], 0)

    def test_a_null_v2_is_never_a_zero_across_the_board(self):
        """Every day of a pre-span window is blank for v2, not 0: 0 reads as terrible.

        The v1 points are present and labelled `v1` - the history is not lost -
        but no day is scored by v2 and every blank day carries its reason.
        """
        points = [day("2026-10-%02d" % index, 71.0) for index in range(1, 8)]
        trend = eff_v2.daily(points, lambda day: {}, _fill)
        drawn = [point for segment in trend["segments"] for point in segment]
        self.assertEqual({point["version"] for point in drawn}, {"v1"},
                         "a day before the boundary was scored by v2")
        self.assertFalse(any(point["value"] == 0 for point in drawn),
                         "a pre-span day was drawn at zero")
        self.assertEqual(trend["blank"], [], "no day after the boundary is in this window")
        no_spans = eff_v2.daily([day("2026-11-22", None)], lambda day: {}, _fill)
        self.assertEqual(len(no_spans["blank"]), 1, "the blank day must be named")
        self.assertIsNone(no_spans["blank"][0].get("value"))
        self.assertIn("no spans", no_spans["blank"][0]["reason"])

    def test_no_tool_span_leaves_the_error_rate_unmeasured(self):
        """A friction with no source is absent from the rubric, never a zero."""
        facts = [fact("%d" % index) for index in range(5)]
        spans = [span("%d" % index, "turn", 1) for index in range(5)]
        reading = eff_v2.score_v2(facts, [], spans, None, _fill)
        self.assertNotIn("toolErrorRate", reading["measured"],
                         "an absent tool span was scored as a zero error rate")


class BothVersionsTests(unittest.TestCase):
    """Rule: a window with spans scores both rubrics, each labelled."""

    def block(self):
        facts = [fact("s%d" % index) for index in range(6)]
        spans = spans_of(*["opencode:s%d" % index for index in range(6)])
        return build_efficiency_block({"sessions": facts, "warnings": []},
                                      rows=[], window=SWITCHING, spans=spans,
                                      log_report={"retries": 1})

    def test_both_versions_carry_a_number_and_a_label(self):
        block = self.block()
        self.assertEqual(block["version"], "v1")
        self.assertEqual(block["v1"]["version"], "v1")
        self.assertIsInstance(block["v1"]["value"], (int, float))
        reading = block["effV2"]["v2"]
        self.assertEqual(reading["version"], "v2")
        self.assertEqual(block["effV2"]["v1"]["version"], "v1")
        self.assertIsInstance(reading["value"], (int, float), reading["reason"])
        self.assertTrue(0.0 <= reading["value"] <= 100.0)

    def test_the_v2_weights_are_the_spec_table(self):
        """The rubric is 5.6.1's published set, not a number chosen here."""
        self.assertEqual(rubric.WEIGHTS, {
            "rework": 0.28, "time": 0.18, "toolErrorRate": 0.16, "turns": 0.12,
            "cont": 0.10, "interruptions": 0.06, "viol": 0.04, "gate": 0.03,
            "selfGate": 0.02, "retry": 0.01})
        self.assertAlmostEqual(sum(rubric.WEIGHTS.values()), 1.0, places=6)

    def test_both_numbers_are_not_merged_into_one(self):
        """`refused` is present exactly when both rubrics scored: never a delta."""
        block = self.block()
        refused = block["effV2"]["refused"]
        self.assertIsNotNone(refused, "two numbers without a refusal is a mixed rubric")
        self.assertEqual(refused["versions"], ["v1", "v2"])
        self.assertIsNone(refused["value"])


class TrendBreakTests(unittest.TestCase):
    """Rule 3: the trend carries the boundary date, the break label, and no line across."""

    # One crossing series, oldest first: two v1 days, then a day on the switch
    # whose v2 reading is a number (`sample` gives it spans).
    CROSSING = [day("2026-11-20", 64.0), day("2026-11-21", 61.0),
                day("2026-11-22", None)]

    def test_a_crossing_trend_carries_the_break(self):
        trend = eff_v2.daily(self.CROSSING, sample, _fill)
        self.assertEqual(trend["boundary"], eff_v2.BOUNDARY)
        self.assertIsNotNone(trend["break"], "a crossed boundary must be labelled")
        self.assertEqual(trend["break"]["date"], eff_v2.BOUNDARY)
        self.assertEqual(trend["break"]["label"], eff_v2.BREAK_LABEL)
        self.assertFalse(trend["drawnAcross"], "a line was drawn across the switch")

    def test_the_series_splits_into_two_segments_never_one(self):
        trend = eff_v2.daily(self.CROSSING, sample, _fill)
        self.assertEqual(trend["versions"], ["v1", "v2"],
                         "the two rubrics must be two segments")
        for segment in trend["segments"]:
            self.assertEqual(len({point["version"] for point in segment}), 1,
                             "a segment mixed two rubrics - that is a line across")

    def test_a_window_on_one_side_announces_no_break(self):
        points = [day("2026-11-19", 70.0), day("2026-11-20", 66.0)]
        trend = eff_v2.daily(points, sample, _fill)
        self.assertIsNone(trend["break"], "an uncrossed boundary was announced")
        self.assertEqual(trend["versions"], ["v1"])
        self.assertEqual([point["value"] for point in trend["segments"][0]],
                         [70.0, 66.0], "the v1 values must be the ones the series carries")


class RefusalTests(unittest.TestCase):
    """Rule 4: v1 against v2 is refused, not computed."""

    def test_a_cross_version_comparison_is_a_refusal_object(self):
        refused = eff_v2.compare("v1", "v2")
        self.assertIsInstance(refused, dict)
        self.assertTrue(refused["refused"])
        self.assertEqual(refused["kind"], "version-mismatch")
        self.assertEqual(refused["versions"], ["v1", "v2"])
        self.assertIsNone(refused["value"], "a refusal carried a number")
        self.assertIn("v1", refused["reason"])
        self.assertIn("v2", refused["reason"])

    def test_a_same_version_comparison_needs_no_refusal(self):
        self.assertIsNone(eff_v2.compare("v2", "v2"))

    def test_the_refusal_names_the_measured_rubric(self):
        refused = eff_v2.refusal("v1", "v2")
        self.assertIn("two different rubrics", refused["reason"])
        self.assertEqual(set(refused), {"refused", "kind", "asked", "versions",
                                        "value", "reason"})


class WeightRecordTests(unittest.TestCase):
    """Rule 1: the weights are in the registry, and recorded before any score."""

    def test_the_weights_entry_exists_and_is_the_rubric(self):
        rows = read_rules()
        self.assertTrue(rows, "the fixture registry %s is unreadable" % RULES_FILE)
        entry = next((row for row in rows if row.get("id") == eff_v2.WEIGHTS_RULE),
                     None)
        self.assertIsNotNone(entry, "`%s` is not in harness-rules.jsonl"
                             % eff_v2.WEIGHTS_RULE)
        self.assertEqual(entry["weights"], rubric.WEIGHTS,
                         "the recorded weights drifted from the rubric")
        for key in ("id", "status", "metric", "text"):
            self.assertTrue(str(entry.get(key) or "").strip(),
                            "a registry row needs %s" % key)

    def test_the_valid_from_predates_any_v2_score(self):
        """The weights were fixed before the first measurement, and say so."""
        entry = next((row for row in read_rules()
                      if row.get("id") == eff_v2.WEIGHTS_RULE), None)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["validFrom"], eff_v2.BOUNDARY,
                         "the weights and the boundary must name one date")
        self.assertLessEqual(entry["validFrom"], eff_v2.BOUNDARY,
                             "a weight recorded after the first score is a fit")

    def test_the_entry_the_block_writes_is_the_one_in_the_file(self):
        """`rule_entry()` is what was recorded: one source, not two spellings."""
        entry = eff_v2.rule_entry()
        self.assertEqual(entry["id"], eff_v2.WEIGHTS_RULE)
        self.assertEqual(entry["weights"], rubric.WEIGHTS)
        self.assertEqual(entry["validFrom"], eff_v2.BOUNDARY)
        self.assertEqual(entry["status"], "proposed")


class FrictionListTests(unittest.TestCase):
    """A claimed friction must exist: listed, weighted, and computed by something."""

    def test_every_listed_telemetry_friction_has_a_weight(self):
        """`TELEMETRY_FRICTIONS` is what v2 adds, so each entry needs a `WEIGHTS` key.

        `stalled` was listed with no weight and nothing computing it - a friction
        the board claimed and never measured. It is either implemented (a weight
        and a source, in the same change) or absent from the list.
        """
        self.assertEqual(set(rubric.TELEMETRY_FRICTIONS) - set(rubric.WEIGHTS),
                         set(), "a listed friction has no weight")
        self.assertNotIn("stalled", rubric.TELEMETRY_FRICTIONS)

    def test_the_retry_friction_reads_the_log_that_was_handed_in(self):
        """`log_report` is the source `retry` names; a block that drops it never measures it.

        The live path passes `snapshot.logs` through `summary` into the block, so
        a window with sessions, spans and a log measures `retry`; the same window
        with no log leaves it missing. Both halves are checked, because a test
        that only reads the reported number would pass on a hard-coded zero.
        """
        facts = [fact("s%d" % index) for index in range(5)]
        spans = spans_of(*["opencode:s%d" % index for index in range(5)])
        block = build_efficiency_block({"sessions": facts, "warnings": []},
                                       rows=[], window=SWITCHING, spans=spans,
                                       log_report={"retries": 4})
        measured = block["effV2"]["v2"]["measured"]
        self.assertIn("retry", measured, "the log was not read for the retry rate")
        self.assertGreater(block["effV2"]["v2"]["factors"]["retry"]["raw"], 0.0,
                           "the log's retries never reached the retry rate")
        bare = build_efficiency_block({"sessions": facts, "warnings": []},
                                      rows=[], window=SWITCHING, spans=spans,
                                      log_report=None)
        self.assertEqual(bare["effV2"]["v2"]["factors"]["retry"]["raw"], 0.0,
                         "a retry was invented without a log")


class DaySeriesTests(unittest.TestCase):
    """Blocker 1: the day series fills for a realistic window, and the trend draws it.

    The unit cases below (`trend_row`/`days_out` separately) are exactly how the
    bug survived, so this group builds the **block** from a window with a few
    dated rows and asserts the day points exist with their values.
    """

    WINDOW = {"from": "2026-11-05", "to": "2026-11-22"}

    def rows(self):
        """Six journal rows, one or two a day, stamped the way the journal stamps them.

        Two rows carry only `started_at` (a session fact's clock) and two only
        `createdAtParsed` (the journal's own), so a series that reads one key
        alone drops half the days - the bug this group pins.
        """
        return [
            {"key": "a/1", "repo": "alpha", "agent": "backend", "outcome": "merged",
             "fixRounds": 0, "workMinutesMax": 12.0, "createdAtParsed": "2026-11-05T10:00:00+00:00"},
            {"key": "a/2", "repo": "alpha", "agent": "backend", "outcome": "merged",
             "fixRounds": 1, "workMinutesMax": 20.0, "createdAtParsed": "2026-11-06T11:00:00+00:00"},
            {"key": "a/3", "repo": "alpha", "agent": "backend", "outcome": "closed",
             "fixRounds": 0, "workMinutesMax": 30.0, "createdAtParsed": "2026-11-06T17:00:00+00:00"},
            {"key": "a/4", "repo": "alpha", "agent": "backend", "outcome": "merged",
             "fixRounds": 0, "workMinutesMax": 8.0, "started_at": "2026-11-07T09:00:00Z"},
            {"key": "a/5", "repo": "alpha", "agent": "backend", "outcome": "merged",
             "fixRounds": 0, "workMinutesMax": 15.0, "createdAtParsed": "2026-11-09T09:00:00+00:00"},
            {"key": "a/6", "repo": "alpha", "agent": "backend", "outcome": "closed",
             "fixRounds": 2, "workMinutesMax": 25.0, "started_at": "2026-11-12T09:00:00Z"},
        ]

    def block(self):
        return build_efficiency_block({"sessions": [], "warnings": []},
                                      rows=self.rows(), window=self.WINDOW)

    def test_the_day_points_exist_with_their_values(self):
        days = self.block()["v1"]["days"]
        self.assertEqual([point["date"] for point in days],
                         ["2026-11-05", "2026-11-06", "2026-11-07", "2026-11-09",
                          "2026-11-12"],
                         "a day of the window landed on no point")
        self.assertTrue(all(isinstance(point["value"], (int, float)) for point in days),
                        days)
        self.assertTrue(all(point["version"] == "v1" for point in days))
        self.assertEqual([point["tasks"] for point in days], [1, 2, 1, 1, 1])

    def test_a_started_at_only_row_lands_on_its_own_day(self):
        """A session fact's `started_at` with no `createdAtParsed` is still a day."""
        days = {point["date"]: point for point in self.block()["v1"]["days"]}
        self.assertIn("2026-11-07", days, "`started_at` was not read as a stamp")
        self.assertIn("2026-11-12", days, "`started_at` was not read as a stamp")

    def test_a_thin_day_is_scored_without_the_group_floor(self):
        """One task on a day is still a day point: `MIN_WORK_SAMPLE` is a group floor."""
        days = {point["date"]: point for point in self.block()["v1"]["days"]}
        self.assertIsNotNone(days["2026-11-05"]["value"],
                             "a one-task day was dropped by the group's floor")

    def test_the_trend_draws_those_days(self):
        """The trend is built from the block's own series, so it cannot be empty."""
        trend = self.block()["trend"]
        drawn = [point for segment in trend["segments"] for point in segment]
        self.assertTrue(drawn, "the trend drew nothing over a window that has days")
        self.assertEqual([point["date"] for point in drawn],
                         ["2026-11-05", "2026-11-06", "2026-11-07", "2026-11-09",
                          "2026-11-12"])
        self.assertEqual(trend["headline"], "one rubric across this window (v1); no break to draw")


if __name__ == "__main__":
    unittest.main(verbosity=2)
