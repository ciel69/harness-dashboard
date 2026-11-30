// Builds the coverage matrix: one mark per runtime × field (R7.5, R8.6).
//
// The module is pure: the catalog, the answers and the current locale go in; a
// grid of cells - each with its mark kind, its fill strength, its formatted
// count and its sentence - and the legend's entries come out. Three invariants
// are enforced here:
//
//   1. A cell that is not `data` carries no number at all - not a zero, not a
//      dash, not a placeholder - so a missing measurement can never be read as
//      one (R7.1). A `data` cell whose group measured zero is the exception
//      that proves it: zero is a measurement, and it prints as `0` (R1.6a).
//   2. Every cell carries the localized sentence of its state, and the matrix
//      never prints it: the sentence is the cell's `title` and its accessible
//      name, and it is written out once per state in the legend. Printing it in
//      every cell was 36 identical brown plaques on a 6 × 7 board (measured
//      29.11.2026); the reader learned nothing from the second one. (R7.5 asks
//      that the states be distinguishable, not that each of them be spelled out
//      in place - distinguishability is a property of the encoding.)
//   3. The states differ by *shape*, never by colour alone: a solid fill for
//      `data`, a hollow outline for `no-data`, a diagonal hatch for
//      `not-attributable`, a dashed outline for `unavailable`. Grayscale, a
//      colour-blind reader and forced-colours mode all keep them apart.
//
// One number, one string: `count` and the `{count}` inside `text` are the same
// `int` output, so the visible count, the cell's `title` and its accessible
// name cannot disagree about one figure (R1.7).
//
// The matrix has one surface. The ECharts heatmap this widget used to draw above
// the table is gone: it could only paint a point where an answer had series
// (invariant 1 forbids a point for the other two states), so it showed one of
// the matrix's states and duplicated that column's counts - two encodings, one
// of them partial, of one truth.

import type { CoverageCell, CoverageCellState, SeriesKey, SeriesMap } from "@/entities/otel";
import { coverageCell, entryOf, isUnlabeled, seriesKeys } from "@/entities/otel";
import type { OtelQueryResult } from "@/shared/api";
import { t } from "@/shared/i18n";
import { int } from "@/shared/lib";

/** Answers keyed by field (`SeriesKey`); `null` = not asked. */
export type CoverageAnswers = Partial<Record<SeriesKey, OtelQueryResult | null>>;

/**
 * The mark a cell draws. It is the cell's state, named as what it paints: one
 * shape per state, so the vocabulary of the matrix and the vocabulary of the
 * legend cannot drift apart.
 */
export type CoverageMark = CoverageCellState;

/** One cell of the grid, decorated for reading: indexes, mark, strength, count, sentence. */
export interface CoverageGridCell extends CoverageCell {
  rowIndex: number;
  colIndex: number;
  /** What the cell paints - and the only thing that decides its shape. */
  mark: CoverageMark;
  /**
   * The group's value in the board's shared formatter (`int`), or `null` where
   * the cell carries no number. The visible count prints this string, and
   * `text` is built around the very same one.
   */
  count: string | null;
  /** The localized sentence: the cell's `title` and its accessible name. */
  text: string;
  /**
   * The fill strength of a `data` mark, 0..1 (`strengthOf`); every other mark
   * paints itself from its own rule and ignores it.
   */
  strength: number;
}

/** One line of the legend: a mark and the sentence it stands for. */
export interface CoverageLegendEntry {
  mark: CoverageMark;
  text: string;
}

/**
 * The `data` mark's fill, as the ramp rule has it: the larger the group's
 * value, the stronger the fill.
 *
 * The floor is 0.6 rather than a whisper because the count sits *inside* the
 * fill in `--bg` ink: at 0.6 over the panel the lime is `#839b45`, where the
 * field's darkest colour holds 6.4 : 1 (measured from the two tokens, not
 * guessed). Below that the number would be the least readable thing on the
 * board, which is the opposite of what a count is for. The ceiling leaves the
 * panel's own colour in the cell, so a full-strength mark still reads as a tint
 * of the accent rather than as a lamp of its own.
 */
export function strengthOf(value: number): number {
  const total = Math.max(value, 1);
  return Math.min(0.96, 0.6 + 0.12 * (total - 1));
}

/**
 * The fields (columns) of the coverage matrix, in catalog order.
 *
 * The catalog is the only source of a field (`seriesKeys`); anything the
 * catalog does not carry is not a column, so a stale catalog cannot paint a
 * phantom row of cells. A field the producer never emits is not a column
 * either: a declared but impossible series would only paint a whole column of
 * `unavailable` for something that was never going to exist.
 */
export function fieldsOf(map: SeriesMap): SeriesKey[] {
  const known = Object.keys(map.series ?? {}) as SeriesKey[];
  const ordered = seriesKeys.filter((key) => known.includes(key));
  const usable = ordered.length > 0 ? ordered : known;
  return usable.filter((key) => map.series?.[key]?.state !== "absent-by-design");
}

/**
 * The measured value of one cell through the board's formatter (`int`), or
 * `null` when the cell carries no number.
 *
 * A `data` cell whose group summed to `0` returns `"0"`, not `null`: the stack
 * measured nothing, and that nothing is the answer (R1.6a). Only a genuinely
 * missing value - a `data` cell with no value at all - reads as no number.
 */
export function cellCount(cell: CoverageCell): string | null {
  if (cell.state !== "data" || cell.value === null || cell.value === undefined) return null;
  return int(cell.value);
}

/** The localized sentence one cell reads, by its state and nothing else. */
export function cellText(cell: CoverageCell): string {
  switch (cell.state) {
    case "data": {
      // One string, two places: the sentence carries the same `int` output the
      // visible count prints (R1.7), so «данные (52 543)» and «52 543» can
      // never disagree. A `data` cell with no value at all says «данные» -
      // the count is absent, not zero.
      const count = cellCount(cell);
      return count === null ? t("obs.coverage.dataNoCount") : t("obs.coverage.data", { count });
    }
    case "no-data":
      return t("obs.coverage.noData");
    case "not-attributable":
      return t("obs.coverage.notAttributable");
    case "unavailable":
      return t("obs.coverage.unavailable");
  }
}

/**
 * The rows of the matrix (R5.4): the catalog's runtimes, the label values the
 * answers carried, and the group with no label value when one came.
 *
 * The order is the answer's: runtimes with data go first, by descending total
 * (ties by label, `localeCompare`), then the declared runtimes the stack did
 * not answer in catalog order, and the unlabeled group last. "Such a group
 * exists" is settled by `isUnlabeled` from the barrel, the same predicate the
 * `data` cell uses - row composition and cell reading never drift apart.
 */
export function rowsOf(map: SeriesMap, answers: CoverageAnswers): string[] {
  const totals = new Map<string, number>();
  let hasUnlabeled = false;

  for (const field of fieldsOf(map)) {
    const runtimeLabel = entryOf(map, field).runtimeLabel ?? null;
    if (runtimeLabel === null) continue;
    const answer = answers[field] ?? null;
    if (answer === null || answer.status !== "success") continue;

    for (const series of answer.data?.result ?? []) {
      const raw = series.metric?.[runtimeLabel];
      if (isUnlabeled(raw)) {
        hasUnlabeled = true;
        continue;
      }
      const runtime = String(raw);
      if (!totals.has(runtime)) totals.set(runtime, 0);
      const sample = Number(series.value?.[1]);
      if (Number.isFinite(sample)) totals.set(runtime, (totals.get(runtime) ?? 0) + sample);
    }
  }

  const withData = [...totals.keys()].sort((a, b) => {
    const diff = (totals.get(b) ?? 0) - (totals.get(a) ?? 0);
    return diff !== 0 ? diff : a.localeCompare(b);
  });
  const declared = map.runtimes ?? [];
  const withoutData = declared.filter((runtime) => runtime !== "" && !totals.has(runtime));

  const rows = [...withData, ...withoutData];
  if (hasUnlabeled) rows.push("");
  return [...new Set(rows)];
}

/**
 * The runtime × field grid: one cell per row `rowsOf` returns and catalog field
 * (columns), in that order.
 *
 * A dead refresh is not a cell state: when the whole stack cannot answer the
 * panel says so once and draws no matrix (the widget's `unavailable` phase).
 * What is left here is the per-field verdict - including a single field whose
 * answer was refused while the others landed, which stays `unavailable` for that
 * column alone rather than hiding the other correct ones.
 */
export function buildCoverageGrid(map: SeriesMap, answers: CoverageAnswers): CoverageGridCell[] {
  const fields = fieldsOf(map);
  const runtimes = rowsOf(map, answers);
  const cells: CoverageGridCell[] = [];

  for (let rowIndex = 0; rowIndex < runtimes.length; rowIndex += 1) {
    const runtime = runtimes[rowIndex];
    for (let colIndex = 0; colIndex < fields.length; colIndex += 1) {
      const field = fields[colIndex];
      const cell = coverageCell(entryOf(map, field), field, runtime, answers[field] ?? null);
      cells.push({
        ...cell,
        rowIndex,
        colIndex,
        mark: cell.state,
        count: cellCount(cell),
        text: cellText(cell),
        strength: cell.state === "data" ? strengthOf(cell.value ?? 0) : 0,
      });
    }
  }

  return cells;
}

/**
 * The legend: exactly one entry per state, in the order a reader meets them.
 *
 * `данные (N)` names the count rather than showing one: the legend is the key
 * to the matrix, and a key that printed a real number would be claiming a
 * measurement of its own.
 */
export function coverageLegend(): CoverageLegendEntry[] {
  return [
    { mark: "data", text: t("obs.coverage.data", { count: "N" }) },
    { mark: "no-data", text: t("obs.coverage.noData") },
    { mark: "not-attributable", text: t("obs.coverage.notAttributable") },
    { mark: "unavailable", text: t("obs.coverage.unavailable") },
  ];
}
