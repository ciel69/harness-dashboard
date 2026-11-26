// Owner test for the efficiency trend model: the reading's three honest
// absences (no block, no trend, no segments), the segment series that never
// join across a gap or a break, the break seam that exists only when the
// payload names one, the rubric badge in the tooltip (the one check this
// port carries over from the removed `effmatrix` view), and the stats row's
// dash-safety. Pure builders, literal texts, no mount.

import { describe, expect, it } from "vitest";

import {
  efficiencyReadingOf,
  efficiencyStatsOf,
  toTrendOption,
  trendFactsOf,
  trendMedianOf,
  type TrendTexts,
} from "./efficiency-trend";

const TEXTS: TrendTexts = {
  breakLabel: "definition changed",
  verTip: (version) => `Index ${version}: the five frictions of the ledger.`,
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

describe("toTrendOption", () => {
  /** The option's series list, narrowed to what the assertions read. */
  function seriesOf(option: NonNullable<ReturnType<typeof toTrendOption>>): Array<{
    name: string;
    data: Array<unknown>;
    markLine?: { data: Array<Record<string, unknown>> };
  }> {
    return option.series as unknown as ReturnType<typeof seriesOf>;
  }

  it("draws one series per segment and breaks the line at a gap, never joining it", () => {
    const option = toTrendOption(reading(null, null), AXIS, facts(), TEXTS);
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

  it("draws no break line when the payload's break is null", () => {
    const option = toTrendOption(reading(null, null), AXIS, facts(), TEXTS);
    const first = seriesOf(option!)[0];

    // The median line stays; the seam does not: no markLine entry addresses
    // the x axis at all.
    expect(first.markLine).toBeDefined();
    expect(first.markLine!.data.every((entry) => !("xAxis" in entry))).toBe(true);
  });

  it("draws the v1 -> v2 seam only when the break names a day the axis carries", () => {
    const crossed = toTrendOption(reading("2026-11-10", "2026-11-10"), AXIS, facts(), TEXTS);
    const first = seriesOf(crossed!)[0];
    const seam = first.markLine!.data.find((entry) => "xAxis" in entry);

    expect(seam).toMatchObject({ xAxis: "2026-11-10" });

    // A break outside the window is not announced: the seam stays away even
    // though the payload named one.
    const outside = toTrendOption(reading("2026-11-10", "2026-11-30"), AXIS, facts(), TEXTS);
    const noSeam = seriesOf(outside!)[0];
    expect(noSeam.markLine!.data.find((entry) => "xAxis" in entry)).toBeUndefined();
  });

  it("carries the rubric badge in the tooltip, named for the point's own version", () => {
    const option = toTrendOption(reading(null, null), AXIS, facts(), TEXTS);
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

  it("returns null for fewer than two drawable points", () => {
    const single = efficiencyReadingOf({
      trend: {
        break: null,
        boundary: null,
        segments: [[{ date: "2026-11-07", value: 46.7, version: "v1" }]],
      },
    })!;
    expect(toTrendOption(single, AXIS, facts(), TEXTS)).toBeNull();
  });

  it("prints the median markLine with the reading's own median", () => {
    const view = reading(null, null);
    const option = toTrendOption(view, AXIS, facts(), TEXTS);
    const first = seriesOf(option!)[0];
    const medianLine = first.markLine!.data.find((entry) => "yAxis" in entry);

    const expected = trendMedianOf(view);
    expect(expected).toBeCloseTo(66.7, 5);
    expect(medianLine).toMatchObject({ yAxis: 66.7 });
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
