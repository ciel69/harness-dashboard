// A console answer, read by a human: one row per series, label set on the left
// and one number on the right.
//
// Two formatting rules, both about not lying with a tidier number:
//
//   * the label set is printed **complete**, `__name__` first and the rest in
//     key order. A console is where a reader checks what a query selected, so
//     `job` or `instance` is not noise to be hidden - and a dropped label is a
//     row that cannot be told from its neighbour;
//   * a value is printed as the stack answered it. An integer stays exact and
//     grouped (`int`), a float keeps its digits, and `NaN` / `+Inf` are passed
//     through as words rather than as a dash: they are answers, not absences.
//     A tiny non-zero float never collapses to `0,000` - that would turn
//     "0.0000034 of something" into "nothing".

import type { OtelQueryResult, PromSeries } from "@/shared/api";
import { int, num } from "@/shared/lib";

/** One printed row of an instant answer. */
export interface ConsoleRow {
  /** A stable key for `v-for`: the position plus the label set. */
  key: string;
  /** The label set as `k="v"` pairs, or the caller's sentence when empty. */
  labels: string;
  /** The value, formatted for a human. */
  value: string;
  /** The raw number, for the ordering only; `-Infinity` when it is not one. */
  order: number;
}

/** The label set of one series, `__name__` first, then keys alphabetically. */
export function labelTextOf(metric: Record<string, string> | undefined): string {
  if (metric === undefined) return "";
  const keys = Object.keys(metric).sort();
  const ordered = metric.__name__ === undefined ? keys : ["__name__", ...keys.filter((key) => key !== "__name__")];
  return ordered.map((key) => `${key}="${metric[key]}"`).join(", ");
}

/**
 * A value as Prometheus spelled it, made readable - and never rounded into a
 * zero.
 */
export function valueTextOf(raw: string): string {
  const value = Number(raw);
  // `NaN`, `+Inf`, `-Inf` are legitimate answers to a query, and a dash here
  // would erase the difference between "no series" and "not a number".
  if (!Number.isFinite(value)) return raw;
  if (Number.isInteger(value)) return int(value);
  const scale = Math.abs(value) >= 1 ? 3 : 6;
  // Below half of the last printed digit the fixed form would read as zero; the
  // exponential spelling of the same number is the honest one.
  if (Math.abs(value) > 0 && Math.abs(value) < 0.5 * 10 ** -scale) return value.toExponential(2);
  // `num` pads to the scale; trailing zeros are precision the answer does not
  // have, so `0,0034` is not printed as `0,003400`.
  return num(value, scale)
    .replace(/([.,]\d*?)0+$/, "$1")
    .replace(/[.,]$/, "");
}

/** The moment an instant answer was taken, in seconds, or `null`. */
export function instantMomentOf(result: OtelQueryResult | null): number | null {
  const at = result?.data?.result?.[0]?.value?.[0];
  return typeof at === "number" && Number.isFinite(at) ? at : null;
}

/**
 * Rows of an instant answer, largest first.
 *
 * Ordered by value rather than by label: the reader of a console asks "who is
 * biggest", and Prometheus's own order is whatever the engine produced. Ties
 * keep a stable alphabetical order so two runs of the same query print the same
 * table. A series with no `value` - which is what a `matrix` answer carries - is
 * not a row: it has nothing to print.
 */
export function instantRowsOf(series: readonly PromSeries[] | null | undefined, noLabels: string): ConsoleRow[] {
  const rows: ConsoleRow[] = [];
  const list = series ?? [];
  list.forEach((item, index) => {
    const raw = item.value?.[1];
    if (raw === undefined) return;
    const parsed = Number(raw);
    const labels = labelTextOf(item.metric);
    rows.push({
      key: `${index}:${labels}`,
      labels: labels === "" ? noLabels : labels,
      value: valueTextOf(raw),
      order: Number.isFinite(parsed) ? parsed : Number.NEGATIVE_INFINITY,
    });
  });
  return rows.sort((left, right) => {
    if (right.order !== left.order) return right.order - left.order;
    return left.labels.localeCompare(right.labels);
  });
}
