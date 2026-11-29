// Option builder for the "Spend per day" chart (frontend-vue item 19): the
// four measured parts of a day stacked, and a day nobody measured drawn as an
// outline, never as a column of zeros.
//
// The port keeps the legacy reading rules (`src/charts/spend.js`): only a
// measured day gets solid parts, a part counts when it is finite and above
// zero, and an unmeasured day is an outline at its total height when the
// server carried one - a marker, not a claim.
//
// The colours are the foundation's chart ink system ("Чёрнила графиков"): the
// four parts of one total take the ordered ramp (`RAMP`: lime -> mint -> teal ->
// steel blue), adjacent parts are separated by a 1 px gap in the panel's own
// colour, and the unmeasured day is a frame in `INK.gray` - a marker, never a
// column of zeros. This file is also where the whole slice's ink lives, because
// all five builders need the same fourteen values and a second copy would drift.

import { moneyCell } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";

/**
 * The ink system, as hex and rgba - an ECharts series is drawn by the chart,
 * not styled by the page's custom properties.
 *
 * Roles, not colours: `accent` is a chart's primary series, `series2` its
 * second, `gray` any reference line (median, target, limit - always dashed,
 * always neutral), and `pos`/`warn`/`neg` are reserved for a value's status.
 * The three chrome values come from the same table: labels `--muted`, the grid
 * `rgba(255,255,255,.07)`, the axis line `rgba(255,255,255,.14)`.
 */
export const INK = {
  accent: "#cdf564", // var(--accent) at full strength
  series2: "rgba(124, 196, 255, 0.75)", // var(--series-2): #7CC4FF at 75 %
  gray: "#9ba1a8", // var(--gray): every reference line (median, target, limit)
  pos: "#5be49b", // var(--pos)
  warn: "#ff9f45", // var(--warn)
  neg: "#ff6b6b", // var(--neg)
  axisLabel: "#9aa1a6", // var(--muted)
  /** The field's darkest colour: the last point's plate text sits on the accent. */
  bg: "#08080a", // var(--bg)
  splitLine: "rgba(255, 255, 255, 0.07)",
  axisLine: "rgba(255, 255, 255, 0.14)",
  /** The cross-hair the cursor draws: the accent at 45 %, never a fill. */
  pointer: "rgba(205, 245, 100, 0.45)",
  /** The glow a primary line carries: `shadowBlur` plus this colour. */
  glow: "rgba(205, 245, 100, 0.45)",
  tooltipBg: "#1c1e23", // var(--raised), level 2
  tooltipBorder: "rgba(255, 255, 255, 0.14)",
  tooltipInk: "#f2f3ee", // var(--ink)
  /** The panel's own fill, for the 1 px gap a stack draws between its parts. */
  panel: "#131418", // var(--panel)
} as const;

/** The tooltip's level-2 box: the shadow and the radius its CSS cannot take. */
export const TOOLTIP_CSS = "box-shadow: 0 24px 48px -20px #000; border-radius: 10px;";

/**
 * The parts-of-a-total ramp (foundation, "Чернила графиков"): four ordered steps
 * of one family, lime -> mint -> teal -> steel blue, so a stack reads as one
 * object made of ordered parts instead of four unrelated series.
 *
 * It replaced a grey ladder, which failed exactly here: four near-identical
 * neutrals in one stack read as a greyscale photo, the legend explained nothing
 * and the largest chart on the page lost its subject. The steps are spaced in
 * lightness so each boundary is visible without a stroke - every neighbour pair
 * is at least 1.39 : 1 against the panel, and the stack still draws a 1 px
 * separator of panel colour between parts.
 *
 * The order is by role, never re-sorted per day: rubles are the provider's own
 * billed money (the largest part by construction and the figure the hero
 * states), then the converted dollars, then the Kiro credits estimate, then the
 * monthly subscription share. A colour must mean one provider on every day.
 *
 * Ownership: these four hexes are the only chromatic this chart may use, and
 * they live on the panel - no text sits on a fill, so the ramp carries no
 * contrast obligation beyond its own visibility.
 */
export const RAMP = ["#cdf564", "#58dd8f", "#2fb3a6", "#4b82b4"] as const;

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
    { name: texts.rub, color: RAMP[0], values: days.map((d) => part(d, d.rub)) },
    { name: texts.usd, color: RAMP[1], values: days.map((d) => part(d, d.usdRub)) },
    { name: texts.credits, color: RAMP[2], values: days.map((d) => part(d, d.creditsRub)) },
    { name: texts.subs, color: RAMP[3], values: days.map((d) => part(d, d.subscriptionsRub)) },
  ];

  const series: Array<Record<string, unknown>> = stacked.map((entry) => ({
    name: entry.name,
    type: "bar",
    stack: "spend",
    barWidth: "55%",
    // At a full-width band the category pitch is ~80 px; a percentage width
    // alone would turn each day into a slab, so the bar keeps its own cap and
    // the gaps grow instead.
    barMaxWidth: 30,
    // The 1 px gap between neighbouring parts is the panel showing through, so
    // the boundary reads even where two ramp steps come close. No gradient on a
    // bar: the area gradient belongs to line charts only.
    itemStyle: { color: entry.color, borderColor: INK.panel, borderWidth: 1 },
    data: entry.values,
  }));

  // The unmeasured day: an outline at its true height when the total is
  // known, a 2 px marker when it is not - `barMinHeight` draws the marker, the
  // transparent fill keeps it a frame rather than a column.
  series.push({
    name: texts.notMeasured,
    type: "bar",
    barWidth: "55%",
    barMaxWidth: 30,
    barMinHeight: 2,
    silent: false,
    itemStyle: {
      color: "rgba(0, 0, 0, 0)",
      borderColor: INK.gray,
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
      backgroundColor: INK.tooltipBg,
      borderColor: INK.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: INK.tooltipInk, fontSize: 11 },
      extraCssText: TOOLTIP_CSS,
      formatter: (params: unknown): string => {
        const list = Array.isArray(params) ? params : [params];
        const first = list[0] as { dataIndex?: number } | undefined;
        const index = typeof first?.dataIndex === "number" ? first.dataIndex : 0;
        const day = days[index];
        return day === undefined ? "" : tipOf(day);
      },
    },
    // The four-square legend is gone: four small swatches cannot carry the
    // ramp's order, and at 390 they were crowding the plot. The component
    // prints the order as one caption under the chart instead, with the same
    // four colours in the same order.
    grid: { left: 52, right: 16, top: 16, bottom: 24 },
    xAxis: {
      type: "category",
      data: dates,
      axisLine: { lineStyle: { color: INK.axisLine } },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5, formatter: (value: string) => axisDate(value) },
    },
    yAxis: {
      type: "value",
      splitLine: { lineStyle: { color: INK.splitLine, type: "dashed" } },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5, formatter: (value: number) => axisRubles(value) },
    },
    series: series as EChartsOption["series"],
  };
}
