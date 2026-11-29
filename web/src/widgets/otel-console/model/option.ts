// A range answer, drawn: one line per series, in the panel's own ink.
//
// Two rules differ from the curated panels on purpose, and both are console
// rules rather than chart rules:
//
//   * **no smoothing.** `otel-retries` and `otel-cost` draw a monotone curve
//     because their subjects are rates of a counter and a curve reads better
//     than a staircase. Here the reader is checking data they asked for, so the
//     line joins the samples and invents nothing between them;
//   * **no "all zeros is empty" rule.** Every curated view treats a window of
//     zeros as "nothing happened" (`useRangeQuery.isRangeEmpty`) because its
//     builders ask for events over a window. A console answer of zeros is an
//     answer - `sum(up) * 0` is a measurement - so a flat zero line is drawn,
//     not replaced by a sentence. Only an empty `result` is empty here.
//
// Colours come from the shared ramp by series index (`rampStep`), which keeps
// its order and ends in the neutral rather than wrapping into a second lime.

import type { PromSeries } from "@/shared/api";
import { compactNum, shortTime } from "@/shared/lib";
import { INK, chartMotion, rampStep, TOOLTIP_CSS, type EChartsOption } from "@/shared/ui/chart";

import { labelTextOf } from "./rows";

/** What a series is called in the legend and the tooltip. */
export function seriesNameOf(
  metric: Record<string, string> | undefined,
  index: number,
  unnamed: string,
  short = false,
): string {
  if (short && metric !== undefined) {
    const only = producerKeys(metric);
    if (only.length === 1) return metric[only[0]!];
  }
  const text = labelTextOf(metric);
  return text === "" ? `${unnamed} ${index + 1}` : text;
}

/** The label keys a producer chose: `__name__` is the series' name, not a facet. */
function producerKeys(metric: Record<string, string>): string[] {
  return Object.keys(metric)
    .filter((key) => key !== "__name__")
    .sort();
}

/**
 * True when every series is named by the same single label - the shape
 * `sum by (agent) (…)` answers.
 *
 * Then the legend prints the *value* (`conductor`) instead of the pair
 * (`agent="conductor"`): eight pairs are ~110 px each, and on a 390 px plot
 * ECharts pages the legend six times to show them, which is a legend nobody
 * reads. Two or more keys keep the full spelling, because a value alone would
 * no longer identify the series. The table keeps the full label set either way.
 */
function singleLabel(list: readonly PromSeries[]): boolean {
  const keys = producerKeys(list[0]?.metric ?? {});
  if (keys.length !== 1) return false;
  return list.every((item) => {
    const own = producerKeys(item.metric ?? {});
    return own.length === 1 && own[0] === keys[0];
  });
}

/**
 * Turns a matrix answer into a line option, or `null` when there is no finite
 * point to draw at all.
 *
 * The x axis is the union of the series' timestamps, so a series that starts
 * mid-window starts mid-window: `connectNulls: false` keeps that gap visible
 * instead of drawing a line back to the beginning.
 */
export function toConsoleOption(
  series: readonly PromSeries[] | null | undefined,
  reducedMotion = false,
  unnamed = "",
): EChartsOption | null {
  const list = (series ?? []).filter((item) => (item.values ?? []).length > 0);
  if (list.length === 0) return null;

  const stamps = new Set<number>();
  for (const item of list) {
    for (const [ts] of item.values ?? []) {
      if (Number.isFinite(ts)) stamps.add(ts);
    }
  }
  if (stamps.size === 0) return null;

  const sorted = [...stamps].sort((left, right) => left - right);
  const index = new Map(sorted.map((ts, position) => [ts, position]));
  const categories = sorted.map((ts) => shortTime(new Date(ts * 1000).toISOString()));
  const short = singleLabel(list);

  const drawn = list
    .map((item, position) => {
      const points: (number | null)[] = sorted.map(() => null);
      for (const [ts, raw] of item.values ?? []) {
        const position2 = index.get(ts);
        const value = Number(raw);
        if (position2 === undefined || !Number.isFinite(value)) continue;
        points[position2] = value;
      }
      return { name: seriesNameOf(item.metric, position, unnamed, short), points };
    })
    // A series whose every sample was unreadable draws nothing and earns no
    // legend entry: a name over an empty line is a promise the chart breaks.
    .filter((item) => item.points.some((point) => point !== null));

  if (drawn.length === 0) return null;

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
    // The legend keeps its own band above the plot and scrolls once a query
    // selects more series than fit: a console answer can be any width.
    legend: {
      type: "scroll",
      data: drawn.map((item) => item.name),
      icon: "circle",
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 16,
      top: 0,
      left: 0,
      textStyle: { color: INK.axisLabel, fontSize: 11 },
    },
    // `left` is the room a compact tick needs (`10,68 млн` at 10.5 px) and
    // `right` the half of the last caption that hangs past the plot's edge -
    // the same measured pair the cost panel uses.
    grid: { left: 64, right: 52, top: 44, bottom: 28 },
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
      // A console answers with counters as often as with rates, so the ticks
      // carry millions: `10,68 млн` is a label, `10679861` is a wall of digits
      // that pushes the plot to the right.
      axisLabel: {
        color: INK.axisLabel,
        fontSize: 10.5,
        formatter: (value: number) => compactNum(value),
      },
    },
    series: drawn.map((item, position) => ({
      id: item.name,
      name: item.name,
      type: "line" as const,
      connectNulls: false,
      showSymbol: false,
      smooth: false,
      itemStyle: { color: rampStep(position) },
      lineStyle: { color: rampStep(position), width: 2, cap: "round", join: "round" },
      data: item.points,
    })),
  };
}
