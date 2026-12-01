// Owner test for the efficiency trend model: the reading's three honest
// absences (no block, no trend, no segments), the segment series that never
// join across a gap or a break, the break seam that exists only when the
// payload names one, the rubric badge in the tooltip (the one check this port
// carries over from the removed `effmatrix` view), and the stats row's
// dash-safety. Pure builders, literal texts, no mount.
//
// Direction B added three more promises on top:
//
//   * the panel draws the rubric reading when the payload has one and the daily
//     series when it has not - `trendViewOf` is that switch, and it is the only
//     one;
//   * the median is the middle of the *visible window* (so its line and its
//     label move with the range), computed from the same points as the slope;
//   * the chip's direction is a fitted slope, absent below three points.

import { describe, expect, it } from "vitest";

import {
  directionOf,
  efficiencyReadingOf,
  efficiencyStatsOf,
  FLAT_THRESHOLD,
  slopeOf,
  toTrendOption,
  trendFactsOf,
  trendViewOf,
  windowMedianOf,
  windowPointsOf,
  type TrendTexts,
} from "./efficiency-trend";

const TEXTS: TrendTexts = {
  breakLabel: "definition changed",
  verTip: (version) => `Index ${version}: the five frictions of the ledger.`,
  medianLine: (value) => `median ${value}%`,
  detailMerged: "merged / all rows",
  detailRework: "rework",
  detailUnder30: "mean work per task",
  detailCont: "continuation after a gate",
  detailViol: "rule violations",
  detailCost: "cost",
  detailTokens: "tokens",
  factorTimeValue: (n) => `${n} min`,
  points: "p.",
  vsMedian: "vs the median",
};

/** Two segments over a four-day axis, the switch at the last day. */
function reading(breakDate: string | null, boundary: string | null) {
  return efficiencyReadingOf({
    version: "v2",
    trend: {
      break: breakDate,
      boundary,
      headline: null,
      segments: [
        [
          { date: "2026-11-07", value: 46.7, version: "v1" },
          { date: "2026-11-08", value: null, version: "v1" },
          { date: "2026-11-09", value: 66.7, version: "v1" },
        ],
        [{ date: "2026-11-10", value: 100, version: "v2" }],
      ],
    },
  })!;
}

/** The rubric view of the payload above, as the panel reads it. */
function rubricView(breakDate: string | null = null, boundary: string | null = null) {
  return trendViewOf(
    {
      version: "v2",
      trend: {
        break: breakDate,
        boundary,
        segments: [
          [
            { date: "2026-11-07", value: 46.7, version: "v1" },
            { date: "2026-11-08", value: null, version: "v1" },
            { date: "2026-11-09", value: 66.7, version: "v1" },
          ],
          [{ date: "2026-11-10", value: 100, version: "v2" }],
        ],
      },
    },
    null,
    null,
  )!;
}

const AXIS = ["2026-11-07", "2026-11-08", "2026-11-09", "2026-11-10"];

/** The facts map the golden days would give the tooltip. */
function facts() {
  return trendFactsOf([
    {
      start: "2026-11-07",
      merged: 0,
      total: 1,
      fix: 1,
      workCount: 1,
      workSum: 14,
      contTasks: 0,
      violationRows: 0,
      pricedMerged: 0,
      cost: 0,
      tokens: 11440,
      tokensMerged: 0,
    },
  ]);
}

/** The golden board's day series: five measured days of fourteen, no rubric trend. */
function goldenDays() {
  const measured: Array<[string, number]> = [
    ["2026-11-07", 46.7],
    ["2026-11-11", 66.7],
    ["2026-11-14", 100],
    ["2026-11-17", 100],
    ["2026-11-19", 100],
  ];
  const start = new Date("2026-11-07T00:00:00Z").getTime();
  const days = [];
  for (let index = 0; index < 14; index += 1) {
    const date = new Date(start + index * 86_400_000).toISOString().slice(0, 10);
    const found = measured.find(([day]) => day === date);
    days.push({ start: date, eff: found === undefined ? null : found[1] });
  }
  return {
    spend: { days: days.map((day) => ({ date: day.start })) },
    days,
  };
}

describe("efficiencyReadingOf", () => {
  it("reads an absent block, a block without a trend, and empty segments as null", () => {
    expect(efficiencyReadingOf(undefined)).toBeNull();
    expect(efficiencyReadingOf(null)).toBeNull();
    expect(efficiencyReadingOf({ version: "v2" })).toBeNull();
    expect(efficiencyReadingOf({ trend: { segments: [] } })).toBeNull();
  });

  it("keeps the server's split: segments with their own versions, the latest as the reading's", () => {
    const view = reading("2026-11-10", "2026-11-10");
    expect(view.segments.map((segment) => segment.version)).toEqual(["v1", "v2"]);
    expect(view.version).toBe("v2");
    expect(view.break).toBe("2026-11-10");
    expect(view.boundary).toBe("2026-11-10");
  });
});

describe("trendViewOf", () => {
  it("prefers the rubric reading when the payload carries one", () => {
    const view = rubricView();
    expect(view.source).toBe("rubric");
    expect(view.series.map((series) => series.name)).toEqual(["v1", "v2"]);
    // Every date a segment names is a category, the gap included: a hole inside
    // a segment is a real absence and must break the line.
    expect(view.axis).toEqual(AXIS);
  });

  it("falls back to the day series, on the measured days as the axis", () => {
    const golden = goldenDays();
    const view = trendViewOf(undefined, golden.spend, golden.days)!;

    expect(view.source).toBe("days");
    // Five of fourteen days carry a value: those five are the curve, so the
    // axis names them and no unmeasured day can stretch the line across a gap.
    expect(view.axis).toEqual([
      "2026-11-07",
      "2026-11-11",
      "2026-11-14",
      "2026-11-17",
      "2026-11-19",
    ]);
    expect(view.series).toHaveLength(1);
    expect(view.series[0].version).toBeNull();
    expect(view.series[0].points.map((point) => point.value)).toEqual([46.7, 66.7, 100, 100, 100]);
  });

  it("returns null when neither source names a day to draw", () => {
    expect(trendViewOf(undefined, null, null)).toBeNull();
    expect(trendViewOf(undefined, { days: [] }, [{ start: "2026-11-07", eff: null }])).toBeNull();
  });
});

describe("the window's median and direction", () => {
  it("takes the median of the current segment's drawn points only", () => {
    const view = rubricView();
    // v1's two drawn points are history: the reference is the middle of the
    // window the reader is looking at, which is v2's single day.
    expect(windowPointsOf(view).map((point) => point.value)).toEqual([100]);
    expect(windowMedianOf(view)).toBe(100);
  });

  it("measures the slope over calendar distance, not over the drawn count", () => {
    const golden = goldenDays();
    const view = trendViewOf(undefined, golden.spend, golden.days)!;
    const points = windowPointsOf(view);
    const slope = slopeOf(points)!;

    // Days 0, 4, 7, 10, 12 carrying 46.7 -> 100: a least-squares fit over the
    // real spacing. Compressing the gaps to 0..4 would read ~14 p./day instead.
    expect(points.map((point) => point.position)).toEqual([0, 1, 2, 3, 4]);
    expect(points.map((point) => point.day)).toEqual([0, 4, 7, 10, 12]);
    expect(slope).toBeCloseTo(4.81, 2);
    expect(directionOf(points)).toMatchObject({ dir: "up", days: 5 });
  });

  it("calls a gentle fit flat, and a falling one down", () => {
    const flat = [
      { position: 0, day: 0, date: "2026-11-07", value: 60 },
      { position: 1, day: 1, date: "2026-11-08", value: 60.2 },
      { position: 2, day: 2, date: "2026-11-09", value: 60.4 },
    ];
    expect(directionOf(flat)?.dir).toBe("flat");

    const down = [
      { position: 0, day: 0, date: "2026-11-07", value: 90 },
      { position: 1, day: 1, date: "2026-11-08", value: 80 },
      { position: 2, day: 2, date: "2026-11-09", value: 70 },
    ];
    expect(directionOf(down)).toMatchObject({ dir: "down" });
  });

  it("refuses a direction from two points", () => {
    // Two points are not a trend: the chip does not exist rather than guessing.
    expect(
      directionOf([
        { position: 0, day: 0, date: "2026-11-07", value: 40 },
        { position: 1, day: 1, date: "2026-11-08", value: 90 },
      ]),
    ).toBeNull();
  });

  it("keeps the flat band where the design puts it", () => {
    expect(FLAT_THRESHOLD).toBe(0.6);
  });
});

describe("toTrendOption", () => {
  /** The option's series list, narrowed to what the assertions read. */
  function seriesOf(option: NonNullable<ReturnType<typeof toTrendOption>>): Array<{
    name: string;
    data: Array<unknown>;
    smooth?: unknown;
    smoothMonotone?: unknown;
    markLine?: { data: Array<Record<string, unknown>> };
  }> {
    return option.series as unknown as ReturnType<typeof seriesOf>;
  }

  it("draws one series per segment and breaks the line at a gap, never joining it", () => {
    const option = toTrendOption(rubricView(), facts(), TEXTS);
    const series = seriesOf(option!);

    expect(series.map((entry) => entry.name)).toEqual(["v1", "v2"]);
    // v1 owns the first three days and carries nothing on the fourth; its own
    // middle day is a gap, so the two points never join across it.
    expect(series[0].data[1]).toBeNull();
    expect(series[0].data[3]).toBeNull();
    expect(series[0].data[0]).toMatchObject({ value: 46.7, version: "v1" });
    expect(series[1].data[3]).toMatchObject({ value: 100, version: "v2" });
    expect(series[1].data[0]).toBeNull();
  });

  it("smooths every line monotonically, so the curve never overshoots the data", () => {
    const option = toTrendOption(rubricView(), facts(), TEXTS);
    for (const entry of seriesOf(option!)) {
      expect(entry.smooth, "a numeric smooth, never `true`").toBe(0.35);
      expect(entry.smoothMonotone).toBe("x");
    }
  });

  it("draws no break line when the payload's break is null", () => {
    const option = toTrendOption(rubricView(), facts(), TEXTS);
    const first = seriesOf(option!)[0];

    // The median line stays; the seam does not: no markLine entry addresses
    // the x axis at all.
    expect(first.markLine).toBeDefined();
    expect(first.markLine!.data.every((entry) => !("xAxis" in entry))).toBe(true);
  });

  it("draws the v1 -> v2 seam only when the break names a day the axis carries", () => {
    const crossed = toTrendOption(rubricView("2026-11-10", "2026-11-10"), facts(), TEXTS);
    const first = seriesOf(crossed!)[0];
    const seam = first.markLine!.data.find((entry) => "xAxis" in entry);

    expect(seam).toMatchObject({ xAxis: "2026-11-10" });

    // A break outside the window is not announced: the seam stays away even
    // though the payload named one.
    const outside = toTrendOption(rubricView("2026-11-10", "2026-11-30"), facts(), TEXTS);
    const noSeam = seriesOf(outside!)[0];
    expect(noSeam.markLine!.data.find((entry) => "xAxis" in entry)).toBeUndefined();
  });

  it("carries the rubric badge in the tooltip, named for the point's own version", () => {
    const option = toTrendOption(rubricView(), facts(), TEXTS);
    const formatter = (option!.tooltip as { formatter: (params: unknown) => string }).formatter;
    const series = seriesOf(option!);

    const v1 = formatter([{ dataIndex: 0, data: series[0].data[0] }]);
    // The badge is the legacy `.ver` chip with its own tooltip, and it names
    // the version the number was scored by - v1 on a v1 point, even when the
    // reading's latest is v2.
    expect(v1).toContain('class="ver"');
    expect(v1).toContain(">v1</span>");
    expect(v1).toContain("Index v1: the five frictions of the ledger.");

    const v2 = formatter([{ dataIndex: 3, data: series[1].data[3] }]);
    expect(v2).toContain(">v2</span>");
    // The facts travel with the day: merged and rework rows are the tooltip's.
    expect(v2).toContain("merged / all rows");
    expect(v1).toContain("rework");
  });

  it("prints the window's median as a labelled dashed reference line", () => {
    const view = rubricView();
    const option = toTrendOption(view, facts(), TEXTS);
    const first = seriesOf(option!)[0];
    const medianLine = first.markLine!.data.find((entry) => "yAxis" in entry);

    expect(windowMedianOf(view)).toBe(100);
    expect(medianLine).toMatchObject({
      yAxis: 100,
      lineStyle: { color: "#9ba1a8", type: [5, 4], width: 1, opacity: 1 },
    });
    // The reference is labelled, and the label is the catalogue's sentence.
    expect((medianLine as { label: { show: boolean; formatter: string } }).label).toMatchObject({
      show: true,
      formatter: "median 100%",
    });
  });

  it("returns null for fewer than two drawable points", () => {
    const single = trendViewOf(
      {
        trend: {
          break: null,
          boundary: null,
          segments: [[{ date: "2026-11-07", value: 46.7, version: "v1" }]],
        },
      },
      null,
      null,
    )!;
    expect(toTrendOption(single, facts(), TEXTS)).toBeNull();
  });

  it("fills the area under the line with the series' own hue, never a second colour", () => {
    const golden = goldenDays();
    const option = toTrendOption(trendViewOf(undefined, golden.spend, golden.days)!, facts(), TEXTS);
    for (const entry of seriesOf(option!)) {
      const fill = (entry as unknown as { areaStyle?: { color: { colorStops: Array<{ offset: number; color: string }> } } })
        .areaStyle;
      expect(fill, "a line series carries its area").toBeDefined();
      const stops = fill!.color.colorStops;
      // Densest at the top of the plot, gone at the baseline, one hue.
      expect(stops.map((stop) => stop.color)).toEqual([
        "rgba(205, 245, 100, 0.26)",
        "rgba(205, 245, 100, 0.07)",
        "rgba(205, 245, 100, 0)",
      ]);
      expect(stops[stops.length - 1].offset).toBe(1);
    }
  });

  it("draws the day series without a legend and with a dated axis", () => {
    const golden = goldenDays();
    const option = toTrendOption(trendViewOf(undefined, golden.spend, golden.days)!, facts(), TEXTS);

    expect(option!.legend).toBeUndefined();
    expect((option!.xAxis as { data: string[] }).data).toHaveLength(5);
    // One unnamed line, and its last point carries the plate with the value.
    const series = seriesOf(option!);
    expect(series).toHaveLength(1);
    expect(series[0].name).toBe("");
    expect(series[0].data[4]).toMatchObject({
      label: { show: true, formatter: "100%" },
      symbolSize: 7,
    });
  });
});

describe("efficiencyStatsOf", () => {
  /** The golden shape: five dated eff days, no cost figures. */
  function goldenSummary(): Record<string, unknown> {
    const eff = [
      { start: "2026-11-07", eff: 46.7 },
      { start: "2026-11-11", eff: 66.7 },
      { start: "2026-11-14", eff: 100 },
      { start: "2026-11-17", eff: 100 },
      { start: "2026-11-19", eff: 100 },
    ];
    return {
      days: eff,
      spend: { days: eff.map((day) => ({ date: day.start })) },
      fixShare: { value: 0, limit: 10 },
      cost: { perMergedRub: null, pricedMergedTasks: 0, coveragePct: null, pricedTasks: 0, tasksWithCostField: 0 },
    };
  }

  it("reads median, last and delta over the day-level series", () => {
    const stats = efficiencyStatsOf(goldenSummary());
    expect(stats.medianDays).toBe(5);
    expect(stats.median).toBe(100);
    expect(stats.last).toMatchObject({ date: "2026-11-19", eff: 100 });
    expect(stats.delta).toBe(0);
    expect(stats.fixShareValue).toBe(0);
    expect(stats.fixShareLimit).toBe(10);
  });

  it("answers a summary without the blocks in dashes, never in zeros", () => {
    const empty = efficiencyStatsOf(null);
    expect(empty.median).toBeNull();
    expect(empty.medianDays).toBe(0);
    expect(empty.last).toBeNull();
    expect(empty.perMergedRub).toBeNull();

    const noCost = efficiencyStatsOf({ days: [], spend: { days: [] } });
    expect(noCost.coveragePct).toBeNull();
    expect(noCost.pricedTasks).toBeNull();
  });
});

describe("the trend axis", () => {
  it("prints the percentage axis through the shared formatter, grouped and signed", () => {
    const option = toTrendOption(rubricView(), facts(), TEXTS);
    const axis = (option!.yAxis as { axisLabel: { formatter: (value: number) => string } }).axisLabel;
    expect(axis.formatter(1234.5)).toBe("1\u00a0235%");
    expect(axis.formatter(0)).toBe("0%");
  });
});
