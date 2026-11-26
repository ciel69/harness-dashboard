// Option builder for `otel-cost`: stacked columns by `currency`, no total series,
// and `null` for missing points so gaps never pretend to be zero money (R7.1,
// R7.2, R7.4, R8.1).

import type { PromSeries } from "@/shared/api";
import type { EChartsOption } from "@/shared/ui/chart";

// The page tokens from `/styles.css`, spelled as hex because an ECharts series
// color is drawn by the chart, not styled by the page's CSS variables:
// accent, pos, warn, overhead, teal, neg - so a currency keeps the palette the
// surrounding dashboard already speaks.
const PALETTE = ["#4db3ff", "#5fd38d", "#f5a524", "#9b87f5", "#3cc4b5", "#ff7b7b"];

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

/**
 * Turns a Prometheus matrix answer into an ECharts stacked bar option with one
 * series per distinct `currency` value and no summed total series.
 *
 * Returns `null` when there are no series or no finite points, so the caller
 * falls through to the empty state block instead of drawing a zero axis.
 */
export function toCostOption(series: readonly PromSeries[] | null | undefined): EChartsOption | null {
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
  const categories = sortedTs.map(formatAxisTime);
  const currencies = [...byCurrency.keys()];

  const echartsSeries = currencies.map((currency, index) => {
    const bucket = byCurrency.get(currency)!;
    const data: (number | null)[] = sortedTs.map((ts) =>
      bucket.has(ts) ? bucket.get(ts)! : null,
    );
    return {
      name: currency,
      type: "bar" as const,
      stack: "currency",
      connectNulls: false,
      itemStyle: { color: PALETTE[index % PALETTE.length] },
      data,
    };
  });

  return {
    tooltip: { trigger: "axis" },
    legend: { data: currencies, textStyle: { color: "#93a4b8" } },
    grid: { left: 48, right: 16, top: 32, bottom: 28 },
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
    series: echartsSeries,
  };
}
