// Owner test for the merged-vs-fix model: the grain's own source, the legacy
// trim with its one empty neighbour, the two columns per bucket, and the
// honest absence (no buckets) that leaves the empty sentence. Pure builder,
// literal texts, no mount.

import { describe, expect, it } from "vitest";

import { bucketsOf, toMergedFixOption, trimBuckets, type MergedFixTexts } from "./merged-fix";

const TEXTS: MergedFixTexts = {
  mergedLegend: "merged",
  fixLegend: "with a fix round",
};

function bucket(key: string, merged: number, fix: number, total: number, start = `2026-11-${key.padStart(2, "0")}`) {
  return { key, start, end: null, merged, fix, total };
}

/** Empty weeks on both sides of one working week, the trim's own case. */
function weeks(): Array<ReturnType<typeof bucket>> {
  return [
    bucket("W36", 0, 0, 0),
    bucket("W37", 0, 0, 0),
    bucket("W38", 1, 1, 2),
    bucket("W39", 0, 0, 0),
    bucket("W40", 0, 0, 0),
  ];
}

describe("bucketsOf", () => {
  it("reads weeks and days from the block the grain names, and nothing else", () => {
    const summary = {
      weeks: [{ key: "W38", merged: 1, fix: 1, total: 2, start: "2026-11-09" }],
      days: [{ key: "10", merged: 0, fix: 1, total: 1, start: "2026-11-10" }],
    };
    expect(bucketsOf(summary, "week")).toHaveLength(1);
    expect(bucketsOf(summary, "day")[0].key).toBe("10");
    expect(bucketsOf(undefined, "week")).toEqual([]);
    expect(bucketsOf({ weeks: "nope" }, "week")).toEqual([]);
    // A malformed entry is skipped, not a throw.
    expect(bucketsOf({ days: [null, { key: "07", merged: 0, fix: 1, total: 1 }] }, "day")).toHaveLength(1);
  });
});

describe("trimBuckets", () => {
  it("cuts the empty neighbours but keeps one on each side", () => {
    const { shown, trimmed } = trimBuckets(weeks());
    expect(shown.map((bucket) => bucket.key)).toEqual(["W37", "W38", "W39"]);
    expect(trimmed).toBe(true);
  });

  it("leaves a window with nothing to trim alone", () => {
    const all = [bucket("W38", 1, 1, 2)];
    const { shown, trimmed } = trimBuckets(all);
    expect(shown).toEqual(all);
    expect(trimmed).toBe(false);

    // An all-empty window is shown whole, its emptiness stated by the chart.
    const empties = trimBuckets(weeks().slice(0, 2));
    expect(empties.shown).toHaveLength(2);
    expect(empties.trimmed).toBe(false);
  });
});

describe("toMergedFixOption", () => {
  it("returns null without buckets, so the caller shows the empty sentence", () => {
    expect(toMergedFixOption([], TEXTS)).toBeNull();
  });

  it("draws two columns per bucket, never a stack and never a sum", () => {
    const option = toMergedFixOption(trimBuckets(weeks()).shown, TEXTS);
    const series = option!.series as unknown as Array<{
      name: string;
      type: string;
      stack?: string;
      data: number[];
    }>;

    expect(series.map((entry) => entry.name)).toEqual(["merged", "with a fix round"]);
    expect(series.every((entry) => entry.type === "bar" && entry.stack === undefined)).toBe(true);
    expect(series[0].data).toEqual([0, 1, 0]);
    expect(series[1].data).toEqual([0, 1, 0]);

    // The axis carries the trim's own categories.
    expect((option!.xAxis as { data: string[] }).data).toEqual(["W37", "W38", "W39"]);
  });

  it("prints a bucket's own two numbers in its tooltip", () => {
    const option = toMergedFixOption(trimBuckets(weeks()).shown, TEXTS);
    const formatter = (option!.tooltip as { formatter: (params: unknown) => string }).formatter;

    const tip = formatter([{ dataIndex: 1 }]) as string;
    expect(tip).toContain("W38");
    expect(tip).toContain("merged");
    expect(tip).toContain("1");
  });
});

describe("the counts of merged-fix", () => {
  it("prints the tooltip's two numbers and the count axis through the shared formatter", () => {
    const option = toMergedFixOption([bucket("W38", 1234, 56, 1290)], TEXTS);
    const formatter = (option!.tooltip as { formatter: (params: unknown) => string }).formatter;
    const tip = formatter([{ dataIndex: 0 }]) as string;
    // Grouped with the formatter's U+00A0, never the bare digits.
    expect(tip).toContain("1\u00a0234");
    expect(tip).toContain("56");

    const axis = (option!.yAxis as { axisLabel: { formatter: (value: number) => string } }).axisLabel;
    expect(axis.formatter(1234)).toBe("1\u00a0234");
    expect(axis.formatter(Number.NaN)).toBe("\u2014");
  });

  it("prints a measured zero as `0`, not the dash", () => {
    // W37 is a real bucket whose two counts are zero: absent is a dash, a zero
    // is a measurement, and the formatter keeps the two apart.
    const option = toMergedFixOption(trimBuckets(weeks()).shown, TEXTS);
    const formatter = (option!.tooltip as { formatter: (params: unknown) => string }).formatter;
    expect(formatter([{ dataIndex: 0 }])).toContain("<dd>0</dd>");
  });
});
