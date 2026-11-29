// Option builder for `otel-cost`: stacked columns by `currency`, no total series,
// and `null` for missing points so gaps never pretend to be zero money (R7.1,
// R7.2, R7.4, R8.1).
//
// The ink is the foundation's, not this file's: `shared/ui/chart/ink.ts` owns
// every value a chart draws with, because a hex pasted into a slice is exactly
// how a page keeps the palette of the previous direction. A currency is a part
// of one total, so the currencies take the ordered ramp from its first step -
// the order never follows the biggest part of a bucket, so a colour means the
// same currency on every column - and the chart's chrome (axes, grid, labels,
// tooltip) sits on the panel's own scale.

import type { PromSeries } from "@/shared/api";
import { shortTime } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";
import { BAR_TOP_RADIUS, chartMotion, INK, RAMP, TOOLTIP_CSS } from "@/shared/ui/chart";

function parsePoint(raw: unknown): number | null {
  if (raw === null || raw === undefined || raw === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

/**
 * One spelling of a moment on this page: `shortTime` of the UTC ISO string
 * ("2026-11-29 04:26"). The same conversion the sessions view makes on its own
 * input - `shortTime` reads ISO and escapes everything else, so a number here
 * would print as a number.
 */
function axisLabelOf(sec: number): string {
  return shortTime(new Date(sec * 1000).toISOString());
}

/**
 * The data of one stack part, with the value end rounded only where this part
 * is the outermost drawn segment of its bucket.
 *
 * ECharts takes a radius per data item, and a radius on every segment would
 * read as a chain of pills; the panel-coloured 1 px border already separates
 * the parts, so only the top of the whole column is rounded.
 */
function stackData(
  parts: ReadonlyArray<ReadonlyArray<number | null>>,
  index: number,
): Array<number | { value: number; itemStyle: Record<string, unknown> } | null> {
  return parts[index].map((value, bucket) => {
    if (value === null) return null;
    const top = parts.reduce((last, part, partIndex) => (part[bucket] !== null ? partIndex : last), -1);
    if (top !== index) return value;
    return {
      value,
      itemStyle: {
        color: RAMP[index % RAMP.length],
        borderColor: INK.panel,
        borderWidth: 1,
        borderRadius: BAR_TOP_RADIUS,
      },
    };
  });
}

/**
 * Turns a Prometheus matrix answer into an ECharts stacked bar option with one
 * series per distinct `currency` value and no summed total series.
 *
 * Returns `null` when there are no series or no finite points, so the caller
 * falls through to the empty state block instead of drawing a zero axis.
 *
 * `reducedMotion` turns the entry growth off; the caller reads the media query.
 */
export function toCostOption(
  series: readonly PromSeries[] | null | undefined,
  reducedMotion = false,
): EChartsOption | null {
  if (!series || series.length === 0) return null;

  const timestamps = new Set<number>();
  const byCurrency = new Map<string, Map<number, number>>();

  for (const item of series) {
    const currency = item.metric?.currency?.trim() || "unknown";
    const points = item.values ?? (item.value ? [item.value] : []);
    let bucket = byCurrency.get(currency);
    for (const [ts, raw] of points) {
      const value = parsePoint(raw);
      if (value === null || !Number.isFinite(ts)) continue;
      timestamps.add(ts);
      if (!bucket) {
        bucket = new Map<number, number>();
        byCurrency.set(currency, bucket);
      }
      bucket.set(ts, (bucket.get(ts) ?? 0) + value);
    }
  }

  if (timestamps.size === 0 || byCurrency.size === 0) return null;

  const sortedTs = [...timestamps].sort((a, b) => a - b);
  const categories = sortedTs.map(axisLabelOf);
  const currencies = [...byCurrency.keys()];

  const parts = currencies.map((currency) => {
    const bucket = byCurrency.get(currency)!;
    return sortedTs.map((ts) => (bucket.has(ts) ? bucket.get(ts)! : null));
  });

  const echartsSeries = currencies.map((currency, index) => ({
    name: currency,
    type: "bar" as const,
    stack: "currency",
    connectNulls: false,
    itemStyle: { color: RAMP[index % RAMP.length], borderColor: INK.panel, borderWidth: 1 },
    data: stackData(parts, index),
  }));

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "axis",
      backgroundColor: INK.tooltipBg,
      borderColor: INK.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: INK.tooltipInk, fontSize: 11 },
      extraCssText: TOOLTIP_CSS,
    },
    // The legend keeps its own band above the plot (`grid.top`), and its
    // swatches are dots: nothing on this board keeps a square corner.
    legend: {
      data: currencies,
      icon: "circle",
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 16,
      top: 0,
      left: 0,
      textStyle: { color: INK.axisLabel, fontSize: 11 },
    },
    grid: { left: 48, right: 16, top: 44, bottom: 28 },
    xAxis: {
      type: "category",
      data: categories,
      axisLine: { lineStyle: { color: INK.axisLine } },
      axisTick: { show: false },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5 },
    },
    yAxis: {
      type: "value",
      splitLine: { lineStyle: { color: INK.splitLine, type: "dashed" } },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5 },
    },
    series: echartsSeries,
  };
}
