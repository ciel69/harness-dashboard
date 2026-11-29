// Option builder for the "merged vs fix rounds" chart (frontend-vue item 19):
// the ledger's own buckets (`summary.weeks` / `summary.days`), two bars per
// bucket - what was merged and what came back - trimmed of the empty
// neighbours the legacy chart trimmed, so a young ledger is not one bar in a
// field of nothing.
//
// The trim and the caption's window note are the legacy `visibleBuckets()`
// rules, kept digit for digit; the chart itself is ECharts, so the buckets
// are categories and the two measures are side-by-side columns.

import type { EChartsOption } from "@/shared/ui/chart";

import { chartMotion } from "./spend";

/** The chart's drawing colors, as hex from the page tokens. */
const MERGED_COLOR = "#4db3ff"; // var(--accent)
const FIX_COLOR = "#f5a524"; // var(--warn)
const AXIS_COLOR = "#93a4b8"; // var(--muted)
const GRID_COLOR = "#223142"; // var(--line)
const LINE_COLOR = "#31445a"; // var(--line-2)

/** One bucket of `summary.weeks` / `summary.days`. */
export interface FixBucket {
  key: string;
  start: string;
  end: string | null;
  merged: number | null;
  fix: number | null;
  total: number | null;
}

/** The grain the chart is opened on; the weekly view is the default, as legacy. */
export type FixGrain = "week" | "day";

/** The sentences the option prints, resolved by the component. */
export interface MergedFixTexts {
  mergedLegend: string;
  fixLegend: string;
}

/**
 * `summary.weeks` or `summary.days` as buckets, in the payload's own order.
 * A block that is not an array of objects reads as no buckets (Requirement
 * 4.5) - the chart falls through to its empty sentence.
 */
export function bucketsOf(summary: unknown, grain: FixGrain): FixBucket[] {
  if (summary === null || typeof summary !== "object") return [];
  const block = summary as Record<string, unknown>;
  const raw = Array.isArray(block[grain === "week" ? "weeks" : "days"]) ? block[grain === "week" ? "weeks" : "days"] : null;
  if (raw === null) return [];
  return (raw as unknown[])
    .filter((entry): entry is Record<string, unknown> => !!entry && typeof entry === "object")
    .map((entry) => ({
      key: String(entry["key"] ?? ""),
      start: typeof entry["start"] === "string" ? entry["start"] : "",
      end: typeof entry["end"] === "string" ? entry["end"] : null,
      merged: entry["merged"] === undefined ? null : Number(entry["merged"]),
      fix: entry["fix"] === undefined ? null : Number(entry["fix"]),
      total: entry["total"] === undefined ? null : Number(entry["total"]),
    }))
    .filter((bucket) => bucket.key !== "");
}

/**
 * The legacy trim: leading and trailing buckets with nothing in them are cut,
 * one empty neighbour kept on each side for context. The result also says
 * whether anything was cut, because the caption states it.
 */
export function trimBuckets(
  buckets: readonly FixBucket[],
): { shown: FixBucket[]; trimmed: boolean } {
  const first = buckets.findIndex((bucket) => (bucket.total ?? 0) > 0);
  if (first === -1) return { shown: [...buckets], trimmed: false };
  let last = buckets.length - 1;
  while (last > 0 && (buckets[last].total ?? 0) === 0) last -= 1;
  const from = Math.max(0, first - 1);
  const to = Math.min(buckets.length - 1, last + 1);
  return { shown: buckets.slice(from, to + 1), trimmed: from > 0 || to < buckets.length - 1 };
}

/**
 * The two-column option over the shown buckets.
 *
 * Returns `null` when there is nothing to draw, so the caller shows its empty
 * sentence rather than a zero axis.
 */
export function toMergedFixOption(
  shown: readonly FixBucket[],
  texts: MergedFixTexts,
  reducedMotion = false,
): EChartsOption | null {
  if (shown.length === 0) return null;

  const numberOrZero = (value: number | null): number => (value === null || !Number.isFinite(value) ? 0 : value);

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "axis",
      backgroundColor: "rgba(18, 28, 40, 0.96)",
      borderColor: LINE_COLOR,
      textStyle: { color: "#e8eef4", fontSize: 11 },
      formatter: (params: unknown): string => {
        const list = Array.isArray(params) ? params : [params];
        const first = list[0] as { dataIndex?: number } | undefined;
        const bucket = first === undefined ? undefined : shown[first.dataIndex ?? 0];
        if (bucket === undefined) return "";
        const row = (label: string, value: string) =>
          `<div><dt style="opacity:.75">${label}</dt><dd>${value}</dd></div>`;
        return `<div style="display:flex;justify-content:space-between;gap:14px;font-weight:600">${bucket.key}</div><div style="display:grid;grid-template-columns:auto auto;gap:2px 10px;font-size:11px">${row(
          texts.mergedLegend,
          String(numberOrZero(bucket.merged)),
        )}${row(texts.fixLegend, String(numberOrZero(bucket.fix)))}</div>`;
      },
    },
    // The legend sits in its own band above the plot. Without `top` ECharts
    // centres it vertically over the grid, which lands the labels on the
    // x-axis row and on top of the category tick (measured: "W46" under
    // "слито"). `top: 0` plus a `grid.top` that clears it keep the two apart
    // at any width; an overflowing legend wraps onto a second row inside the
    // band instead of being clipped.
    legend: {
      data: [texts.mergedLegend, texts.fixLegend],
      top: 0,
      left: 0,
      itemGap: 14,
      textStyle: { color: AXIS_COLOR, fontSize: 11 },
      itemWidth: 9,
      itemHeight: 9,
    },
    grid: { left: 34, right: 8, top: 48, bottom: 26 },
    xAxis: {
      type: "category",
      data: shown.map((bucket) => bucket.key),
      axisLine: { lineStyle: { color: LINE_COLOR } },
      axisLabel: { color: AXIS_COLOR, fontSize: 10.5 },
    },
    yAxis: {
      type: "value",
      minInterval: 1,
      splitLine: { lineStyle: { color: GRID_COLOR, type: "dashed" } },
      axisLabel: { color: AXIS_COLOR, fontSize: 10.5 },
    },
    series: [
      {
        name: texts.mergedLegend,
        type: "bar",
        itemStyle: { color: MERGED_COLOR },
        data: shown.map((bucket) => numberOrZero(bucket.merged)),
      },
      {
        name: texts.fixLegend,
        type: "bar",
        itemStyle: { color: FIX_COLOR },
        data: shown.map((bucket) => numberOrZero(bucket.fix)),
      },
    ],
  };
}
