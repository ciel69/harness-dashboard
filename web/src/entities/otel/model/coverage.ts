// The coverage heatmap's cell state: "runtime × field" reads as one of four
// things, and three of them are *not* a number (R7.5, `design.md` line 172).
//
//   data            - the answer carried points for that runtime;
//   no-data         - the stack answered, and this runtime has nothing to say;
//   not-attributable - the series carries no runtime label, so a cell by
//                     runtime does not exist at all (a third state, not zero);
//   unavailable     - the stack could not answer (502/504, network, a
//                     Prometheus `status: "error"`), which is never "no data".
//
// The distinction is the whole point of the view: a zero would claim the
// producer measured something, and an empty cell that reads "no data" would
// hide an unattributable field as merely quiet.

import { isOtelUnavailable } from "@/shared/api";
import type { OtelQueryResult } from "@/shared/api";

import type { CoverageCell, CoverageCellState, SeriesEntry } from "./types";

/** How many points the answer holds for one runtime label, or `0`. */
function pointsFor(answer: OtelQueryResult, runtimeLabel: string, runtime: string): number {
  const result = answer.data?.result ?? [];
  let count = 0;
  for (const series of result) {
    if (series.metric?.[runtimeLabel] === runtime) count += 1;
  }
  return count;
}

/**
 * The state of one coverage cell.
 *
 * `field` and `runtime` name the row/column; `answer` is the Prometheus answer
 * for that field (a `count by (runtime)` vector), an error to read as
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
  const points = pointsFor(answer, field.runtimeLabel as string, runtime);
  return points > 0 ? "data" : "no-data";
}

/** The same verdict as a full cell, with the point count when there is one. */
export function coverageCell(
  field: SeriesEntry,
  fieldKey: CoverageCell["field"],
  runtime: string,
  answer: OtelQueryResult | null,
): CoverageCell {
  const state = cellState(field, runtime, answer);
  if (state !== "data") return { field: fieldKey, runtime, state };
  return { field: fieldKey, runtime, state, series: pointsFor(answer!, field.runtimeLabel as string, runtime) };
}

/** True for any thrown error this module treats as "the stack is unavailable". */
export function isUnavailableError(error: unknown): boolean {
  return isOtelUnavailable(error);
}
