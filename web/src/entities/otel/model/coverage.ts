// The coverage matrix's cell state: "runtime × field" reads as one of four
// things, and three of them are *not* a number (R7.5, `design.md` line 172).
//
//   data            - the answer carried at least one series for that runtime;
//   no-data         - the stack answered, and this runtime has nothing to say;
//   not-attributable - the series carries no runtime label, so a cell by
//                     runtime does not exist at all (a third state, not zero);
//   unavailable     - the stack could not answer (502/504, network, a
//                     Prometheus `status: "error"`), which is never "no data".
//
// The distinction is the whole point of the view: a zero would claim the
// producer measured something, and an empty cell that reads "no data" would
// hide an unattributable field as merely quiet.
//
// A `data` cell carries the group's value, not the number of series behind it:
// `sum by (runtimeLabel)` answers the amount the label stands for, and the cut
// prints that amount.

import { isOtelUnavailable } from "@/shared/api";
import type { OtelQueryResult } from "@/shared/api";

import type { CoverageCell, CoverageCellState, SeriesEntry } from "./types";

/**
 * True when a label value is absent: `undefined`, `null` or `""`.
 *
 * The one predicate the cut (`cutRows`), the matrix rows (`rowsOf`) and the
 * `data` cell of the unlabeled group (`cellState`) share (R2.3). `"0"` is a
 * value, not an absence.
 */
export function isUnlabeled(raw: unknown): boolean {
  return raw === undefined || raw === null || raw === "";
}

/**
 * True when a label value came from the answer but the catalog does not
 * declare it (R2.3). The unlabeled group is not "outside": there is no value
 * to compare, so `""` is never outside the catalog.
 */
export function isOutsideCatalog(value: string, declared: readonly string[]): boolean {
  return value !== "" && !declared.includes(value);
}

/** One row of the runtime cut: the group, its total, and how it reads. */
export type CoverageCutRow = {
  /** The raw label value; `""` for the group with no label value. */
  runtime: string;
  /** The group's total: the sum of its series. */
  value: number;
  /** The group has no label value (R2.3). */
  unlabeled: boolean;
  /** The value is in the answer but not in the catalog's `runtimes`. */
  outsideCatalog: boolean;
};

/** One series sample as a number, or `null` when it is not numeric. */
function sampleOf(series: { value?: [number, string] }): number | null {
  const raw = series.value?.[1];
  if (raw === undefined) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

/**
 * The series of one runtime group and their total.
 *
 * `present` is "the answer carried a series of this group", not "the total is
 * above zero": a group the stack answered `0` for is a measurement, and it
 * stays `data` (R4.4). The group `""` is matched through `isUnlabeled`, so the
 * check lives here rather than in a third copy of `undefined || null || ""`.
 */
function groupOf(
  answer: OtelQueryResult,
  runtimeLabel: string,
  runtime: string,
): { present: boolean; value: number } {
  const result = answer.data?.result ?? [];
  let present = false;
  let value = 0;
  for (const series of result) {
    const label = series.metric?.[runtimeLabel];
    const matches = runtime === "" ? isUnlabeled(label) : label === runtime;
    if (!matches) continue;
    present = true;
    const sample = sampleOf(series);
    if (sample !== null) value += sample;
  }
  return { present, value };
}

/**
 * The state of one coverage cell.
 *
 * `field` and `runtime` name the row/column; `answer` is the Prometheus answer
 * for that field (a `sum by (runtimeLabel)` vector), an error to read as
 * `unavailable`, or `null` while nothing was asked yet.
 *
 * The catalog entry decides attributability before the answer is looked at: a
 * series with no runtime label cannot be split by runtime, so it is
 * `not-attributable` even when the stack is down - there is nothing to
 * attribute, and saying "unavailable" would imply a query was possible.
 */
export function cellState(
  field: SeriesEntry,
  runtime: string,
  answer: OtelQueryResult | null,
): CoverageCellState {
  if ((field.runtimeLabel ?? null) === null) return "not-attributable";
  if (answer === null) return "unavailable";
  if (answer.status === "error") return "unavailable";
  return groupOf(answer, field.runtimeLabel as string, runtime).present ? "data" : "no-data";
}

/** The same verdict as a full cell, with the group's value when there is one. */
export function coverageCell(
  field: SeriesEntry,
  fieldKey: CoverageCell["field"],
  runtime: string,
  answer: OtelQueryResult | null,
): CoverageCell {
  const state = cellState(field, runtime, answer);
  if (state !== "data") return { field: fieldKey, runtime, state, value: null };
  return {
    field: fieldKey,
    runtime,
    state,
    value: groupOf(answer!, field.runtimeLabel as string, runtime).value,
  };
}

/**
 * The rows of the runtime cut for one attributable field (R2).
 *
 * Only the groups the answer carried become rows: a runtime the catalog
 * declares but the stack did not answer is a `no-data` cell in the matrix, not
 * an empty row of the cut. The value is the group's total, a group that sums
 * to `0` keeps its row (R2.6), and the unlabeled group always sorts last.
 */
export function cutRows(
  field: SeriesEntry,
  answer: OtelQueryResult | null,
  declared: readonly string[],
): CoverageCutRow[] {
  const runtimeLabel = field.runtimeLabel ?? null;
  if (runtimeLabel === null || answer === null || answer.status !== "success") return [];

  const totals = new Map<string, number>();
  for (const series of answer.data?.result ?? []) {
    const raw = series.metric?.[runtimeLabel];
    const runtime = isUnlabeled(raw) ? "" : String(raw);
    if (!totals.has(runtime)) totals.set(runtime, 0);
    const sample = sampleOf(series);
    if (sample !== null) totals.set(runtime, (totals.get(runtime) ?? 0) + sample);
  }

  const rows: CoverageCutRow[] = [...totals.entries()].map(([runtime, value]) => ({
    runtime,
    value,
    unlabeled: runtime === "",
    outsideCatalog: isOutsideCatalog(runtime, declared),
  }));

  rows.sort((a, b) => {
    if (a.unlabeled !== b.unlabeled) return a.unlabeled ? 1 : -1;
    if (a.value !== b.value) return b.value - a.value;
    return a.runtime.localeCompare(b.runtime);
  });
  return rows;
}

/** True for any thrown error this module treats as "the stack is unavailable". */
export function isUnavailableError(error: unknown): boolean {
  return isOtelUnavailable(error);
}
