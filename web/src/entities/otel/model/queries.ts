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

/**
 * The expression the console opens with.
 *
 * Tokens per agent: the same counter the panel beside it splits by type, split
 * by the other label a reader can act on, so the two readings complement each
 * other instead of repeating. It is short enough to read in the field, it
 * answers something real at the instant (a vector: one row per agent) and it
 * answers something else over a window (one line per agent) - which is exactly
 * the lesson the mode switch teaches: the same expression is both questions.
 *
 * Built from the catalogue, never spelled out: a renamed counter changes the
 * prefill with it (R6.4).
 */
export function consoleExampleQuery(map: SeriesMap): string {
  return `sum by (agent) (${name(map, "tokens")})`;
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
 * R8.3: retries. The series may be `absent-until-event`; that is a state of the
 * answer ("no data"), never a reason to build a zero line.
 */
export function retriesQuery(map: SeriesMap, stepSec: number): string {
  return `sum(increase(${name(map, "retryCount")}[${stepSec}s]))`;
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

/** The evidence a span is an agent invocation (`design.md` line 124). */
const AGENT_SPAN_FILTER = 'gen_ai_operation_name="invoke_agent"';

/**
 * R8.5: sessions, stacked by the chosen dimension.
 *
 * `agent` and `model` split the session counter by that label. `runtime` has no
 * label on the session counter at all: it reads `spanCalls`, filtered to agent
 * invocations, and splits by its runtime label. When that label is `null` the
 * dimension cannot be answered, so the builder answers `null` - the view shows
 * "not attributable by runtime" rather than an empty chart (R7.5).
 */
export function sessionsQuery(
  map: SeriesMap,
  dim: "agent" | "model" | "runtime",
  stepSec: number,
): string | null {
  if (dim === "agent" || dim === "model") {
    return `sum by (${dim}) (increase(${name(map, "sessionCount")}[${stepSec}s]))`;
  }
  const runtimeLabel = map.series?.spanCalls?.runtimeLabel ?? null;
  if (runtimeLabel === null) return null;
  return `sum by (${runtimeLabel}) (increase(${name(map, "spanCalls")}{${AGENT_SPAN_FILTER}}[${stepSec}s]))`;
}

/**
 * R12.5: the session list - one series per session id, over the window.
 *
 * `null` when the catalog cannot answer: `session_id` is not among the session
 * counter's measured labels, or the counter itself is not `present`. The list
 * then prints "the catalogue has no session_id label" instead of asking a
 * question Prometheus would answer with nothing - the same shape as
 * `isDimensionEnabled` on the sessions view (R7.5).
 *
 * The name comes from the catalog and nowhere else (R6.4): a renamed counter
 * changes this query without a second edit.
 */
export function sessionListQuery(map: SeriesMap, stepSec: number): string | null {
  const entry = map.series?.sessionCount;
  if (entry === undefined || entry.state !== "present") return null;
  if (!entry.labels.includes("session_id")) return null;
  return `sum by (session_id) (increase(${name(map, "sessionCount")}[${stepSec}s]))`;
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
