// Pure ECharts option builder for `widgets/otel-sessions` (R8.5, R7.1, R7.2,
// R11.1, R11.3).
//
// Builds a stacked bar chart grouped by the selected dimension's label value
// (`agent`, `model`, or the catalog's `spanCalls.runtimeLabel` for `runtime`).
// Missing points stay `null` — never `0` — and an empty series list returns
// `null` so `BaseChart` renders `EmptyState` instead of an empty axis.
//
// The axis is the redemption of W-24. `shortTime` accepts an ISO string and
// escapes everything else verbatim, so handing it `ts * 1000` (a number) printed
// thirteen-digit epoch milliseconds across the axis. The conversion therefore
// belongs *here*, on the builder's input: `new Date(ts * 1000).toISOString()` is
// UTC by definition, so the label is the same string on a machine in Tokyo as on
// one in UTC, and `shortTime` itself stays frozen by `redesign-format`.
//
// The ink comes from `shared/ui/chart/ink.ts`, never from a literal in this
// file: one lime per chart, the parts of the stack on the ordered ramp, a
// rounded value end only on the outermost drawn segment, and a dot for the
// legend. A hex pasted here is how a page keeps the palette of the previous
// direction.

import type { SeriesMap } from "@/entities/otel";
import type { PromSeries } from "@/shared/api";
import { t } from "@/shared/i18n";
import { shortTime } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";
import { BAR_TOP_RADIUS, chartMotion, INK, rampStep, TOOLTIP_CSS } from "@/shared/ui/chart";

export type SessionDimension = "agent" | "model" | "runtime";

export const SESSION_DIMENSIONS: readonly SessionDimension[] = ["agent", "model", "runtime"];

/**
 * The label name on the returned `PromSeries.metric` for a given dimension,
 * or `null` when the catalog does not carry that label.
 */
export function dimensionLabel(map: SeriesMap, dim: SessionDimension): string | null {
  if (dim === "runtime") {
    return map.series?.spanCalls?.runtimeLabel ?? null;
  }
  const labels = map.series?.sessionCount?.labels ?? [];
  return labels.includes(dim) ? dim : null;
}

/**
 * Whether a dimension has a measured label in the catalog and can be queried.
 */
export function isDimensionEnabled(map: SeriesMap, dim: SessionDimension): boolean {
  return dimensionLabel(map, dim) !== null;
}

/**
 * One bucket of a stack part, with its value end rounded only where this part
 * is the outermost drawn segment.
 *
 * ECharts takes a radius per data item. Rounding every segment would read as a
 * chain of pills, and the panel-coloured 1 px border already separates two
 * neighbouring parts, so only the top of the whole column takes the radius.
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
        color: rampStep(index),
        borderColor: INK.panel,
        borderWidth: 1,
        borderRadius: BAR_TOP_RADIUS,
      },
    };
  });
}

/**
 * Converts a Prometheus range matrix into a stacked bar EChartsOption.
 * Returns `null` when there are no finite points.
 *
 * `reducedMotion` turns the entry growth off; the caller reads the media query.
 */
export function toSessionsOption(
  seriesList: PromSeries[] | null,
  labelKey: string,
  reducedMotion = false,
): EChartsOption | null {
  if (seriesList === null || seriesList.length === 0) return null;

  const timestamps = new Set<number>();
  const groups = new Map<string, Map<number, number>>();

  for (const s of seriesList) {
    const groupName = s.metric?.[labelKey] || t("obs.sessions.unlabeled");
    let byTs = groups.get(groupName);
    if (byTs === undefined) {
      byTs = new Map<number, number>();
      groups.set(groupName, byTs);
    }
    for (const [ts, raw] of s.values ?? []) {
      const num = Number(raw);
      if (!Number.isFinite(num)) continue;
      byTs.set(ts, (byTs.get(ts) ?? 0) + num);
    }
  }

  // A group that moved nothing in this window draws no segment: keeping it
  // would put a name in the legend over a stack the reader cannot see.
  for (const [name, byTs] of groups) {
    if ([...byTs.values()].every((value) => value === 0)) groups.delete(name);
  }
  for (const byTs of groups.values()) {
    for (const ts of byTs.keys()) timestamps.add(ts);
  }

  if (timestamps.size === 0 || groups.size === 0) return null;

  const sortedTs = [...timestamps].sort((a, b) => a - b);
  // UTC, on the builder's input: `shortTime` reads an ISO string and is frozen;
  // the number it used to receive is what the axis printed verbatim.
  const categories = sortedTs.map((ts) => shortTime(new Date(ts * 1000).toISOString()));
  const names = [...groups.keys()].sort();

  const parts = names.map((name) => {
    const byTs = groups.get(name)!;
    return sortedTs.map((ts) => {
      const val = byTs.get(ts);
      return val === undefined ? null : val;
    });
  });

  const series = names.map((name, index) => ({
    name,
    type: "bar" as const,
    stack: "sessions",
    itemStyle: { color: rampStep(index), borderColor: INK.panel, borderWidth: 1 },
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
    // The legend keeps its band above the plot, and `grid.top` is what gives it
    // that band: at 28 the labels sat on the axis captions of a short window
    // (W-24's second defect), at 44 they have a row of their own whatever the
    // window holds. The swatches are dots - nothing on this board is square.
    legend: {
      data: names,
      icon: "circle",
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 16,
      top: 0,
      left: 0,
      textStyle: { color: INK.axisLabel, fontSize: 11 },
    },
    grid: { left: 44, right: 16, top: 44, bottom: 28 },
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
    series,
  };
}
