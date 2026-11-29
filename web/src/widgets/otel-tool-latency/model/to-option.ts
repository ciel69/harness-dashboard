// Option builder for `otel-tool-latency`: p50/p95/p99 lines plus up to 10 p95
// columns per tool when the catalog knows `toolLabel` (R7.1, R7.2, R8.2).
//
// Missing points stay `null` with `connectNulls: false` so a gap is never
// interpolated or replaced by zero.
//
// The ink is `shared/ui/chart/ink.ts`, never a literal here:
//
//   * the three quantiles are one measurement read at three thresholds, so they
//     are not three colours of equal weight. **p95 is the chart's own number** -
//     it is what the tool split is built on (`toolLatencyByToolQuery`) and what
//     a reader quotes - so it takes the one lime this canvas is allowed. p50 is
//     the calm frame around it (`series2`, the comparison ink at 75 %), and p99
//     is the tail, where pain lives (`warn`);
//   * the per-tool columns are context for those lines, not ten identities:
//     they alternate two muted steps of the ramp rather than inventing a
//     ten-colour palette, which was this file's old shape and the reason the
//     panel read as a different product from the rest of the board;
//   * both line kinds are smoothed with `smoothMonotone: 'x'`: a monotone cubic
//     fit cannot rise above the larger of two neighbours or fall below the
//     smaller, so the curve never claims a spike that a sample did not hold.
//     `smooth: true` is banned for the same reason - it means 0.5 and overshoots.

import type { PromSeries } from "@/shared/api";
import { t } from "@/shared/i18n";
import { shortTime } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";
import {
  BAR_TOP_RADIUS,
  chartMotion,
  INK,
  inkAlpha,
  RAMP,
  TOOLTIP_CSS,
} from "@/shared/ui/chart";

const MAX_TOOL_SERIES = 10;

/**
 * The quantile inks, by role: the comparison frame, the chart's own number, and
 * the tail. One lime per canvas, and it belongs to p95.
 */
const QUANTILE_COLORS: Record<"p50" | "p95" | "p99", string> = {
  p50: INK.series2,
  p95: INK.accent,
  p99: INK.warn,
};

/**
 * The per-tool columns: two muted steps of the ramp, alternating. A tool is
 * context for the quantile lines, so it may not borrow the lime - and ten
 * distinct hues on one panel is a legend nobody can read.
 */
const TOOL_INKS = [RAMP[2], RAMP[3]] as const;

export interface ToolLatencyInput {
  p50: readonly PromSeries[];
  p95: readonly PromSeries[];
  p99: readonly PromSeries[];
  byTool?: readonly PromSeries[] | null;
  toolLabel?: string | null;
}

function parsePoint(raw: unknown): number | null {
  if (raw === null || raw === undefined || raw === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

/**
 * The stable identity of a tool the producer left unnamed.
 *
 * A tool is identified by this key in every language; the legend's word
 * («инструмент не указан» / "tool not stated") is a label drawn on top of it.
 * The translated sentence must never *be* the key: a reader switching language
 * would rename the series, restart its entry and add a second legend entry for
 * the same column (`otel-cost` carries the same split for currency).
 */
const MISSING_TOOL = "missing-tool";

/** The key a tool column is identified by; a missing label is one absence. */
function toolKeyOf(raw: string | undefined): string {
  const value = (raw ?? "").trim();
  if (value === "" || value.toLowerCase() === "unknown") return MISSING_TOOL;
  return value;
}

/**
 * One spelling of a moment on this page: `shortTime` of the UTC ISO string
 * ("2026-11-29 04:26"). `shortTime` reads ISO and escapes everything else, so
 * a number here would print as a number - the epoch-milliseconds axis this
 * page shipped once.
 */
function axisLabelOf(sec: number): string {
  return shortTime(new Date(sec * 1000).toISOString());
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
 * Builds the ECharts option for tool latency:
 * - three line series (`p50`, `p95`, `p99`) with `connectNulls: false`;
 * - when `toolLabel` is non-null and `byTool` carries data, up to 10 bar series
 *   (one per tool, sorted by peak p95 descending).
 *
 * A tool whose every point in the window is zero draws no column and earns no
 * legend entry: the panel is a reading of latency, not a list of names.
 *
 * The columns are **context under the lines** and are drawn as tints
 * (`inkAlpha`, 0.3) for that reason. Measured at 1440 on the live stack
 * 2026-11-29: ten tools over a 6h window are ten series inside a ~1.5 px band,
 * so at full strength they overlap into one opaque wall - the two inks read as
 * a stack that is not there, and the p50/p95/p99 lines the panel is about
 * disappear into it. At a third of the strength the same columns say where the
 * slow tools were and leave the lines on top, which is the `z: 3` the lines
 * already carry.
 *
 * A tool the producer left unnamed is not called `unknown` in the legend -
 * `unknown` is Prometheus's spelling of an absent label value, not a word a
 * reader can use - it is keyed `MISSING_TOOL` and labelled `toolMissing`
 * («инструмент не указан»).
 *
 * Returns `null` when every input series is empty or carries no finite points.
 * `reducedMotion` turns the entry growth off; the caller reads the media query.
 */
export function toToolLatencyOption(
  input: ToolLatencyInput | null | undefined,
  reducedMotion = false,
  toolMissing = "unknown",
): EChartsOption | null {
  if (!input) return null;

  const timestamps = new Set<number>();
  const p50Map = collectSeriesPoints(input.p50 ?? [], timestamps);
  const p95Map = collectSeriesPoints(input.p95 ?? [], timestamps);
  const p99Map = collectSeriesPoints(input.p99 ?? [], timestamps);

  const toolLabel = input.toolLabel ?? null;
  const byToolMaps = new Map<string, Map<number, number>>();

  if (toolLabel !== null && Array.isArray(input.byTool)) {
    for (const item of input.byTool) {
      const toolName = toolKeyOf(item.metric?.[toolLabel]);
      const rawPoints = item.values ?? (item.value ? [item.value] : []);
      let bucket = byToolMaps.get(toolName);
      for (const [ts, raw] of rawPoints) {
        const value = parsePoint(raw);
        if (value === null || !Number.isFinite(ts)) continue;
        if (!bucket) {
          bucket = new Map<number, number>();
          byToolMaps.set(toolName, bucket);
        }
        bucket.set(ts, value);
      }
    }
  }

  // A tool that moved nothing in this window is not a column: its name would
  // sit in the legend over a bar the reader cannot see.
  for (const [tool, map] of byToolMaps) {
    if ([...map.values()].every((value) => value === 0)) byToolMaps.delete(tool);
  }
  for (const map of byToolMaps.values()) {
    for (const ts of map.keys()) timestamps.add(ts);
  }

  const hasQuantiles = p50Map.size > 0 || p95Map.size > 0 || p99Map.size > 0;
  const hasTools = byToolMaps.size > 0;
  if (timestamps.size === 0 || (!hasQuantiles && !hasTools)) return null;

  const sortedTs = [...timestamps].sort((a, b) => a - b);
  const categories = sortedTs.map(axisLabelOf);

  const quantiles: Array<{ key: "p50" | "p95" | "p99"; label: string; map: Map<number, number> }> = [
    { key: "p50", label: t("obs.toolLatency.p50"), map: p50Map },
    { key: "p95", label: t("obs.toolLatency.p95"), map: p95Map },
    { key: "p99", label: t("obs.toolLatency.p99"), map: p99Map },
  ];

  const lineSeries = quantiles.map(({ key, label, map }) => ({
    name: label,
    type: "line" as const,
    connectNulls: false,
    showSymbol: false,
    symbol: "circle",
    smooth: 0.35,
    smoothMonotone: "x" as const,
    // Above the tool columns: they are the context this chart is read against,
    // and a column drawn on top of a quantile hides the very line a reader came
    // for (measured at 1440: ten tool columns buried p50 and p95).
    z: 3,
    itemStyle: { color: QUANTILE_COLORS[key] },
    lineStyle: {
      width: key === "p95" ? 2 : 1.5,
      color: QUANTILE_COLORS[key],
      cap: "round" as const,
      join: "round" as const,
    },
    data: sortedTs.map((ts) => (map.has(ts) ? map.get(ts)! : null)),
  }));

  const rankedTools = [...byToolMaps.entries()]
    .map(([tool, map]) => {
      let peak = -Infinity;
      for (const v of map.values()) {
        if (v > peak) peak = v;
      }
      return { tool, map, peak };
    })
    .sort((a, b) => b.peak - a.peak)
    .slice(0, MAX_TOOL_SERIES);

  const barSeries = rankedTools.map(({ tool, map }, index) => ({
    // `id` is the tool's stable key; the legend reads the translated template,
    // so a language switch renames the entry without creating a new series.
    id: tool,
    name: t("obs.toolLatency.toolSeries", {
      tool: tool === MISSING_TOOL ? toolMissing : tool,
    }),
    type: "bar" as const,
    connectNulls: false,
    barMaxWidth: 14,
    // Under the quantile lines - see the `z: 3` on `lineSeries`.
    z: 1,
    // No panel-coloured border, for the reason the cost chart's rule states: a
    // 240-bucket band is ~1.5 px per column and eleven tool series side by side
    // give each one a fraction of that, so a 1 px border in the panel's own
    // colour is the whole column - invisible bars over a real measurement
    // (measured on the cost chart 2026-11-29). These columns are not a stack,
    // so there is no part boundary for a separator to mark.
    //
    // The ink is a tint, not the solid step: at full strength ten overlapping
    // columns read as one opaque wall over the lines (measured 2026-11-29).
    itemStyle: {
      color: inkAlpha(TOOL_INKS[index % TOOL_INKS.length], 0.3),      borderWidth: 0,
      borderRadius: BAR_TOP_RADIUS,
    },
    data: sortedTs.map((ts) => (map.has(ts) ? map.get(ts)! : null)),
  }));

  const allSeries = [...lineSeries, ...barSeries];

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
    // The legend has its band above the plot: with four to thirteen entries it
    // wraps, and a wrapped legend drawn over the canvas would land on the axis.
    legend: {
      data: allSeries.map((s) => s.name),
      type: "scroll",
      icon: "circle",
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 14,
      top: 0,
      left: 0,
      textStyle: { color: INK.axisLabel, fontSize: 11 },
    },
    // `right` holds half of the last axis label, which ECharts centres on the
    // plot's right edge - at 16 px the caption was cut by the panel's border
    // (measured at 1440 on «Стоимость», the same axis rule here).
    grid: { left: 52, right: 52, top: 44, bottom: 28 },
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
    series: allSeries,
  };
}
