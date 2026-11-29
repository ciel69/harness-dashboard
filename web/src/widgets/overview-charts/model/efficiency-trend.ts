// Option builder and stats for the efficiency trend (frontend-vue item 19).
//
// The reading is the server's own (`summary.efficiency.trend`): segments the
// server already split by rubric version, a break date it names itself, and
// nothing the client joins across - two rubrics are not one curve, so the
// client draws each segment as its own series and never computes a difference
// over the break (the legacy `efficiencyTrend()` rules, kept).
//
// A block that is absent - or present without a `trend` - is the empty chart
// state, never a fallback series (Requirement 9.7: the trend reads the block,
// and an older server without it shows the sentence, not a curve of a rubric
// the payload never named).
//
// The stats row under the chart is the legacy `renderEfficiency` block: median
// and last over the day-level `eff` series, the rework share, the per-merge
// bill and the price coverage. They do not depend on the trend block, so a
// payload without `summary.efficiency` keeps them alive next to an empty
// chart.

import { compactNum, int, money, num } from "@/shared/lib";
import { esc } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";

import { chartMotion, spendDaysOf } from "./spend";

/** The chart's drawing colors, as hex from the page tokens. */
const LINE_COLOR = "#4db3ff"; // var(--accent)
const POS_COLOR = "#5fd38d"; // var(--pos)
const NEG_COLOR = "#ff7b7b"; // var(--neg)
const BREAK_COLOR = "#f5a524"; // var(--warn)
const AXIS_COLOR = "#93a4b8"; // var(--muted)
const GRID_COLOR = "#223142"; // var(--line)
const MEDIAN_COLOR = "#e8eef4"; // var(--text)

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
 * summary has one, and `null` for a gap. The two charts therefore share one
 * day axis - and one cursor group.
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

/** The trend the server split, as the chart reads it. */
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
 * without segments: all three are "the payload named no curve", which is the
 * empty chart state (never an exception, Requirement 9.7).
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

/** The median over every segment point the reading carries, drawable ones only. */
export function trendMedianOf(reading: TrendReading): number | null {
  const values = reading.segments
    .flatMap((segment) => segment.points)
    .map((point) => point.value)
    .filter((value): value is number => value !== null);
  return medianOf(values);
}

/** The sentences and the labeler the tooltip prints, resolved by the component. */
export interface TrendTexts {
  breakLabel: string;
  verTip: (version: string) => string;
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
 * The trend option: one line series per server segment (never joined across
 * the break or a gap), the median as a dashed line, and the break seam drawn
 * only when the payload names one (`break !== null`).
 *
 * `axis` is the shared day axis (`efficiencyDaysOf`), so the cursor group the
 * page hands to `BaseChart` moves the spend chart and this one together.
 *
 * Returns `null` when fewer than two drawable points exist - the caller shows
 * the "not enough days" sentence rather than a single floating point.
 */
export function toTrendOption(
  reading: TrendReading,
  axis: readonly string[],
  facts: ReadonlyMap<string, TrendFact>,
  texts: TrendTexts,
  reducedMotion = false,
): EChartsOption | null {
  const points = reading.segments.flatMap((segment) => segment.points);
  const drawable = points.filter((point) => point.value !== null);
  if (drawable.length < 2) return null;

  const median = trendMedianOf(reading);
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

  const byDate = new Map(reading.segments.flatMap((segment) => segment.points.map((point) => [point.date, point] as const)));

  /** The point at an axis date, or null: a gap breaks the line, never joins it. */
  const pointAt = (segment: TrendReading["segments"][number], date: string) =>
    segment.points.find((point) => point.date === date && point.value !== null) ?? null;

  const series = reading.segments.map((segment) => ({
    name: segment.version,
    type: "line" as const,
    connectNulls: false,
    symbol: "circle",
    symbolSize: 5,
    lineStyle: { color: LINE_COLOR, width: 2, opacity: 0.75 },
    itemStyle: { color: LINE_COLOR },
    data: axis.map((date) => {
      const point = pointAt(segment, date);
      if (point === null || point.value === null) return null;
      const fact = facts.get(date);
      const good = median !== null && point.value >= median;
      const data: Record<string, unknown> = {
        value: point.value,
        version: point.version,
        date,
        itemStyle: { color: good ? POS_COLOR : NEG_COLOR },
        fact: fact === undefined ? null : fact,
      };
      // The last drawable point of all: a ring and its percentage, so the
      // eye lands on where the series stands today.
      const isLast = point.date === drawable[drawable.length - 1].date;
      if (isLast) {
        data["symbolSize"] = 7;
        data["label"] = {
          show: true,
          position: "top",
          color: LINE_COLOR,
          fontSize: 10,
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
      lineStyle: { color: MEDIAN_COLOR, opacity: 0.45, type: "dashed", width: 1 },
      label: { show: false },
    });
  }
  const crossed = reading.break !== null && reading.boundary !== null && axis.includes(reading.boundary);
  if (crossed) {
    markLines.push({
      xAxis: reading.boundary,
      silent: true,
      symbol: "none",
      lineStyle: { color: BREAK_COLOR, opacity: 0.9, type: "dashed", width: 1.2 },
      label: { show: true, position: "end", color: BREAK_COLOR, fontSize: 10, formatter: texts.breakLabel },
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
  const tipOf = (date: string, point: { value: number | null; version: string } | null, fact: TrendFact | null): string => {
    const hasPoint = point !== null && point.value !== null;
    const badge = hasPoint ? badgeOf(point!.version, texts) : "";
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

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "axis",
      backgroundColor: "rgba(18, 28, 40, 0.96)",
      borderColor: GRID_COLOR,
      textStyle: { color: "#e8eef4", fontSize: 11 },
      formatter: (params: unknown): string => {
        const list = Array.isArray(params) ? params : [params];
        const first = list[0] as { dataIndex?: number; data?: Record<string, unknown> } | undefined;
        if (first === undefined) return "";
        const date = axis[first.dataIndex ?? 0] ?? "";
        const point = byDate.get(date) ?? null;
        const fact = (first.data?.["fact"] as TrendFact | null | undefined) ?? facts.get(date) ?? null;
        return tipOf(date, point, fact);
      },
    },
    // Legend in its own band above the plot (see `merged-fix.ts`): the default
    // vertical centring drops the version labels onto the x-axis row.
    legend: {
      data: reading.segments.map((segment) => segment.version),
      top: 0,
      left: 0,
      itemGap: 14,
      textStyle: { color: AXIS_COLOR, fontSize: 11 },
      itemWidth: 14,
      itemHeight: 2,
    },
    grid: { left: 42, right: 16, top: 44, bottom: 24 },
    xAxis: {
      type: "category",
      data: [...axis],
      boundaryGap: false,
      axisLine: { lineStyle: { color: GRID_COLOR } },
      axisLabel: { color: AXIS_COLOR, fontSize: 10.5, formatter: (value: string) => orDash(value.slice(5)) },
    },
    yAxis: {
      type: "value",
      min: lo,
      max: hi,
      splitLine: { lineStyle: { color: GRID_COLOR, type: "dashed" } },
      axisLabel: { color: AXIS_COLOR, fontSize: 10.5, formatter: (value: number) => `${Math.round(value)}%` },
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
