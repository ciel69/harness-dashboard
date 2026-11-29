// PromQL builders for the six OTel views, quoted from `design.md` lines 113-126.
//
// Three rules are structural here, not stylistic:
//
//   * a metric name is read from the catalog and never written as a string
//     literal (R6.4) - `name()` is the only road to one;
//   * a histogram is stored *without* its unit suffix, so `_bucket` is appended
//     at build time and never stored (R6.3, `series-map.json` `$comment`);
//   * no builder ever emits `vector(0)` or `or on()` (R7.2). Filling a gap with
//     a zero would turn "no data" into "you spent nothing", which is a lie
//     about money; the gap stays a gap and the view says "no data".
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
 * **Not `increase`, and not a difference of totals.** The session counter is
 * written as one series per session, created at `1` and never incremented, and
 * the producer stops exposing a series once the session is over. Measured on the
 * live stack 2026-11-29 (six-hour window): `increase(…[21600s])` answered `0`
 * in every point, because nothing ever grows; `sum(c) - sum(c offset 6h)`
 * answered 48 while 102 sessions had started, because it nets every session
 * that ended during the window against the ones that began. What is wanted is
 * "series that were not there at the window's start":
 *
 *     count by (…)(count_over_time(counter[<window>])) - count by (…)(counter offset <window>)
 *
 * whose answer on the same window is 103 (72 main + 31 subagent) - the number
 * the session list derives client-side from the same series. A session alive at
 * the window's start is counted in both terms and cancels; one that started and
 * ended inside the window is counted once. The instant that is asked is the
 * window's `end`, not the stack's `now`.
 *
 * A split value with no series at the window's start has nothing to subtract, so
 * Prometheus drops the group and its count reads too high by the group's size.
 * That is the honest direction of the error (the group really did start inside
 * the window) and it is reported, not hidden.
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
  const select = by === null ? "count(" : `count by (${by}) (`;
  const active = `${select}count_over_time(${counter}[${windowSec}s]))`;
  const aliveAtStart = `${select}${counter} offset ${windowSec}s)`;
  return `${active} - ${aliveAtStart}`;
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
        : `count by (${runtimeLabel}) (${entry.name})`;
    out.push({ field, runtime: runtimeLabel ?? "", expr });
  }
  return out;
}
