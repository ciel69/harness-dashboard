// Owner test for the spend option builder: the stack, the outline, and the
// tooltip's two sentences (measured, not measured). The builder is pure, so
// the fixtures are hand-written days and literal texts - no store, no mount;
// the "same instance, one setOption" behaviour of the live chart is owned by
// the page test.

import { describe, expect, it } from "vitest";

import { moneyCell } from "@/shared/lib";

import { RAMP, spendDaysOf, toSpendOption, type SpendDay, type SpendTexts } from "./spend";

const TEXTS: SpendTexts = {
  rub: "Rubles",
  usd: "Dollars",
  credits: "Kiro credits",
  subs: "Subscriptions",
  total: "Total",
  notMeasured: "not measured",
  basisProvider: "from provider bill",
  unpriced: "Unpriced",
  unit: "\u20bd",
};

/** A measured day whose parts sum to its total, and an unmeasured neighbour. */
function days(): SpendDay[] {
  return [
    {
      date: "2026-11-17",
      measured: true,
      estimated: true,
      basis: "provider",
      rub: 0,
      usdRub: null,
      creditsRub: 2.22,
      subscriptionsRub: 61.6667,
      totalRub: 63.8867,
      unpricedRows: 0,
    },
    {
      date: "2026-11-18",
      measured: false,
      estimated: true,
      basis: "rows",
      rub: null,
      usdRub: null,
      creditsRub: null,
      subscriptionsRub: 61.6667,
      totalRub: 61.6667,
      unpricedRows: 0,
    },
    {
      date: "2026-11-19",
      measured: false,
      estimated: true,
      basis: "rows",
      rub: null,
      usdRub: null,
      creditsRub: null,
      subscriptionsRub: null,
      totalRub: null,
      unpricedRows: 0,
    },
  ];
}

/** The option's series list, narrowed to what the assertions read. */
function seriesOf(option: NonNullable<ReturnType<typeof toSpendOption>>): Array<{
  name: string;
  data: Array<number | null>;
  stack?: string;
  barMinHeight?: number;
  itemStyle?: { color?: string; borderColor?: string };
}> {
  return option.series as unknown as ReturnType<typeof seriesOf>;
}

describe("spendDaysOf", () => {
  it("reads an absent or malformed block as no days, never as a throw", () => {
    expect(spendDaysOf(undefined)).toEqual([]);
    expect(spendDaysOf(null)).toEqual([]);
    expect(spendDaysOf({ days: "nope" })).toEqual([]);
    expect(spendDaysOf({ days: [null, 17, { date: "2026-11-07", measured: true }] })).toHaveLength(1);
  });
});

describe("toSpendOption", () => {
  it("returns null without days, so the caller shows the empty sentence", () => {
    expect(toSpendOption([], TEXTS)).toBeNull();
  });

  it("stacks the four measured parts of a day and adds no total series", () => {
    const option = toSpendOption(days(), TEXTS);
    const all = seriesOf(option!);

    // Four part series on one stack, the outline apart from it, and no fifth
    // solid series that would sum the parts into an invoice of its own.
    const solid = all.filter((s) => s.stack === "spend");
    expect(solid.map((s) => s.name).sort()).toEqual(["Dollars", "Kiro credits", "Rubles", "Subscriptions"]);
    expect(all).toHaveLength(5);

    // The measured day: parts land where the day carried them, and a zero rub
    // part stays out of the columns rather than standing in as a measurement.
    const rub = solid.find((s) => s.name === "Rubles")!;
    expect(rub.data[0]).toBeNull();
    const credits = solid.find((s) => s.name === "Kiro credits")!;
    expect(credits.data[0]).toBeCloseTo(2.22, 5);
    const subs = solid.find((s) => s.name === "Subscriptions")!;
    expect(subs.data[0]).toBeCloseTo(61.6667, 3);
    // The parts the chart does stack sum to the day's own total.
    const stacked = [rub.data[0], credits.data[0], subs.data[0]].reduce(
      (sum: number, value: number | null) => sum + (value ?? 0),
      0,
    );
    expect(stacked).toBeCloseTo(63.8867, 3);
  });

  it("draws the unmeasured day as an outline at its height, never as solid parts", () => {
    const option = toSpendOption(days(), TEXTS);
    const all = seriesOf(option!);
    const outline = all.find((s) => s.stack === undefined)!;

    // A frame, not a column: transparent fill, a border, and the parts' series
    // carry nothing for this day.
    expect(outline.itemStyle?.color).toBe("rgba(0, 0, 0, 0)");
    expect(outline.itemStyle?.borderColor).toBe("#9ba1a8");
    // Day 2 (unmeasured, total known): the outline stands at the total.
    expect(outline.data[1]).toBeCloseTo(61.6667, 3);
    // Day 1 (measured): the outline series carries nothing.
    expect(outline.data[0]).toBeNull();
    for (const solid of all.filter((s) => s.stack === "spend")) {
      expect(solid.data[1]).toBeNull();
    }
    // Day 3 (unmeasured, no total): a marker with no invented height, drawn by
    // barMinHeight rather than by a made-up value.
    expect(outline.data[2]).toBe(0);
    expect(outline.barMinHeight).toBe(2);
  });

  it("draws the stack as one ordered ramp, one hue path from lime to blue", () => {
    const option = toSpendOption(days(), TEXTS);
    const solid = seriesOf(option!).filter((entry) => entry.stack === "spend");

    // The four parts keep one order on every day: the provider's own money is
    // the accent, then the converted dollars, the credits estimate and the
    // subscription share step away from it. A colour always means one provider.
    expect(solid.map((entry) => entry.itemStyle?.color)).toEqual([...RAMP]);
    expect(RAMP[0]).toBe("#cdf564");
    expect(new Set(RAMP).size).toBe(4);

    // One family, ordered: each step stands a measured distance from the one
    // before it against the panel, so the boundary reads even without the 1 px
    // separator. The numbers are the design's own (design.md, "Чёрнила
    // графиков": 1,39 / 1,50 / 1,58), held to the token table's ±0.05 tolerance
    // and to a floor that keeps a shrinking step visible. Pair 1 is 1,386 by
    // arithmetic and the design rounds it up to 1,39; the 0.02 floor margin is
    // what turns a 0.03 drift red, since the ±0.05 tolerance alone would not.
    const luminance = (hex: string): number => {
      const body = hex.replace("#", "");
      const channels = [0, 2, 4].map((index) => parseInt(body.slice(index, index + 2), 16) / 255);
      const linear = channels.map((value) =>
        value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4),
      );
      return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
    };
    const contrast = (left: string, right: string): number => {
      const a = luminance(left);
      const b = luminance(right);
      return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    };
    const DESIGN_STEPS = [1.39, 1.5, 1.58];
    for (let index = 1; index < RAMP.length; index += 1) {
      const measured = contrast(RAMP[index - 1], RAMP[index]);
      const design = DESIGN_STEPS[index - 1];
      expect(
        Math.abs(measured - design),
        `step ${index}: ${measured.toFixed(3)} vs the design's ${design}`,
      ).toBeLessThanOrEqual(0.05);
      expect(
        measured,
        `step ${index}: ${measured.toFixed(3)} must not fall below ${Math.max(1.38, design - 0.02)}`,
      ).toBeGreaterThanOrEqual(Math.max(1.38, design - 0.02));
    }
  });

  it("prints the ramp's order once under the chart instead of a four-swatch legend", () => {
    const option = toSpendOption(days(), TEXTS);
    // A four-square legend above the plot could not say which way the ramp runs.
    expect(option!.legend).toBeUndefined();
    // And no bar takes a gradient: the area fill belongs to line charts.
    for (const entry of seriesOf(option!)) {
      expect(JSON.stringify(entry.itemStyle)).not.toContain("colorStops");
    }
  });

  it("answers the tooltip's own sentences", () => {
    const option = toSpendOption(days(), TEXTS);
    const formatter = (option!.tooltip as { formatter: (params: unknown) => string }).formatter;

    const measured = formatter([{ dataIndex: 0 }]) as string;
    // The estimated marker travels with the figures, the provider basis line
    // with the day it belongs to, and the ruble unit with every value.
    expect(measured).toContain("\u2248");
    expect(measured).toContain("from provider bill");
    expect(measured).toContain(`${moneyCell(63.8867)} \u20bd`);
    expect(measured).toContain("Kiro credits");
    // A zero rub part is not a row: absence never prints as a zero value.
    expect(measured).not.toContain("Rubles");

    const unmeasured = formatter([{ dataIndex: 1 }]) as string;
    expect(unmeasured).toContain("not measured");
    expect(unmeasured).not.toContain("from provider bill");

    const unknown = formatter([{ dataIndex: 2 }]) as string;
    // No total at all: the head is the dash, not a zero and not the marker.
    expect(unknown).toContain("\u2014");
    expect(unknown).not.toContain("\u2248");
  });
});

describe("the ruble axis", () => {
  it("prints its ticks through the money formatter, grouped with U+00A0", () => {
    const option = toSpendOption(days(), TEXTS);
    const axis = (option!.yAxis as { axisLabel: { formatter: (value: number) => string } }).axisLabel;
    // The money triple, not a counter: two decimals, the no-break group
    // separator, and the same digits the tooltip of this chart prints.
    expect(axis.formatter(1234)).toBe("1\u00a0234,00");
    expect(axis.formatter(1234.56)).toBe(moneyCell(1234.56));
    expect(axis.formatter(0.5)).toBe("0,500");
    // Absent readings keep the formatter's dash.
    expect(axis.formatter(Number.NaN)).toBe("\u2014");
  });
});
