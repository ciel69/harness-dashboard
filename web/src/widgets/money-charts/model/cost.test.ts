// Owner test for the "Spend per period" option builder (frontend-vue item 20).
//
// One `it` per reading rule the port must keep:
//
//   * three stack parts on one stack, and a part the payload did not measure
//     stays `null` - never a zero column standing in for a measurement
//     nobody made (Requirement 7.1);
//   * no priced bucket at all means `null`, so the caller shows the empty
//     sentence instead of an axis of zeros;
//   * the per-merge line exists only when there is a trend to read - two or
//     more priced buckets - and one priced bucket draws no line and no right
//     axis;
//   * the overhead stack sums the per-day rows inside each bucket's window,
//     and a field that is not a number contributes nothing;
//   * the legacy window trim: leading/trailing buckets without rows are cut
//     beyond one measured neighbour, and a `null` row count is unknown, not
//     empty, so it stops the trim;
//   * series names are data, not translations - the builder stays pure and
//     the widget owns the language.

import { describe, expect, it } from "vitest";

import { buildCostChart, type CostSeriesNames } from "./cost";

/** The names the widget would pass after `t()`; fixed here, so the assertions
 *  about them are about the builder, not about the dictionary. */
const NAMES: CostSeriesNames = {
  work: "work",
  gate: "gates",
  overhead: "overhead",
  line: "per merged",
};

/** A day-bucket with the fields the chart reads; `over` fills the rest. */
function bucket(over: Record<string, unknown>): Record<string, unknown> {
  return { total: 1, cost: 0, costWork: null, costGate: null, ...over };
}

/** One priced two-bucket window: the smallest chart with a line on it. */
function pricedWindow() {
  const buckets = [
    bucket({
      key: "10",
      start: "2026-11-10",
      end: "2026-11-10",
      cost: 10,
      costWork: 6,
      costGate: 4,
      pricedMerged: 1,
      merged: 1,
    }),
    bucket({
      key: "11",
      start: "2026-11-11",
      end: "2026-11-11",
      cost: 5,
      costWork: null, // the split of this bucket was never measured
      costGate: 5,
      pricedMerged: 1,
      merged: 1,
    }),
  ];
  const overheadPerDay = [{ at: "2026-11-11", sessionRub: 2, residualRub: 1 }];
  return { buckets, overheadPerDay };
}

/** The series list of a built option, narrowed to what the assertions read. */
function seriesOf(option: NonNullable<ReturnType<typeof buildCostChart>["option"]>): Array<
  Record<string, unknown>
> {
  return (option as unknown as { series: Array<Record<string, unknown>> }).series;
}

describe("buildCostChart", () => {
  it("stacks work, gates and overhead, keeping an unmeasured part null", () => {
    const { option, facts } = buildCostChart({ ...pricedWindow(), names: NAMES });
    expect(option).not.toBeNull();

    const series = seriesOf(option!);
    expect(series.map((entry) => entry.name)).toEqual(["work", "gates", "overhead", "per merged"]);
    for (const entry of series.slice(0, 3)) {
      expect(entry.type).toBe("bar");
      expect(entry.stack).toBe("cost");
    }

    // The first bucket's parts, in stack order: work 6, gates 4, no overhead.
    const work = series[0].data as Array<number | null>;
    const gate = series[1].data as Array<number | null>;
    const overhead = series[2].data as Array<number | null>;
    expect(work).toEqual([6, null]); // null, never 0: the split is unknown
    expect(gate).toEqual([4, 5]);
    expect(overhead).toEqual([null, 3]); // the per-day rows land in the window
    expect(facts).toEqual({ pricedBuckets: 2, line: true, overhead: true });
  });

  it("returns null when no bucket carries a priced figure", () => {
    const buckets = [bucket({ key: "10", start: "2026-11-10" }), bucket({ key: "11", start: "2026-11-11" })];
    const { option, facts } = buildCostChart({ buckets, overheadPerDay: [], names: NAMES });
    expect(option).toBeNull();
    expect(facts).toEqual({ pricedBuckets: 0, line: false, overhead: false });
  });

  it("draws no line and no right axis for a single priced bucket", () => {
    const buckets = [
      bucket({
        key: "10",
        start: "2026-11-10",
        cost: 7,
        costWork: 7,
        costGate: 0,
        pricedMerged: 1,
        merged: 1,
      }),
    ];
    const { option, facts } = buildCostChart({ buckets, overheadPerDay: [], names: NAMES });
    expect(option).not.toBeNull();

    const series = seriesOf(option!);
    expect(series.map((entry) => entry.name)).toEqual(["work", "gates"]); // no line, no overhead
    const axes = (option as unknown as { yAxis: Array<Record<string, unknown>> }).yAxis;
    expect(axes).toHaveLength(1); // no right axis without a line
    expect(facts.line).toBe(false);
  });

  it("keeps the per-merge line's gaps null instead of zero", () => {
    const buckets = [
      bucket({ key: "10", start: "2026-11-10", cost: 9, costWork: 9, costGate: 0, pricedMerged: 1, merged: 1 }),
      bucket({ key: "11", start: "2026-11-11", cost: 4, costWork: 4, costGate: 0, pricedMerged: 0, merged: 1 }),
      bucket({ key: "12", start: "2026-11-12", cost: 2, costWork: 2, costGate: 0, pricedMerged: 1, merged: 1 }),
    ];
    const { option } = buildCostChart({ buckets, overheadPerDay: [], names: NAMES });
    expect(option).not.toBeNull();

    const line = seriesOf(option!).find((entry) => entry.name === "per merged")!;
    expect(line.type).toBe("line");
    expect(line.connectNulls).toBe(false);
    // The unpriced middle bucket has no per-merge figure: a gap, not a zero.
    expect(line.data).toEqual([9, null, 2]);
  });

  it("sums overhead only from the per-day rows inside each bucket's window", () => {
    const buckets = [
      bucket({ key: "10", start: "2026-11-10", end: "2026-11-10", cost: 1, costWork: 1, costGate: 0, pricedMerged: 1, merged: 1 }),
      bucket({ key: "12", start: "2026-11-12", end: "2026-11-12", cost: 1, costWork: 1, costGate: 0, pricedMerged: 1, merged: 1 }),
    ];
    const overheadPerDay = [
      { at: "2026-11-10", sessionRub: 2.5, residualRub: 0.5 }, // inside the first window
      { at: "2026-11-11", sessionRub: 100, residualRub: 100 }, // between the two windows
      { at: "2026-11-12", sessionRub: "<volatile>", residualRub: null }, // not a number: nothing
    ];
    const { option } = buildCostChart({ buckets, overheadPerDay, names: NAMES });
    expect(option).not.toBeNull();

    const overhead = seriesOf(option!).find((entry) => entry.name === "overhead")!;
    expect(overhead.data).toEqual([3, null]); // 2.5 + 0.5, and nothing invented
  });

  it("trims rowless edge buckets beyond one neighbour, and a null count is not empty", () => {
    // Two overhead-carrying but rowless buckets before the first measured one:
    // the trim keeps only the immediate neighbour, so E1 falls out of the
    // window and its overhead must not be drawn either.
    const buckets = [
      bucket({ key: "E1", start: "2026-11-01", total: 0 }),
      bucket({ key: "E2", start: "2026-11-02", total: 0 }),
      bucket({ key: "M", start: "2026-11-03", total: 2 }),
      // A trailing bucket whose row count is null is unknown, not empty, so
      // the trim stops at it and its overhead stays measurable.
      bucket({ key: "N", start: "2026-11-04", total: null }),
    ];
    const overheadPerDay = [
      { at: "2026-11-01", sessionRub: 2 },
      { at: "2026-11-02", sessionRub: 2 },
      { at: "2026-11-03", sessionRub: 2 },
      { at: "2026-11-04", sessionRub: 2 },
    ];
    const { option, facts } = buildCostChart({ buckets, overheadPerDay, names: NAMES });
    expect(option).not.toBeNull();

    const axis = (option as unknown as { xAxis: { data: string[] } }).xAxis;
    expect(axis.data).toEqual(["E2", "M", "N"]); // E1 was trimmed away
    expect(facts.pricedBuckets).toBe(3);
  });

  it("takes the series names as data, so the language is the caller's", () => {
    const { option } = buildCostChart({
      ...pricedWindow(),
      names: { work: "работа", gate: "гейты", overhead: "overhead", line: "₽ за слитую задачу" },
    });
    expect(option).not.toBeNull();
    expect(seriesOf(option!).map((entry) => entry.name)).toEqual([
      "работа",
      "гейты",
      "overhead",
      "₽ за слитую задачу",
    ]);
  });
});
