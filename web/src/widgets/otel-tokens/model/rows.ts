// The tokens-by-type answer, read as one row per type.
//
// One number per `type` and its share of the total, which is what the Grafana
// dashboard this panel replaces printed (`sum by (type)` of the same counter,
// `ops/grafana/dashboards/tokens-by-type.json`) - and what a reader can use:
// the split, not a total. The shares are computed from the same answer rather
// than asked for, because a second query for the denominator would be a second
// opinion about the same number.

import type { PromSeries } from "@/shared/api";

/** One printed row: a token type, its count, and its share of the total. */
export interface TokenRow {
  /** A stable key for `v-for`: the label value, or the fallback word. */
  key: string;
  /** What the cell prints: the `type` label, or the caller's sentence. */
  label: string;
  /** The counter's value for that type, as the stack reports it. */
  tokens: number;
  /** The share of every type's sum, `0`…`1`; `null` when nothing is counted. */
  share: number | null;
}

/**
 * The latest value of one series: an instant answer carries `value`, a range one
 * `values`, and the panel asks for the instant form - reading both keeps a
 * surprise shape from printing a row of nothing.
 */
function latestOf(series: PromSeries): number | null {
  const raw = series.value?.[1] ?? series.values?.[series.values.length - 1]?.[1];
  if (raw === undefined) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

/**
 * Rows of a tokens answer, largest first.
 *
 * A series without one readable point is not a row - printing `0` there would
 * claim a measurement that does not exist. A type the stack counted as `0` *is*
 * a row: `cacheCreation` really is zero on this stack, and hiding it would hide
 * the fact that the counter carries it at all.
 */
export function tokenRowsOf(
  series: readonly PromSeries[] | null | undefined,
  noType: string,
): TokenRow[] {
  const counted: Array<{ label: string; tokens: number }> = [];
  for (const item of series ?? []) {
    const tokens = latestOf(item);
    if (tokens === null) continue;
    const label = (item.metric?.type ?? "").trim();
    counted.push({ label: label === "" ? noType : label, tokens });
  }
  if (counted.length === 0) return [];

  const total = counted.reduce((sum, row) => sum + row.tokens, 0);
  return counted
    .map((row) => ({
      key: row.label,
      label: row.label,
      tokens: row.tokens,
      share: total === 0 ? null : row.tokens / total,
    }))
    .sort((left, right) => {
      if (right.tokens !== left.tokens) return right.tokens - left.tokens;
      return left.label.localeCompare(right.label);
    });
}
