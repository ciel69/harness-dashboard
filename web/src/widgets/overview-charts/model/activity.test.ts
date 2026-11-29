// Owner test for the activity calendar model: the metric's own value (measured
// spend, counted actions), the five quantile greens, the merge of the spend
// parts for the tooltip, and the three honest absences (no block, no days, no
// range). Pure builder, literal texts, no mount.

import { describe, expect, it } from "vitest";

import { toActivityOption, activityTitleOf, DEFAULT_MONTH_LABEL_PX, type ActivityTexts } from "./activity";

const TEXTS: ActivityTexts = {
  total: "Total",
  notMeasured: "not measured",
  rub: "Rubles",
  usd: "Dollars",
  credits: "Kiro credits",
  subs: "Subscriptions",
  unit: "\u20bd",
  dispatches: "Dispatches",
  merged: "Merged",
  sessions: "Sessions",
  requests: "Requests",
  gates: "Gates",
  creditsLabel: "Credits",
  topRepos: "Top repos",
  weekdayMon: "Mon",
  weekdayWed: "Wed",
  weekdayFri: "Fri",
};

/**
 * A four-day year: two measured spend days, one unmeasured with actions, one
 * unmeasured and empty - the shapes the metric has to tell apart.
 */
function activity(): Record<string, unknown> {
  return {
    year: {
      from: "2026-11-05",
      to: "2026-11-08",
      activeDays: 3,
      totalActions: 5,
      days: [
        { date: "2026-11-05", actions: 2, spendRub: 316.0417, measured: true, dispatches: 1, sessions: 1, topRepos: ["demo-showcase"] },
        { date: "2026-11-06", actions: 2, spendRub: null, measured: false, dispatches: 0, sessions: 0, topRepos: [] },
        { date: "2026-11-07", actions: 1, spendRub: 61.6667, measured: true, dispatches: 1, sessions: 1, topRepos: ["demo-showcase"] },
        { date: "2026-11-08", actions: 0, spendRub: null, measured: false, dispatches: 0, sessions: 0, topRepos: [] },
      ],
    },
  };
}

/** The spend days whose parts the tooltip merges into 11-07. */
function spend(): Record<string, unknown> {
  return {
    days: [
      {
        date: "2026-11-07",
        measured: true,
        estimated: true,
        rub: 0,
        creditsRub: 2.22,
        subscriptionsRub: 61.6667,
        totalRub: 63.8867,
      },
    ],
  };
}

/** The heatmap series' data items, narrowed to what the assertions read. */
function cellsOf(option: NonNullable<ReturnType<typeof toActivityOption>>): Array<{
  value: [string, number];
  itemStyle: { color: string };
}> {
  const series = option.series as unknown as Array<{
    data: Array<{ value: [string, number]; itemStyle: { color: string } }>;
  }>;
  return series[0].data;
}

describe("activityTitleOf", () => {
  it("carries the year's own counts, and the days' when the year has none", () => {
    expect(activityTitleOf(activity())).toMatchObject({ days: 3, actions: 5, from: "2026-11-05", to: "2026-11-08" });

    const daysOnly = {
      days: [
        { date: "2026-11-05", actions: 2 },
        { date: "2026-11-06", actions: 0 },
      ],
      range: { from: "2026-11-05", to: "2026-11-06" },
    };
    expect(activityTitleOf(daysOnly)).toMatchObject({ days: 1, actions: 2 });
    expect(activityTitleOf(undefined)).toBeNull();
    expect(activityTitleOf({ year: { days: [] }, days: [] })).toBeNull();
  });
});

describe("toActivityOption", () => {
  it("returns null for an absent block, a block without days, or one without a range", () => {
    expect(toActivityOption(undefined, null, "spend", TEXTS, "en")).toBeNull();
    expect(toActivityOption({ year: {} }, null, "spend", TEXTS, "en")).toBeNull();
    expect(toActivityOption({ days: [] }, null, "spend", TEXTS, "en")).toBeNull();
    expect(toActivityOption({ days: [{ date: "2026-11-05" }] }, null, "spend", TEXTS, "en")).toBeNull();
  });

  it("heats the spend metric only where the day was measured", () => {
    const option = toActivityOption(activity(), spend(), "spend", TEXTS, "en");
    const cells = cellsOf(option!);

    // A cell exists for every day the payload named - zeros included, so the
    // day keeps its tooltip - but only the measured ones carry heat.
    expect(cells).toHaveLength(4);
    expect(cells[0].value[1]).toBeCloseTo(316.0417, 3);
    expect(cells[1].itemStyle.color).toBe("rgba(0, 0, 0, 0)");
    expect(cells[3].itemStyle.color).toBe("rgba(0, 0, 0, 0)");
    // The calendar addresses the year the payload named.
    expect((option!.calendar as { range: unknown[] }).range).toEqual(["2026-11-05", "2026-11-08"]);
  });

  it("heats the actions metric from the day's own count, measured or not", () => {
    const option = toActivityOption(activity(), spend(), "actions", TEXTS, "en");
    const cells = cellsOf(option!);

    expect(cells[0].value[1]).toBe(2);
    expect(cells[1].value[1]).toBe(2);
    expect(cells[3].value[1]).toBe(0);
    expect(cells[3].itemStyle.color).toBe("rgba(0, 0, 0, 0)");
  });

  it("grades the colors by the five quantile steps of the active metric", () => {
    const option = toActivityOption(activity(), null, "spend", TEXTS, "en");
    const cells = cellsOf(option!);
    const colors = cells.map((cell) => cell.itemStyle.color);

    // Three spend values (316.04, 61.67 and one null): the strongest day gets
    // the deepest green, the smallest measured one a lighter one, and the
    // unmeasured stay empty rather than zero-green.
    expect(new Set(colors).size).toBeGreaterThan(1);
    expect(colors[0]).not.toBe("rgba(0, 0, 0, 0)");
    expect(colors[2]).not.toBe("rgba(0, 0, 0, 0)");
    expect(colors[1]).toBe("rgba(0, 0, 0, 0)");
  });

  it("merges the spend parts into the day for the tooltip, with the estimate mark", () => {
    const option = toActivityOption(activity(), spend(), "spend", TEXTS, "en");
    const formatter = (option!.tooltip as { formatter: (params: unknown) => string }).formatter;

    // Day 11-07 has an activity record of its own; its spend parts come from
    // the spend chart's day, and the estimate mark travels with them.
    const tip = formatter({ data: cellsOf(option!)[2] });
    expect(tip).toContain("2026-11-07");
    expect(tip).toContain("Kiro credits");
    expect(tip).toContain("\u2248");
    expect(tip).toContain("Top repos");

    // An unmeasured day says the sentence, never a zero with a sign.
    const unmeasured = formatter({ data: cellsOf(option!)[1] });
    expect(unmeasured).toContain("not measured");
    expect(unmeasured).not.toContain("0.00 \u20bd");
  });

  it("names the months in the page's language and the weekdays it always showed", () => {
    const en = toActivityOption(activity(), null, "spend", TEXTS, "en");
    expect((en!.calendar as { monthLabel: { nameMap: string[] } }).monthLabel.nameMap[0]).toBe("Jan");

    const ru = toActivityOption(activity(), null, "spend", TEXTS, "ru");
    expect((ru!.calendar as { monthLabel: { nameMap: string[] } }).monthLabel.nameMap[10]).toBe("нояб.");

    const dayLabel = (en!.calendar as { dayLabel: { nameMap: string[]; firstDay: number } }).dayLabel;
    expect(dayLabel.firstDay).toBe(1);
    expect(dayLabel.nameMap).toEqual(["", "Mon", "", "Wed", "", "Fri", ""]);
  });

  it("sizes the month row to the width it was given", () => {
    // The labels are drawn from their first column and are wider than the gap
    // between two months, so a narrow panel needs a smaller row or the twelve
    // names run together ("нояб.янв.февр.март…"). The builder takes the size
    // it should use, and falls back to the readable default when not told.
    const sizeOf = (option: NonNullable<ReturnType<typeof toActivityOption>>) =>
      (option.calendar as { monthLabel: { fontSize: number } }).monthLabel.fontSize;

    const wide = toActivityOption(activity(), null, "spend", TEXTS, "ru");
    expect(sizeOf(wide!)).toBe(DEFAULT_MONTH_LABEL_PX);

    const narrow = toActivityOption(activity(), null, "spend", TEXTS, "ru", false, 7);
    expect(sizeOf(narrow!)).toBe(7);
    // The names themselves are never shortened to make them fit.
    expect((narrow!.calendar as { monthLabel: { nameMap: string[] } }).monthLabel.nameMap[10]).toBe("нояб.");
  });
});
