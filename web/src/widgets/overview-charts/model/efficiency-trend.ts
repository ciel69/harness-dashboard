// Option builder, stats and the direction measure for the efficiency panel
// (frontend-vue item 19, redesign-overview "Секция 4").
//
// **Two sources, one panel.** The rubric reading (`summary.efficiency.trend`,
// segments the server already split by rubric version) is the source the panel
// prefers, and nothing produces it yet. Until something does, the panel reads
// the daily series the payload actually carries - `summary.days[].eff`, five
// measured days of a fourteen-day window on the golden board - so the curve,
// the median line and the direction chip have something to say today. When
// `summary.efficiency` starts arriving the panel switches to it on its own; the
// daily series then stays as the fallback for a payload without the block. One
// switch, not a redesign: `trendViewOf` is the only place that decides.
//
// **The axis is the drawn days.** A day with no value is not a category: a gap
// must break the line, never stretch it, and `connectNulls: false` keeps that
// rule from the foundation. On the day series that means five dated categories
// rather than fourteen calendar ones, so the labels say which days the curve is
// made of. The rubric path keeps every date its segments name, nulls included,
// because there a gap inside a segment is a real absence.
//
// **Median and direction read the same points.** Both are computed from the
// drawn points of the visible window of the current series (`windowPointsOf`),
// so the dashed line, its label and the chip cannot disagree with each other.
// The median is the middle of that window, not of the whole history: change the
// range and the reference moves with it.
//
// The five statistics under the chart are the legacy `renderEfficiency` block:
// median and last over the day-level `eff` series, the rework share, the
// per-merge bill and the price coverage. They do not depend on either series
// source, so a panel without a curve still answers.

import { compactNum, int, money, num } from "@/shared/lib";
import { esc } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";

import { chartMotion, INK, spendDaysOf, TOOLTIP_CSS } from "./spend";

/** The area under a line: the accent at 26 % at the top, gone at the baseline. */
const AREA_STOPS = [
  { offset: 0, color: "rgba(205, 245, 100, 0.26)" },
  { offset: 0.55, color: "rgba(205, 245, 100, 0.07)" },
  { offset: 1, color: "rgba(205, 245, 100, 0)" },
];

/**
 * The fill under a single-series line, as ECharts' own gradient object.
 *
 * Data ink, so it may only use the series' hue - no second colour, no neutral
 * wash. ECharts builds the area from the curve it has already drawn, so the
 * fill's edge and the stroke coincide by construction. The gradient is for line
 * areas only: bars, the violations bars and the heatmap never take one.
 */
const AREA_FILL = {
  type: "linear" as const,
  x: 0,
  y: 0,
  x2: 0,
  y2: 1,
  colorStops: AREA_STOPS,
};

const DASH = "\u2014";

/** A finite number, or null. */
function finite(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/** The legacy `medianOf`: the middle of the finite values, or their mean. */
function medianOf(values: readonly number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/** One bucket of `summary.days`, the facts the trend's tooltip prints. */
export interface TrendFact {
  merged: number | null;
  total: number | null;
  fix: number | null;
  workCount: number | null;
  workSum: number | null;
  contTasks: number | null;
  violationRows: number | null;
  pricedMerged: number | null;
  cost: number | null;
  tokens: number | null;
  tokensMerged: number | null;
}

/**
 * The day-level efficiency series, ported from `efficiencyDays()`: the spend
 * chart's own dates as the axis, each carrying the day's `eff` when the
 * summary has one, and `null` for a gap.
 */
export interface EffDay {
  start: string;
  eff: number | null;
}

/**
 * `summary.days` as an axis of day facts, keyed by the bucket's own date.
 *
 * A bucket without a date reads as nothing at all; the tooltip then prints the
 * dash row for that day instead of a fact the payload never carried.
 */
export function trendFactsOf(summaryDays: unknown): Map<string, TrendFact> {
  const facts = new Map<string, TrendFact>();
  if (!Array.isArray(summaryDays)) return facts;
  for (const entry of summaryDays) {
    if (!entry || typeof entry !== "object") continue;
    const bucket = entry as Record<string, unknown>;
    const start = typeof bucket["start"] === "string" ? bucket["start"] : null;
    if (start === null) continue;
    facts.set(start, {
      merged: finite(bucket["merged"]),
      total: finite(bucket["total"]),
      fix: finite(bucket["fix"]),
      workCount: finite(bucket["workCount"]),
      workSum: finite(bucket["workSum"]),
      contTasks: finite(bucket["contTasks"]),
      violationRows: finite(bucket["violationRows"]),
      pricedMerged: finite(bucket["pricedMerged"]),
      cost: finite(bucket["cost"]),
      tokens: finite(bucket["tokens"]),
      tokensMerged: finite(bucket["tokensMerged"]),
    });
  }
  return facts;
}

/**
 * The day axis the trend shares with the spend chart: the spend days' dates
 * with the day-level `eff`, falling back to the summary's own dated buckets
 * when the payload carries no spend days (the legacy rule, so an older
 * server still gives the trend an axis).
 */
export function efficiencyDaysOf(spend: unknown, summaryDays: unknown): EffDay[] {
  const spendDates = spendDaysOf(spend).map((day) => day.date);
  const effByDate = new Map<string, number | null>();
  if (Array.isArray(summaryDays)) {
    for (const entry of summaryDays) {
      if (!entry || typeof entry !== "object") continue;
      const bucket = entry as Record<string, unknown>;
      const start = typeof bucket["start"] === "string" ? bucket["start"] : null;
      if (start === null) continue;
      effByDate.set(start, finite(bucket["eff"]));
    }
  }
  if (spendDates.length === 0) {
    return [...effByDate.entries()]
      .filter((entry): entry is [string, number] => entry[1] !== null)
      .map(([start, eff]) => ({ start, eff }));
  }
  return spendDates.map((date) => ({ start: date, eff: effByDate.get(date) ?? null }));
}

/** The trend the server split by rubric version, as the chart reads it. */
export interface TrendReading {
  /** The rubric the last segment was scored by - the badge at the value. */
  version: string;
  /** One entry per server segment, its points carrying their own versions. */
  segments: Array<{
    version: string;
    points: Array<{ date: string; value: number | null; version: string }>;
  }>;
  /** The `v1 -> v2` switch date, or null when the window never crossed one. */
  break: string | null;
  /** Where the break seam is drawn; null without a break. */
  boundary: string | null;
}

/**
 * Reads `summary.efficiency` into the chart's reading.
 *
 * Returns `null` for an absent block, a block without a `trend`, or a `trend`
 * without segments: all three are "the payload named no curve" (Requirement
 * 9.7), and the panel falls through to the daily series.
 */
export function efficiencyReadingOf(efficiency: unknown): TrendReading | null {
  if (efficiency === null || typeof efficiency !== "object") return null;
  const block = efficiency as Record<string, unknown>;
  const trend = block["trend"];
  if (trend === null || typeof trend !== "object") return null;
  const wire = trend as Record<string, unknown>;
  if (!Array.isArray(wire["segments"]) || wire["segments"].length === 0) return null;

  const blockVersion = typeof block["version"] === "string" && block["version"] ? block["version"] : null;
  const segments: TrendReading["segments"] = [];
  for (const rawSegment of wire["segments"]) {
    if (!Array.isArray(rawSegment)) continue;
    const points: TrendReading["segments"][number]["points"] = [];
    for (const rawPoint of rawSegment) {
      if (!rawPoint || typeof rawPoint !== "object") continue;
      const point = rawPoint as Record<string, unknown>;
      const date = typeof point["date"] === "string" ? point["date"] : null;
      if (date === null) continue;
      const version =
        typeof point["version"] === "string" && point["version"] ? point["version"] : "v1";
      points.push({ date, value: finite(point["value"]), version });
    }
    if (points.length === 0) continue;
    const version = points[0].version || blockVersion || "v1";
    segments.push({ version, points });
  }
  if (segments.length === 0) return null;

  const latest = segments[segments.length - 1].version;
  const boundary = typeof wire["boundary"] === "string" ? wire["boundary"] : null;
  const breakDate = typeof wire["break"] === "string" ? wire["break"] : null;
  return {
    version: latest || blockVersion || "v1",
    segments,
    break: breakDate,
    boundary,
  };
}

/** One drawn line of the panel: a rubric segment, or the whole day series. */
export interface TrendSeries {
  /** The legend caption; empty for the day series, which needs no legend. */
  name: string;
  /** The rubric version the points were scored by; null on the day series. */
  version: string | null;
  points: Array<{ date: string; value: number | null }>;
}

/** What the panel draws, whichever source it came from. */
export interface TrendView {
  series: TrendSeries[];
  /** The visible window, in order: one category per date the series names. */
  axis: string[];
  /** Where the series came from - the panel's own badge reads it. */
  source: "rubric" | "days";
  /** The `v1 -> v2` switch the payload named, and where its seam is drawn. */
  break: string | null;
  boundary: string | null;
}

/**
 * The view the panel draws: the rubric reading when the payload carries one,
 * the daily series otherwise (see the header). Returns `null` when neither
 * source names a single drawable day - that is the empty panel, never a curve
 * invented from nothing.
 */
export function trendViewOf(efficiency: unknown, spend: unknown, summaryDays: unknown): TrendView | null {
  const reading = efficiencyReadingOf(efficiency);
  if (reading !== null) {
    const axis: string[] = [];
    for (const segment of reading.segments) {
      for (const point of segment.points) {
        if (!axis.includes(point.date)) axis.push(point.date);
      }
    }
    const series = reading.segments.map((segment) => ({
      name: segment.version,
      version: segment.version,
      points: segment.points.map((point) => ({ date: point.date, value: point.value })),
    }));
    return { series, axis, source: "rubric", break: reading.break, boundary: reading.boundary };
  }

  const days = efficiencyDaysOf(spend, summaryDays).filter((day) => day.eff !== null);
  if (days.length === 0) return null;
  return {
    series: [
      {
        name: "",
        version: null,
        points: days.map((day) => ({ date: day.start, value: day.eff })),
      },
    ],
    axis: days.map((day) => day.start),
    source: "days",
    break: null,
    boundary: null,
  };
}

/** One value of the current series, with its place in the window and in time. */
export interface WindowPoint {
  /** The day's ordinal among the axis categories - the order the chart draws. */
  position: number;
  /** Days since the window's first drawn day - what the slope is measured per. */
  day: number;
  date: string;
  value: number;
}

/** "2026-11-07" as milliseconds, or null when the date does not read. */
function dayStamp(date: string): number | null {
  const stamp = Date.parse(`${date}T00:00:00Z`);
  return Number.isFinite(stamp) ? stamp : null;
}

/**
 * The drawn points of the current series, in the window's own order.
 *
 * "Current" is the last segment: two rubrics are not one curve, so a median or
 * a slope gathered across a `v1 -> v2` seam would measure the ruler's change
 * rather than the work. On the day series there is one segment and this is all
 * of it.
 *
 * `day` is the distance in calendar days from the first drawn point, not the
 * position among the drawn points: five measured days spread over thirteen
 * calendar days are thirteen days apart, and reading them as five adjacent
 * categories would inflate a slope roughly threefold. `position` keeps the
 * drawing order, which is all the chart needs.
 */
export function windowPointsOf(view: TrendView): WindowPoint[] {
  const series = view.series[view.series.length - 1];
  if (series === undefined) return [];
  const order = new Map(view.axis.map((date, index) => [date, index] as const));
  const drawn: Array<{ position: number; date: string; value: number }> = [];
  for (const point of series.points) {
    const position = order.get(point.date);
    if (position === undefined || point.value === null) continue;
    drawn.push({ position, date: point.date, value: point.value });
  }
  drawn.sort((left, right) => left.position - right.position);

  const first = drawn.length > 0 ? dayStamp(drawn[0].date) : null;
  return drawn.map((point, index) => {
    const stamp = dayStamp(point.date);
    const day = first === null || stamp === null ? index : Math.round((stamp - first) / 86_400_000);
    return { ...point, day };
  });
}

/** The median of the window's drawn points, or null with nothing to measure. */
export function windowMedianOf(view: TrendView): number | null {
  return medianOf(windowPointsOf(view).map((point) => point.value));
}

/**
 * The slope a direction is read from: index points per calendar day, by least
 * squares over the window's drawn points.
 *
 * The last point alone is a bad measure of direction - it jumps - while a fit
 * over the whole window survives an outlier at its edge.
 */
export function slopeOf(points: readonly WindowPoint[]): number | null {
  if (points.length < 2) return null;
  const meanDay = points.reduce((sum, point) => sum + point.day, 0) / points.length;
  const meanValue = points.reduce((sum, point) => sum + point.value, 0) / points.length;
  let covariance = 0;
  let variance = 0;
  for (const point of points) {
    covariance += (point.day - meanDay) * (point.value - meanValue);
    variance += (point.day - meanDay) ** 2;
  }
  return variance === 0 ? null : covariance / variance;
}

/** The smallest slope that reads as a change rather than a flat line. */
export const FLAT_THRESHOLD = 0.6;

/** The fewest points a slope can be called a trend from. */
export const MIN_DIRECTION_POINTS = 3;

/** Which way the window is going, and by how much per day. */
export interface TrendDirection {
  dir: "up" | "down" | "flat";
  /** The signed slope, in index points per day. */
  slope: number;
  /** How many days carried a value - the window the chip describes. */
  days: number;
}

/**
 * The window's direction, or `null` when it cannot be called one: two points
 * are not a trend, and drawing an arrow from them would state a fact the data
 * does not hold. `abs(slope) < FLAT_THRESHOLD` is "flat" - the band a reader
 * cannot tell from a horizontal line.
 */
export function directionOf(points: readonly WindowPoint[]): TrendDirection | null {
  if (points.length < MIN_DIRECTION_POINTS) return null;
  const slope = slopeOf(points);
  if (slope === null) return null;
  const dir = Math.abs(slope) < FLAT_THRESHOLD ? "flat" : slope > 0 ? "up" : "down";
  return { dir, slope, days: points.length };
}

/** The sentences and the labeler the tooltip prints, resolved by the component. */
export interface TrendTexts {
  breakLabel: string;
  verTip: (version: string) => string;
  /** The dashed reference line's own caption, e.g. `median 71%`. */
  medianLine: (value: string) => string;
  detailMerged: string;
  detailRework: string;
  detailUnder30: string;
  detailCont: string;
  detailViol: string;
  detailCost: string;
  detailTokens: string;
  factorTimeValue: (n: string) => string;
  points: string;
  vsMedian: string;
}

/** The rubric badge: the version at the value it scored, as the legacy `.ver` chip. */
function badgeOf(version: string, texts: TrendTexts): string {
  return `<span class="ver" title="${esc(texts.verTip(version))}">${esc(version)}</span>`;
}

/** "merged 1 / 4" and friends: the dash when the payload never carried the fact. */
function orDash(value: string): string {
  return value === "" ? DASH : value;
}

/**
 * The trend option: one line per series (never joined across the break or a
 * gap), the window's median as a dashed reference, and the break seam drawn
 * only when the payload names a break inside the axis.
 *
 * Every line is smoothed with `smoothMonotone: 'x'` - a monotone cubic fit
 * cannot rise above the larger of two neighbouring points or fall below the
 * smaller, so the curve never claims a month that did not happen (foundation,
 * "Сглаживание линий"). `smooth: true` is banned for exactly that reason: it
 * means 0.5 and overshoots.
 *
 * Returns `null` when fewer than two drawable points exist - the caller shows
 * the "not enough days" sentence rather than a single floating point.
 */
export function toTrendOption(
  view: TrendView,
  facts: ReadonlyMap<string, TrendFact>,
  texts: TrendTexts,
  reducedMotion = false,
): EChartsOption | null {
  const drawable = view.series
    .flatMap((series) => series.points)
    .filter((point) => point.value !== null);
  if (drawable.length < 2) return null;

  const window = windowPointsOf(view);
  const median = medianOf(window.map((point) => point.value));
  const values = drawable.map((point) => point.value as number);

  /* The 45-75 band on a 0-100 axis is a straight line; the window is padded
   * and rounded so the shape reads, while labels keep real percentages - the
   * legacy calculation, kept digit for digit. */
  let lo = Math.max(0, Math.floor((Math.min(...values) - 8) / 10) * 10);
  let hi = Math.min(100, Math.ceil((Math.max(...values) + 8) / 10) * 10);
  if (hi - lo < 30) {
    const centre = (hi + lo) / 2;
    lo = Math.max(0, Math.round((centre - 15) / 5) * 5);
    hi = Math.min(100, lo + 30);
  }

  const byDate = new Map(
    view.series.flatMap((series) =>
      series.points.map((point) => [point.date, { value: point.value, version: series.version }] as const),
    ),
  );
  const lastDate = drawable[drawable.length - 1].date;

  /** The point at an axis date, or null: a gap breaks the line, never joins it. */
  const pointAt = (series: TrendSeries, date: string) =>
    series.points.find((point) => point.date === date && point.value !== null) ?? null;

  const series = view.series.map((entry) => ({
    name: entry.name,
    type: "line" as const,
    connectNulls: false,
    // A marker on every day turns a 40-day line into a dotted one; above that
    // the markers are only shown under the cursor.
    showSymbol: entry.points.length <= 40,
    symbol: "circle",
    symbolSize: 5,
    smooth: 0.35,
    smoothMonotone: "x" as const,
    emphasis: { scale: false },
    lineStyle: {
      color: INK.accent,
      width: 2,
      shadowBlur: 14,
      shadowColor: INK.glow,
    },
    itemStyle: { color: INK.accent, borderColor: INK.panel, borderWidth: 1 },
    // Light falling on the data: the accent's own hue under the curve, densest
    // at the top of the plot and gone at the baseline. The reference line is
    // drawn over it, and the label of that line keeps its panel-coloured plate
    // so no word sits on the fill.
    areaStyle: { color: AREA_FILL },
    data: view.axis.map((date) => {
      const point = pointAt(entry, date);
      if (point === null || point.value === null) return null;
      const fact = facts.get(date);
      // The value owns the status ink, the series owns the line (foundation,
      // "Чернила графиков", пункт 2): a day above the median is green, a day
      // under it is red, and the line between them stays the chart's own colour.
      const good = median !== null && point.value >= median;
      const data: Record<string, unknown> = {
        value: point.value,
        version: entry.version,
        date,
        itemStyle: { color: good ? INK.pos : INK.neg },
        fact: fact === undefined ? null : fact,
      };
      // The last drawable day of all: a ring and its plate, so the eye lands on
      // where the series stands today. The plate is the one filled accent mark
      // this chart owns.
      if (date === lastDate) {
        data["symbolSize"] = 7;
        data["label"] = {
          show: true,
          position: "top",
          distance: 6,
          // The design's own pair: the accent plate with `--bg` text (16,05 : 1).
          color: INK.bg,
          backgroundColor: INK.accent,
          borderRadius: 4,
          padding: [2, 5],
          fontSize: 10,
          fontWeight: 600,
          formatter: `${num(point.value, 0)}%`,
        };
      }
      return data;
    }),
  }));

  const markLines: Array<Record<string, unknown>> = [];
  if (median !== null) {
    markLines.push({
      yAxis: median,
      silent: true,
      symbol: "none",
      lineStyle: { color: INK.gray, opacity: 1, type: [5, 4], width: 1 },
      label: {
        show: true,
        position: "insideEndTop",
        color: INK.gray,
        fontSize: 10,
        // A plate in the panel's own fill, so the dashes never run through the
        // word: at a phone width the curve swings across the reference's right
        // end, and a label printed straight over it reads as part of the line.
        backgroundColor: INK.panel,
        padding: [2, 4],
        borderRadius: 3,
        formatter: texts.medianLine(num(median, 0)),
      },
    });
  }
  const crossed =
    view.break !== null && view.boundary !== null && view.axis.includes(view.boundary);
  if (crossed) {
    markLines.push({
      xAxis: view.boundary,
      silent: true,
      symbol: "none",
      lineStyle: { color: INK.gray, opacity: 1, type: [5, 4], width: 1 },
      label: { show: true, position: "end", color: INK.gray, fontSize: 10, formatter: texts.breakLabel },
    });
  }
  if (markLines.length > 0) {
    (series[0] as Record<string, unknown>)["markLine"] = {
      silent: true,
      symbol: "none",
      data: markLines,
    };
  }

  /** One day's tip: the head with the score and its rubric badge, the delta
   * against the median, and the facts the day carried. */
  const tipOf = (date: string, point: { value: number | null; version: string | null } | null, fact: TrendFact | null): string => {
    const hasPoint = point !== null && point.value !== null;
    const badge = hasPoint && point!.version !== null ? badgeOf(point!.version, texts) : "";
    const head = hasPoint ? `${num(point!.value, 1)}%${badge}` : DASH;
    const cells: Array<[string, string]> = [];
    if (!hasPoint) {
      cells.push([texts.detailMerged, DASH]);
    } else if (fact !== null) {
      const share = (part: number | null, whole: number | null): string =>
        whole && whole > 0 ? `${Math.round((100 * (part ?? 0)) / whole)}%` : DASH;
      const work =
        fact.workCount !== null && fact.workCount >= 5 && fact.workSum !== null
          ? texts.factorTimeValue(num(fact.workSum / fact.workCount, 0))
          : null;
      cells.push([texts.detailMerged, `${int(fact.merged)} / ${int(fact.total)}`]);
      cells.push([texts.detailRework, `${int(fact.fix)} \u00b7 ${share(fact.fix, fact.total)}`]);
      cells.push([texts.detailUnder30, work === null ? DASH : work]);
      cells.push([texts.detailCont, `${int(fact.contTasks)} \u00b7 ${share(fact.contTasks, fact.total)}`]);
      cells.push([texts.detailViol, `${int(fact.violationRows)} \u00b7 ${share(fact.violationRows, fact.total)}`]);
      cells.push([texts.detailCost, fact.pricedMerged !== null && fact.pricedMerged > 0 && fact.cost !== null ? money(fact.cost) : DASH]);
      cells.push([texts.detailTokens, fact.tokensMerged !== null && fact.tokensMerged > 0 && fact.tokens !== null ? compactNum(fact.tokens) : DASH]);
    } else {
      cells.push([texts.detailMerged, DASH]);
    }
    let delta = "";
    if (hasPoint && median !== null && point!.value !== null) {
      const d = (point!.value as number) - median;
      const sign = d >= 0 ? "\u25b2" : "\u25bc";
      delta = `<div style="font-size:10px;opacity:.8">${sign} ${num(Math.abs(d), 1)} ${esc(texts.points)} ${esc(texts.vsMedian)}</div>`;
    }
    const rows = cells
      .map(([label, value]) => `<div><dt style="opacity:.75">${esc(label)}</dt><dd>${esc(value)}</dd></div>`)
      .join("");
    return `<div style="display:flex;justify-content:space-between;gap:14px;font-weight:600">${esc(date)}<span>${head}</span></div>${delta}<div style="display:grid;grid-template-columns:auto auto;gap:2px 10px;font-size:11px">${rows}</div>`;
  };

  const named = view.series.filter((entry) => entry.name !== "");

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "axis",
      backgroundColor: INK.tooltipBg,
      borderColor: INK.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: INK.tooltipInk, fontSize: 11 },
      extraCssText: TOOLTIP_CSS,
      axisPointer: {
        type: "line",
        lineStyle: { color: INK.pointer, width: 1 },
      },
      formatter: (params: unknown): string => {
        const list = Array.isArray(params) ? params : [params];
        const first = list[0] as { dataIndex?: number; data?: Record<string, unknown> } | undefined;
        if (first === undefined) return "";
        const date = view.axis[first.dataIndex ?? 0] ?? "";
        const point = byDate.get(date) ?? null;
        const fact = (first.data?.["fact"] as TrendFact | null | undefined) ?? facts.get(date) ?? null;
        return tipOf(date, point, fact);
      },
    },
    // The legend appears only when the panel really has two named lines (the
    // rubric seams). The day series is one unnamed line: a legend for it would
    // label the only thing on the canvas with its own colour.
    ...(named.length > 1
      ? {
          legend: {
            // Its own band above the plot (see `merged-fix.ts`): the default
            // vertical centring drops the version labels onto the x-axis row.
            data: named.map((entry) => entry.name),
            top: 0,
            left: 0,
            itemGap: 14,
            textStyle: { color: INK.axisLabel, fontSize: 11 },
            itemWidth: 14,
            itemHeight: 2,
          },
        }
      : {}),
    grid: { left: 42, right: 16, top: named.length > 1 ? 44 : 16, bottom: 24 },
    xAxis: {
      type: "category",
      data: [...view.axis],
      boundaryGap: false,
      axisLine: { lineStyle: { color: INK.axisLine } },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5, formatter: (value: string) => orDash(value.slice(5)) },
    },
    yAxis: {
      type: "value",
      min: lo,
      max: hi,
      splitLine: { lineStyle: { color: INK.splitLine, type: "dashed" } },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5, formatter: (value: number) => `${Math.round(value)}%` },
    },
    series,
  };
}

/** The five stats the panel prints under the chart, all dash-safe. */
export interface EfficiencyStats {
  median: number | null;
  medianDays: number;
  last: { date: string; eff: number } | null;
  delta: number | null;
  fixShareValue: number | null;
  fixShareLimit: number | null;
  perMergedRub: number | null;
  pricedMergedTasks: number | null;
  coveragePct: number | null;
  pricedTasks: number | null;
  tasksWithCostField: number | null;
}

/**
 * The legacy stat row: median and last over the day-level `eff` series, the
 * rework share, the per-merge bill and the price coverage. A summary without
 * the blocks still answers - every figure a block did not carry is `null` and
 * prints the dash, never a zero (Requirement 4.5).
 */
export function efficiencyStatsOf(summary: unknown): EfficiencyStats {
  if (summary === null || typeof summary !== "object") {
    return {
      median: null,
      medianDays: 0,
      last: null,
      delta: null,
      fixShareValue: null,
      fixShareLimit: null,
      perMergedRub: null,
      pricedMergedTasks: null,
      coveragePct: null,
      pricedTasks: null,
      tasksWithCostField: null,
    };
  }
  const block = summary as Record<string, unknown>;

  const days = efficiencyDaysOf(block["spend"], block["days"]).filter((day) => day.eff !== null);
  const median = medianOf(days.map((day) => day.eff as number));
  const last = days.length > 0 ? { date: days[days.length - 1].start, eff: days[days.length - 1].eff as number } : null;
  const delta = median !== null && last !== null ? last.eff - median : null;

  const fixShare = (block["fixShare"] ?? {}) as Record<string, unknown>;
  const cost = (block["cost"] ?? {}) as Record<string, unknown>;

  return {
    median,
    medianDays: days.length,
    last,
    delta,
    fixShareValue: finite(fixShare["value"]),
    fixShareLimit: finite(fixShare["limit"]),
    perMergedRub: finite(cost["perMergedRub"]),
    pricedMergedTasks: finite(cost["pricedMergedTasks"]),
    coveragePct: finite(cost["coveragePct"]),
    pricedTasks: finite(cost["pricedTasks"]),
    tasksWithCostField: finite(cost["tasksWithCostField"]),
  };
}
