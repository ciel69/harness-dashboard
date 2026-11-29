// Option builder for the activity calendar (frontend-vue item 19): a
// GitHub-style year of days, one cell per date, colored by the chosen metric
// (spend or actions) through the same five quantile steps the legacy
// `views/heatmap.js` used.
//
// ECharts' own `calendar` coordinate draws the grid, so the cells, month and
// weekday labels are the library's - the port keeps the legacy's quantile
// boundaries and its merge of the spend parts into each day for the tooltip.
//
// The ramp is the chart's primary ink at five depths (foundation, "Р§РµСЂРЅРёР»Р°
// РіСЂР°С„РёРєРѕРІ"): one metric, one hue, depth is the value. It used to be five
// greens, which read as "in norm" on a calendar that merely counts work.
//
// A payload without `activity.year` and without `activity.days` is the empty
// chart state, never an exception (Requirement 9.7).

import { int, moneyCell, num } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";

import { chartMotion, INK, spendDaysOf, TOOLTIP_CSS, type SpendDay } from "./spend";

/** The five depths of the accent: 20, 40, 60, 80 and 100 % of `--accent`. */
export const HEAT_STEPS = [
  "rgba(205, 245, 100, 0.20)",
  "rgba(205, 245, 100, 0.40)",
  "rgba(205, 245, 100, 0.60)",
  "rgba(205, 245, 100, 0.80)",
  "rgba(205, 245, 100, 1.00)",
] as const;

/**
 * A day with nothing to heat is a cell, not a hole.
 *
 * The heatmap used to paint zero and unmeasured days transparent, which meant
 * the calendar only showed the weeks that had data - November appeared at the
 * right end of a year-wide grid, and the panel read as a broken chart. The
 * quiet fill keeps every day of the window a cell, visibly present and visibly
 * quieter than any active one. The value is the design's: `redesign-overview`,
 * «Секция 4-6 — графики», «тихая клетка» — 6 % белого над панелью.
 */
export const EMPTY_FILL = "rgba(255, 255, 255, 0.06)";

/** The weekday column the grid leaves on its left, and its right gutter. */
export const CALENDAR_LEFT = 26;
export const CALENDAR_RIGHT = 6;

/** The gap between cells: the panel's own fill, so a year reads as a grid. */
const CELL_BORDER = INK.panel;

const DASH = "\u2014";

/** Which column of the day the heat measures. */
export type ActivityMetric = "spend" | "actions";

/** One day of `activity.year.days`, with the spend parts merged for the tooltip. */
export interface ActivityDay {
  date: string;
  actions: number | null;
  spendRub: number | null;
  measured: boolean;
  estimated: boolean;
  dispatches: number | null;
  merged: number | null;
  sessions: number | null;
  requests: number | null;
  gates: number | null;
  credits: number | null;
  topRepos: string[];
  /** The day's spend parts, from `summary.spend.days` when it carries this date. */
  rub: number | null;
  usdRub: number | null;
  creditsRub: number | null;
  subscriptionsRub: number | null;
  totalRub: number | null;
}

/** The sentences the tooltip prints, resolved by the component. */
export interface ActivityTexts {
  total: string;
  notMeasured: string;
  rub: string;
  usd: string;
  credits: string;
  subs: string;
  unit: string;
  dispatches: string;
  merged: string;
  sessions: string;
  requests: string;
  gates: string;
  creditsLabel: string;
  topRepos: string;
  weekdayMon: string;
  weekdayWed: string;
  weekdayFri: string;
}

/** A finite number, or null. */
function finite(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/**
 * The five quantile boundaries over the non-zero values, ported from
 * `heatSteps`: [20%, 40%, 60%, 80%, max]. No values means every step is zero
 * and every cell stays empty - a flat month is not a hot one.
 */
function heatSteps(values: readonly number[]): number[] {
  if (values.length === 0) return [0, 0, 0, 0, 0];
  const sorted = [...values].sort((a, b) => a - b);
  const quantile = (pct: number): number => {
    const index = Math.ceil((pct / 100) * sorted.length) - 1;
    return sorted[Math.max(0, index)];
  };
  return [quantile(20), quantile(40), quantile(60), quantile(80), sorted[sorted.length - 1]];
}

/** The step color for a value; zero and null keep the quiet empty cell. */
function colorFor(value: number, steps: readonly number[]): string {
  if (!Number.isFinite(value) || value <= 0) return EMPTY_FILL;
  if (value <= steps[0]) return HEAT_STEPS[0];
  if (value <= steps[1]) return HEAT_STEPS[1];
  if (value <= steps[2]) return HEAT_STEPS[2];
  if (value <= steps[3]) return HEAT_STEPS[3];
  return HEAT_STEPS[4];
}

/** The most days one calendar may draw: a year and its leader week, plus slack. */
const MAX_CELLS = 400;

/**
 * Every date from `from` to `to`, inclusive, as `YYYY-MM-DD`.
 *
 * The grid is the window, not the data: a day the payload never mentioned is
 * still a day of the year and still a cell. An unreadable or inverted range
 * yields nothing, and a runaway one is capped rather than trusted.
 */
function dateRangeOf(from: string, to: string): string[] {
  const start = Date.parse(`${from}T00:00:00Z`);
  const end = Date.parse(`${to}T00:00:00Z`);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return [];
  const dates: string[] = [];
  for (let stamp = start; stamp <= end && dates.length < MAX_CELLS; stamp += 86_400_000) {
    dates.push(new Date(stamp).toISOString().slice(0, 10));
  }
  return dates;
}

/** The day's record, with the spend parts merged in (the legacy merge). */
function dayOf(entry: Record<string, unknown>, spendByDate: Map<string, SpendDay>): ActivityDay {
  const date = String(entry["date"] ?? "");
  const spend = spendByDate.get(date);
  const measured = entry["measured"] === true || (spend?.measured ?? false);
  return {
    date,
    actions: finite(entry["actions"]),
    spendRub: finite(entry["spendRub"]),
    measured,
    estimated: entry["estimated"] === true || (spend?.estimated ?? false),
    dispatches: finite(entry["dispatches"]),
    merged: finite(entry["merged"]),
    sessions: finite(entry["sessions"]),
    requests: finite(entry["requests"]),
    gates: finite(entry["gates"]),
    credits: finite(entry["credits"]),
    topRepos: Array.isArray(entry["topRepos"]) ? entry["topRepos"].map((repo) => String(repo)) : [],
    rub: spend?.rub ?? null,
    usdRub: spend?.usdRub ?? null,
    creditsRub: spend?.creditsRub ?? null,
    subscriptionsRub: spend?.subscriptionsRub ?? null,
    totalRub: spend?.totalRub ?? null,
  };
}

/** What the panel's title line prints, or null when there is no activity at all. */
export interface ActivityTitle {
  days: number;
  actions: number;
  from: string;
  to: string;
}

/**
 * Reads the activity block's own headline numbers: the year's counts when the
 * payload carries them, the days' own when it does not (the legacy fallback).
 */
export function activityTitleOf(activity: unknown): ActivityTitle | null {
  if (activity === null || typeof activity !== "object") return null;
  const block = activity as Record<string, unknown>;
  const year = block["year"];
  const rawDays = Array.isArray(block["days"])
    ? (block["days"] as unknown[]).filter(
        (entry): entry is Record<string, unknown> => !!entry && typeof entry === "object",
      )
    : [];

  if (year !== null && typeof year === "object") {
    const view = year as Record<string, unknown>;
    const days = Array.isArray(view["days"])
      ? (view["days"] as unknown[]).filter(
          (entry): entry is Record<string, unknown> => !!entry && typeof entry === "object",
        )
      : [];
    if (days.length > 0 || typeof view["from"] === "string") {
      const activeDays = finite(view["activeDays"]) ?? days.filter((day) => (finite(day["actions"]) ?? 0) > 0).length;
      const totalActions =
        finite(view["totalActions"]) ?? days.reduce((sum, day) => sum + (finite(day["actions"]) ?? 0), 0);
      const range = (block["range"] ?? {}) as Record<string, unknown>;
      return {
        days: activeDays,
        actions: totalActions,
        from: typeof view["from"] === "string" ? view["from"] : String(range["from"] ?? ""),
        to: typeof view["to"] === "string" ? view["to"] : String(range["to"] ?? ""),
      };
    }
  }

  if (rawDays.length > 0) {
    const range = (block["range"] ?? {}) as Record<string, unknown>;
    // The days fallback needs the block's own range, as the legacy view did:
    // without it there is no calendar to place the days on.
    if (typeof range["from"] !== "string" || typeof range["to"] !== "string") return null;
    return {
      days: rawDays.filter((day) => (finite(day["actions"]) ?? 0) > 0).length,
      actions: rawDays.reduce((sum, day) => sum + (finite(day["actions"]) ?? 0), 0),
      from: range["from"],
      to: range["to"],
    };
  }
  return null;
}

/** The month names in the page's language, as the legacy `Intl` rendering did. */
export function monthNames(locale: string): string[] {
  const formatter = new Intl.DateTimeFormat(locale || "en", { month: "short" });
  return Array.from({ length: 12 }, (_, month) =>
    formatter.format(new Date(Date.UTC(2026, month, 1))),
  );
}

/** One week column, in px, when nothing measured the box. */
const DEFAULT_CELL_SIZE = 9;

/** The month row's size where there is room for all twelve names. */
export const DEFAULT_MONTH_LABEL_PX = 11;

/** The design's cap for the widest row: 53 × 16 already fits, and a larger cell
 * would make the year look sparse rather than big. */
export const CALENDAR_MAX_CELL_PX = 16;
/** The smallest cell worth drawing. */
const CALENDAR_MIN_CELL_PX = 4;
/** The gap between two cells: 3 px where a cell can give it, a hairline where
 * the row is narrow enough that 3 px would eat the cell itself. */
const WIDE_GAP_FROM_PX = 10;
const WIDE_GAP_PX = 1.5;
const NARROW_GAP_PX = 0.5;
/** A year is fifty-three week columns and seven weekday rows, and twelve month
 * anchors along the top. */
const CALENDAR_WEEKS = 53;
const CALENDAR_ROWS = 7;
const CALENDAR_MONTHS = 12;
/** The month row above the grid, the breath under it, and the legend line. */
const MONTH_BAND_PX = 20;
const LEGEND_GAP_PX = 10;
const LEGEND_BAND_PX = 20;
/** px of text width one point of the month font occupies, measured. */
const MONTH_PX_PER_POINT = 3.4;

/**
 * How the calendar is laid out inside its box, measured by the component.
 *
 * The model owns the geometry's *meaning* (square cells, a stepped month row),
 * the component owns the measurement: jsdom has no layout, and a builder that
 * guessed at the panel's width would be wrong in both places.
 */
export interface ActivityGeometry {
  /** Cell edge in px - square by construction, capped at 16. */
  cellSize: number;
  /** Half the gap between two cells: the cell's own border, in px. */
  cellGap: number;
  /** Draw every `monthStep`-th month name, so neighbours never collide. */
  monthStep: number;
  /** The grid's top offset: clears the month row, centres what is left. */
  top: number;
  /** The month row's font size, in px. */
  monthLabelSize: number;
  /** The grid's left offset: the weekday column plus the centring slack. */
  left: number;
}

/** The geometry a caller that measures nothing gets (tests, first paint). */
export const DEFAULT_GEOMETRY: ActivityGeometry = {
  cellSize: DEFAULT_CELL_SIZE,
  cellGap: 1,
  monthStep: 1,
  top: 26,
  monthLabelSize: DEFAULT_MONTH_LABEL_PX,
  left: CALENDAR_LEFT,
};

/**
 * The calendar's geometry for a row of `width` px.
 *
 * A year is fifty-three week columns, so the cell is what the row can give:
 * `pitch = width / 53`, then `cell = pitch - 2·gap`, capped at 16. The gap is
 * subtracted rather than ignored because ECharts draws a cell's border *outside*
 * its `cellSize` - a 16 px cell with a 1.5 px border costs 19 px of the row.
 *
 * What is left over is split evenly, so the grid sits centred instead of
 * stretched or flush left, and the month names are stepped (never shrunk) to
 * whatever the resulting columns carry.
 */
export function calendarGeometryOf(width: number): ActivityGeometry {
  const usable = Math.max(0, width - CALENDAR_LEFT - CALENDAR_RIGHT);
  const pitch = Math.floor(usable / CALENDAR_WEEKS);
  const cellGap = pitch >= WIDE_GAP_FROM_PX ? WIDE_GAP_PX : NARROW_GAP_PX;
  const cellSize = Math.max(
    CALENDAR_MIN_CELL_PX,
    Math.min(CALENDAR_MAX_CELL_PX, pitch - Math.round(cellGap * 2)),
  );
  const gridWidth = CALENDAR_WEEKS * (cellSize + cellGap * 2);
  const left = CALENDAR_LEFT + Math.max(0, Math.round((usable - gridWidth) / 2));

  const monthLabelSize = DEFAULT_MONTH_LABEL_PX;
  const monthSpacing = gridWidth / CALENDAR_MONTHS;
  const labelWidth = monthLabelSize * MONTH_PX_PER_POINT;
  const monthStep = Math.max(1, Math.ceil((labelWidth * 1.15) / monthSpacing));

  return { cellSize, cellGap, monthStep, top: MONTH_BAND_PX, monthLabelSize, left };
}

/** The box the calendar needs - the month row, seven rows, a breath, the legend. */
export function calendarChartHeight(geometry: ActivityGeometry): number {
  return calendarLegendTop(geometry) + LEGEND_BAND_PX;
}

/** Where the legend's top edge sits, from the same geometry. */
export function calendarLegendTop(geometry: ActivityGeometry): number {
  return MONTH_BAND_PX + CALENDAR_ROWS * (geometry.cellSize + geometry.cellGap * 2) + LEGEND_GAP_PX;
}

/**
 * The calendar option over the activity days.
 *
 * Returns `null` when the block carries no days at all, so the caller shows
 * its own empty sentence instead of an empty year.
 */
export function toActivityOption(
  activity: unknown,
  spend: unknown,
  metric: ActivityMetric,
  texts: ActivityTexts,
  locale: string,
  reducedMotion = false,
  geometry: ActivityGeometry = DEFAULT_GEOMETRY,
): EChartsOption | null {
  if (activity === null || typeof activity !== "object") return null;
  const block = activity as Record<string, unknown>;

  const year = block["year"] !== null && typeof block["year"] === "object"
    ? (block["year"] as Record<string, unknown>)
    : null;
  const rawDays = year !== null && Array.isArray(year["days"]) ? year["days"] : block["days"];
  if (!Array.isArray(rawDays)) return null;

  const spendByDate = new Map(spendDaysOf(spend).map((day) => [day.date, day] as const));
  const days = (rawDays as unknown[])
    .filter((entry): entry is Record<string, unknown> => !!entry && typeof entry === "object")
    .map((entry) => dayOf(entry, spendByDate))
    .filter((day) => day.date !== "");
  if (days.length === 0) return null;

  const range = (block["range"] ?? {}) as Record<string, unknown>;
  const hasYear = year !== null;
  // The days fallback needs the block's own range, as the legacy view did:
  // without a range there is no calendar to place the days on.
  const from = hasYear && typeof year["from"] === "string"
    ? year["from"]
    : typeof range["from"] === "string" ? range["from"] : "";
  const to = hasYear && typeof year["to"] === "string"
    ? year["to"]
    : typeof range["to"] === "string" ? range["to"] : "";
  if (from === "" || to === "" || to < from) return null;

  /** The heat a day carries under the active metric. */
  const valueOf = (day: ActivityDay): number | null => {
    if (metric === "spend") {
      const rub = day.spendRub !== null ? day.spendRub : day.totalRub;
      return day.measured && rub !== null ? rub : null;
    }
    return day.actions !== null ? day.actions : 0;
  };

  const inRange = days.filter((day) => day.date >= from && day.date <= to);
  const values = inRange
    .map(valueOf)
    .filter((value): value is number => value !== null && value > 0);
  const steps = heatSteps(values);

  /** The day's tooltip, the legacy rows in the legacy order. */
  const tipOf = (day: ActivityDay): string => {
    const approx = day.estimated ? "\u2248 " : "";
    const rub = day.spendRub !== null ? day.spendRub : day.totalRub;
    const head = day.measured && rub !== null ? `${approx}${moneyCell(rub)} ${texts.unit}` : texts.notMeasured;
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
    }
    rows.push([texts.dispatches, day.dispatches === null ? DASH : String(day.dispatches)]);
    rows.push([texts.merged, day.merged === null ? DASH : String(day.merged)]);
    rows.push([texts.sessions, day.sessions === null ? DASH : String(day.sessions)]);
    rows.push([texts.requests, day.requests === null ? DASH : int(day.requests)]);
    rows.push([texts.gates, day.gates === null ? DASH : String(day.gates)]);
    rows.push([texts.creditsLabel, day.credits === null ? DASH : num(day.credits, 1)]);
    if (day.topRepos.length > 0) {
      rows.push([texts.topRepos, day.topRepos.slice(0, 3).join(", ")]);
    }
    const cells = rows
      .map(([label, value]) => `<div><dt style="opacity:.75">${label}</dt><dd>${value}</dd></div>`)
      .join("");
    return `<div style="display:flex;justify-content:space-between;gap:14px;font-weight:600">${day.date}<span>${head}</span></div><div style="display:grid;grid-template-columns:auto auto;gap:2px 10px;font-size:11px">${cells}</div>`;
  };

  // A cell exists for **every day of the declared window**, not only for the
  // days the payload mentioned: a quiet day is a cell with the empty fill, and
  // a day the payload never named is the same quiet cell without a tooltip.
  // The range is the block's own window, never the extent of the points it
  // carries - a sparse payload must not shrink the year to a fortnight.
  const byDate = new Map(inRange.map((day) => [day.date, day] as const));
  const data = dateRangeOf(from, to).map((date) => {
    const day = byDate.get(date);
    const value = day === undefined ? null : valueOf(day);
    const cell: { value: [string, number]; day?: ActivityDay; itemStyle: { color: string } } = {
      value: [date, value ?? 0],
      itemStyle: { color: colorFor(value ?? 0, steps) },
    };
    if (day !== undefined) cell.day = day;
    return cell;
  });

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "item",
      backgroundColor: INK.tooltipBg,
      borderColor: INK.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: INK.tooltipInk, fontSize: 11 },
      extraCssText: TOOLTIP_CSS,
      formatter: (params: unknown): string => {
        const day = (params as { data?: { day?: ActivityDay } }).data?.day;
        return day === undefined ? "" : tipOf(day);
      },
    },
    calendar: {
      // The year the block declares, not the span of the days it carried: a
      // payload with 78 active days still draws fifty-odd week columns, and
      // every other day of that window is a quiet cell (see `dateRangeOf`).
      range: [from, to],
      // The grid is laid out from the panel's left edge, one 12 px cell per
      // week: a year is 53 cells, so the box has to end inside the panel or
      // the last months paint past the right edge (measured at 1440: "РёСЋР»СЊ"
      // ran into "РёСЋвЂ¦" at the boundary, five month labels outside the host).
      // `left: 34` clears the weekday column; `right: 8` keeps the final month
      // label inside the panel. `top: 26` clears the month row.
      // `left` comes from the component (the weekday column plus whatever
      // centring the cells leave), `right` keeps the final month label inside
      // the panel; `top` centres the grid in the box after the month row.
      left: geometry.left,
      right: CALENDAR_RIGHT,
      top: geometry.top,
      cellSize: geometry.cellSize,
      splitLine: { show: false },
      itemStyle: { color: "rgba(0, 0, 0, 0)", borderColor: CELL_BORDER, borderWidth: geometry.cellGap },
      // The border in the page's own background color is the gap the legacy
      // grid drew between cells: contiguous ECharts cells read as one block
      // without it.
      dayLabel: {
        firstDay: 1,
        nameMap: ["", texts.weekdayMon, "", texts.weekdayWed, "", texts.weekdayFri, ""],
        color: INK.axisLabel,
        fontSize: 9,
      },
      // A month label is drawn from its first column and is wider than the gap
      // between two months, so at a phone width every label ran into its
      // neighbour and the row read as one word, "РЅРѕСЏР±.СЏРЅРІ.С„РµРІСЂ.РјР°СЂС‚вЂ¦". The
      // calendar has no `interval`, and with `left`/`right` pinned the cell
      // size cannot change the column spacing either - so the label is sized to
      // the space it actually gets, by the component (`monthFontSize`).
      monthLabel: {
        nameMap: monthNames(locale).map((name, index) => (index % geometry.monthStep === 0 ? name : "")),
        color: INK.axisLabel,
        fontSize: geometry.monthLabelSize,
        margin: 3,
      },
      yearLabel: { show: false },
    },
    series: [
      {
        type: "heatmap",
        coordinateSystem: "calendar",
        data,
      },
    ],
  };
}
