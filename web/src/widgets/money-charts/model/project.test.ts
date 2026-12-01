// Owner test for the project chart's option builder (frontend-vue item 20).
//
// One `it` per reading rule the port must keep:
//
//   * the buckets come from the repo's own rows, grouped by the day key of
//     `createdAtParsed`, merged counted per day, and only the last fourteen
//     days drawn;
//   * a row whose date is absent or the `<volatile>` sentinel is skipped, not
//     bucketed under garbage (Requirement 4.5) - and a window with no dated
//     row means `null`, so the caller shows the empty sentence;
//   * a day's cost sums only rows the producer priced; an unpriced day's cost
//     is absent, never a zero claiming the day was free;
//   * zero merges on a day that has rows is a real measurement and stays a
//     zero - "no data" is a row without a date, not a quiet day;
//   * the data items carry the day's facts beside the bar value, so a tooltip
//     formatter reads them without re-walking the rows.

import { describe, expect, it } from "vitest";

import { buildProjectChart } from "./project";

/** A ledger row with the fields the builder reads; `over` fills the rest. */
function row(over: Record<string, unknown>): Record<string, unknown> {
  return { outcome: "closed", costReported: 0, costRub: null, ...over };
}

/** The series list of a built option, narrowed to what the assertions read. */
interface Point {
  value: number;
  day: string;
  total: number;
  cost: number | null;
  priced: boolean;
}

function pointsOf(option: NonNullable<ReturnType<typeof buildProjectChart>["option"]>): Point[] {
  const series = (option as unknown as { series: Array<{ data: unknown[] }> }).series;
  return series[0].data as Point[];
}

describe("buildProjectChart", () => {
  it("buckets the repo's rows by day, counting merges and summing priced cost", () => {
    const rows = [
      row({ createdAtParsed: "2026-11-05T10:00:00Z", outcome: "closed" }),
      row({ createdAtParsed: "2026-11-05T11:00:00Z", outcome: "merged" }),
      row({
        createdAtParsed: "2026-11-07T09:30:00Z",
        outcome: "merged",
        costReported: 1,
        costRub: 2.75,
      }),
      row({ createdAtParsed: "2026-11-05T12:00:00Z", outcome: "merged" }),
    ];
    const { option, facts } = buildProjectChart({ rows, names: { merged: "merged" } });
    expect(option).not.toBeNull();
    expect(facts.days).toBe(2);

    const points = pointsOf(option!);
    expect(points).toEqual([
      // The fifth: two closed, two merged; nothing priced, so no cost.
      { value: 2, day: "2026-11-05", total: 3, cost: null, priced: false },
      // The seventh: one merged, priced 2.75.
      { value: 1, day: "2026-11-07", total: 1, cost: 2.75, priced: true },
    ]);

    const axis = (option as unknown as { xAxis: { data: string[] } }).xAxis;
    expect(axis.data).toEqual(["05", "07"]); // the legacy label: day of month
  });

  it("skips rows whose date is absent or the volatile sentinel", () => {
    const rows = [
      row({ createdAtParsed: "<volatile>", outcome: "merged" }),
      row({ createdAtParsed: null, outcome: "merged" }),
      row({ createdAtParsed: "not-a-date", outcome: "merged" }),
      row({ createdAtParsed: "2026-11-07T08:00:00Z", outcome: "merged" }),
    ];
    const { option, facts } = buildProjectChart({ rows, names: { merged: "merged" } });
    expect(option).not.toBeNull();
    expect(facts.days).toBe(1);
    expect(pointsOf(option!)[0].value).toBe(1);
  });

  it("returns null when no row carries a day, so the caller shows the empty sentence", () => {
    const rows = [row({ createdAtParsed: "<volatile>" }), row({ createdAtParsed: "" })];
    const { option, facts } = buildProjectChart({ rows, names: { merged: "merged" } });
    expect(option).toBeNull();
    expect(facts.days).toBe(0);
  });

  it("keeps a zero-merge day that has rows: a quiet day is a measurement", () => {
    const rows = [
      row({ createdAtParsed: "2026-11-05T10:00:00Z", outcome: "open" }),
      row({ createdAtParsed: "2026-11-05T11:00:00Z", outcome: "closed" }),
    ];
    const { option } = buildProjectChart({ rows, names: { merged: "merged" } });
    expect(option).not.toBeNull();
    expect(pointsOf(option!)[0]).toMatchObject({ value: 0, total: 2 });
  });

  it("draws only the last fourteen days, as the legacy window did", () => {
    // Twenty dated rows, one per day: only the last fourteen buckets remain.
    const rows = Array.from({ length: 20 }, (_, index) =>
      row({ createdAtParsed: `2026-11-${String(index + 1).padStart(2, "0")}T10:00:00Z` }),
    );
    const { option, facts } = buildProjectChart({ rows, names: { merged: "merged" } });
    expect(facts.days).toBe(14);
    const points = pointsOf(option!);
    expect(points[0].day).toBe("2026-11-07");
    expect(points[points.length - 1].day).toBe("2026-11-20");
  });

  it("counts a priced row's cost without writing anything back into it", () => {
    const rows = [
      row({ key: "demo/1.1", createdAtParsed: "2026-11-05T10:00:00Z", costReported: 1, costRub: 1.5 }),
    ];
    buildProjectChart({ rows, names: { merged: "merged" } });
    // The payload row is exactly what it was (Requirement 4.6): no derived
    // flag or summed field was appended by the reader.
    expect(Object.keys(rows[0]).sort()).toEqual(
      ["costReported", "costRub", "createdAtParsed", "key", "outcome"].sort(),
    );
    expect(rows[0].costReported).toBe(1);
  });
});

describe("the merge-count axis", () => {
  it("prints the y axis through the shared formatter, grouped with U+00A0", () => {
    const option = buildProjectChart({
      rows: [row({ createdAtParsed: "2026-11-05T10:00:00Z", outcome: "merged" })],
      names: { merged: "merged" },
    }).option;
    const axis = (option as unknown as { yAxis: { axisLabel: { formatter: (value: number) => string } } }).yAxis;
    expect(axis.axisLabel.formatter(1234)).toBe("1\u00a0234");
  });
});
