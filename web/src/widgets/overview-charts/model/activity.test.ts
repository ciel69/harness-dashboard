// Owner test for the activity calendar model: the metric's own value (measured
// spend, counted actions), the five quantile greens, the merge of the spend
// parts for the tooltip, and the three honest absences (no block, no days, no
// range). Pure builder, literal texts, no mount.

import { describe, expect, it } from "vitest";

import {
  CALENDAR_LEFT,
  CALENDAR_RIGHT,
  calendarChartHeight,
  calendarGeometryOf,
  calendarLegendTop,
  DEFAULT_GEOMETRY,
  DEFAULT_MONTH_LABEL_PX,
  EMPTY_FILL,
  toActivityOption,
  activityTitleOf,
  type ActivityTexts,
} from "./activity";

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

describe("calendarGeometryOf", () => {
  it("caps the cell at 16 px and centres what the row leaves", () => {
    // The full-width band: 1126 px of host, 32 px of gutter, 53 weeks.
    const wide = calendarGeometryOf(1126);
    expect(wide.cellSize).toBe(16);
    // 3 px between cells (the border is drawn outside `cellSize`).
    expect(wide.cellGap).toBe(1.5);
    // 53 x (16 + 3) = 1007 px of grid, so 43 px of slack on each side.
    expect(wide.left).toBe(CALENDAR_LEFT + 44);
    // All twelve month names fit 240 px apart.
    expect(wide.monthStep).toBe(1);
    expect(wide.monthLabelSize).toBe(DEFAULT_MONTH_LABEL_PX);
  });

  it("shrinks the gap and the cell in a 390 px row, and steps the months", () => {
    const narrow = calendarGeometryOf(324);
    expect(narrow.cellSize).toBe(4);
    expect(narrow.cellGap).toBe(0.5);
    // 53 x 5 = 265 px - still inside the 292 px the row gives.
    expect(53 * (narrow.cellSize + narrow.cellGap * 2)).toBeLessThanOrEqual(324 - CALENDAR_LEFT - CALENDAR_RIGHT);
    expect(narrow.monthStep).toBe(2);
  });

  it("derives the box height from the cells, so the band never holds a void", () => {
    expect(calendarChartHeight(calendarGeometryOf(1126))).toBe(183);
    expect(calendarChartHeight(calendarGeometryOf(324))).toBe(85);
    // The legend sits just under the last row of the same geometry.
    expect(calendarLegendTop(calendarGeometryOf(1126))).toBe(163);
  });
});

describe("toActivityOption", () => {
  it("returns null for an absent block, a block without days, or one without a range", () => {
    expect(toActivityOption(undefined, null, "spend", TEXTS, "en")).toBeNull();
    expect(toActivityOption({ year: {} }, null, "spend", TEXTS, "en")).toBeNull();
    expect(toActivityOption({ days: [] }, null, "spend", TEXTS, "en")).toBeNull();
    expect(toActivityOption({ days: [{ date: "2026-11-05" }] }, null, "spend", TEXTS, "en")).toBeNull();
  });

  it("draws the whole declared window, not the extent of the days it carried", () => {
    // The payload names a four-day year and four days; the grid is the year.
    const option = toActivityOption(activity(), spend(), "spend", TEXTS, "en");
    const cells = cellsOf(option!);
    expect((option!.calendar as { range: unknown[] }).range).toEqual(["2026-11-05", "2026-11-08"]);
    expect(cells).toHaveLength(4);

    // A year-wide window with only two active days: 365 cells (2026 is not a
    // leap year), the other 363 quiet. This is the regression the owner saw - a
    // grid that only appeared where the data was, at the right end of the panel.
    const sparse = {
      year: {
        from: "2026-01-01",
        to: "2026-12-31",
        days: [
          { date: "2026-03-04", actions: 3, spendRub: 12, measured: true },
          { date: "2026-11-20", actions: 5, spendRub: 30, measured: true },
        ],
      },
    };
    const yearCells = cellsOf(toActivityOption(sparse, null, "spend", TEXTS, "en")!);
    expect(yearCells).toHaveLength(365);
    expect(yearCells[0].value[0]).toBe("2026-01-01");
    expect(yearCells[yearCells.length - 1].value[0]).toBe("2026-12-31");
    // Every day is a cell: the quiet fill, not a hole in the grid.
    expect(yearCells.filter((cell) => cell.itemStyle.color === EMPTY_FILL)).toHaveLength(363);
  });

  it("gives an empty day a visible cell of its own, quieter than any active one", () => {
    const option = toActivityOption(activity(), spend(), "spend", TEXTS, "en");
    const cells = cellsOf(option!);

    // The measured day carries heat; both unmeasured days carry the quiet fill
    // rather than a transparent box.
    expect(cells[0].itemStyle.color).not.toBe(EMPTY_FILL);
    expect(cells[1].itemStyle.color).toBe(EMPTY_FILL);
    expect(cells[3].itemStyle.color).toBe(EMPTY_FILL);
    expect(EMPTY_FILL).not.toBe("rgba(0, 0, 0, 0)");
  });

  it("heats the spend metric only where the day was measured", () => {
    const option = toActivityOption(activity(), spend(), "spend", TEXTS, "en");
    const cells = cellsOf(option!);

    // A cell exists for every day of the window - zeros included, so the day
    // keeps its tooltip - but only the measured ones carry heat.
    expect(cells[0].value[1]).toBeCloseTo(316.0417, 3);
    expect(cells[1].value[1]).toBe(0);
  });

  it("heats the actions metric from the day's own count, measured or not", () => {
    const option = toActivityOption(activity(), spend(), "actions", TEXTS, "en");
    const cells = cellsOf(option!);

    expect(cells[0].value[1]).toBe(2);
    expect(cells[1].value[1]).toBe(2);
    expect(cells[3].value[1]).toBe(0);
    expect(cells[3].itemStyle.color).toBe(EMPTY_FILL);
  });

  it("grades the colors by the five quantile steps of the active metric", () => {
    const option = toActivityOption(activity(), null, "spend", TEXTS, "en");
    const cells = cellsOf(option!);
    const colors = cells.map((cell) => cell.itemStyle.color);

    // Three spend values (316.04, 61.67 and one null): the strongest day gets
    // the deepest step of the ramp, the smallest measured one a lighter one,
    // and the unmeasured stay quiet rather than zero-hot.
    expect(new Set(colors).size).toBeGreaterThan(1);
    expect(colors[0]).not.toBe(EMPTY_FILL);
    expect(colors[2]).not.toBe(EMPTY_FILL);
    expect(colors[1]).toBe(EMPTY_FILL);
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

  it("steps the month row instead of shrinking it, keeping each name on its own column", () => {
    const monthLabels = (option: NonNullable<ReturnType<typeof toActivityOption>>) =>
      (option.calendar as { monthLabel: { nameMap: string[]; fontSize: number } }).monthLabel;

    // Wide: every month fits over its own column.
    const wide = toActivityOption(activity(), null, "spend", TEXTS, "ru");
    expect(monthLabels(wide!).fontSize).toBe(DEFAULT_MONTH_LABEL_PX);
    expect(monthLabels(wide!).nameMap.filter((name) => name !== "")).toHaveLength(12);

    // Narrow: every second name, and the font stays readable instead of
    // collapsing to 6 px - which is what made the row one grey word.
    const narrow = toActivityOption(activity(), null, "spend", TEXTS, "ru", false, {
      ...DEFAULT_GEOMETRY,
      cellSize: 5,
      monthStep: 2,
    });
    const labels = monthLabels(narrow!).nameMap;
    expect(labels.filter((name) => name !== "")).toHaveLength(6);
    expect(labels[0]).toBe("янв.");
    expect(labels[1]).toBe("");
    expect(labels[2]).toBe("март");
    expect(monthLabels(narrow!).fontSize).toBe(DEFAULT_MONTH_LABEL_PX);
  });

  it("takes the cell size and the grid's top from the geometry it is given", () => {
    const option = toActivityOption(activity(), null, "spend", TEXTS, "en", false, {
      ...DEFAULT_GEOMETRY,
      cellSize: 9,
      top: 78,
    });
    const calendar = option!.calendar as { cellSize: number; top: number };
    expect(calendar.cellSize).toBe(9);
    expect(calendar.top).toBe(78);
  });
});

describe("the tooltip counts", () => {
  it("prints each count through the shared formatter, grouped with U+00A0", () => {
    const block = {
      year: {
        from: "2026-11-01",
        to: "2026-11-01",
        days: [
          {
            date: "2026-11-01",
            actions: 1,
            spendRub: null,
            measured: false,
            dispatches: 1234,
            merged: 1235,
            sessions: 1236,
            topRepos: [],
          },
        ],
      },
    };
    const option = toActivityOption(block, null, "actions", TEXTS, "en")!;
    const formatter = (option.tooltip as { formatter: (params: unknown) => string }).formatter;
    const tip = formatter({ data: cellsOf(option)[0] }) as string;
    expect(tip).toContain("1\u00a0234");
    expect(tip).toContain("1\u00a0235");
    expect(tip).toContain("1\u00a0236");
  });
});
