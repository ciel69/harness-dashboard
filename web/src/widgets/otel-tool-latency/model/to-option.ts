// Option builder for `otel-tool-latency`: p50/p95/p99 lines plus up to 10 p95
// columns per tool when the catalog knows `toolLabel` (R7.1, R7.2, R8.2).
//
// Missing points stay `null` with `connectNulls: false` so a gap is never
// interpolated or replaced by zero.

import type { PromSeries } from "@/shared/api";
import { t } from "@/shared/i18n";
import type { EChartsOption } from "@/shared/ui/chart";

const MAX_TOOL_SERIES = 10;

// The page tokens from `/styles.css`, as hex (a chart draws its own colors):
// pos for the median, accent for p95, warn for p99 - severity reads left to
// right, green to amber.
const QUANTILE_COLORS: Record<"p50" | "p95" | "p99", string> = {
  p50: "#5fd38d",
  p95: "#4db3ff",
  p99: "#f5a524",
};

// Overhead and teal first (the tokens the page already names), then tonal
// steps of the same world: ten tools need ten distinguishable columns.
const TOOL_PALETTE = [
  "#9b87f5",
  "#3cc4b5",
  "#ff7b7b",
  "#63a4ff",
  "#e0a96d",
  "#7bd389",
  "#c792ea",
  "#89ddff",
  "#ffcb6b",
  "#f78c6c",
];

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

function formatAxisTime(sec: number): string {
  const date = new Date(sec * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())} ${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}`;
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
 * Returns `null` when every input series is empty or carries no finite points.
 */
export function toToolLatencyOption(input: ToolLatencyInput | null | undefined): EChartsOption | null {
  if (!input) return null;

  const timestamps = new Set<number>();
  const p50Map = collectSeriesPoints(input.p50 ?? [], timestamps);
  const p95Map = collectSeriesPoints(input.p95 ?? [], timestamps);
  const p99Map = collectSeriesPoints(input.p99 ?? [], timestamps);

  const toolLabel = input.toolLabel ?? null;
  const byToolMaps = new Map<string, Map<number, number>>();

  if (toolLabel !== null && Array.isArray(input.byTool)) {
    for (const item of input.byTool) {
      const toolName = item.metric?.[toolLabel]?.trim() || "unknown";
      const rawPoints = item.values ?? (item.value ? [item.value] : []);
      let bucket = byToolMaps.get(toolName);
      for (const [ts, raw] of rawPoints) {
        const value = parsePoint(raw);
        if (value === null || !Number.isFinite(ts)) continue;
        timestamps.add(ts);
        if (!bucket) {
          bucket = new Map<number, number>();
          byToolMaps.set(toolName, bucket);
        }
        bucket.set(ts, value);
      }
    }
  }

  const hasQuantiles = p50Map.size > 0 || p95Map.size > 0 || p99Map.size > 0;
  const hasTools = byToolMaps.size > 0;
  if (timestamps.size === 0 || (!hasQuantiles && !hasTools)) return null;

  const sortedTs = [...timestamps].sort((a, b) => a - b);
  const categories = sortedTs.map(formatAxisTime);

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
    itemStyle: { color: QUANTILE_COLORS[key] },
    lineStyle: { width: 2, color: QUANTILE_COLORS[key] },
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
    name: t("obs.toolLatency.toolSeries", { tool }),
    type: "bar" as const,
    connectNulls: false,
    itemStyle: { color: TOOL_PALETTE[index % TOOL_PALETTE.length] },
    data: sortedTs.map((ts) => (map.has(ts) ? map.get(ts)! : null)),
  }));

  const allSeries = [...lineSeries, ...barSeries];

  return {
    tooltip: { trigger: "axis" },
    legend: {
      data: allSeries.map((s) => s.name),
      textStyle: { color: "#93a4b8" },
    },
    grid: { left: 52, right: 16, top: 32, bottom: 28 },
    xAxis: {
      type: "category",
      data: categories,
      axisLine: { lineStyle: { color: "#31445a" } },
      axisLabel: { color: "#93a4b8" },
    },
    yAxis: {
      type: "value",
      splitLine: { lineStyle: { color: "#223142", type: "dashed" } },
      axisLabel: { color: "#93a4b8" },
    },
    series: allSeries,
  };
}
