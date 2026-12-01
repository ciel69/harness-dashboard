// Option builder for `otel-cost`: stacked columns by `currency`, no total series,
// and `null` for missing points so gaps never pretend to be zero money (R7.1,
// R7.2, R7.4, R8.1).
//
// The ink is the foundation's, not this file's: `shared/ui/chart/ink.ts` owns
// every value a chart draws with, because a hex pasted into a slice is exactly
// how a page keeps the palette of the previous direction. A currency is a part
// of one total, so the currencies take the ordered ramp from its first step -
// the order never follows the biggest part of a bucket, so a colour means the
// same currency on every column - and the chart's chrome (axes, grid, labels,
// tooltip) sits on the panel's own scale.

import type { PromSeries } from "@/shared/api";
import { localClock, moneyCell } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";
import { BAR_TOP_RADIUS, chartMotion, INK, rampStep, TOOLTIP_CSS } from "@/shared/ui/chart";

function parsePoint(raw: unknown): number | null {
  if (raw === null || raw === undefined || raw === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

/**
 * The stable identity of a currency that was never named.
 *
 * A series is identified by this key **in every language**: the legend's word
 * («валюта не указана» / "currency not stated") is a label drawn on top of it,
 * never the key itself. Using the translated sentence as the key would rename
 * the series the moment a reader switches language - a new series identity, a
 * restarted entry animation and a second legend entry for one sum of money.
 */
const MISSING_CURRENCY = "missing-currency";

/**
 * The key a cost series is identified by, in any language.
 *
 * The producer writes `currency="unknown"` on series it could not attribute
 * (measured 2026-11-29: the live cost series carries exactly that label), and a
 * missing label is Prometheus's other spelling of the same nothing; both take
 * `MISSING_CURRENCY`. Any real value - `USD`, `RUB` - is the key verbatim.
 */
function currencyKeyOf(raw: string | undefined): string {
  const value = (raw ?? "").trim();
  if (value === "" || value.toLowerCase() === "unknown") return MISSING_CURRENCY;
  return value;
}

/** The word the legend prints for a key: the currency, or what it is not. */
function currencyLabelOf(key: string, currencyMissing: string): string {
  return key === MISSING_CURRENCY ? currencyMissing : key;
}

/**
 * One spelling of a moment on this page: `localClock`, the time of day in the
 * reader's own zone ("15:26"). The bucket's epoch seconds are the instant; the
 * frozen `shortTime` would print the same moment in UTC, three hours behind on
 * a Moscow machine.
 */
function axisLabelOf(sec: number): string {
  return localClock(new Date(sec * 1000).toISOString());
}

/**
 * The data of one stack part, with the value end rounded only where this part
 * is the outermost drawn segment of its bucket.
 *
 * ECharts takes a radius per data item, and a radius on every segment would
 * read as a chain of pills, so only the top of the whole column is rounded.
 *
 * The 1 px panel-coloured separator between two parts is drawn **only when
 * there are two parts to separate**. A six-hour window at a 90 s step is 240
 * buckets - about 1.5 px a column in a 450 px panel - and a 1 px border on each
 * side of such a column paints the whole column in the panel's own colour: the
 * cost chart drew nothing at all over a window that really had money in it
 * (measured 2026-11-29). One part needs no separator, so it gets no border.
 */
function stackData(
  parts: ReadonlyArray<ReadonlyArray<number | null>>,
  index: number,
  separated: boolean,
): Array<number | { value: number; itemStyle: Record<string, unknown> } | null> {
  return parts[index].map((value, bucket) => {
    if (value === null) return null;
    const top = parts.reduce((last, part, partIndex) => (part[bucket] !== null ? partIndex : last), -1);
    if (top !== index) return value;
    return {
      value,
      itemStyle: {
        color: rampStep(index),
        borderColor: INK.panel,
        borderWidth: separated ? 1 : 0,
        borderRadius: BAR_TOP_RADIUS,
      },
    };
  });
}

/**
 * The money string a tooltip line prints for one stacked part.
 *
 * ECharts hands the tooltip the point exactly as it sits in `data`, and the
 * rounded top of a stack is an object (`{ value, itemStyle }`), so the value is
 * unwrapped before the shared trio sees it. A gap is `null` and prints the
 * formatter's dash, never `undefined`.
 */
function tooltipValue(value: unknown): string {
  if (Array.isArray(value)) return moneyCell(value[value.length - 1]);
  if (typeof value === "object" && value !== null) {
    return moneyCell((value as { value?: unknown }).value);
  }
  return moneyCell(value);
}

/**
 * Turns a Prometheus matrix answer into an ECharts stacked bar option with one
 * series per distinct `currency` value and no summed total series.
 *
 * Returns `null` when there are no series or no finite points, so the caller
 * falls through to the empty state block instead of drawing a zero axis.
 *
 * Two label rules, measured on the live stack (2026-11-29):
 *
 *   * a series whose `currency` label is missing is **not** called `unknown` in
 *     the legend - `unknown` is Prometheus's spelling of an absent value, not a
 *     word a reader can use. It is keyed `MISSING_CURRENCY` and labelled
 *     `currencyMissing` («валюта не указана»), and the series is kept: the money
 *     was spent, only its unit was not named;
 *   * a currency whose every point in the window is zero draws no column and
 *     earns no legend entry, so its name is not listed for nothing.
 *
 * `reducedMotion` turns the entry growth off; the caller reads the media query.
 */
export function toCostOption(
  series: readonly PromSeries[] | null | undefined,
  reducedMotion = false,
  currencyMissing = "unknown",
): EChartsOption | null {
  if (!series || series.length === 0) return null;

  const byCurrency = new Map<string, Map<number, number>>();

  for (const item of series) {
    const currency = currencyKeyOf(item.metric?.currency);
    const points = item.values ?? (item.value ? [item.value] : []);
    let bucket = byCurrency.get(currency);
    for (const [ts, raw] of points) {
      const value = parsePoint(raw);
      if (value === null || !Number.isFinite(ts)) continue;
      if (!bucket) {
        bucket = new Map<number, number>();
        byCurrency.set(currency, bucket);
      }
      bucket.set(ts, (bucket.get(ts) ?? 0) + value);
    }
  }

  // A currency that moved nothing in this window is not a stack part: keeping
  // it would put a name in the legend over a column the reader cannot see.
  for (const [currency, bucket] of byCurrency) {
    if ([...bucket.values()].every((value) => value === 0)) byCurrency.delete(currency);
  }

  // The axis is the buckets the surviving currencies were measured at, so a
  // dropped currency leaves no empty slot behind it.
  const timestamps = new Set<number>();
  for (const bucket of byCurrency.values()) {
    for (const ts of bucket.keys()) timestamps.add(ts);
  }

  if (timestamps.size === 0 || byCurrency.size === 0) return null;

  const sortedTs = [...timestamps].sort((a, b) => a - b);
  const categories = sortedTs.map(axisLabelOf);
  const currencies = [...byCurrency.keys()];
  const currencyLabels = currencies.map((key) => currencyLabelOf(key, currencyMissing));

  const parts = currencies.map((currency) => {
    const bucket = byCurrency.get(currency)!;
    return sortedTs.map((ts) => (bucket.has(ts) ? bucket.get(ts)! : null));
  });

  const echartsSeries = currencies.map((currency, index) => ({
    // The key ECharts matches a series by, and the word the legend prints:
    // `id` never changes with the language, `name` is the reader's.
    id: currency,
    name: currencyLabels[index],
    type: "bar" as const,
    stack: "currency",
    connectNulls: false,
    itemStyle: {
      color: rampStep(index),
      borderColor: INK.panel,
      borderWidth: parts.length > 1 ? 1 : 0,
    },
    data: stackData(parts, index, parts.length > 1),
  }));

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "axis",
      backgroundColor: INK.tooltipBg,
      borderColor: INK.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: INK.tooltipInk, fontSize: 11 },
      extraCssText: TOOLTIP_CSS,
      // The tooltip prints the point in the same digits as the axis under it:
      // without this ECharts shows the raw value (`0.0045`), so one number
      // would read two ways on one panel (R2.7).
      valueFormatter: tooltipValue,
    },
    // The legend keeps its own band above the plot (`grid.top`), and its
    // swatches are dots: nothing on this board keeps a square corner. Its
    // entries are the labels - the same words the series carry - so a legend
    // entry and its series can never spell one currency two ways.
    legend: {
      data: currencyLabels,
      icon: "circle",
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 16,
      top: 0,
      left: 0,
      textStyle: { color: INK.axisLabel, fontSize: 11 },
    },
    // `right` is the room the last axis label needs, not a taste: the last
    // bucket's tick sits on the plot's right edge and its label is centred on
    // it. The label is a clock time («15:26», ~30 px at 10.5 px), so half of it
    // plus air is 24 px; the 52 px this chart used to take belonged to the
    // "2026-11-29 11:11" caption that `shortTime` printed, and at 16 px that
    // one was cut in half at the panel's edge (measured at 1440).
    grid: { left: 48, right: 24, top: 44, bottom: 28 },
    xAxis: {
      type: "category",
      data: categories,
      axisLine: { lineStyle: { color: INK.axisLine } },
      axisTick: { show: false },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5 },
    },
    yAxis: {
      type: "value",
      splitLine: { lineStyle: { color: INK.splitLine, type: "dashed" } },
      // Money on the axis: the shared trio's digit half (grouping, comma,
      // three decimals below one), never a raw float like `0.0045`.
      axisLabel: { color: INK.axisLabel, fontSize: 10.5, formatter: (value: number) => moneyCell(value) },
    },
    series: echartsSeries,
  };
}
