// One line, from a Prometheus range matrix, in the panel's ink.
//
// Two panels on «Наблюдаемость» carry a figure *and* a shape: «Сессии» prints
// how many sessions started over the window, and under it draws how many are
// alive at every instant; «Ретраи» prints the window's count and under it draws
// the cumulative counter. Both shapes are the same drawing, so the option lives
// here once instead of twice in two widgets - `shared` has no slices, and a
// widget may reach `shared/ui/chart` (R2.3/R2.4).
//
// The rules are the board's, not this file's taste:
//
//   * **one accent line, no fill** - the shape is the panel's subject and there
//     is no second series, so no legend and no area under the curve;
//   * **x labels are the reader's clock** (`localClock`), never the ISO prefix
//     of the wire value: the header badge and every axis on this page print the
//     same moment, and a UTC axis beside a local badge showed two clocks three
//     hours apart on one screen;
//   * **`grid.top` is small** - with no legend band above the plot, 44 px of
//     reserved space would be a hole;
//   * **no smoothing.** The points are samples; a curve through them would
//     invent values between two scrapes.
//
// A matrix with no finite point returns `null`, so the caller renders its own
// sentence instead of an empty axis.

import type { PromSeries } from "@/shared/api";
import { compactNum, localClock } from "@/shared/lib";

import type { EChartsOption } from "./echarts-setup";
import { chartMotion, INK, TOOLTIP_CSS } from "./ink";

export interface SingleLineOptions {
  /** Turn the entry growth off; the caller reads the media query. */
  reducedMotion?: boolean;
  /** What the tooltip calls the series. */
  name?: string;
  /** The y-axis spelling; compact numbers by default (`10,68 млн`). */
  format?: (value: number) => string;
}

/**
 * The top of a count axis: a little air above the data, on a round number.
 *
 * A line that lands exactly on the axis's maximum (the flat retry counter at 8)
 * is drawn along the plot's top edge and reads as clipped; 5 % of air fixes
 * that. The ceiling is then snapped to the 1 / 2 / 5 ladder, so the top gridline
 * is a number a reader recognises (`100`, `10`) rather than `91` - the axis is
 * secondary, and an odd ceiling draws the eye to it.
 */
export function ceilingOf(max: number): number {
  const padded = max > 0 ? max * 1.05 : 1;
  const magnitude = 10 ** Math.floor(Math.log10(padded));
  const normalised = padded / magnitude;
  const step = normalised <= 1 ? 1 : normalised <= 2 ? 2 : normalised <= 5 ? 5 : 10;
  return step * magnitude;
}

/**
 * A range matrix as one accent line, or `null` when there is nothing to draw.
 *
 * Every series is folded into one by timestamp: these two panels ask for a
 * single scalar per instant (`count(...)`, `sum(...)`), and folding keeps the
 * option honest if a caller ever hands over more than one.
 */
export function toSingleLineOption(
  series: readonly PromSeries[] | null | undefined,
  options: SingleLineOptions = {},
): EChartsOption | null {
  const byTs = new Map<number, number>();
  for (const item of series ?? []) {
    for (const [ts, raw] of item.values ?? []) {
      if (!Number.isFinite(ts) || raw === "" || raw === null || raw === undefined) continue;
      const value = Number(raw);
      if (!Number.isFinite(value)) continue;
      byTs.set(ts, (byTs.get(ts) ?? 0) + value);
    }
  }
  if (byTs.size === 0) return null;

  const sortedTs = [...byTs.keys()].sort((left, right) => left - right);
  const categories = sortedTs.map((ts) => localClock(new Date(ts * 1000).toISOString()));
  const values = sortedTs.map((ts) => byTs.get(ts)!);
  const format = options.format ?? compactNum;

  return {
    ...chartMotion(options.reducedMotion === true),
    tooltip: {
      trigger: "axis",
      backgroundColor: INK.tooltipBg,
      borderColor: INK.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: INK.tooltipInk, fontSize: 11 },
      extraCssText: TOOLTIP_CSS,
    },
    // No legend: one line is the whole canvas, and a legend naming it would
    // repeat the caption that already sits under the plot.
    grid: { left: 44, right: 24, top: 8, bottom: 24 },
    xAxis: {
      type: "category",
      data: categories,
      axisLine: { lineStyle: { color: INK.axisLine } },
      axisTick: { show: false },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5 },
    },
    yAxis: {
      type: "value",
      // A count axis starts at zero: on 51 → 84 a "nice" 20..100 window would
      // exaggerate the slope by a fifth, and this line is read as a shape, not
      // as a zoom. `ceilingOf` keeps the top round and off the data.
      min: 0,
      max: (value: { max: number }) => ceilingOf(value.max),
      splitLine: { lineStyle: { color: INK.splitLine, type: "dashed" } },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5, formatter: (value: number) => format(value) },
    },
    series: [
      {
        name: options.name ?? "",
        type: "line",
        connectNulls: false,
        showSymbol: false,
        smooth: false,
        itemStyle: { color: INK.accent },
        lineStyle: { color: INK.accent, width: 2, cap: "round", join: "round" },
        data: values,
      },
    ],
  };
}
