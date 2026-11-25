// Pure ECharts option builder for `widgets/otel-sessions` (R8.5, R7.1, R7.2).
//
// Builds a stacked bar chart grouped by the selected dimension's label value
// (`agent`, `model`, or the catalog's `spanCalls.runtimeLabel` for `runtime`).
// Missing points stay `null` — never `0` — and an empty series list returns
// `null` so `BaseChart` renders `EmptyState` instead of an empty axis.

import type { SeriesMap } from "@/entities/otel";
import type { PromSeries } from "@/shared/api";
import { t } from "@/shared/i18n";
import { shortTime } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";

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
 * Converts a Prometheus range matrix into a stacked bar EChartsOption.
 * Returns `null` when there are no finite points.
 */
export function toSessionsOption(
  seriesList: PromSeries[] | null,
  labelKey: string,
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
      timestamps.add(ts);
      byTs.set(ts, (byTs.get(ts) ?? 0) + num);
    }
  }

  if (timestamps.size === 0 || groups.size === 0) return null;

  const sortedTs = [...timestamps].sort((a, b) => a - b);
  const categories = sortedTs.map((ts) => shortTime(ts * 1000));
  const names = [...groups.keys()].sort();

  const series = names.map((name) => {
    const byTs = groups.get(name)!;
    return {
      name,
      type: "bar" as const,
      stack: "sessions",
      data: sortedTs.map((ts) => {
        const val = byTs.get(ts);
        return val === undefined ? null : val;
      }),
    };
  });

  return {
    tooltip: { trigger: "axis" },
    legend: { data: names },
    grid: { left: 44, right: 16, top: 28, bottom: 28 },
    xAxis: { type: "category", data: categories },
    yAxis: { type: "value" },
    series,
  };
}
