// Builds the coverage heatmap's grid and ECharts option (R7.5, R8.6,
// `design.md` line 172).
//
// The module is pure: the catalog, the answers and the current locale go in;
// cells decorated with a sentence and a style kind, and the chart option,
// come out. Two invariants are enforced here and pinned by the owner test:
//
//   1. `option.series[0].data` holds a `[col, row, series]` point ONLY for a
//      cell whose state is `data`. Empty (`no-data`), not-attributable and
//      unavailable cells never get a point - not `0`, not `null`, not a
//      placeholder tuple - so ECharts cannot render a missing measurement as
//      a zero (R7.1).
//   2. Every cell of the grid carries its own sentence and style kind, so
//      "no data" is never read as zero and is never confused with "not
//      attributable by runtime" (R7.5) or "metrics unavailable" (R7.3).
//
// When the whole stack could not answer (`unavailable: true` - the refresh
// died on a 502/504 or the network), every cell of the matrix reads
// "metrics unavailable", not-attributable columns included: the task pins the
// sentence per cell. (`cellState` in `entities/otel` keeps not-attributable
// above a *null answer* - there the question is "what did this one field's
// answer say"; here the question is "is the whole board alive", and while
// nothing on it can be trusted, a column footnote would be noise.)

import type { CoverageCell, CoverageCellState, SeriesKey, SeriesMap } from "@/entities/otel";
import { coverageCell, entryOf, seriesKeys } from "@/entities/otel";
import type { OtelQueryResult } from "@/shared/api";
import { t } from "@/shared/i18n";
import type { EChartsOption } from "@/shared/ui/chart";
import { INK, inkAlpha } from "@/shared/ui/chart";

/** Answers keyed by field (`SeriesKey`); `null` = not asked. */
export type CoverageAnswers = Partial<Record<SeriesKey, OtelQueryResult | null>>;

/** One cell of the grid, decorated for reading: indexes, sentence, style kind. */
export interface CoverageGridCell extends CoverageCell {
  rowIndex: number;
  colIndex: number;
  /** The localized sentence the cell reads. */
  text: string;
  /** The state as a style kind: "no data" and "not attributable" never share a look. */
  styleKind: CoverageCellState;
}

/** The extra argument `toOption` and `buildCoverageGrid` accept. */
export interface CoverageGridOptions {
  /** True when the refresh itself failed: every cell reads "metrics unavailable". */
  unavailable?: boolean;
}

/**
 * One cell-state's colors. The values come from the chart ink system
 * (`shared/ui/chart/ink.ts`), which is the one place a chart colour may be
 * spelled - the canvas and the reading grid both read this table, so the two
 * surfaces cannot drift.
 *
 * The roles, not the shades: a `data` cell is what this chart is about and
 * takes the lime; `no-data` is a measured silence and stays neutral grey;
 * `not-attributable` is a field the producer never split by runtime, which is a
 * fact to look at rather than an absence, so it takes `warn`; `unavailable` is
 * the stack being down and takes `neg`. A fill is its border's ink at a tint,
 * through `inkAlpha`: the channels are not spelled here, so a cell cannot keep
 * a copy of the palette after the ink moves. The text is the same ink on every
 * tint, because the sentence in the cell - never the tint - is what tells the
 * four apart (R7.5, and "never rely on colour alone").
 */
export const CELL_STYLE_PALETTE: Record<
  CoverageCellState,
  { fill: string; border: string; text: string }
> = {
  data: { fill: inkAlpha(INK.accent, 0.18), border: INK.accent, text: INK.tooltipInk },
  "no-data": { fill: inkAlpha(INK.gray, 0.1), border: INK.gray, text: INK.tooltipInk },
  "not-attributable": { fill: inkAlpha(INK.warn, 0.12), border: INK.warn, text: INK.tooltipInk },
  unavailable: { fill: inkAlpha(INK.neg, 0.14), border: INK.neg, text: INK.tooltipInk },
};

/**
 * The fields (columns) of the coverage matrix, in catalog order.
 *
 * The catalog is the only source of a field (`seriesKeys`); anything the
 * catalog does not carry is not a column, so a stale catalog cannot paint a
 * phantom row of cells.
 */
export function fieldsOf(map: SeriesMap): SeriesKey[] {
  const known = Object.keys(map.series ?? {}) as SeriesKey[];
  const ordered = seriesKeys.filter((key) => known.includes(key));
  return ordered.length > 0 ? ordered : known;
}

/** The localized sentence one cell reads, by its state and nothing else. */
export function cellText(cell: CoverageCell): string {
  switch (cell.state) {
    case "data":
      return t("obs.coverage.data", { count: cell.series ?? 1 });
    case "no-data":
      return t("obs.coverage.noData");
    case "not-attributable":
      return t("obs.coverage.notAttributable");
    case "unavailable":
      return t("obs.coverage.unavailable");
  }
}

/**
 * The runtime × field grid: one cell per catalog runtime (rows) and catalog
 * field (columns), in catalog order.
 */
export function buildCoverageGrid(
  map: SeriesMap,
  answers: CoverageAnswers,
  options: CoverageGridOptions = {},
): CoverageGridCell[] {
  const fields = fieldsOf(map);
  const runtimes = map.runtimes ?? [];
  const cells: CoverageGridCell[] = [];

  for (let rowIndex = 0; rowIndex < runtimes.length; rowIndex += 1) {
    const runtime = runtimes[rowIndex];
    for (let colIndex = 0; colIndex < fields.length; colIndex += 1) {
      const field = fields[colIndex];
      // A dead refresh overrules the catalog (see the module comment); a live
      // one asks the entity's own verdict for this cell.
      const cell: CoverageCell =
        options.unavailable === true
          ? { field, runtime, state: "unavailable" }
          : coverageCell(entryOf(map, field), field, runtime, answers[field] ?? null);
      cells.push({
        ...cell,
        rowIndex,
        colIndex,
        text: cellText(cell),
        styleKind: cell.state,
      });
    }
  }

  return cells;
}

/**
 * The chart-level state a finished grid settles into:
 *
 *   ok           at least one cell carries data - there is a heatmap to draw;
 *   unavailable  no data anywhere and at least one `status: "error"` answer -
 *                the stack answered a fault, which "empty" would hide (R7.3);
 *   empty        the stack answered and every attributable cell is quiet.
 */
export function chartStateOf(cells: CoverageGridCell[]): "ok" | "empty" | "unavailable" {
  if (cells.some((cell) => cell.state === "data")) return "ok";
  if (cells.some((cell) => cell.state === "unavailable")) return "unavailable";
  return "empty";
}

/**
 * The ECharts heatmap option.
 *
 * Rows (`yAxis`) are the catalog's runtimes, columns (`xAxis`) its fields,
 * and `series[0].data` carries a `[col, row, series]` point ONLY for a cell
 * whose state is `data` (invariant 1) - empty and not-attributable cells are
 * omitted completely, so nothing renders as a zero.
 */
export function toOption(
  map: SeriesMap,
  answers: CoverageAnswers,
  options: CoverageGridOptions = {},
): EChartsOption {
  const fields = fieldsOf(map);
  const runtimes = [...(map.runtimes ?? [])];
  const cells = buildCoverageGrid(map, answers, options);

  const dataPoints: Array<{
    value: [number, number, number];
    name: string;
    itemStyle: { color: string; borderColor: string; borderWidth: number };
  }> = [];

  for (const cell of cells) {
    if (cell.state !== "data" || typeof cell.series !== "number" || cell.series <= 0) continue;
    const palette = CELL_STYLE_PALETTE.data;
    dataPoints.push({
      value: [cell.colIndex, cell.rowIndex, cell.series],
      name: `${cell.runtime} × ${t(`obs.coverage.field.${cell.field}`)}`,
      itemStyle: {
        color: palette.fill,
        borderColor: palette.border,
        borderWidth: 1,
      },
    });
  }

  return {
    // A polling board that re-animates its whole plot every 30 s is noise;
    // the reading grid carries the state changes instead.
    animation: false,
    grid: { top: 24, right: 16, bottom: 8, left: 96, containLabel: true },
    tooltip: {
      trigger: "item",
      backgroundColor: INK.tooltipBg,
      borderColor: INK.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: INK.tooltipInk, fontSize: 11 },
      // "opencode × span calls: 2" - the default formatter would print the
      // raw `[col, row, value]` triple, which reads as coordinates, not data.
      formatter: (params: unknown) => {
        const point = params as { name?: string; value?: unknown };
        const value = point.value;
        const count = Array.isArray(value) ? value[2] : undefined;
        return typeof count === "number" ? `${point.name ?? ""}: ${count}` : "";
      },
    },
    xAxis: {
      type: "category",
      data: fields.map((field) => t(`obs.coverage.field.${field}`)),
      splitArea: { show: false },
      axisLine: { lineStyle: { color: INK.axisLine } },
      axisTick: { show: false },
      axisLabel: { color: INK.axisLabel, interval: 0, rotate: 30 },
    },
    yAxis: {
      type: "category",
      data: runtimes,
      splitArea: { show: false },
      axisLine: { lineStyle: { color: INK.axisLine } },
      axisTick: { show: false },
      axisLabel: { color: INK.axisLabel },
    },
    series: [
      {
        name: t("obs.coverage.title"),
        type: "heatmap",
        data: dataPoints,
        label: {
          show: true,
          color: INK.tooltipInk,
          formatter: (params: unknown) => {
            const value = (params as { value?: unknown }).value;
            const count = Array.isArray(value) ? value[2] : undefined;
            return typeof count === "number" ? String(count) : "";
          },
        },
      },
    ],
  };
}
