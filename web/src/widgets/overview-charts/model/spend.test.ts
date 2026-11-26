// Owner test for the spend option builder: the stack, the outline, and the
// tooltip's two sentences (measured, not measured). The builder is pure, so
// the fixtures are hand-written days and literal texts - no store, no mount;
// the "same instance, one setOption" behaviour of the live chart is owned by
// the page test.

import { describe, expect, it } from "vitest";

import { moneyCell } from "@/shared/lib";

import { spendDaysOf, toSpendOption, type SpendDay, type SpendTexts } from "./spend";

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
    expect(outline.itemStyle?.borderColor).toBe("#31445a");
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

  it("prints the measured day's parts and the not-measured day's own sentence", () => {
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
