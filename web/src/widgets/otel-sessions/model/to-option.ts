// Pure ECharts option builder for `widgets/otel-sessions` (R8.5, R7.1, R7.2,
// R11.1, R11.3).
//
// Builds a stacked bar chart grouped by the selected dimension's label value
// (`agent`, `model`, or the catalog's `spanCalls.runtimeLabel` for `runtime`).
// Missing points stay `null` — never `0` — and an empty series list returns
// `null` so `BaseChart` renders `EmptyState` instead of an empty axis.
//
// The axis is the redemption of W-24. The formatter accepts an ISO string, so
// handing it `ts * 1000` (a number) printed thirteen-digit epoch milliseconds
// across the axis. The conversion therefore belongs *here*, on the builder's
// input: `new Date(ts * 1000).toISOString()` is the instant, and `localClock`
// prints its time of day in the reader's own zone («15:26») - the frozen
// `shortTime`, still byte-stable for anyone who needs it, would print the same
// moment in UTC and sit three hours behind a Moscow wall clock.
//
// The ink comes from `shared/ui/chart/ink.ts`, never from a literal in this
// file: one lime per chart, the parts of the stack on the ordered ramp, a
// rounded value end only on the outermost drawn segment, and a dot for the
// legend. A hex pasted here is how a page keeps the palette of the previous
// direction.

import type { SeriesMap } from "@/entities/otel";
import type { PromSeries } from "@/shared/api";
import { t } from "@/shared/i18n";
import { localClock } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";
import { BAR_TOP_RADIUS, chartMotion, INK, rampStep, TOOLTIP_CSS } from "@/shared/ui/chart";

export type SessionDimension = "agent" | "model" | "runtime";

export const SESSION_DIMENSIONS: readonly SessionDimension[] = ["agent", "model", "runtime"];

/**
 * The stable identity of a stack part the producer left unlabelled.
 *
 * The legend word («без метки» / "unlabeled") is a label drawn on top of this
 * key, never the key itself: a translated sentence used as a series name
 * renames the series the moment the reader switches language, which restarts
 * its entry and splits one part into two (`otel-cost` carries the same split
 * for currency).
 */
const MISSING_LABEL = "missing-label";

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
  separated: boolean,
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
        borderWidth: separated ? 1 : 0,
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
    // The key is the label value itself, never its translation: a reader
    // switching language must rename a legend entry, not create a new series.
    const rawName = (s.metric?.[labelKey] ?? "").trim();
    const groupKey = rawName === "" ? MISSING_LABEL : rawName;
    let byTs = groups.get(groupKey);
    if (byTs === undefined) {
      byTs = new Map<number, number>();
      groups.set(groupKey, byTs);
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
  // The reader's own clock: `localClock` parses the bucket's instant and prints
  // its time of day in the browser's zone. The frozen `shortTime` would print
  // the same moment in UTC ("04:26" against a 07:26 wall clock).
  const categories = sortedTs.map((ts) => localClock(new Date(ts * 1000).toISOString()));
  // Sorted by key, so the stack's order does not move when the language does.
  const keys = [...groups.keys()].sort();
  const labels = keys.map((key) => (key === MISSING_LABEL ? t("obs.sessions.unlabeled") : key));

  const parts = keys.map((name) => {
    const byTs = groups.get(name)!;
    return sortedTs.map((ts) => {
      const val = byTs.get(ts);
      return val === undefined ? null : val;
    });
  });

  // A six-hour window at a 90 s step is 240 buckets - about 1.5 px a column in
  // a 450 px panel - and a 1 px panel-coloured border on each side of such a
  // column paints the whole column invisible (measured on the cost chart
  // 2026-11-29, which drew nothing over a window that had money in it). The
  // separator is drawn only when there are two parts to separate; one runtime
  // needs no border.
  const separated = parts.length > 1;

  const series = keys.map((key, index) => ({
    // `id` is the label value (or `MISSING_LABEL`); the legend word is `name`.
    id: key,
    name: labels[index],
    type: "bar" as const,
    stack: "sessions",
    itemStyle: {
      color: rampStep(index),
      borderColor: INK.panel,
      borderWidth: separated ? 1 : 0,
    },
    data: stackData(parts, index, separated),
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
      data: labels,
      icon: "circle",
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 16,
      top: 0,
      left: 0,
      textStyle: { color: INK.axisLabel, fontSize: 11 },
    },
    // `right` holds half of the last axis label, which ECharts centres on the
    // plot's right edge: at 16 px the caption ran into the panel's border
    // (measured at 1440 on «Стоимость»; this axis has the same rule). The label
    // is a clock time now («15:26», ~30 px), so 24 px is the room it needs.
    grid: { left: 44, right: 24, top: 44, bottom: 28 },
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
