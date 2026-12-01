// Option builder for the project page's chart (frontend-vue item 20), ported
// from the legacy `renderProjectChart` (`src/main.js`): merged tasks per day
// for one repo, with that day's priced rubles riding along for the tooltip.
//
// The port keeps the legacy reading rules:
//
//   * the buckets come from the repo's own ledger rows, grouped by the day key
//     of `createdAtParsed` - a row without a parseable day key is skipped, not
//     bucketed under garbage; the `<volatile>` sentinel is exactly such a row
//     (Requirement 4.5);
//   * a day's cost sums only rows the producer priced (`costReported > 0`,
//     the same flag every money view derives without writing it back,
//     Requirement 4.6); an unpriced day shows the dash in the tooltip, never a
//     zero that would claim the day was free;
//   * the last fourteen days, as the legacy drew them, so a long-lived repo
//     does not squeeze its whole history into unreadable columns;
//   * zero merges on a day that has rows is a real measurement and stays a
//     zero - "no data" is a row without a date, not a quiet day.
//
// The data points carry their day's facts (`total`, `cost`, `priced`) beside
// the bar `value`, because ECharts hands the whole data item to a tooltip
// formatter - the widget reads the fields without a second pass over the
// rows. The builder itself stays language-free: the series name arrives as
// data.

import { int } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";
import { BAR_TOP_RADIUS, chartMotion, INK, TOOLTIP_CSS } from "@/shared/ui/chart";

/*
 * The ink: the merge count is this chart's primary series, so it takes the
 * accent at full strength (foundation, "Чернила графиков"); the chrome is the
 * panel's own scale and comes from the same shared module.
 */

/** The legacy window: `days.slice(-14)` in `renderProjectChart`. */
const SHOWN_DAYS = 14;

/** The series name, translated by the caller. */
export interface ProjectSeriesNames {
  merged: string;
}

/** The builder's inputs: the repo's raw ledger rows. */
export interface ProjectChartInputs {
  rows: readonly unknown[];
  names: ProjectSeriesNames;
}

/** What the builder hands back besides the option. */
export interface ProjectChartFacts {
  /** Days drawn; the panel's note states it, and 0 means the empty sentence. */
  days: number;
}

/** The built view: the option, or `null` when there is nothing to draw. */
export interface ProjectChartView {
  option: EChartsOption | null;
  facts: ProjectChartFacts;
}

/** A payload row as a record, or `null` for every other shape. */
function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** A finite number, or `null`. */
function figure(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** The row's day key, or `null` when `createdAtParsed` names no calendar day. */
function dayKeyOf(row: Record<string, unknown>): string | null {
  if (typeof row.createdAtParsed !== "string") return null;
  const day = row.createdAtParsed.slice(0, 10);
  return /^\d{4}-\d{2}-\d{2}$/.test(day) ? day : null;
}

/**
 * Builds the option, or reports there is nothing to draw.
 *
 * `null` means the caller shows the empty sentence - never an axis of zeros.
 * `reducedMotion` turns the entry growth off; the caller reads the media query.
 */
export function buildProjectChart(inputs: ProjectChartInputs, reducedMotion = false): ProjectChartView {
  const rows = (Array.isArray(inputs.rows) ? inputs.rows : [])
    .map(asRecord)
    .filter((row): row is Record<string, unknown> => row !== null);

  const byDay = new Map<string, { day: string; total: number; merged: number; cost: number; priced: boolean }>();
  for (const row of rows) {
    const day = dayKeyOf(row);
    if (day === null) continue;
    const bucket = byDay.get(day) ?? { day, total: 0, merged: 0, cost: 0, priced: false };
    bucket.total += 1;
    if (row.outcome === "merged") bucket.merged += 1;
    // The producer's own priced flag, derived here and never written back into
    // the row (Requirement 4.6): only a priced row's rubles enter the tooltip.
    if ((figure(row.costReported) ?? 0) > 0) {
      bucket.priced = true;
      bucket.cost += figure(row.costRub) ?? 0;
    }
    byDay.set(day, bucket);
  }

  const days = [...byDay.values()].sort((left, right) => left.day.localeCompare(right.day)).slice(-SHOWN_DAYS);
  if (days.length === 0) {
    return { option: null, facts: { days: 0 } };
  }

  return {
    option: {
      ...chartMotion(reducedMotion),
      tooltip: {
        trigger: "axis",
        backgroundColor: INK.tooltipBg,
        borderColor: INK.tooltipBorder,
        borderWidth: 1,
        textStyle: { color: INK.tooltipInk, fontSize: 11 },
        extraCssText: TOOLTIP_CSS,
      },
      grid: { left: 34, right: 12, top: 24, bottom: 26 },
      xAxis: {
        type: "category",
        // The legacy label: the day of the month, `day.day.slice(8)`.
        data: days.map((bucket) => bucket.day.slice(8)),
        axisLine: { lineStyle: { color: INK.axisLine } },
        axisLabel: { color: INK.axisLabel },
      },
      yAxis: {
        type: "value",
        // Counts are whole numbers: a fractional gridline would invent merges.
        minInterval: 1,
        splitLine: { lineStyle: { color: INK.splitLine, type: "dashed" } },
        axisLabel: { color: INK.axisLabel, formatter: (value: number) => int(value) },
      },
      series: [
        {
          name: inputs.names.merged,
          type: "bar",
          // The value end of a vertical bar: rounded, because nothing on this
          // board keeps a square corner.
          itemStyle: { color: INK.accent, borderRadius: BAR_TOP_RADIUS },
          data: days.map((bucket) => ({
            value: bucket.merged,
            day: bucket.day,
            total: bucket.total,
            cost: bucket.priced ? bucket.cost : null,
            priced: bucket.priced,
          })),
        },
      ],
    },
    facts: { days: days.length },
  };
}
