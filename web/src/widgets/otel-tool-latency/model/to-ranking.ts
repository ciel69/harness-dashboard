// The second surface of `otel-tool-latency`: «Самые медленные инструменты».
//
// The panel used to answer two questions on one canvas - "how did latency move"
// and "which tool is slowest" - and at a 240-bucket step the second one was
// unanswerable by construction: ten tool series over the same width are a wall.
// The ranking is therefore its own block, drawn as horizontal bars so the
// answer is a length rather than a column a reader has to hunt for (measured
// 2026-11-29).
//
// The data is the `topk` answer `toolLatencyByToolQuery` already asks for:
// `topk(10, histogram_quantile(0.95, sum by (le, tool_name) (rate(...[window]))))`.
// Prometheus answers, per tool, a matrix whose every point is that tool's p95
// over the window ending there; the window's number is the **last** finite
// point. Ten arrive, eight are printed - a cap, so the block stays a glance.
//
// Sorting is by that p95, descending, with the tool key as the tie-break, so two
// runs over the same window print the same rows in the same order.
//
// A tool whose p95 is zero (or whose series carries no finite point) is not a
// row: `histogram_quantile` over a rate of zero answers zero, and a zero-length
// bar in a list of slow tools is a claim about a measurement that does not
// exist. A tool the producer left unnamed is keyed by one stable key and
// labelled with the translated sentence, never with Prometheus's `unknown`.

import type { PromSeries } from "@/shared/api";

/** The most rows one window may print. */
export const TOOL_RANKING_LIMIT = 8;

/**
 * The shortest bar drawn, in percent of the leader.
 *
 * A tool at 1 % of the slowest still earned its row - dropping it would hide a
 * name the query returned - but a bar under four percent is a hairline the eye
 * reads as a rendering fault. The value beside it carries the difference.
 */
const MIN_BAR_SHARE = 4;

/** The stable identity of a tool the producer left unnamed. */
const MISSING_TOOL = "missing-tool";

/** One printed row of the ranking. */
export interface ToolRankRow {
  /** The tool's stable key: the label, or `missing-tool`. */
  key: string;
  /** What the row prints: the full tool name, or «инструмент не указан». */
  label: string;
  /** p95 over the window, in milliseconds. */
  value: number;
  /** The bar's length, in percent of the leader's: `MIN_BAR_SHARE`..100. */
  share: number;
}

/** The key a tool column is identified by; a missing label is one absence. */
function toolKeyOf(raw: string | undefined): string {
  const value = (raw ?? "").trim();
  if (value === "" || value.toLowerCase() === "unknown") return MISSING_TOOL;
  return value;
}

/** The last finite point of one series: p95 over the window ending at its end. */
function windowValueOf(item: PromSeries): number | null {
  const points = item.values ?? (item.value ? [item.value] : []);
  let last: { ts: number; value: number } | null = null;
  for (const [ts, raw] of points) {
    if (!Number.isFinite(ts)) continue;
    if (raw === null || raw === undefined || raw === "") continue;
    const value = Number(raw);
    if (!Number.isFinite(value)) continue;
    if (last === null || ts >= last.ts) last = { ts, value };
  }
  return last === null ? null : last.value;
}

/**
 * Rows from the `topk` answer: one per tool, ordered by p95 descending and
 * capped at `TOOL_RANKING_LIMIT`.
 *
 * `toolLabel` is the catalogue's own name for the split; when it is `null` the
 * catalogue never measured a tool dimension and no query was asked, so there is
 * nothing to rank (the caller says so in words).
 */
export function toToolRanking(
  byTool: readonly PromSeries[] | null | undefined,
  toolLabel: string | null,
  toolMissing: string,
): ToolRankRow[] {
  if (toolLabel === null || !Array.isArray(byTool)) return [];

  // One row per tool. Two series carrying the same key (a producer splitting a
  // tool across shards) keep the slower reading: the block names slow tools.
  const byKey = new Map<string, { value: number; raw: string }>();
  for (const item of byTool) {
    const raw = (item.metric?.[toolLabel] ?? "").trim();
    const key = toolKeyOf(raw);
    const value = windowValueOf(item);
    if (value === null || value <= 0) continue;
    const seen = byKey.get(key);
    if (seen === undefined || value > seen.value) byKey.set(key, { value, raw });
  }

  const rows = [...byKey.entries()]
    .map(([key, { value, raw }]) => ({
      key,
      label: key === MISSING_TOOL ? toolMissing : raw,
      value,
    }))
    .sort((left, right) => (right.value !== left.value ? right.value - left.value : left.key.localeCompare(right.key)))
    .slice(0, TOOL_RANKING_LIMIT);

  if (rows.length === 0) return [];

  const leader = rows[0].value;
  return rows.map((row) => ({
    ...row,
    share: Math.max(MIN_BAR_SHARE, Math.round((row.value / leader) * 100)),
  }));
}
