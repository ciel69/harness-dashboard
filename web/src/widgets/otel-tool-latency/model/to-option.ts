// Option builder for `otel-tool-latency`: the panel's time surface, and
// nothing else on its canvas.
//
// Three lines - p50, p95, p99 - over the tool-duration histogram. The per-tool
// columns this file used to draw are gone, and they are not coming back: ten
// tool series at a 240-bucket step gave each column a fraction of a pixel, so
// the panel was an opaque wall in which neither the trend nor the slow tool
// could be read (measured 2026-11-29). The ranking is its own surface beside
// this one (`model/to-ranking.ts`), where a bar has room to be a bar.
//
// Missing points stay `null` with `connectNulls: false` so a gap is never
// interpolated or replaced by zero.
//
// The ink is `shared/ui/chart/ink.ts`, never a literal here:
//
//   * the three quantiles are one measurement read at three thresholds, so they
//     are not three colours of equal weight. **p95 is the chart's own number** -
//     it is what a reader quotes and what the ranking beside it is built on -
//     so it takes the one lime this canvas is allowed and the 2 px line;
//   * p50 *is* the median, and the `gray` role of the ink system is exactly the
//     reference the other two are read against, so it takes `INK.gray`;
//   * p99 is the tail, where pain lives (`warn`).
//
// No area fill: three fills under three lines read as one muddy shape, and the
// panel is a reading of lines, not of volume.
//
// The lines are smoothed with `smoothMonotone: 'x'`: a monotone cubic fit cannot
// rise above the larger of two neighbours or fall below the smaller, so the
// curve never claims a spike a sample did not hold. `smooth: true` is banned for
// the same reason - it means 0.5 and overshoots.

import type { PromSeries } from "@/shared/api";
import { t } from "@/shared/i18n";
import { int, localClock } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";
import { chartMotion, INK, TOOLTIP_CSS } from "@/shared/ui/chart";

/**
 * The quantile inks, by role: the median as the neutral frame, the chart's own
 * number, and the tail. One lime per canvas, and it belongs to p95.
 */
const QUANTILE_COLORS: Record<"p50" | "p95" | "p99", string> = {
  p50: INK.gray,
  p95: INK.accent,
  p99: INK.warn,
};

export interface ToolLatencyInput {
  p50: readonly PromSeries[];
  p95: readonly PromSeries[];
  p99: readonly PromSeries[];
}

function parsePoint(raw: unknown): number | null {
  if (raw === null || raw === undefined || raw === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

/**
 * One spelling of a moment on this page: `localClock`, the time of day in the
 * reader's own zone ("15:26"). The instant comes from the bucket's epoch
 * seconds, so the axis is compared with the reader's clock, not with UTC on the
 * wire; `shortTime` stays frozen for anything that must not move.
 */
function axisLabelOf(sec: number): string {
  return localClock(new Date(sec * 1000).toISOString());
}

function collectSeriesPoints(
  seriesList: readonly PromSeries[],
  timestamps: Set<number>,
): Map<number, number> {
  const pointsMap = new Map<number, number>();
  for (const item of seriesList) {
    const rawPoints = item.values ?? (item.value ? [item.value] : []);
    for (const [ts, raw] of rawPoints) {
      const value = parsePoint(raw);
      if (value === null || !Number.isFinite(ts)) continue;
      timestamps.add(ts);
      pointsMap.set(ts, value);
    }
  }
  return pointsMap;
}

/**
 * Builds the ECharts option for the latency trend: exactly three line series
 * (`p50`, `p95`, `p99`), each with `connectNulls: false`.
 *
 * Returns `null` when every input series is empty or carries no finite points,
 * so `BaseChart` renders the shared empty state instead of a bare axis.
 * `reducedMotion` turns the entry growth off; the caller reads the media query.
 * `unit` is the millisecond suffix the axis prints after each tick - the number
 * alone would not say what it measures.
 */
export function toToolLatencyOption(
  input: ToolLatencyInput | null | undefined,
  reducedMotion = false,
  unit = t("obs.toolLatency.unit"),
): EChartsOption | null {
  if (!input) return null;

  const timestamps = new Set<number>();
  const p50Map = collectSeriesPoints(input.p50 ?? [], timestamps);
  const p95Map = collectSeriesPoints(input.p95 ?? [], timestamps);
  const p99Map = collectSeriesPoints(input.p99 ?? [], timestamps);

  if (timestamps.size === 0) return null;

  const sortedTs = [...timestamps].sort((a, b) => a - b);
  const categories = sortedTs.map(axisLabelOf);

  const quantiles: Array<{ key: "p50" | "p95" | "p99"; label: string; map: Map<number, number> }> =
    [
      { key: "p50", label: t("obs.toolLatency.p50"), map: p50Map },
      { key: "p95", label: t("obs.toolLatency.p95"), map: p95Map },
      { key: "p99", label: t("obs.toolLatency.p99"), map: p99Map },
    ];

  const series = quantiles.map(({ key, label, map }) => ({
    name: label,
    type: "line" as const,
    connectNulls: false,
    showSymbol: false,
    symbol: "circle",
    smooth: 0.35,
    smoothMonotone: "x" as const,
    itemStyle: { color: QUANTILE_COLORS[key] },
    lineStyle: {
      width: key === "p95" ? 2 : 1.5,
      color: QUANTILE_COLORS[key],
      cap: "round" as const,
      join: "round" as const,
    },
    data: sortedTs.map((ts) => (map.has(ts) ? map.get(ts)! : null)),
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
    // Three entries, and they are always three: a plain legend, not the scrolling
    // one thirteen tool names needed. Nothing on this panel is a pager.
    legend: {
      data: series.map((s) => s.name),
      icon: "circle",
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 14,
      top: 0,
      left: 0,
      textStyle: { color: INK.axisLabel, fontSize: 11 },
    },
    // `left` holds a whole tick with its unit ("1 000 мс"); `right` holds half of
    // the last axis label, which ECharts centres on the plot's right edge - at
    // 16 px the caption was cut by the panel's border (measured at 1440 on
    // «Стоимость», the same axis rule here). The label is a clock time now
    // («15:26», ~30 px), so the room it needs is 24 px, not 52.
    grid: { left: 58, right: 24, top: 44, bottom: 28 },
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
      axisLabel: {
        color: INK.axisLabel,
        fontSize: 10.5,
        // Grouped the way every other number on the board is (`int`), so the
        // axis and the ranking beside it spell 1 318 the same way.
        formatter: (value: number) => `${int(value)} ${unit}`,
      },
    },
    series,
  };
}
