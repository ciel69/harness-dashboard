// Owner test for `shared/ui/chart/line.ts` - the one accent line two panels of
// «Наблюдаемость» draw under their figures.
//
// The rules the widget tests only see indirectly are pinned here: one series in
// the panel's accent ink, no fill, no legend, the reader's own clock on the x
// axis, and `null` when there is nothing to draw (the caller then prints its own
// sentence instead of an empty axis).

import { afterAll, beforeAll, describe, expect, it } from "vitest";

import type { PromSeries } from "@/shared/api";

import { toSingleLineOption, ceilingOf } from "./line";
import { INK } from "./ink";

const ORIGINAL_TZ = process.env.TZ;

beforeAll(() => {
  process.env.TZ = "Europe/Moscow";
});

afterAll(() => {
  process.env.TZ = ORIGINAL_TZ;
});

/** 12:55 UTC, 15:55 in the zone this file pins. */
const T = 1_795_956_900;

const series: PromSeries[] = [
  { metric: {}, values: [[T - 1800, "51"], [T, "84"]] },
];

describe("toSingleLineOption", () => {
  it("draws one accent line with no fill and no legend", () => {
    const option = toSingleLineOption(series)!;
    const line = (option.series as Array<Record<string, unknown>>)[0]!;
    expect(option.series).toHaveLength(1);
    expect(line.type).toBe("line");
    expect(line.smooth).toBe(false);
    expect((line.lineStyle as { color: string }).color).toBe(INK.accent);
    expect((line.itemStyle as { color: string }).color).toBe(INK.accent);
    // A shape, not an area: no fill under the curve and no second axis.
    expect(line.areaStyle).toBeUndefined();
    expect(option.legend).toBeUndefined();
    expect(option.yAxis).toBeDefined();
  });

  it("labels the x axis with the reader's clock, not the ISO prefix", () => {
    const option = toSingleLineOption(series)!;
    const xAxis = option.xAxis as unknown as { data: string[] };
    expect(xAxis.data).toEqual(["15:25", "15:55"]);
  });

  it("gives the legend no band: a single line keeps the plot's height", () => {
    const option = toSingleLineOption(series)!;
    expect((option.grid as unknown as { top: number }).top).toBe(8);
  });

  it("starts the count axis at zero and leaves the flat line off the top edge", () => {
    // A truncated axis would exaggerate 51 → 84 by a fifth; a line at the top
    // gridline reads as clipped. 0 .. a round ceiling above the data.
    const option = toSingleLineOption(series)!;
    const yAxis = option.yAxis as unknown as {
      min: number;
      max: (value: { max: number }) => number;
    };
    expect(yAxis.min).toBe(0);
    expect(ceilingOf(84)).toBe(100);
    expect(ceilingOf(8)).toBe(10);
    expect(ceilingOf(0)).toBe(1);
    expect(ceilingOf(1200)).toBe(2000);
  });

  it("is null when there is no finite point, so the caller can say so", () => {
    expect(toSingleLineOption(null)).toBeNull();
    expect(toSingleLineOption([])).toBeNull();
    expect(toSingleLineOption([{ metric: {}, values: [] }])).toBeNull();
    expect(toSingleLineOption([{ metric: {}, values: [[T, "NaN"]] }])).toBeNull();
  });

  it("keeps a flat line: a shape at rest is still a shape", () => {
    const flat = toSingleLineOption([{ metric: {}, values: [[T - 1800, "8"], [T, "8"]] }]);
    expect(flat).not.toBeNull();
    const line = (flat!.series as Array<{ data: number[] }>)[0]!;
    expect(line.data).toEqual([8, 8]);
  });

  it("turns the entry growth off under reduced motion", () => {
    const option = toSingleLineOption(series, { reducedMotion: true })!;
    expect(option.animation).toBe(false);
  });
});
