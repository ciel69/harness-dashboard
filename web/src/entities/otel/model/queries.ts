// PromQL builders for the six OTel views, quoted from `design.md` lines 113-126.
//
// Three rules are structural here, not stylistic:
//
//   * a metric name is read from the catalog and never written as a string
//     literal (R6.4) - `name()` is the only road to one;
//   * a histogram is stored *without* its unit suffix, so `_bucket` is appended
//     at build time and never stored (R6.3, `series-map.json` `$comment`);
//   * no builder fills a gap with a zero *about money* (R7.2), and none uses
//     `or on()`. Filling a missing price with a zero would turn "no data" into
//     "you spent nothing", which is a lie; that gap stays a gap and the view
//     says "no data". The one exception is the session count, where `0` is a
//     measured number of events and an empty answer would be printed as a
//     sentence about the stack instead of the window - see
//     `sessionsInWindowQuery`.
//
// A builder that cannot be expressed returns `null` rather than a query that
// would fail or mislead - `absent-by-design` TTFT, a sessions dimension with no
// label, an instrument split with no tool label.

import type { SeriesEntry, SeriesKey, SeriesMap } from "./types";

/**
 * The name of a catalog entry, or a throw naming the field.
 *
 * `absent-by-design` carries `name: null`: a caller that gets this far has
 * already asked the wrong question, and a `null` spliced into a query would be
 * the only silent alternative.
 */
function name(map: SeriesMap, key: SeriesKey): string {
  const entry: SeriesEntry | undefined = map.series?.[key];
  if (entry === undefined || entry.name === null) {
    throw new Error(`series-map: "${key}" has no metric name (state: ${entry?.state ?? "missing"})`);
  }
  return entry.name;
}

/** The `_bucket` series of a histogram; the suffix is never stored. */
function bucket(map: SeriesMap, key: SeriesKey): string {
  return `${name(map, key)}_bucket`;
}

/**
 * R8.1: money, split by `currency`.
 *
 * `by (currency)` is mandatory - summing USD and EUR into one number would be
 * an invoice, and this is producer data, not one (R7.4).
 */
export function costQuery(map: SeriesMap, stepSec: number): string {
  return `sum by (currency) (increase(${name(map, "cost")}[${stepSec}s]))`;
}

/**
 * The tokens-by-type panel: the running counter, summed by `type`.
 *
 * **Not `increase()`.** This counter is re-registered by the producer often
 * enough that Prometheus sees a reset at nearly every scrape, and `increase`
 * counts the value before each reset again: measured 2026-11-29 on the live
 * stack, `sum by (type) (increase(...[90s]))` answered ~5·10⁸ cache tokens per
 * 90 s against a counter whose total is 7·10⁸ - a rate of 5.4 million tokens a
 * second, which is a fiction. The bare counter is what the stack actually
 * holds: a monotone staircase that only grows, one step per finished turn.
 *
 * `type` is the label the producer splits the counter by (`input`, `output`,
 * `reasoning`, `cacheRead`, `cacheCreation` - docs/otel-stack.md, the token
 * series' row), and it is a label name, not a metric name, so it is written
 * here rather than read from the catalogue (R6.4 is about names).
 */
export function tokensByTypeQuery(map: SeriesMap): string {
  return `sum by (type) (${name(map, "tokens")})`;
}

/** The label the session counter splits main sessions from subagent ones by. */
export const SESSION_SPLIT_LABEL = "is_subagent";

/**
 * R8.5: how many sessions **started** over the window, optionally split.
 *
 * **Not `increase`, not a difference of totals, and not arithmetic at all.**
 * The session counter is written as one series per session, created at `1` and
 * never incremented, and the producer stops exposing a series once the session
 * is over. Measured on the live stack 2026-11-29 (six-hour window):
 * `increase(…[21600s])` answered `0` in every point, because nothing ever
 * grows; `sum(c) - sum(c offset 6h)` answered 48 while 102 sessions had
 * started, because it nets every session that ended during the window against
 * the ones that began. What is wanted is "series that were not there at the
 * window's start":
 *
 *     count(count_over_time(counter[<window>]) unless counter offset <window>)
 *
 * `unless` is a set operation: it keeps exactly the left-hand series whose
 * label set has no partner on the right. A series that appeared inside the
 * window and was not there at its start survives; one present in both terms is
 * dropped; nothing is subtracted, so no answer can go negative and no group
 * can disappear for want of a partner. The instant that is asked is the
 * window's `end`, not the stack's `now`.
 *
 * **`count_over_time` is the left side, not the bare counter.** The bare
 * `counter` selects what is alive at the instant it is asked - measured 76
 * series on the live stack - so every session that started *and ended* inside
 * the window would be missing from the answer. `count_over_time(counter[W])`
 * selects every series with at least one sample in the window (133 measured on
 * the same stack); its value is a sample count no one reads - only the label
 * set feeds the `unless`. That is why the answer was 107 there (133 present in
 * the window, 26 already alive at its start), the number the session list
 * derives from the same series.
 *
 * **Why the subtraction that this replaced is gone (measured 2026-11-29).**
 * `count by (…)(…) - count by (…)(… offset …)` is vector-to-vector arithmetic,
 * and Prometheus drops label sets with no partner on either side:
 *
 *   * at a window whose start had no live session - routine for a 24 h or 7 d
 *     window - the whole expression answered an empty vector over the 70
 *     sessions that had started in it, and the panel printed «стек не отдал
 *     счётчик сессий за 6 ч»;
 *   * a split group with no series at the start vanished: one measured window
 *     answered 15 where 20 sessions had started, and its split summed to 13 -
 *     the projection of that error reads too **low**, not high (this comment
 *     said the opposite before the gate caught it);
 *   * a series whose last sample fell inside the `offset` instant's five-minute
 *     lookback but before the window subtracted one that the window never
 *     counted: `-1` was measured twice, printed as «-1 sessions».
 *
 * **Zero is a value on this panel, and the expression says so.** An
 * aggregation over an empty set returns nothing, which the view prints as "the
 * counter was not returned" over a window in which merely nothing started. The
 * plain total therefore ends in `or vector(0)` - the only zero this module
 * ever emits, because this is a count of events and «no session started» is a
 * measurement (R8.5), not a missing price. The zero cannot pollute anything:
 * `count(...)` is unlabelled, `vector(0)` is unlabelled, so `or` matches them
 * exactly and adds the zero only when the answer is empty.
 *
 * The split needs its own handling, because `or vector(0)` next to a
 * `by (…)`-aggregation carries no label: it matches no group, so the view
 * would render a phantom «без метки 0» row beside the real ones (and the total,
 * which adds the rows up, would grow a row nobody counted). The split instead
 * is filled from the split values the window itself carries -
 * `count by (…) (count_over_time(…[W])) * 0` - so every zero arrives with its
 * own label, a group with sessions but no new ones prints `0` instead of
 * vanishing, and a window with no session series at all still answers an empty
 * vector, which is the honest reading of a counter that has nothing to say.
 *
 * `null` when the catalogue carries no session counter at all
 * (`absent-by-design`), which is the only case in which no question can be
 * asked. A split the measured labels do not carry is silently not applied
 * rather than answered with an empty vector: the caller passes
 * `SESSION_SPLIT_LABEL` and gets either the split or the plain total.
 */
export function sessionsInWindowQuery(
  map: SeriesMap,
  windowSec: number,
  splitBy: string | null = null,
): string | null {
  const entry = map.series?.sessionCount;
  if (entry === undefined || entry.name === null) return null;
  const counter = entry.name;
  const by = splitBy !== null && entry.labels.includes(splitBy) ? splitBy : null;
  const inWindow = `count_over_time(${counter}[${windowSec}s])`;
  const started = `${inWindow} unless ${counter} offset ${windowSec}s`;
  if (by === null) return `count(${started}) or vector(0)`;
  return `count by (${by}) (${started}) or (count by (${by}) (${inWindow}) * 0)`;
}

/**
 * R8.3: how many retries happened over the window.
 *
 * `sum(increase(counter[<window>]))`, asked at the window's end. The retry
 * counter *does* increment - four series holding 8 retries at measurement time -
 * so `increase` over the whole window is the honest reading, and the defect the
 * owner saw was the *step*: `increase(…[90s])` answered zero in every one of 121
 * points over six hours because a 90-second step rarely holds a retry.
 *
 * A series that appears inside the window already carrying a value above zero
 * contributes nothing here: its pre-window value was never observed. That misses
 * at most the retries of a session that began and retried within one scrape, and
 * no PromQL recovers them - the data does not carry a start value to subtract.
 *
 * Zero is a legitimate answer and the panel prints it as a number.
 */
export function retriesInWindowQuery(map: SeriesMap, windowSec: number): string | null {
  const entry = map.series?.retryCount;
  if (entry === undefined || entry.name === null) return null;
  return `sum(increase(${entry.name}[${windowSec}s]))`;
}

/**
 * R8.5: the **shape** of «Сессии» - how many session series Prometheus holds at
 * each instant of the window.
 *
 * The figure on that panel is a count of events (how many sessions started);
 * this is the quantity that is alive rather than counted, and it is what turns
 * the panel into a chart without lying about the number: measured on the live
 * stack 2026-11-29 over six hours, `count(counter)` ran 51 → 84 with every one
 * of its points non-zero - a real curve, where `increase` of the same counter
 * was a row of zeros.
 *
 * `null` when the catalogue has no session counter (`absent-by-design`).
 */
export function liveSessionsQuery(map: SeriesMap): string | null {
  const entry = map.series?.sessionCount;
  if (entry === undefined || entry.name === null) return null;
  return `count(${entry.name})`;
}

/**
 * R8.3: the **shape** of «Ретраи» - the cumulative retry counter over the
 * window.
 *
 * The figure counts retries inside the window; this line is the counter itself,
 * so it can sit flat at a number that is not zero next to a zero figure, and
 * the two captions say which is which. Measured 2026-11-29: flat at 8 across
 * six hours while the window held no retry - which is the honest picture of
 * "no retries", not missing data.
 *
 * `null` when the catalogue has no retry counter (`absent-by-design`).
 */
export function retriesTotalQuery(map: SeriesMap): string | null {
  const entry = map.series?.retryCount;
  if (entry === undefined || entry.name === null) return null;
  return `sum(${entry.name})`;
}

/** R8.2: one latency quantile of the tool-duration histogram. */
export function toolLatencyQuery(map: SeriesMap, q: 0.5 | 0.95 | 0.99): string {
  return `histogram_quantile(${q}, sum by (le) (rate(${bucket(map, "toolDuration")}[5m])))`;
}

/**
 * R8.2: the ten slowest tools at p95, or `null` when the catalog knows no tool
 * label - a split by a label Prometheus never saw would answer nothing.
 */
export function toolLatencyByToolQuery(map: SeriesMap, rangeSec: number): string | null {
  const toolLabel = map.series?.toolDuration?.toolLabel ?? null;
  if (toolLabel === null) return null;
  return `topk(10, histogram_quantile(0.95, sum by (le, ${toolLabel}) (rate(${bucket(map, "toolDuration")}[${rangeSec}s]))))`;
}

/**
 * R8.4: TTFT quantiles, or `null` when the catalog says `absent-by-design`.
 * An absent TTFT is never replaced by the step's duration (R8.4).
 */
export function ttftQuery(map: SeriesMap, q: number): string | null {
  const entry = map.series?.ttft;
  if (entry === undefined || entry.state === "absent-by-design" || entry.name === null) return null;
  return `histogram_quantile(${q}, sum by (le) (rate(${entry.name}_bucket[5m])))`;
}

/**
 * R12.5: the session list - the counter itself, one series per `session_id`.
 *
 * **Not `increase(...[step])`.** Measured 2026-11-29: `sum by (session_id)
 * (increase(claude_code_session_count_total[90s]))` over six hours answered 112
 * series and 6 953 points, none of them non-zero, because each session's series
 * is created at `1` and never increments; the list therefore printed "no
 * sessions" while 56 had started. The bare counter carries the same thing the
 * stack actually holds - a series per session - and the widget reads a session
 * as *started in the window* from its first sample (see `sessionRowsOf`).
 *
 * `null` when the catalog cannot answer: `session_id` is not among the session
 * counter's measured labels, or the counter itself is not `present`. The list
 * then prints "the catalogue has no session_id label" instead of asking a
 * question Prometheus would answer with nothing (R7.5).
 *
 * The name comes from the catalog and nowhere else (R6.4): a renamed counter
 * changes this query without a second edit.
 */
export function sessionListQuery(map: SeriesMap): string | null {
  const entry = map.series?.sessionCount;
  if (entry === undefined || entry.state !== "present") return null;
  if (!entry.labels.includes("session_id")) return null;
  return `sum by (session_id) (${name(map, "sessionCount")})`;
}

/**
 * R8.6: one coverage query per runtime-split field.
 *
 * The query asks for the field's **value** per runtime (`sum by`), not the
 * number of series the answer holds: under a «calls» heading the series count
 * would print the volume of data as the number of calls (measured 29.11.2026:
 * 163 series against 781 calls for `opencode`).
 *
 * `expr` is `null` for a field whose series carries no runtime label - it is
 * "not attributable by runtime" (R7.5), a third state, and no query can turn it
 * into a number.
 */
export function coverageQueries(
  map: SeriesMap,
): { field: string; runtime: string; expr: string | null }[] {
  const keys = Object.keys(map.series ?? {}) as SeriesKey[];
  const out: { field: string; runtime: string; expr: string | null }[] = [];
  for (const field of keys) {
    const entry = map.series[field];
    const runtimeLabel = entry.runtimeLabel ?? null;
    // `runtime` names the label the query splits by; `expr` is null when the
    // split does not exist. For a non-attributable field the label is empty so
    // the consumer never mistakes `runtime` for a real value.
    const expr =
      runtimeLabel === null || entry.name === null
        ? null
        : `sum by (${runtimeLabel}) (${entry.name})`;
    out.push({ field, runtime: runtimeLabel ?? "", expr });
  }
  return out;
}
