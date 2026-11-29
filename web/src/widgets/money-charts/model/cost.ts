// Option builder for the Money page's "Spend per period" chart (frontend-vue
// item 20), ported from the legacy `renderCostChart` (`src/main.js`): stacked
// columns of worker time, gates and overhead per bucket, plus the "per merged
// task" line on its own right axis when there is a trend to read.
//
// The port keeps the legacy reading rules, because they are the page's honesty
// contract, not its taste:
//
//   * a bucket is drawn only when it carries a priced figure - `(cost > 0)` or
//     overhead measured inside its window - so an unpriced window never reads
//     as a zero column (Requirement 7.1);
//   * a stack part that the payload did not measure is `null`, never `0`
//     (same requirement), and the per-merge line keeps its gaps;
//   * one priced bucket is a number, not a trend: the legacy drew no line for
//     a single point, and neither does this option;
//   * the bucket windows come straight from the payload's `start`/`end` day
//     keys, compared as strings the way the legacy compared them - they are
//     ISO day keys, where lexicographic order is calendar order.
//
// The builder is pure and language-free: series names arrive as data (`names`)
// so the widget can hand over `t()` values and keep the legend reactive to the
// language switch. Facts (priced bucket count, whether the line was drawn)
// ride back with the option, because the caption under the chart states them
// and recomputing the stack just to count it would be a second copy of this
// file's arithmetic.

import { DASH } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";

/** The page tokens as hex (the same palette note as `otel-cost`'s model). */
const WORK_COLOR = "#4db3ff"; // --accent, legacy `.bar-merged`
const GATE_COLOR = "#f5a524"; // --warn, legacy `.bar-fix`
const OVERHEAD_COLOR = "#9b87f5"; // --overhead, legacy `.bar-overhead`
const LINE_COLOR = "#4db3ff"; // --blue, legacy `.cost-line`
const AXIS_LINE_COLOR = "#31445a";
const GRID_COLOR = "#223142";
const LABEL_COLOR = "#93a4b8";

/** The legacy caption's "thin sample" threshold (`MIN_COST_SAMPLE` in `src/main.js`). */
export const MIN_COST_SAMPLE = 8;

/** One `summary.days` / `summary.weeks` bucket; every field optional on a wire payload. */
export interface CostBucket {
  key?: unknown;
  start?: unknown;
  end?: unknown;
  total?: unknown;
  cost?: unknown;
  costWork?: unknown;
  costGate?: unknown;
  priced?: unknown;
  pricedMerged?: unknown;
  merged?: unknown;
}

/** One `summary.overhead.perDay` row. */
export interface OverheadDay {
  at?: unknown;
  sessionRub?: unknown;
  residualRub?: unknown;
}

/** The series names, translated by the caller; the builder never formats them. */
export interface CostSeriesNames {
  work: string;
  gate: string;
  overhead: string;
  line: string;
}

/** What the option builder hands back besides the option itself. */
export interface CostChartFacts {
  /** Buckets that carry a priced figure; the caption's "thin sample" reads it. */
  pricedBuckets: number;
  /** Whether the per-merge line was drawn (two or more points on it). */
  line: boolean;
  /** Whether any drawn bucket carries overhead (the legend names it only then). */
  overhead: boolean;
}

/** The built view: the option, or `null` when there is nothing to draw. */
export interface CostChartView {
  option: EChartsOption | null;
  facts: CostChartFacts;
}

/** The builder's inputs: raw payload blocks, narrowed here and nowhere else. */
export interface CostChartInputs {
  buckets: readonly unknown[];
  overheadPerDay: readonly unknown[];
  names: CostSeriesNames;
}

/** A payload block as a record, or `null` for every other shape. */
function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** A finite number, or `null`: absence is never a zero (Requirement 7.1). */
function figure(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** A positive finite number as chart data, `null` for everything else. */
function positivePart(value: unknown): number | null {
  const n = figure(value);
  return n !== null && n > 0 ? n : null;
}

/** The bucket's window: `[start, end]`, with a missing `end` closing at its start. */
function windowOf(bucket: Record<string, unknown>): [string, string] {
  const start = typeof bucket.start === "string" ? bucket.start : "";
  const rawEnd = typeof bucket.end === "string" && bucket.end !== "" ? bucket.end : start;
  return [start, rawEnd];
}

/**
 * The legacy `visibleBuckets` trim: the summary always carries the full
 * 12-week window, so a young ledger would render as one bar in a field of
 * nothing. Leading and trailing buckets without any row are cut, keeping one
 * measured neighbour on each side. A `total` that is not exactly `0` (null,
 * `<volatile>`) is not "empty" - it is unknown - and stops the trim, exactly
 * as the legacy comparison `buckets[last].total === 0` did.
 */
function trimEmptyBuckets(buckets: Array<Record<string, unknown>>): Array<Record<string, unknown>> {
  const hasRows = (bucket: Record<string, unknown>): boolean => bucket.total === 0;
  const first = buckets.findIndex((bucket) => !hasRows(bucket) && figure(bucket.total) !== null);
  if (first === -1) return buckets;
  let last = buckets.length - 1;
  while (last > 0 && hasRows(buckets[last])) last -= 1;
  const from = Math.max(0, first - 1);
  const to = Math.min(buckets.length - 1, last + 1);
  return buckets.slice(from, to + 1);
}

/**
 * Overhead per bucket, summed from `summary.overhead.perDay`: session rubles
 * plus the residual, over the days that fall inside each bucket's window.
 * Days outside every window add nothing, and a field that is not a number
 * contributes nothing - the legacy `|| 0` arithmetic without its coercion.
 */
function overheadSums(
  buckets: Array<Record<string, unknown>>,
  perDay: Array<Record<string, unknown>>,
): number[] {
  return buckets.map((bucket) => {
    const [start, end] = windowOf(bucket);
    if (start === "") return 0;
    let sum = 0;
    for (const day of perDay) {
      const at = typeof day.at === "string" ? day.at : "";
      if (at === "" || at < start || at > end) continue;
      sum += (figure(day.sessionRub) ?? 0) + (figure(day.residualRub) ?? 0);
    }
    return sum;
  });
}

/** The bucket's axis label: its own key, or the dash when the payload sent none. */
function bucketLabel(bucket: Record<string, unknown>): string {
  return typeof bucket.key === "string" && bucket.key !== "" ? bucket.key : DASH;
}

/**
 * Builds the option, or reports there is nothing to draw.
 *
 * `null` means the caller shows the empty sentence - never an axis of zeros.
 */
export function buildCostChart(inputs: CostChartInputs): CostChartView {
  const names = inputs.names;
  const buckets = trimEmptyBuckets(
    (Array.isArray(inputs.buckets) ? inputs.buckets : [])
      .map(asRecord)
      .filter((bucket): bucket is Record<string, unknown> => bucket !== null),
  );
  const perDay = (Array.isArray(inputs.overheadPerDay) ? inputs.overheadPerDay : [])
    .map(asRecord)
    .filter((day): day is Record<string, unknown> => day !== null);

  const overhead = overheadSums(buckets, perDay);
  const priced = buckets
    .map((bucket, index) => ({ bucket, overhead: overhead[index] }))
    .filter(
      ({ bucket, overhead: sum }) =>
        (figure(bucket.cost) ?? 0) > 0 || sum > 0,
    );

  if (priced.length === 0) {
    return { option: null, facts: { pricedBuckets: 0, line: false, overhead: false } };
  }

  const hasOverhead = priced.some(({ overhead: sum }) => sum > 0);
  const perMerge = priced.map(({ bucket }) => {
    const merged = figure(bucket.pricedMerged);
    const cost = figure(bucket.cost);
    return merged !== null && merged > 0 && cost !== null ? cost / merged : null;
  });
  // One priced bucket is a number, not a trend: no line, no right axis.
  const showLine = perMerge.filter((value) => value !== null).length > 1;

  const series: Array<Record<string, unknown>> = [
    {
      name: names.work,
      type: "bar",
      stack: "cost",
      itemStyle: { color: WORK_COLOR },
      data: priced.map(({ bucket }) => positivePart(bucket.costWork)),
    },
    {
      name: names.gate,
      type: "bar",
      stack: "cost",
      itemStyle: { color: GATE_COLOR },
      data: priced.map(({ bucket }) => positivePart(bucket.costGate)),
    },
  ];
  if (hasOverhead) {
    series.push({
      name: names.overhead,
      type: "bar",
      stack: "cost",
      itemStyle: { color: OVERHEAD_COLOR },
      data: priced.map(({ overhead: sum }) => (sum > 0 ? sum : null)),
    });
  }
  if (showLine) {
    series.push({
      name: names.line,
      type: "line",
      yAxisIndex: 1,
      connectNulls: false,
      symbol: "circle",
      symbolSize: 5,
      itemStyle: { color: LINE_COLOR },
      lineStyle: { color: LINE_COLOR, width: 2 },
      data: perMerge,
    });
  }

  const yAxes: Array<Record<string, unknown>> = [
    {
      type: "value",
      splitLine: { lineStyle: { color: GRID_COLOR, type: "dashed" } },
      axisLabel: { color: LABEL_COLOR },
    },
  ];
  if (showLine) {
    yAxes.push({
      type: "value",
      splitLine: { show: false },
      axisLabel: { color: LABEL_COLOR },
    });
  }

  const legendNames: string[] = series.map((entry) => String(entry.name));

  return {
    option: {
      tooltip: { trigger: "axis" },
      // The legend sits under the plot, not over it. Above, the legend is laid
      // over the plot area and lands on the x-axis labels of a short window -
      // measured at 1440 (the day numbers 16-29 ran through "work / gates /
      // overhead / ₽ per merged task"), and at 390 it wraps to a second row
      // that a fixed grid `top` cannot make room for. Below the plot it has a
      // band of its own at every width.
      legend: {
        data: legendNames,
        textStyle: { color: LABEL_COLOR },
        bottom: 0,
        left: 0,
        itemGap: 16,
        itemWidth: 14,
        itemHeight: 8,
      },
      // Room for the axis labels under the plot and the legend under them.
      grid: { left: 48, right: showLine ? 54 : 16, top: 24, bottom: 64 },
      xAxis: {
        type: "category",
        data: priced.map(({ bucket }) => bucketLabel(bucket)),
        axisLine: { lineStyle: { color: AXIS_LINE_COLOR } },
        axisLabel: { color: LABEL_COLOR },
      },
      yAxis: yAxes,
      series,
    },
    facts: { pricedBuckets: priced.length, line: showLine, overhead: hasOverhead },
  };
}
