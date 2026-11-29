// `useRangeQuery` - one range answer, four states, a timer that pauses.
//
// The range charts (cost, latency, retries, sessions…) all ask the same
// question of the same stack: "this window, this step - what do you have?".
// Their differences are the query builder and the option builder; the answer's
// *state* must be identical everywhere, because it is the state the user reads:
//
//   loading      nothing has been asked yet (or a refresh is in flight)
//   ok           a 2xx answer that carries something to draw: at least one
//                series, each holding a finite, non-zero point
//   empty        a **successful** answer with nothing to draw - an empty
//                `result`, or a matrix whose every point is zero. The stack is
//                up and has nothing. This is not `ok` with zeros: drawing a
//                zero line would claim a measurement that does not exist.
//   unavailable  the stack cannot answer: `OtelUnavailableError` (502/504/no
//                network) or a `status: "error"` body. Also not `empty`, and
//                also not `ok`.
//
// The all-zero shape is not hypothetical. Measured 2026-11-29 against the live
// stack: a six-hour window of `sum by (harness_runtime) (increase(
// traces_span_metrics_calls_total{gen_ai_operation_name="invoke_agent"}[90s]))`
// answered two series of 121 zeros, and the retries counter answered 241 - the
// views drew flat lines over empty grids, which reads as a broken chart. A
// matrix of zeros after `increase()` is "nothing happened in this window", the
// same statement an empty `result` makes.
//
// The timer is `usePolling`: every `intervalMs` (30 s by default), paused while
// the tab is hidden, and `refresh()` on demand inside `start()`. A refresh
// while an answer is in flight is dropped rather than queued - two overlapping
// requests would let the older answer overwrite the newer one.

import { ref, watch } from "vue";
import type { Ref } from "vue";

import type { OtelQueryResult, PromSeries, Range } from "@/shared/api";

import { usePolling } from "./usePolling";

/** The four answers a range chart can be in. */
export type QueryState = "loading" | "ok" | "empty" | "unavailable";

/** What one run produced, before the composable decides a state. */
export interface RangeOutcome {
  state: QueryState;
  data: PromSeries[] | null;
  error: string | null;
}

export interface UseRangeQueryOptions {
  /** The window; changing it re-runs immediately. */
  range: Ref<Range>;
  /** The period, 30 s by default. */
  intervalMs?: number;
  /** Start the timer on creation; `false` runs only on `refresh()`. */
  immediate?: boolean;
  /**
   * Keep zeros: a view whose query counts events over the window rather than a
   * rate (sessions, retries) answers `0` for "none", and `0` there is data.
   * See `isRangeEmpty`.
   */
  zerosAreData?: boolean;
}

export interface UseRangeQueryReturn {
  state: Ref<QueryState>;
  data: Ref<PromSeries[] | null>;
  error: Ref<string | null>;
  /** The raw last answer, for a chart that needs `resultType` or warnings. */
  answer: Ref<OtelQueryResult | null>;
  /** Runs once now; a run already in flight is not duplicated. */
  refresh(): Promise<void>;
}

/**
 * True when at least one series holds a finite, non-zero point.
 *
 * A missing point (`""`, `null`, a hole) is not a zero and neither is a `NaN`
 * from `histogram_quantile`: both are skipped, so a matrix made of them has no
 * signal either.
 *
 * **The zero rule is a counter rule, and it is stated here rather than hidden
 * in a call site.** Every builder in `entities/otel` asks for a *rate over the
 * window* - `increase(counter[...])`, `rate(histogram_bucket[...])`,
 * `histogram_quantile` over that rate - so a zero is "this window saw no
 * event", the same statement as an empty `result`, and a matrix of zeros is
 * nothing to draw. It is **not** a general claim that `0` is not a measurement:
 * a gauge (queue depth, open sessions, memory) at `0` is a measurement, and a
 * gauge landing on this helper would be silently reported as "no data". Such a
 * view must not come through `isRangeEmpty`: it needs its own predicate that
 * keeps zeros (an empty `result` only), or a catalogue field saying the series
 * is a gauge, which `series-map.json` does not carry today - every entry there
 * is a `counter` or a `histogram`. `queries.test.ts` pins the counter shape of
 * every builder, so a future gauge query fails there first.
 */
function hasSignal(series: readonly PromSeries[]): boolean {
  for (const item of series) {
    const points = item.values ?? (item.value ? [item.value] : []);
    for (const [, raw] of points) {
      if (raw === null || raw === undefined || raw === "") continue;
      const value = Number(raw);
      if (Number.isFinite(value) && value !== 0) return true;
    }
  }
  return false;
}

/**
 * The one rule for `empty`: a successful answer with nothing to draw.
 *
 * Two shapes answer to it, and they are the same statement about the window -
 * "the stack is up and nothing happened here": an empty `result`, and a matrix
 * whose every series is a row of zeros. Anything that is not a success is not
 * empty; it is `unavailable`, which is a different sentence.
 *
 * The second shape is honest only for the queries this product actually asks -
 * rates and quantiles over counters, where a zero means "no event in this
 * window". `hasSignal` above carries that assumption and says what a gauge
 * would have to do instead; the rule is a range-view rule, not a law about
 * zeros.
 *
 * `zerosAreData` is that "instead": a view whose query *is* the count of events
 * over the window (the sessions and retries panels, `sessionsInWindowQuery` and
 * `retriesInWindowQuery` in `entities/otel`) answers `0` when no event
 * happened, and `0` there is a measurement - "no retry in six hours" - not an
 * absence. Such a view keeps its zero and only an empty `result` stays empty.
 */
export function isRangeEmpty(answer: OtelQueryResult, zerosAreData = false): boolean {
  if (answer.status !== "success") return false;
  const series = answer.data?.result;
  if (!Array.isArray(series) || series.length === 0) return true;
  return zerosAreData ? false : !hasSignal(series);
}

/** Turns a thrown value into the state the chart shows. */
function failureState(error: unknown): RangeOutcome {
  const message = error instanceof Error ? error.message : String(error);
  return { state: "unavailable", data: null, error: message };
}

/** Classifies one answer. `error` status is "the stack answered a fault". */
export function classifyAnswer(answer: OtelQueryResult, zerosAreData = false): RangeOutcome {
  if (answer.status !== "success") {
    return { state: "unavailable", data: null, error: answer.error ?? "the query failed" };
  }
  if (isRangeEmpty(answer, zerosAreData)) return { state: "empty", data: [], error: null };
  return { state: "ok", data: [...(answer.data?.result ?? [])], error: null };
}

export function useRangeQuery(
  run: (range: Range) => Promise<OtelQueryResult>,
  options: UseRangeQueryOptions,
): UseRangeQueryReturn {
  const state = ref<QueryState>("loading");
  const data = ref<PromSeries[] | null>(null);
  const error = ref<string | null>(null);
  const answer = ref<OtelQueryResult | null>(null);

  let inFlight = false;
  /** The run counter: only the newest answer is allowed to land. */
  let generation = 0;

  const apply = (outcome: RangeOutcome) => {
    state.value = outcome.state;
    data.value = outcome.data;
    error.value = outcome.error;
  };

  const refresh = async () => {
    if (inFlight) return;
    inFlight = true;
    const mine = ++generation;
    // The previous answer stays on screen while a refresh is in flight (a
    // chart that blanks every 30 s is unreadable); only the first run shows
    // `loading`.
    if (answer.value === null) state.value = "loading";
    try {
      const result = await run(options.range.value);
      if (mine !== generation) return;
      answer.value = result;
      apply(classifyAnswer(result, options.zerosAreData === true));
    } catch (thrown) {
      if (mine !== generation) return;
      // 502/504/no network and anything else that prevented an answer: the
      // stack is unavailable. Never `empty` - that would read as zero money.
      answer.value = null;
      apply(failureState(thrown));
    } finally {
      inFlight = false;
    }
  };

  const polling = usePolling(refresh, options.intervalMs);

  // A new window is a new question: ask it at once, and let the timer continue
  // on its own period rather than restarting it (a range change is a click,
  // not a reason to move every tick).
  watch(options.range, () => {
    void refresh();
  });

  if (options.immediate !== false) polling.start();

  return { state, data, error, answer, refresh };
}
