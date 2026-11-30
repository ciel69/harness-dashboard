// The one reading rule of `otel-tool-latency`: a Prometheus point becomes a
// finite number, and a series' number is its **last finite point**.
//
// Prometheus answers a quantile with no data as `"NaN"` in the trailing sample
// (`histogram_quantile` over an empty rate), so "the last element of `values`"
// and "the window ending at its end" are not the same statement. Both surfaces
// of this panel read one series, and they must read it the same way: the
// ranking prints a tool's p95 (`model/to-ranking.ts`) and the caption prints
// the window's median - a caption saying "median unavailable" beside a ranking
// row that prints a number would be two answers to one question.
//
// A point whose timestamp is not finite is skipped as well: a bucket the stack
// cannot place in time is not a reading.

import type { PromSeries } from "@/shared/api";

/**
 * One Prometheus sample value as a finite number, or `null` when it is not one.
 *
 * `""` is a missing point, `null`/`undefined` a hole, and `"NaN"` (or any other
 * non-finite spelling) is a quantile with no data - all three are the same
 * absence and none of them may be printed as a number.
 */
export function finitePoint(raw: unknown): number | null {
  if (raw === null || raw === undefined || raw === "") return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

/**
 * The window's number of one series: its last finite point, by timestamp.
 *
 * `null` when the series is missing, empty, or holds no finite point at all -
 * that is an answer too, and the caller says so in words instead of printing a
 * zero.
 */
export function windowValueOf(item: PromSeries | null | undefined): number | null {
  if (item === null || item === undefined) return null;
  const points = item.values ?? (item.value ? [item.value] : []);
  let last: { ts: number; value: number } | null = null;
  for (const [ts, raw] of points) {
    if (!Number.isFinite(ts)) continue;
    const value = finitePoint(raw);
    if (value === null) continue;
    if (last === null || ts >= last.ts) last = { ts, value };
  }
  return last === null ? null : last.value;
}
