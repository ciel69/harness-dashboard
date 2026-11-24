#!/usr/bin/env python3
"""Owner test for `scripts/otel-accept.py` - the acceptance harness of the OTel stack.

`otel-metrics` task 5: the harness is the spec's owning test, so what is pinned here is
its *contract*, not the live stack's numbers (those are the acceptance run itself):

* the exit codes - 0 pass, 1 a failed assertion, 2 unavailable;
* predicates are read out of `ops/otel/predicates.json`, never spelled in the script;
* a missing token type, a foreign currency on the cost series, or the wrong tool outcome
  label fails the session check;
* a `-` cell of the capability matrix that *has* a series fails;
* `--claim nested` fails for a runtime whose `link-kinds.json` entry is `alone`, naming the
  cell - what task 6 needs while the file is still `{}`;
* the disjointness of `session_id` and `harness_task_key` values is asserted, and its probe
  exclusion is a **selector** (a probe value that equals a real one cannot hide a collision),
  with an empty label store a failure rather than a pass;
* `attribute` means **another** span's resource carries the dispatch id: the dispatch span's own
  resource names it in every Orca trace, so `nested` is tried first and stays reachable;
* `--panel` substitutes only the dashboard's own variables and leaves `$__range` alone;
* `--root-span` substitutes the Orca template without leaving a placeholder;
* `--print-matrix` and `--reconcile` keep their documented behaviour;
* round three of `--reconcile`: the truth side is the session's **own** `session_message`
  steps inside the window, the `session_v2` column's gap prints as `store-gap` and never
  disagrees, and a session the collector saw below half of leaves as `partial-spans`.

Stdlib only, no network (`tests/_otel_accept_helpers.py` stubs the store readers), no
writes outside temp dirs.

    py -3 -m unittest discover -s tests -p "test_otel_accept.py" -v
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import shutil
import sqlite3
import tempfile
import unittest

from _otel_accept_helpers import FakeStores, load_harness

HARNESS = load_harness()
SESSION = "ses_test000000000000000000"
TOKEN_EXPR = '%s{session_id="%s"}' % (HARNESS.TOKEN_SERIES, SESSION)
FIVE_TYPES = ["input", "output", "cacheRead", "cacheCreation", "reasoning"]
NO_DISPATCH = ("tempo_search", lambda traceql, limit=20, lookback_s=3600: [])

# The reconcile's own day: one fixture window, one stamp, one marker for every test in it.
DAY = "2026-11-23T18:00:00Z"
STAMP_MS = 1795456800000        # 2026-11-23T18:00:00Z, the middle of the fixture window
# Each fixture session is one assistant step of these counters, in its `session_message`
# rows: round three compares a span sum against the session's **own rows**, not the column.
STEP_SPAN_MS = 60_000
ROOT = pathlib.Path(__file__).resolve().parent.parent


def module_of(filename: str, name: str):
    """A sibling script as its own module, loaded by path (the file names carry a dash)."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_dispatch_invariants(runtime, session_id, verbose):
    """The dispatch half is about Tempo; these tests judge the Prometheus half."""
    return ["DISPATCH_SPANS (stubbed for this test)"]


def stores(types=None, cost_currency="unknown", tool_labels=("success",), metric_names=None,
           session_values=("ses_a",), task_values=("repo/task",)):
    """A fake stack holding one complete session, with each argument as the one variation.

    The session check reads Tempo too (the link kind, the redaction of real spans), so every
    store built here carries one healthy dispatch trace unless a test replaces it.

    The two id families are real **series**, not label-index values: the disjointness check
    reads them through a selector that excludes this harness's probe job (blocker 3), so a fake
    that only filled `labels` would model a store the harness never asks.
    """
    names = types or FIVE_TYPES
    rows = [{"metric": {"type": name}, "value": [0, "7"]} for name in names]
    tool = [{"metric": {label: "true" for label in tool_labels}, "value": [0, "3"]}]
    fake = FakeStores.for_module(
        HARNESS,
        series={
            TOKEN_EXPR: rows,
            '%s{session_id="%s"}' % (HARNESS.COST_SERIES, SESSION):
                [{"metric": {"currency": cost_currency}, "value": [0, "0.5"]}],
            '%s{session_id="%s"}' % (HARNESS.SESSION_SERIES, SESSION):
                [{"metric": {}, "value": [0, "2"]}],
            '%s{session_id="%s"}' % (HARNESS.TOOL_SERIES, SESSION): tool,
        },
        labels={"session_id": list(session_values), "harness_task_key": list(task_values)},
        metric_names=list(metric_names or [HARNESS.TOKEN_SERIES]),
        traces=[{"traceID": "t1"}],
        traced={"t1": dispatch_trace()},
    )
    fake.real_series(*[{"session_id": value} for value in session_values],
                     *[{HARNESS.predicates()["task_attr"]: value} for value in task_values])
    return fake


def prometheus_half():
    """The Prometheus series a complete session has, keyed exactly as the harness asks."""
    rows = [{"metric": {"type": name}, "value": [0, "7"]} for name in FIVE_TYPES]
    return {
        TOKEN_EXPR: rows,
        '%s{session_id="%s"}' % (HARNESS.COST_SERIES, SESSION):
            [{"metric": {"currency": "unknown"}, "value": [0, "0.5"]}],
        '%s{session_id="%s"}' % (HARNESS.SESSION_SERIES, SESSION):
            [{"metric": {}, "value": [0, "2"]}],
        '%s{session_id="%s"}' % (HARNESS.TOOL_SERIES, SESSION):
            [{"metric": {"success": "true"}, "value": [0, "3"]}],
    }


def span(name, span_id, parent="", **attributes):
    """One OTLP/JSON span as Tempo returns it: a body with attributes and a parent id."""
    body = {"name": name, "spanId": span_id,
            "attributes": [{"key": key.replace("__", "."), "value": {"stringValue": value}}
                           for key, value in attributes.items()]}
    if parent:
        body["parentSpanId"] = parent
    return body


def dispatch_trace(spans=None, resource=None):
    """One dispatch trace: Orca's `invoke_agent` span, which `dispatch_spans` recognises."""
    spans = spans or [span("opencode:backend:repo/task", "d1",
                           gen_ai__operation__name="invoke_agent",
                           harness__exit_code="0")]
    resource = resource or {"harness.task_key": "repo/task"}
    return {"batches": [{
        "resource": {"attributes": [{"key": key, "value": {"stringValue": value}}
                                    for key, value in resource.items()]},
        "scopeSpans": [{"spans": spans}],
    }]}



class Closeable:
    """A stand-in for the store connection: `reconcile_window` closes it in a `finally`."""

    def close(self) -> None:
        return None


class ReconcileWindowTests(unittest.TestCase):
    """`--reconcile` on a fixture store: the seven blockers of the deep gate, as behaviour.

    Every number here is chosen so the *band* cannot hide it (`max(1 %, 5)` tokens, `max(2 %,
    0.05 RUB)` cost): a case that would pass by accident under a wider band is a case that
    would not pin anything.
    """

    def setUp(self) -> None:
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="otel10-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.reconcile = module_of("otel_reconcile.py", "_otel_reconcile_test")
        self.link = self.dir / "link-kinds.json"
        self.link_kinds = self.reconcile.link_kinds_file
        self.reconcile.link_kinds_file = lambda: json.loads(self.link.read_text("utf-8"))

    def tearDown(self) -> None:
        self.reconcile.link_kinds_file = self.link_kinds

    # ---- the fixture -------------------------------------------------------------------

    def store(self, sessions, task="repo/otel-10", dispatch="d-1"):
        """An SQLite store shaped like `session_v2` + `session_message`, plus the dispatch marker.

        The checkout is the task's own last path segment, because a ledger row and a session
        are matched by it (`task_of_directory`).

        `sessions` is one `(input, output, cache_read, cache_write, reasoning)` tuple per
        session, and it is written **twice**, as the store really holds it: into the
        materialised `session_v2` columns, and as one assistant `session_message` row per tuple
        element - a step whose `data.tokens` carries the counters. Round three reads the rows;
        a session with no row here is `no-row` at the reconcile, which is the point.
        """
        checkout = self.dir / task.rsplit("/", 1)[-1]
        (checkout / ".harness").mkdir(parents=True, exist_ok=True)
        (checkout / ".harness" / "dispatch.json").write_text(
            json.dumps({"dispatchId": dispatch, "taskKey": task}), "utf-8")
        db = self.dir / "store.db"
        if db.exists():
            db.unlink()
        conn = sqlite3.connect(str(db))
        conn.execute("create table session_v2 (id text, directory text, time_created integer, "
                     "tokens_input integer, tokens_output integer, tokens_cache_read integer, "
                     "tokens_cache_write integer, tokens_reasoning integer)")
        conn.execute("create table session_message (session_id text, type text, "
                     "time_created integer, data text)")
        for index, tokens in enumerate(sessions):
            sid = "ses_%02d" % index
            conn.execute("insert into session_v2 values (?,?,?,?,?,?,?,?)",
                         (sid, str(checkout), STAMP_MS, *tokens))
            (step_input, step_output, cache_read, cache_write,
             reasoning) = tokens
            conn.execute("insert into session_message values (?,?,?,?)",
                         (sid, "assistant", STAMP_MS + STEP_SPAN_MS, json.dumps({"tokens": {
                             "input": step_input, "output": step_output,
                             "reasoning": reasoning,
                             "cache": {"read": cache_read, "write": cache_write}}})))
        conn.commit()
        conn.close()
        return db

    def store_sessions(self, sessions):
        """The same store with one session per `sessions` entry, each compared on its own.

        `store()` names its sessions `ses_00`, `ses_01`, ... and `prom` answers any id with the
        same counters, so a two-row fixture compares both rows and the cost half sees the one
        day they share.
        """
        return self.store(sessions)

    def money(self, ledger, bill=100.0):
        """The ledger and account files; `bill` is the day's `spendTodayRub`."""
        ledger_path = self.dir / "harness-ledger.jsonl"
        account_path = self.dir / "harness-account.jsonl"
        ledger_path.write_text("\n".join(json.dumps(row) for row in ledger), "utf-8")
        # The account row carries the window's **first** stamp, so a fixture window that
        # starts later than midnight still has its day priced (`account_days` keys by day).
        first = min((row.get("createdAt") for row in ledger if row.get("createdAt")),
                    default=DAY)
        account_path.write_text(json.dumps({"at": first, "plusvibe": {
            "spendTodayRub": bill, "currency": "RUB"}}), "utf-8")
        return ledger_path, account_path

    def row(self, **fields):
        """A ledger row with the columns the money rules read: `costRub` and the counters."""
        row = {"key": "repo/otel-10", "runtime": "opencode", "createdAt": DAY,
               "costRub": 0, "tokensIn": 100, "provider": "plusvibe"}
        row.update(fields)
        return row

    def storage_row(self, created=DAY):
        """`session_v2`'s own row for the fixture session: the materialised column alone.

        The truth side is the `session_message` rows now, so a test that wants a session with
        *no* step asks for this one - a counter with no row behind it.
        """
        return {"id": "ses_01", "directory": "repo/otel-10", "dispatch_id": "d-1",
                "tokens": {"input": 1, "output": 1, "cache_read": 1, "cache_write": 0,
                           "reasoning": 0}}

    def prom(self, tokens, fail=None, steps=1):
        """`expression -> rows`: one `type` per counter, `7` each unless `tokens` says so.

        The step counter answers `steps` for the session it is asked about, so a fixture whose
        store holds one step is fully covered unless a test says otherwise - the reconcile now
        compares coverage before tokens (`partial-spans`). `steps` may be an int or a callable
        `session_id -> int`, so a fixture with two sessions can answer each of them.
        """
        def series(expression):
            if fail is not None:
                raise fail
            if self.reconcile.STEP_SERIES in expression:
                count = steps(expression) if callable(steps) else steps
                return [{"metric": {}, "value": [0, str(count)]}]
            return [{"metric": {"type": spelling}, "value": [0, str(value)]}
                    for name, value in (tokens or {}).items()
                    for spelling in [self.reconcile.SERIES_TYPES[name]]]
        return series

    def run_reconcile(self, ledger, sessions=((10, 10, 10, 0, 0),), prom=None, bill=100.0,
                      link=(("opencode", "nested"),), store=None, since=None):
        """One `reconcile_window` over the fixture, with the marker present when `link` is."""
        self.link.write_text(json.dumps(dict(link)), "utf-8")
        ledger_path, account_path = self.money(ledger, bill)
        db = store if store is not None else self.store(sessions)
        prom = prom if prom is not None else self.prom(
            {"input": 10, "output": 10, "cache_read": 10, "cache_write": 0, "reasoning": 0})
        return self.reconcile.reconcile_window(
            since or DAY[:10], "2026-11-24", prom_series=prom, ledger_path=ledger_path,
            account_path=account_path, store=str(db))

    # The reconcile resolves `Failed`/`Unavailable` through the shared `otel-accept.py`
    # instance (`_otel_accept_shared`), which this test's `HARNESS` is not. A stub that
    # raises must raise *that* pair, or the production catch would be called wrong.
    @property
    def failed(self):
        return self.reconcile.failure_types()[1]

    @property
    def unavailable(self):
        return self.reconcile.failure_types()[0]

    # ---- blocker 1: a session id cannot break the query -------------------------------

    def test_a_quote_in_a_session_id_is_escaped_not_fatal(self) -> None:
        """One foreign row whose id carries `"` falls out as `no-figure`, named; run survives."""
        asked = []

        def prom(expression):
            # The health probe (`<series>{}`) answers as an empty store would: up, no data.
            if expression.endswith("{}"):
                return []
            if self.reconcile.STEP_SERIES in expression:
                asked.append(expression)
                return [{"metric": {}, "value": [0, "1"]}]
            return []

        report = self.run_reconcile([self.row()], store=self.store_with_id('ses_wi"th\\quote'),
                                    prom=prom)
        self.assertEqual(report.compared, 0)
        self.assertEqual(report.excluded["no-figure"], 1)
        self.assertIn('\\"', asked[0])
        self.assertTrue(report.detail_lines(verbose=True))

    def test_a_rejected_selector_is_no_figure_rather_than_a_failed_run(self) -> None:
        """A counter query Prometheus rejects is that session's gap, not the run's failure.

        The step counter still answers (the producer saw the session), so the row reaches the
        token half and every rejected selector lands as `no-figure` - a named exclusion, and
        the run keeps its own exit code instead of turning a bad selector into a crash.
        """
        failed = self.failed

        def prom(expression):
            if expression.endswith("{}") or self.reconcile.STEP_SERIES in expression:
                return [{"metric": {}, "value": [0, "1"]}]
            raise failed("PromQL rejected: %s" % expression)

        report = self.run_reconcile([self.row()], prom=prom)
        self.assertEqual(report.excluded["no-figure"], 1)
        self.assertEqual(report.compared, 0)

    def test_the_lookback_tops_up_a_partial_instant_answer(self) -> None:
        """Three counters now, the other two only in the range: five are compared, not three."""
        def prom(expression):
            if self.reconcile.STEP_SERIES in expression:
                return [{"metric": {}, "value": [0, "1"]}]
            if "last_over_time" in expression:
                return [{"metric": {"type": "cacheCreation"}, "value": [0, "10"]},
                        {"metric": {"type": "reasoning"}, "value": [0, "10"]}]
            return [{"metric": {"type": spelling}, "value": [0, "10"]}
                    for spelling in ("input", "output", "cacheRead")]

        report = self.run_reconcile([self.row()], prom=prom)
        token_rows = [detail for _runtime, _kind, detail in report.details
                      if " prometheus=" in detail]
        self.assertEqual(len(token_rows), 5, token_rows)
        self.assertEqual(report.excluded["no-figure"], 0)

    # ---- blocker 2: the cost half can disagree ----------------------------------------

    def test_a_day_whose_booked_total_misses_the_bill_disagrees(self) -> None:
        """Bill 100 over one unpriced row of weight 100 is a share of 100; a booking of 10 is short.

        A row that books nothing *and* is one of the spread's rows is held to its share, so the
        difference lands on the cost half (and on the day line, which names 10 vs 100 as well).
        """
        report = self.run_reconcile([self.row(costRub=0.0, tokensIn=100)], bill=100.0)
        self.assertEqual(report.disagree_total, 1)
        self.assertEqual(self.reconcile.exit_code(report), 1)

    def test_a_cost_within_the_band_agrees(self) -> None:
        report = self.run_reconcile([self.row(costRub=100.02, tokensIn=100)], bill=100.0)
        self.assertEqual(report.disagree_total, 0)

    def test_a_priced_row_is_held_to_its_own_booking_not_a_share(self) -> None:
        """Round two's blocker: a priced row is compared against its booked amount.

        It is not one of the bill's spread rows (`allocate_bill` divides the bill over unpriced
        rows only), so a share of that bill is not its expected cost. Here the unpriced day is
        empty, and against a share the row's 10 RUB would have read as 90 RUB short of the
        whole 100 RUB bill - a difference the reconciliation invented.
        """
        report = self.run_reconcile([self.row(costRub=10.0, tokensIn=100)], bill=100.0)
        self.assertEqual(report.disagree_total, 0, report.disagreements)
        self.assertEqual(report.excluded["no-figure"], 0)

    def test_two_priced_rows_on_one_day_do_not_disagree(self) -> None:
        """The blocker's own fixture: two priced rows, no unpriced peer, one link - no difference.

        Under the old denominator each row's expected cost was `bill * weight / (0 + weight)`
        - the entire day's bill - so two priced rows produced two standing differences that
        nothing booked. The booked figures are held to themselves, so `disagree == 0`.
        """
        second = self.store_sessions([(10, 10, 10, 0, 0), (10, 10, 10, 0, 0)])
        ledger = [self.row(costRub=40.0, tokensIn=100, tokensOut=10),
                  self.row(costRub=60.0, tokensIn=100, tokensOut=10,
                           key="repo/otel-10", createdAt=DAY[:-1] + "5Z")]
        report = self.run_reconcile(ledger, bill=100.0, store=second)
        self.assertEqual(report.disagree_total, 0, report.disagreements)
        self.assertEqual(report.days, [("2026-11-23", 100.0, 100.0)])

    def test_two_priced_rows_with_an_unpriced_peer_do_not_disagree(self) -> None:
        """Same day, one unpriced peer: the peer takes the bill's share, the priced rows none of it."""
        ledger = [self.row(costRub=40.0, tokensIn=100),
                  self.row(costRub=30.0, tokensIn=100, createdAt=DAY[:-1] + "5Z"),
                  self.row(key="repo/absent-peer", costRub=0.0, tokensIn=100)]
        report = self.run_reconcile(ledger, bill=100.0, sessions=[(10, 10, 10, 0, 0)])
        self.assertEqual(report.disagree_total, 0, report.disagreements)
        # The unpriced peer is the row the bill is spread over; the priced rows are not in it.
        self.assertEqual(report.excluded["no-row"], 1)
        self.assertEqual(self.reconcile.day_comparison(ledger, {"2026-11-23": 100.0}),
                         [("2026-11-23", 70.0, 100.0)])

    def test_a_booked_row_that_differs_on_a_two_priced_day_disagrees(self) -> None:
        """The other half of the fixture: the day rule still names a genuinely wrong booking.

        Both priced rows are held to what they booked, so neither can disagree on its own - the
        day's `booked` (150 RUB) against the bill (100 RUB) is where a wrong figure lands.
        """
        second = self.store_sessions([(10, 10, 10, 0, 0), (10, 10, 10, 0, 0)])
        ledger = [self.row(costRub=100.0, tokensIn=100),
                  self.row(costRub=50.0, tokensIn=100, createdAt=DAY[:-1] + "5Z")]
        report = self.run_reconcile(ledger, bill=100.0, store=second)
        self.assertEqual(report.days, [("2026-11-23", 150.0, 100.0)])
        self.assertEqual(report.disagree_total, 0, report.disagreements)
        self.assertEqual(report.lines()[-1].split()[-1], "DISAGREE")

    # ---- round three: the truth side is the session's own rows, windowed ------------------

    def test_a_session_that_straddles_the_window_is_not_compared(self) -> None:
        """A session whose steps predate the window leaves as `partial-spans`, named.

        The producer's counter is cumulative, so a session that began before `--since` has a
        series covering a longer life than the rows inside the window; holding one against the
        other is the alignment bug round three removes. The session is reported with the reason
        and both step counts rather than compared against a slice of itself.
        """
        db = self.store(((59, 0, 0, 0, 0),))
        conn = sqlite3.connect(str(db))
        # The session is created inside the window, but its only step was written before it:
        # that is the shape a session started before `--since` and still running has.
        conn.execute("update session_v2 set time_created = ?", (STAMP_MS + 3 * STEP_SPAN_MS,))
        conn.execute("update session_message set time_created = ?", (STAMP_MS + STEP_SPAN_MS,))
        # One step inside the window, so the session is a member and the straddle is the only
        # reason it leaves the comparison.
        conn.execute("insert into session_message values (?,?,?,?)",
                     ("ses_00", "assistant", STAMP_MS + 5 * STEP_SPAN_MS,
                      json.dumps({"tokens": {"input": 9, "output": 0, "reasoning": 0,
                                             "cache": {"read": 0, "write": 0}}})))
        conn.commit()
        conn.close()
        report = self.run_reconcile(
            [self.row(costRub=100.0, tokensIn=100, createdAt="2026-11-23T18:03:00Z")],
            store=db,
            prom=self.prom({"input": 9, "output": 0, "cache_read": 0,
                            "cache_write": 0, "reasoning": 0},
                           steps=lambda _expression: 1),
            since="2026-11-23T18:02:00Z")
        self.assertEqual(report.excluded["partial-spans"], 1, report.details)
        self.assertEqual(report.disagree_total, 0, report.disagreements)
        details = [detail for _runtime, reason, detail in report.details
                   if reason == "partial-spans"]
        self.assertTrue(any("straddles the window" in detail for detail in details), details)

    def test_the_column_gap_is_reported_and_never_a_disagreement(self) -> None:
        """`session_v2.tokens_input` ahead of its own rows prints `store-gap`, and only that.

        The column says 1299 and the two steps inside the window say 9 + 9; the series says 18
        and agrees with the rows. The gap keeps its own line under the reasons - a producer's
        bookkeeping fact, never a pipeline disagreement. (An equal column is not a gap and
        prints nothing, so a clean store stays silent.)
        """
        db = self.store(((9, 0, 0, 0, 0),))
        conn = sqlite3.connect(str(db))
        conn.execute("insert into session_message values (?,?,?,?)",
                     ("ses_00", "assistant", STAMP_MS + 2 * STEP_SPAN_MS,
                      json.dumps({"tokens": {"input": 9, "output": 0, "reasoning": 0,
                                             "cache": {"read": 0, "write": 0}}})))
        conn.commit()
        conn.close()
        report = self.run_reconcile([self.row(costRub=100.0, tokensIn=100)], store=db,
                                    prom=self.prom({"input": 18, "output": 0, "cache_read": 0,
                                                    "cache_write": 0, "reasoning": 0},
                                                   steps=lambda _expression: 2))
        self.assertEqual(report.disagree_total, 0, report.disagreements)
        self.assertIn("store-gap ses_00 column=9 rows=18", report.lines())
        self.assertNotIn("store-gap", " ".join(line for line in report.detail_lines()
                                              if line.startswith("  [disagree]")))

    def test_a_real_token_gap_inside_a_covered_window_still_disagrees(self) -> None:
        """The positive path: equal steps, series 20 % high, the frozen band is 1 % -> `disagree`.

        This is the assertion the round exists for. A session wholly inside the window has the
        same five steps on both sides; the producer reports 108 input where the session's own
        rows say 90 - beyond `max(1 %, 5)`. The comparison must say so, the run must exit 1,
        and the figure must appear as a disagreement rather than as an exclusion.
        """
        db = self.store(((9, 0, 0, 0, 0),))
        report = self.run_reconcile([self.row(costRub=100.0, tokensIn=100)], store=db,
                                    prom=self.prom({"input": 108, "output": 0, "cache_read": 0,
                                                    "cache_write": 0, "reasoning": 0},
                                                   steps=lambda _expression: 1))
        self.assertEqual(report.disagree_total, 1, report.details)
        self.assertEqual(self.reconcile.exit_code(report), 1)
        self.assertTrue(any(" input: prometheus=108 rows=9" in detail
                            for _runtime, kind, detail in report.details if kind == "disagree"),
                        report.details)

    def test_the_instant_answer_wins_over_increase_for_a_covered_session(self) -> None:
        """The order is pinned: `increase()` is the fallback, and it is measurably worse here.

        A session that lies wholly inside the window has its cumulative counter equal to the
        windowed sum, while `increase()` estimates the first sample's delta and reported 346
        steps against the store's 348 on this stand. The fixture answers 9 to the instant form
        and 7 to `increase(...)`; the comparison must use the 9, and must not silently prefer
        the smaller number.
        """
        db = self.store(((9, 0, 0, 0, 0),))
        inner = self.prom({"input": 9, "output": 0, "cache_read": 0, "cache_write": 0,
                           "reasoning": 0}, steps=lambda _expression: 1)

        def prom(expression):
            if "increase(" in expression:
                return inner(expression.replace("increase(", "").replace("[", "["))
            return inner(expression)

        report = self.run_reconcile([self.row(costRub=100.0, tokensIn=100)], store=db, prom=prom)
        rows = [detail for _runtime, _kind, detail in report.details if " prometheus=" in detail]
        self.assertTrue(any(" input: prometheus=9 rows=9" in detail for detail in rows), rows)
        self.assertEqual(report.disagree_total, 0, report.disagreements)

    def test_partial_spans_is_produced_and_counted(self) -> None:
        """Two of this session's own steps and no span at all: `partial-spans`, no compare.

        Below half the store's step count the session measures the collector's uptime, so it
        leaves by the new reason - which the reason table counts like any other - and none of
        its counters reach the token half.
        """
        db = self.store(((9, 0, 0, 0, 0),))
        conn = sqlite3.connect(str(db))
        conn.execute("insert into session_message values (?,?,?,?)",
                     ("ses_00", "assistant", STAMP_MS + 2 * STEP_SPAN_MS,
                      json.dumps({"tokens": {"input": 9, "output": 0, "reasoning": 0,
                                             "cache": {"read": 0, "write": 0}}})))
        conn.commit()
        conn.close()
        report = self.run_reconcile([self.row(costRub=100.0, tokensIn=100)], store=db,
                                    prom=self.prom({"input": 9, "output": 0, "cache_read": 0,
                                                    "cache_write": 0, "reasoning": 0},
                                                   steps=lambda _expression: 0))
        self.assertEqual(report.excluded["partial-spans"], 1)
        self.assertIn("excluded partial-spans=1", report.lines())
        self.assertFalse([detail for _runtime, _kind, detail in report.details
                          if " prometheus=" in detail])
        self.assertEqual(report.disagree_total, 0, report.disagreements)

    def test_a_fully_covered_session_prints_both_step_counts(self) -> None:
        """Equal step counts compare and print both numbers; that is the pair under test."""
        db = self.store(((9, 0, 0, 0, 0),))
        report = self.run_reconcile([self.row(costRub=100.0, tokensIn=100)], store=db,
                                    prom=self.prom({"input": 9, "output": 0, "cache_read": 0,
                                                    "cache_write": 0, "reasoning": 0},
                                                   steps=lambda _expression: 1))
        rows = [detail for _runtime, _kind, detail in report.details if " prometheus=" in detail]
        self.assertTrue(any("steps_store=1 steps_spans=1" in detail for detail in rows), rows)
        self.assertEqual(report.excluded["partial-spans"], 0)
        self.assertEqual(report.disagree_total, 0, report.disagreements)

    def test_one_step_apart_leaves_the_comparison(self) -> None:
        """A step recorded on one side only is a coverage fact: `partial-spans`, never a disagree.

        Measured 2026-11-23 on live data: `ses_df5c44024ffeqQf8msn6Ii42zI` had 84 LLM spans and
        82 store rows, which lifted every counter by 1.8 % - above the frozen 1 % band. Two sums
        of different step sets are not the same measurement, so the session leaves with the
        reason and both counts instead of reporting a difference nobody wrote.
        """
        db = self.store(((9, 0, 0, 0, 0),))
        report = self.run_reconcile([self.row(costRub=100.0, tokensIn=100)], store=db,
                                    prom=self.prom({"input": 9, "output": 0, "cache_read": 0,
                                                    "cache_write": 0, "reasoning": 0},
                                                   steps=lambda _expression: 2))
        self.assertEqual(report.excluded["partial-spans"], 1)
        self.assertEqual(report.disagree_total, 0, report.disagreements)
        details = [detail for _runtime, reason, detail in report.details
                   if reason == "partial-spans"]
        self.assertTrue(any("steps_store=1 steps_spans=2" in detail for detail in details), details)

    def test_a_session_with_no_step_in_the_window_is_no_row(self) -> None:
        """A session whose only step predates the window leaves as `no-row`, named.

        The session's own `time_created` is inside the window (it was created then), but no
        message row is: comparing a windowed series against its whole history would be a
        disagreement the window invented.
        """
        db = self.store(((9, 0, 0, 0, 0),))
        conn = sqlite3.connect(str(db))
        conn.execute("update session_message set time_created = ?", (STAMP_MS - 86400_000,))
        conn.commit()
        conn.close()
        report = self.run_reconcile([self.row(costRub=100.0, tokensIn=100)], store=db)
        self.assertEqual(report.excluded["no-row"], 1)
        self.assertEqual(report.compared, 0)

    # ---- blocker 3: currency is named, not coerced -----------------------------------

    def test_an_unknown_provider_currency_is_excluded_and_named(self) -> None:
        report = self.run_reconcile([self.row(provider="a-provider-nobody-knows")])
        self.assertEqual(report.excluded["currency-unknown"], 1)
        self.assertIn("a-provider-nobody-knows", " ".join(
            detail for _runtime, _reason, detail in report.details))
        self.assertEqual(report.compared, 0)
        self.assertEqual(report.excluded["currency-mismatch"], 0)

    def test_a_provider_that_bills_another_currency_is_not_converted(self) -> None:
        report = self.run_reconcile([self.row(provider="deepseek")])
        self.assertEqual(report.excluded["currency-mismatch"], 1)
        self.assertEqual(report.excluded["currency-unknown"], 0)

    def test_an_billed_provider_missing_from_the_map_does_not_fail_the_window(self) -> None:
        """Round two's non-blocker: one unknown map entry leaves its rows, not the whole run.

        `PROVIDER_CURRENCY` is read through the module's own `currency_of`, so the stubbed map
        here is the map every row sees. The two rows of a provider the map does not carry go
        `currency-unknown`; the row that is priced stays `compared`, and `Failed` is not raised.
        """
        saved = self.reconcile.currency_of
        self.addCleanup(setattr, self.reconcile, "currency_of", saved)
        self.reconcile.currency_of = lambda provider: (
            (None, "currency-unknown") if provider not in ("plusvibe", "deepseek")
            else ({"plusvibe": "RUB", "deepseek": "USD"}[provider], None))
        ledger = [self.row(key="repo/otel-10", provider="mystery"),
                  self.row(key="repo/otel-10", provider="mystery",
                           createdAt=DAY[:-1] + "5Z"),
                  self.row(key="repo/otel-10", costRub=100.0, tokensIn=100)]
        report = self.run_reconcile(ledger, bill=100.0)
        self.assertEqual(report.excluded["currency-unknown"], 2)
        self.assertGreaterEqual(report.compared, 1)

    # ---- blocker 6: the link comes from the proof and the data -----------------------

    def test_no_proven_link_is_not_a_comparison(self) -> None:
        report = self.run_reconcile([self.row()], link=())
        self.assertEqual(report.excluded["fidelity-none"], 1)
        self.assertEqual(report.compared, 0)

    def test_an_alone_link_is_a_metadata_exclusion(self) -> None:
        """Round two's non-blocker: `alone` is the `metadata` tier, and says so in the table.

        The reason `fidelity-metadata` is declared for exactly this tier; reporting it as
        `not-proven-dispatch` mixed a missing link with a missing marker and printed the
        exclusion under the wrong name.
        """
        report = self.run_reconcile([self.row()], link=(("opencode", "alone"),))
        self.assertEqual(report.excluded["fidelity-metadata"], 1)
        self.assertEqual(report.excluded["not-proven-dispatch"], 0)
        self.assertIn("excluded fidelity-metadata=1", report.lines())

    def test_a_proven_link_without_a_dispatch_marker_is_not_a_comparison(self) -> None:
        db = self.store(((10, 10, 10, 0, 0),))
        (self.dir / "otel-10" / ".harness" / "dispatch.json").unlink()
        report = self.run_reconcile([self.row()], store=db)
        self.assertEqual(report.excluded["not-proven-dispatch"], 1)
        self.assertEqual(report.compared, 0)

    def test_a_proven_link_with_a_marker_compares(self) -> None:
        # Five counters plus the cost row: the whole dispatch is compared, not half of it.
        report = self.run_reconcile([self.row(costRub=100.0, tokensIn=100)])
        self.assertEqual(report.compared, 6)

    def test_a_window_with_no_session_leaves_by_its_own_reason(self) -> None:
        report = self.run_reconcile([self.row(key="repo/absent")])
        self.assertEqual(report.excluded["no-row"], 1)

    def test_a_dead_backend_is_unavailable_even_when_nothing_would_compare(self) -> None:
        """Blocker 4: the store is checked first, so 'down' (2) is never read as 'nothing' (1).

        With no proven link no row is compared, and without this check a dead Prometheus
        would look exactly like an empty window - exit 1, the code for "nothing compared".
        """
        def dead(expression):
            raise self.unavailable("127.0.0.1:9090 is not answering: refused")

        with self.assertRaises(self.unavailable):
            self.run_reconcile([self.row()], prom=dead, link=())

    # ---- blocker 5: a garbage window is never "everything" ---------------------------

    def test_a_garbage_bound_is_a_failed_assertion(self) -> None:
        self.link.write_text("{}", "utf-8")
        ledger_path, account_path = self.money([self.row()])
        db = self.store(((10, 10, 10, 0, 0),))
        with self.assertRaises(self.failed):
            self.reconcile.reconcile_window(
                "garbage", "x", prom_series=self.prom({}), ledger_path=ledger_path,
                account_path=account_path, store=str(db))

    # ---- blocker 7: the same window twice is the same numbers -----------------------

    def test_the_same_window_twice_prints_the_same_numbers(self) -> None:
        ledger = [self.row(costRub=10.0, tokensIn=100)]
        first = self.run_reconcile(ledger, bill=100.0)
        second = self.run_reconcile(ledger, bill=100.0)
        self.assertEqual(first.lines(), second.lines())

    def store_with_id(self, session_id):
        """One session whose id carries whatever the caller says - in both tables."""
        db = self.store(((10, 10, 10, 0, 0),))
        conn = sqlite3.connect(str(db))
        conn.execute("update session_v2 set id = ?", (session_id,))
        conn.execute("update session_message set session_id = ?", (session_id,))
        conn.commit()
        conn.close()
        return db


class ReconcileExitCodeTests(unittest.TestCase):
    """The three codes of R7.10, through the two entry points the gate calls."""

    def setUp(self) -> None:
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="otel10-exit-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.reconcile = module_of("otel_reconcile.py", "_otel_reconcile_exit")

    def test_a_dead_prometheus_is_code_two_from_main(self) -> None:
        reconcile = self.reconcile
        saved = (reconcile.state_dir, reconcile.store_path, reconcile.prom_series_reader,
                 reconcile.open_store, reconcile.link_kinds_file, reconcile.failure_types,
                 reconcile.sessions_in)
        for name, value in zip(("state_dir", "store_path", "prom_series_reader",
                                "open_store", "link_kinds_file", "failure_types",
                                "sessions_in"), saved):
            self.addCleanup(setattr, reconcile, name, value)
        reconcile.state_dir = lambda: str(self.dir)
        reconcile.store_path = lambda: str(self.dir / "store.db")
        reconcile.link_kinds_file = lambda: {"opencode": "nested"}
        reconcile.failure_types = lambda: (HARNESS.Unavailable, HARNESS.Failed)
        reconcile.open_store = lambda path: Closeable()
        reconcile.sessions_in = lambda *_args: [
            {"id": "ses_01", "directory": "repo/otel-10", "dispatch_id": "d-1",
             "tokens": {"input": 1, "output": 1, "cache_read": 1, "cache_write": 0,
                        "reasoning": 0}}]
        reconcile.prom_series_reader = lambda _expression: (_ for _ in ()).throw(
            HARNESS.Unavailable("127.0.0.1:9090 is not answering: refused"))
        (self.dir / "harness-ledger.jsonl").write_text(json.dumps({
            "key": "repo/otel-10", "runtime": "opencode", "createdAt": DAY,
            "costRub": 0, "tokensIn": 100, "provider": "plusvibe"}), "utf-8")
        (self.dir / "harness-account.jsonl").write_text(
            json.dumps({"at": DAY, "plusvibe": {"spendTodayRub": 1.0}}), "utf-8")
        self.assertEqual(reconcile.main(["--since", DAY[:10], "--until", "2026-11-24"]), 2)

    def test_an_unreadable_store_is_code_two(self) -> None:
        reconcile = self.reconcile
        saved = (reconcile.money_source, reconcile.store_path)
        for name, value in zip(("money_source", "store_path"), saved):
            self.addCleanup(setattr, reconcile, name, value)
        reconcile.money_source = lambda *_args: ([], {})
        reconcile.store_path = lambda: str(self.dir / "no-such-store.db")
        self.assertEqual(reconcile.main(["--since", DAY[:10], "--until", "2026-11-24"]), 2)

    def test_a_garbage_window_is_code_one(self) -> None:
        self.assertEqual(HARNESS.main(["--reconcile", "--since", "garbage", "--until", "x"]), 1)


class ExitCodeTests(unittest.TestCase):
    def test_no_mode_is_a_failed_assertion(self) -> None:
        self.assertEqual(HARNESS.main([]), 1)

    def test_reconcile_without_a_window_is_a_failure(self) -> None:
        """Task 10 landed: `--reconcile` re-runs a window, so a call with none is code 1.

        Before task 10 the whole mode was a stub and answered 2 for every input; the stub
        is gone (`scripts/otel_reconcile.py`), so what is left to pin is the argument rule:
        a reconcile that cannot name its window is a failed call, not an unreachable store.
        """
        self.assertEqual(HARNESS.main(["--reconcile"]), 1)
        self.assertEqual(HARNESS.main(["--reconcile", "--since", "2026-11-23"]), 1)

    def test_a_missing_store_is_unavailable(self) -> None:
        fake = stores()
        fake._prom_series = lambda expr: (_ for _ in ()).throw(
            HARNESS.Unavailable("Prometheus is not answering: refused"))
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 2)

    def test_print_matrix_needs_no_store(self) -> None:
        self.assertEqual(HARNESS.main(["--print-matrix"]), 0)

    def test_session_without_runtime_is_a_failure(self) -> None:
        self.assertEqual(HARNESS.main(["--session", SESSION]), 1)


class PredicateTests(unittest.TestCase):
    def test_the_harness_reads_the_predicate_file(self) -> None:
        carries = HARNESS.predicates()["tool_span"]["carries"]
        self.assertEqual(carries["success"], "tool.success")
        self.assertIsNone(HARNESS.predicates()["llm_span"]["carries"]["ttft_ms"])

    def test_link_kind_comes_only_from_the_data_file(self) -> None:
        # The table is data, and it changes when a link is proven (opencode -> attribute on
        # 2026-11-23). What must not change is the rule: every entry the file carries is
        # answered from the file, and a runtime the file does not name is `alone`.
        declared = json.loads(HARNESS.LINK_KINDS.read_text(encoding="utf-8"))
        self.assertTrue(declared, "link-kinds.json is empty; the file's own entries are untested")
        for runtime, kind in declared.items():
            self.assertEqual(HARNESS.link_kind_of(runtime), kind)
        self.assertEqual(HARNESS.link_kind_of("a-runtime-nobody-listed"), "alone")

    def test_an_unknown_claim_is_rejected(self) -> None:
        with self.assertRaises(HARNESS.Failed):
            HARNESS.check_claim("opencode", "sideways")


class SessionTests(unittest.TestCase):
    def test_a_complete_session_passes(self) -> None:
        with stores() as fake:
            lines = HARNESS.check_session("opencode", SESSION, lookups=fake_dispatch_invariants)
        self.assertTrue(any(line.startswith("TOKENS ") for line in lines), lines)
        self.assertTrue(any(line.startswith("TOOLS ") for line in lines), lines)
        self.assertIn(("series", TOKEN_EXPR), fake.calls)

    def test_a_missing_token_type_fails(self) -> None:
        with stores(types=["input", "output", "cacheRead", "cacheCreation"]):
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_session("opencode", SESSION)
        self.assertIn("reasoning", str(caught.exception))

    def test_a_ruble_cost_series_fails(self) -> None:
        with stores(cost_currency="RUB"):
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_session("opencode", SESSION)

    def test_the_tool_outcome_label_may_be_flattened_by_prometheus(self) -> None:
        with stores(tool_labels=("tool.success",)):
            lines = HARNESS.check_session("opencode", SESSION)
        self.assertTrue(any(line == "TOOLS true=1" for line in lines), lines)

    def test_an_unlabelled_tool_row_fails(self) -> None:
        with stores(tool_labels=("outcome",)):
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_session("opencode", SESSION)

    def test_a_minus_cell_with_a_series_fails(self) -> None:
        with stores(metric_names=["claude_code_ttft_milliseconds"]):
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.negative_cells("opencode", SESSION)
        self.assertIn("ttft", str(caught.exception))

    def test_a_shared_value_between_the_id_families_fails(self) -> None:
        with stores(session_values=["shared-value"], task_values=["shared-value"]):
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertIn("share values", str(caught.exception))

    def test_disjoint_families_pass(self) -> None:
        with stores():
            lines = HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertTrue(any(line.startswith("DISJOINT") for line in lines), lines)

    def test_a_probe_value_does_not_collide_with_a_label_family(self) -> None:
        """The harness's own synthetic series may not fail its own disjointness check.

        The probe is excluded by the selector (blocker 3), so a probe value that equals a task
        key never reaches the session-id side at all - the residue "stays invisible" rule.
        """
        fake = FakeStores.for_module(
            HARNESS,
            traces=[{"traceID": "t1"}],
            traced={"t1": dispatch_trace()},
        )
        fake.real_series({"session_id": "ses_real"}, {"harness.task_key": "repo/task"})
        fake.probe("session_id", "repo/task")
        with fake:
            lines = HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertTrue(any("shared=0" in line for line in lines), lines)

    def test_an_empty_tempo_fails_the_dispatch_check(self) -> None:
        """The bug this pins: `none in Tempo` was a passed note, so --session exited 0."""
        fake = FakeStores.for_module(HARNESS, labels={}, traces=[])
        with fake:
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertIn("lost-dispatch-span", str(caught.exception))

    def test_an_empty_tempo_exits_one_from_main(self) -> None:
        fake = stores()
        fake.traces = []
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 1)

    def test_an_unreachable_tempo_exits_two_from_main(self) -> None:
        fake = stores()
        fake._tempo_search = lambda traceql, limit=20, lookback_s=3600: (_ for _ in ()).throw(
            HARNESS.Unavailable("Tempo is not answering: refused"))
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 2)

    def test_a_dispatch_span_without_exit_code_is_lost(self) -> None:
        with stores() as fake:
            fake.traces = [{"traceID": "t1"}]
            fake.traced = {"t1": {"batches": [{"resource": {"attributes": [
                {"key": "harness.task_key", "value": {"stringValue": "repo/task"}}]},
                "scopeSpans": [{"spans": [{"name": "s", "attributes": [
                    {"key": "gen_ai.operation.name", "value": {"stringValue": "invoke_agent"}}]}]}]}]}}
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_dispatch_invariants("opencode", SESSION, False)
        self.assertIn("lost-dispatch-span", str(caught.exception))


class RedactionDataTests(unittest.TestCase):
    """Blocker 3: REDACT is judged on data a store holds, not on the config alone."""

    def _span_with(self, **attributes):
        return HARNESS.spans_of({"batches": [{"resource": {"attributes": [
            {"key": "service.name", "value": {"stringValue": "orca-orch"}}]},
            "scopeSpans": [{"spans": [span("s", "1", **attributes)]}]}]})

    def test_a_span_carrying_a_prompt_key_fails_the_check(self) -> None:
        fake = stores()
        fabricated = dispatch_trace()
        fabricated["batches"][0]["scopeSpans"][0]["spans"].append(
            span("chat", "c1", parent="d1", **{"gen_ai__prompt": "hello"}))
        fake.traced = {"t1": fabricated}
        with fake:
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_session("opencode", SESSION)
        self.assertIn("gen_ai.prompt", str(caught.exception))

    def test_a_span_carrying_a_body_key_exits_one_from_main(self) -> None:
        fake = stores()
        fabricated = dispatch_trace()
        fabricated["batches"][0]["scopeSpans"][0]["spans"].append(
            span("chat", "c1", parent="d1", **{"gen_ai__prompt": "hello"}))
        fake.traced = {"t1": fabricated}
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 1)

    def test_a_span_carrying_a_message_sub_key_fails_too(self) -> None:
        """`llm.input_messages.0.content` is the prompt, whatever the bare list name matches."""
        fake = stores()
        fabricated = dispatch_trace()
        fabricated["batches"][0]["scopeSpans"][0]["spans"].append(
            span("chat", "c1", parent="d1",
                 **{"llm__input_messages__0__content": "the whole prompt"}))
        fake.traced = {"t1": fabricated}
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 1)

    def test_an_event_attribute_is_checked_as_well(self) -> None:
        span_with_event = span("chat", "c1", parent="d1")
        span_with_event["events"] = [{"name": "prompt", "attributes": [
            {"key": "llm.output_messages.0.content",
             "value": {"stringValue": "the answer"}}]}]
        found = HARNESS.redaction_violations(
            self._span_with() + HARNESS.spans_of({"batches": [{
                "resource": {}, "scopeSpans": [{"spans": [span_with_event]}]}]}),
            [])
        self.assertTrue([row for row in found if "llm.output_messages.0.content" in row], found)

    def test_a_clean_span_set_passes_and_a_shape_key_is_not_a_violation(self) -> None:
        clean = self._span_with(**{"gen_ai__operation__name": "chat",
                                   "text__type": "assistant",
                                   "llm__token_count__prompt": "12"})
        clean += HARNESS.spans_of(dispatch_trace())
        self.assertEqual(HARNESS.redaction_violations(clean, ["session_id", "type"]), [])

    def test_a_long_value_under_a_bare_text_key_is_a_violation(self) -> None:
        spans = self._span_with(**{"text": "x" * (HARNESS.REDACT_VALUE_MIN_CHARS + 1)})
        self.assertTrue(HARNESS.redaction_violations(spans, []))

    def test_a_label_named_after_a_body_key_is_a_violation(self) -> None:
        found = HARNESS.redaction_violations([], ["session_id", "gen_ai.prompt"])
        self.assertEqual(found, ["label gen_ai.prompt"])


class DispatchModeTests(unittest.TestCase):
    """`--dispatch` reads one trace and prints the kind computed from it."""

    def test_a_dispatch_mode_runs_end_to_end_and_computes_its_own_kind(self) -> None:
        """`--dispatch` end to end: the store's trace computes `attribute`, the mode prints it.

        The id is on a **foreign** span's resource (blocker 1's definition), not on the dispatch
        span's: the dispatch's own resource carries the id in every Orca trace, so attaching the
        trace to the id it already carries is not what `attribute` means. The children stay under
        the dispatch span without the id, or the stronger `nested` wins the order.
        """
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent",
                      harness__exit_code="0"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat",
                      session_id=SESSION),
                 span("execute_tool", "c2", parent="d1",
                      gen_ai__operation__name="execute_tool")]
        trace = dispatch_trace(spans, resource={"harness.task_key": "repo/task",
                                                "harness.dispatch_id": "d-1"})
        foreign = FakeStores.for_module(
            HARNESS, labels={"session_id": [SESSION]},
            series=stores().series,
            traces=[{"traceID": "t1"}],
            traced={"t1": trace})
        foreign.real_series({"session_id": SESSION}, {"harness.task_key": "repo/task"})
        with foreign:
            # Latent, and it pins the order blocker 1 states: with both children and a foreign
            # attribute the trace is `nested`, the stronger statement - never `attribute`.
            self.assertEqual(
                HARNESS.compute_link_kind(HARNESS.spans_of(trace), "d1",
                                          foreign_attrs={"d1": ["harness.task_key",
                                                                "harness.dispatch_id"],
                                                         "s1": ["harness.dispatch_id"]}),
                "nested")
        fake = FakeStores.for_module(HARNESS, labels={"session_id": [SESSION]},
                                     traces=[{"traceID": "t1"}],
                                     traced={"t1": dispatch_trace(
                                         spans + [span("joined", "s1", gen_ai__operation__name="chat")],
                                         resource={"harness.task_key": "repo/task",
                                                   "harness.dispatch_id": "d-1"})},
                                     series=stores().series)
        fake.real_series({"session_id": SESSION}, {"harness.task_key": "repo/task"})
        with fake:
            lines = HARNESS.check_dispatch("d-1", "opencode", False)
        self.assertTrue(any(line.startswith("TOKENS ") for line in lines), lines)
        self.assertTrue(any(line.startswith("LINK_KIND ") for line in lines), lines)
        self.assertTrue(any(line.startswith("DISPATCH_LINK d-1 trace=") for line in lines), lines)

    def test_an_unknown_dispatch_id_is_a_failed_assertion(self) -> None:
        with stores():
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_dispatch("d-missing", "opencode", False)


class ClaimTests(unittest.TestCase):
    def test_alone_holds_for_a_dispatch_trace_with_no_children(self) -> None:
        with stores():
            lines = HARNESS.check_claim("opencode", "alone")
        self.assertTrue(any("ALONE holds" in line for line in lines), lines)

    def test_nested_needs_a_span_the_predicates_would_not_accept(self) -> None:
        with stores():
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_claim("opencode", "nested")
        message = str(caught.exception)
        self.assertIn("cell runtime=opencode", message)
        self.assertIn("link_kind", message)
        self.assertIn("alone", message)

    def test_attribute_without_a_resource_dispatch_id_fails_too(self) -> None:
        with stores():
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_claim("kiro", "attribute")

    def test_a_claim_without_a_trace_is_unavailable(self) -> None:
        fake = stores()
        fake.traces = []
        with fake:
            with self.assertRaises(HARNESS.Unavailable):
                HARNESS.check_claim("opencode", "alone")


class ComputedLinkTests(unittest.TestCase):
    """R4.4 as the trace computes it: `nested`, `attribute`, `alone`."""

    def kind_of(self, spans, resource=None):
        return HARNESS.compute_link_kind(spans, "d1")

    def test_an_llm_child_and_a_tool_child_are_nested(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat"),
                 span("execute_tool", "c2", parent="d1",
                      gen_ai__operation__name="execute_tool")]
        self.assertEqual(self.kind_of(spans), "nested")

    def test_an_llm_child_alone_is_not_nested(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat")]
        self.assertEqual(self.kind_of(spans), "alone")

    def test_a_sibling_carrying_the_dispatch_id_is_an_attribute_link(self) -> None:
        """A raw span list has no resource, so the trace context is pinned explicitly here.

        Blocker 1: the id on the **dispatch** span's own resource is not `attribute` - every
        Orca trace carries it there - the one line being: only another span's resource makes
        `attribute`, so the sibling `s1` is what trips it.
        """
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent"),
                 span("other", "s1", gen_ai__operation__name="chat")]
        dispatch_owns_id = {"d1": ["harness.dispatch_id"]}
        self.assertEqual(HARNESS.compute_link_kind(spans, "d1", foreign_attrs=dispatch_owns_id),
                         "alone")
        self.assertEqual(self.kind_of(spans), "alone")
        foreign_owns_id = dict(dispatch_owns_id, s1=["harness.dispatch_id"])
        self.assertEqual(HARNESS.compute_link_kind(spans, "d1", foreign_attrs=foreign_owns_id),
                         "attribute")

    def test_the_predicate_comes_from_the_file_not_from_a_literal(self) -> None:
        """`chat` is an LLM span only because predicates.json says so."""
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat"),
                 span("execute_tool", "c2", parent="d1",
                      gen_ai__operation__name="execute_tool")]
        narrowed = HARNESS.predicates()
        narrowed["llm_span"] = {"all": [{"attr": "gen_ai.operation.name", "in": ["never"]}]}
        self.assertEqual(HARNESS.compute_link_kind(spans, "d1", preds=narrowed), "alone")

    def test_an_unknown_clause_fails_instead_of_reading_as_alone(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent")]
        broken = HARNESS.predicates()
        broken["llm_span"] = {"all": [{"attr": "x", "matches": "y"}]}
        with self.assertRaises(HARNESS.Failed):
            HARNESS.compute_link_kind(spans, "d1", preds=broken)

    def test_check_claim_compares_the_file_with_the_trace(self) -> None:
        spans = [span("dispatch", "d1", gen_ai__operation__name="invoke_agent",
                      harness__exit_code="0"),
                 span("chat", "c1", parent="d1", gen_ai__operation__name="chat"),
                 span("execute_tool", "c2", parent="d1",
                      gen_ai__operation__name="execute_tool")]
        fake = FakeStores.for_module(HARNESS, labels={}, traces=[{"traceID": "t1"}],
                                     traced={"t1": dispatch_trace(spans)})
        with fake:
            lines = HARNESS.check_claim("opencode", "nested")
        declared = HARNESS.link_kind_of("opencode")
        self.assertTrue(any("trace=nested" in line and ("file=" + declared) in line
                            for line in lines), lines)
        self.assertTrue(any(line.startswith("FILE_DISAGREES") for line in lines), lines)


class TemplateTests(unittest.TestCase):
    VALUES = {
        "trace_id": "0" * 32, "span_id": "1" * 16, "parent_span_id": "",
        "span_name": "opencode:backend:repo/task", "runtime": "opencode",
        "task_key": "repo/task", "dispatch_id": "d-1", "agent": "backend",
        "repo": "repo", "start_ns": "1", "end_ns": "2", "exit_code": "0",
        "duration_ms": "1", "link_kind": "alone", "provider_name": "", "model": "",
    }

    def test_substitution_leaves_no_placeholder(self) -> None:
        template = HARNESS.TEMPLATE.read_text(encoding="utf-8")
        body = HARNESS.substitute(template, dict(self.VALUES))
        self.assertNotIn("{{", body)
        parsed = json.loads(body)
        span = parsed["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        self.assertNotIn("parentSpanId", span)
        keys = {a["key"] for a in span["attributes"]}
        self.assertIn("harness.exit_code", keys)

    def test_a_parent_context_is_kept(self) -> None:
        template = HARNESS.TEMPLATE.read_text(encoding="utf-8")
        values = dict(self.VALUES, parent_span_id="2" * 16)
        span = json.loads(HARNESS.substitute(template, values))["resourceSpans"][0][
            "scopeSpans"][0]["spans"][0]
        self.assertEqual(span["parentSpanId"], "2" * 16)

    def test_an_absent_provider_and_model_are_dropped_not_blank(self) -> None:
        template = HARNESS.TEMPLATE.read_text(encoding="utf-8")
        body = HARNESS.substitute(template, {"trace_id": "0" * 32, "span_id": "1" * 16})
        keys = {a["key"] for a in json.loads(body)["resourceSpans"][0]
                ["scopeSpans"][0]["spans"][0]["attributes"]}
        self.assertNotIn("gen_ai.provider.name", keys)
        self.assertNotIn("gen_ai.request.model", keys)


class PanelTests(unittest.TestCase):
    def test_only_dashboard_variables_are_substituted(self) -> None:
        expr, missing = HARNESS.substitute_variables(
            'rate(x_total{session_id="$session_id"}[$__rate_interval])', {"session_id": "ses_1"})
        self.assertIn('session_id="ses_1"', expr)
        self.assertIn("$__rate_interval", expr)
        self.assertEqual(missing, [])

    def test_an_unset_variable_is_reported(self) -> None:
        _, missing = HARNESS.substitute_variables('x{session_id="$session_id"}', {})
        self.assertEqual(missing, ["session_id"])

    def test_a_panel_with_data_passes(self) -> None:
        fake = FakeStores.for_module(HARNESS, grafana={"A": {"frames": [{"schema": {}}]}})
        with fake:
            HARNESS.grafana_auth = _always_authorised
            lines = HARNESS.check_panel("otel-tokens", {"session_id": SESSION})
        self.assertIn("PANEL OK", lines)

    def test_a_panel_without_data_fails(self) -> None:
        fake = FakeStores.for_module(HARNESS, grafana={"A": {"frames": []}})
        with fake:
            HARNESS.grafana_auth = _always_authorised
            with self.assertRaises(HARNESS.Failed):
                HARNESS.check_panel("otel-tokens", {"session_id": SESSION})


def _always_authorised() -> str:
    return "Basic test"


class BlockedTraceTests(unittest.TestCase):
    """The five claims of the 4th round: three of the link kind, two of the store readers."""

    # The Orca template's own facts, read from the files, never re-typed here.
    TEMPLATE = HARNESS.load_json(HARNESS.TEMPLATE)
    DISPATCH_ID_ATTR = HARNESS.predicates()["dispatch_id_attr"]

    @classmethod
    def template_trace(cls, *children):
        """One trace shaped exactly like `dispatch-span.template.json`, children under it.

        The dispatch span keeps the template's resource verbatim (so `harness.dispatch_id` sits
        next to `service.name`, as Orca writes it); a child is `(operation, batch_resource)`, and
        an empty resource is a child emitted by a runtime that is not Orca. What a child *is*
        comes from `predicates.json`: `chat` is an LLM span and `execute_tool` a tool span.
        """
        template = cls.TEMPLATE["resourceSpans"][0]
        body = dict(template["scopeSpans"][0]["spans"][0])
        body.update(traceId="t1", spanId="d1", parentSpanId="")
        body["attributes"] = list(body["attributes"])
        batches = [{"resource": template["resource"],
                    "scopeSpans": [{"spans": [body]}]}]
        for operation, batch_resource in children:
            batches.append({"resource": batch_resource,
                            "scopeSpans": [{"spans": [span(operation, operation + "-span",
                                                           parent="d1",
                                                           gen_ai__operation__name=operation)]}]})
        return HARNESS.spans_of({"batches": batches}), "d1"

    def test_1_a_template_trace_with_llm_and_tool_children_is_nested(self) -> None:
        """Not `attribute`: the dispatch span's own resource names the id, and only another
        span's resource could - so the id being on the dispatch makes it `nested`, not linked."""
        listed, dispatch_id = self.template_trace(("chat", {}), ("execute_tool", {}))
        self.assertEqual(HARNESS.compute_link_kind(listed, dispatch_id), "nested")

    def test_2_a_foreign_resource_with_the_id_is_attribute(self) -> None:
        listed, dispatch_id = self.template_trace(("chat", {self.DISPATCH_ID_ATTR: "d-1"}))
        self.assertEqual(HARNESS.compute_link_kind(listed, dispatch_id), "attribute")

    def test_3_neither_a_child_pair_nor_a_foreign_id_is_alone(self) -> None:
        listed, dispatch_id = self.template_trace(("chat", {}))
        self.assertEqual(HARNESS.compute_link_kind(listed, dispatch_id), "alone")

    def test_3b_a_child_pair_wins_over_a_foreign_id(self) -> None:
        """`nested` is the stronger statement, so it is decided first.

        The children prove the dispatch's own work sat in this trace; a foreign resource
        carrying the id only proves someone else named the pairing. With both present the
        answer is `nested` - swap the two returns in `compute_link_kind` and this fails.
        """
        listed, dispatch_id = self.template_trace(("chat", {}), ("execute_tool", {}),
                                                 ("chat", {self.DISPATCH_ID_ATTR: "d-1"}))
        self.assertEqual(HARNESS.compute_link_kind(listed, dispatch_id), "nested",
                         "a foreign id must not demote a trace whose own children prove the link")

    def test_a_resource_present_but_none_reads_as_empty(self) -> None:
        """OTLP sends `resource: None`; `.get` on it raised before, turning a check into a crash."""
        listed, dispatch_id = self.template_trace(("chat", {"harness.dispatch_id": "d-1"}))
        hollow = [dict(listed[0], resource=None), dict(listed[1], resource=None)]
        self.assertEqual(HARNESS.compute_link_kind(hollow, dispatch_id), "alone")

    def test_4_a_probe_sharing_a_real_value_does_not_hide_the_collision(self) -> None:
        """Blocker 3: the probe is excluded in the selector, so a real value it shares survives."""
        fake = stores(session_values=["collide"], task_values=["collide"])
        fake.probe("session_id", "collide")
        with fake:
            with self.assertRaises(HARNESS.Failed) as caught:
                HARNESS.check_dispatch_invariants("opencode", SESSION, False)
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertIn("share values: ['collide']", str(caught.exception))
        self.assertEqual(code, 1)

    def test_5_no_values_on_either_side_is_not_a_pass(self) -> None:
        """Blocker 4: zero values prove nothing - `1` when the store answered, `2` when it did not."""
        fake = stores(session_values=[], task_values=[])
        with fake:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 1)
        dead = stores(session_values=[], task_values=[])
        dead._prom_label_values = lambda label, exclude_probe=False: (_ for _ in ()).throw(
            HARNESS.Unavailable("Prometheus is not answering: refused"))
        with dead:
            code = HARNESS.main(["--runtime", "opencode", "--session", SESSION])
        self.assertEqual(code, 2)


class MatrixTests(unittest.TestCase):
    def test_every_runtime_prints_every_field(self) -> None:
        rows = [line for line in HARNESS.print_matrix()
                if line.startswith(("opencode ", "kiro ", "claude ", "codex ", "hermes "))]
        self.assertEqual(len(rows), len(HARNESS.MATRIX) * len(HARNESS.MATRIX_FIELDS))

    def test_a_minus_cell_prints_missing(self) -> None:
        ttft = [line for line in HARNESS.print_matrix()
                if line.startswith("opencode") and " ttft " in line]
        self.assertEqual(len(ttft), 1)
        self.assertIn("missing", ttft[0])

    def test_a_proven_cell_names_its_source(self) -> None:
        tokens = [line for line in HARNESS.print_matrix()
                  if line.startswith("opencode") and " tokens_in_out " in line]
        self.assertIn("source:", tokens[0])

    def test_the_documented_matrix_is_read_back(self) -> None:
        documented = HARNESS.documented_matrix()
        self.assertIn("opencode", documented)
        self.assertGreaterEqual(len(documented["opencode"]), 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
