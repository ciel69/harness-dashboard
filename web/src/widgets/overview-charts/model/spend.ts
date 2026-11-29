// Option builder for the "Spend per day" chart (frontend-vue item 19): the
// four measured parts of a day stacked, and a day nobody measured drawn as an
// outline, never as a column of zeros.
//
// The port keeps the legacy reading rules (`src/charts/spend.js`): only a
// measured day gets solid parts, a part counts when it is finite and above
// zero, and an unmeasured day is an outline at its total height when the
// server carried one - a marker, not a claim. The colors are the app tokens,
// spelled as hex because an ECharts series is drawn by the chart, not styled
// by the page's CSS variables.
//
// The sentences are the caller's (`SpendTexts`), so the model stays pure data
// shaping and the i18n keys live in the component - same split as task 13's
// `to-option.ts`.

import { moneyCell } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";

/** The page tokens the four parts and the outline draw with, as hex. */
const RUB_COLOR = "#4db3ff"; // var(--accent)
const USD_COLOR = "#3cc4b5"; // var(--teal)
const CREDITS_COLOR = "#5fd38d"; // var(--pos)
const SUBS_COLOR = "#f5a524"; // var(--warn)
const OUTLINE_COLOR = "#31445a"; // var(--line-2)
const AXIS_COLOR = "#93a4b8"; // var(--muted)
const GRID_COLOR = "#223142"; // var(--line)

/** One day of `summary.spend.days`, every figure optional on a wire payload. */
export interface SpendDay {
  date: string;
  measured: boolean;
  estimated: boolean;
  basis: string | null;
  rub: number | null;
  usdRub: number | null;
  creditsRub: number | null;
  subscriptionsRub: number | null;
  totalRub: number | null;
  unpricedRows: number | null;
}

/** The sentences the tooltip and the axis labels print, resolved by the component. */
export interface SpendTexts {
  rub: string;
  usd: string;
  credits: string;
  subs: string;
  total: string;
  notMeasured: string;
  basisProvider: string;
  unpriced: string;
  unit: string;
}

/** The thin space the ruble axis separates thousands with, as the legacy chart did. */
const THIN = "\u202f";

/** A finite number, or null: absence must never read as zero. */
function finite(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/** "2026-11-07" -> "11-07"; the axis keeps the month visible, the tooltip keeps the year. */
function axisDate(date: string): string {
  return date.length >= 10 ? date.slice(5) : date;
}

/** The ruble axis: whole numbers, a thin space above a thousand. */
function axisRubles(value: number): string {
  if (value >= 1000) {
    return `${Math.round(value / 1000)}${THIN}${String(Math.round(value % 1000)).padStart(3, "0")}`;
  }
  return String(Math.round(value));
}

/**
 * Reads `summary.spend.days` as the chart's days, in the payload's own order.
 *
 * A block that is not an array of objects reads as no days at all, so the chart
 * falls through to its empty sentence instead of throwing (Requirement 4.5).
 */
export function spendDaysOf(spend: unknown): SpendDay[] {
  if (spend === null || typeof spend !== "object") return [];
  const raw = (spend as Record<string, unknown>)["days"];
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((entry): entry is Record<string, unknown> => !!entry && typeof entry === "object")
    .map((entry) => ({
      date: String(entry["date"] ?? ""),
      measured: entry["measured"] === true,
      estimated: entry["estimated"] === true,
      basis: typeof entry["basis"] === "string" ? entry["basis"] : null,
      rub: finite(entry["rub"]),
      usdRub: finite(entry["usdRub"]),
      creditsRub: finite(entry["creditsRub"]),
      subscriptionsRub: finite(entry["subscriptionsRub"]),
      totalRub: finite(entry["totalRub"]),
      unpricedRows: finite(entry["unpricedRows"]),
    }))
    .filter((day) => day.date !== "");
}

/**
 * The cursor group the day-carrying charts of this page share (`echarts.connect`
 * through `BaseChart`): the spend chart, the efficiency trend and the activity
 * calendar move one day pointer together, the replacement for the legacy
 * cross-chart cursor. Bucket and kind charts stay out of it - their axes are
 * not days.
 */
export const DAY_CURSOR_GROUP = "overview-days";

/**
 * ECharts timing for this slice's five charts, in one place the other builders
 * import (same slice, so no shared file grows).
 *
 * Frequency: the board refreshes occasionally, so a chart entry is a standard
 * 250 ms ease-out and a re-feed is a 200 ms one - short enough that a reader in
 * a dashboard never waits on choreography. Reduced motion turns the growth
 * off entirely; the CSS transitions in the components carry their own media
 * query.
 */
export function chartMotion(reducedMotion: boolean): EChartsOption {
  if (reducedMotion) {
    return {
      animation: false,
    };
  }
  return {
    animationDuration: 250,
    animationEasing: "cubicOut",
    animationDurationUpdate: 200,
    animationEasingUpdate: "cubicOut",
  };
}

/**
 * The stacked-column option over `days`.
 *
 * Returns `null` when there are no days, so the caller shows the empty
 * sentence rather than a zero axis (Requirement 7.1's rule, carried into a
 * product chart: an empty window is not a zero bill).
 */
export function toSpendOption(
  days: readonly SpendDay[],
  texts: SpendTexts,
  reducedMotion = false,
): EChartsOption | null {
  if (days.length === 0) return null;

  const dates = days.map((day) => day.date);

  /** A measured part above zero, or null: gaps never become columns. */
  const part = (day: SpendDay, value: number | null): number | null =>
    day.measured && value !== null && value > 0 ? value : null;

  const stacked = [
    { name: texts.rub, color: RUB_COLOR, values: days.map((d) => part(d, d.rub)) },
    { name: texts.usd, color: USD_COLOR, values: days.map((d) => part(d, d.usdRub)) },
    { name: texts.credits, color: CREDITS_COLOR, values: days.map((d) => part(d, d.creditsRub)) },
    {
      name: texts.subs,
      color: SUBS_COLOR,
      values: days.map((d) => part(d, d.subscriptionsRub)),
      // The subscriptions share prints hatched, as the legacy swatch did: a
      // flat color would read as one more measured part instead of the
      // monthly slice the tooltip names.
      decal: {
        symbol: "line",
        rotation: Math.PI / 4,
        dashArrayX: [2, 4],
        dashArrayY: [2, 4],
        color: "rgba(11, 18, 26, 0.5)",
      },
    },
  ];

  const series: Array<Record<string, unknown>> = stacked.map((entry) => {
    const itemStyle: Record<string, unknown> = { color: entry.color };
    if (entry.decal !== undefined) itemStyle["decal"] = entry.decal;
    return {
      name: entry.name,
      type: "bar",
      stack: "spend",
      barWidth: "55%",
      itemStyle,
      data: entry.values,
    };
  });

  // The unmeasured day: an outline at its true height when the total is
  // known, a 2 px marker when it is not - `barMinHeight` draws the marker, the
  // transparent fill keeps it a frame rather than a column.
  series.push({
    name: texts.notMeasured,
    type: "bar",
    barWidth: "55%",
    barMinHeight: 2,
    silent: false,
    itemStyle: {
      color: "rgba(0, 0, 0, 0)",
      borderColor: OUTLINE_COLOR,
      borderWidth: 1,
    },
    data: days.map((day) =>
      day.measured ? null : (day.totalRub ?? 0),
    ),
  });

  /** The day's own rows, exactly as the legacy tooltip printed them. */
  const tipOf = (day: SpendDay): string => {
    const approx = day.estimated ? "\u2248 " : "";
    const head = day.totalRub !== null ? `${approx}${moneyCell(day.totalRub)} ${texts.unit}` : "\u2014";
    const rows: Array<[string, string]> = [[texts.total, head]];
    if (day.measured) {
      const parts: Array<[string, number | null]> = [
        [texts.rub, day.rub],
        [texts.usd, day.usdRub],
        [texts.credits, day.creditsRub],
        [texts.subs, day.subscriptionsRub],
      ];
      for (const [label, value] of parts) {
        if (value !== null && value > 0) rows.push([label, `${approx}${moneyCell(value)} ${texts.unit}`]);
      }
      if (day.unpricedRows !== null && day.unpricedRows > 0) {
        rows.push([texts.unpriced, String(day.unpricedRows)]);
      }
    } else {
      rows.push(["", texts.notMeasured]);
    }
    const cells = rows
      .map(([label, value]) => `<div><dt style="opacity:.75">${label}</dt><dd>${value}</dd></div>`)
      .join("");
    const sub = day.basis === "provider" ? `<div style="opacity:.75;font-size:10px">${texts.basisProvider}</div>` : "";
    return `<div style="display:flex;justify-content:space-between;gap:14px;font-weight:600">${day.date}<span>${head}</span></div>${sub}<div style="display:grid;grid-template-columns:auto auto;gap:2px 10px;font-size:11px">${cells}</div>`;
  };

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "axis",
      backgroundColor: "rgba(18, 28, 40, 0.96)",
      borderColor: OUTLINE_COLOR,
      textStyle: { color: "#e8eef4", fontSize: 11 },
      formatter: (params: unknown): string => {
        const list = Array.isArray(params) ? params : [params];
        const first = list[0] as { dataIndex?: number } | undefined;
        const index = typeof first?.dataIndex === "number" ? first.dataIndex : 0;
        const day = days[index];
        return day === undefined ? "" : tipOf(day);
      },
    },
    // Legend in its own band above the plot (see `merged-fix.ts`): the default
    // vertical centring puts the labels on the x-axis row, over the dates.
    // Wrapping is on, so a long label list takes a second band row rather than
    // running past the panel edge at 390 px.
    legend: {
      data: stacked.map((entry) => entry.name),
      top: 0,
      left: 0,
      itemGap: 12,
      textStyle: { color: AXIS_COLOR, fontSize: 11 },
      itemWidth: 9,
      itemHeight: 9,
    },
    grid: { left: 52, right: 16, top: 48, bottom: 24 },
    xAxis: {
      type: "category",
      data: dates,
      axisLine: { lineStyle: { color: OUTLINE_COLOR } },
      axisLabel: { color: AXIS_COLOR, fontSize: 10.5, formatter: (value: string) => axisDate(value) },
    },
    yAxis: {
      type: "value",
      splitLine: { lineStyle: { color: GRID_COLOR, type: "dashed" } },
      axisLabel: { color: AXIS_COLOR, fontSize: 10.5, formatter: (value: number) => axisRubles(value) },
    },
    series: series as EChartsOption["series"],
  };
}
