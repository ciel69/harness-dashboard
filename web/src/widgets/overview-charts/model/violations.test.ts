// Owner test for the violations model: the legacy sort, the three shapes a
// kind can have (counted red, counted amber, not computable with no bar), the
// block's own total, and the honest absence. Pure builder, literal texts, no
// mount.

import { describe, expect, it } from "vitest";

import { toViolationsOption, violationsViewOf, type ViolationsTexts } from "./violations";

const TEXTS: ViolationsTexts = {
  kindLabel: (kind) => (kind === "task-over-30min" ? "worked over 30 min" : kind),
  colRule: "правило",
  ownerNone: "no rule owns this kind",
  nA: "n/a",
};

describe("the rule-name axis", () => {
  it("wraps a long name instead of truncating it", () => {
    // The names are the content of this chart: "работали дольше 30 мин" and
    // "работали дольше 90 мин" must stay tellable apart without hovering, so
    // the axis label may break at a space but must not cut at a fixed width.
    const option = toViolationsOption(
      [
        { kind: "task-over-90min", count: 3, computable: true, registered: true, ruleIds: [] },
      ],
      { ...TEXTS, kindLabel: () => "работали дольше 90 мин" },
    );
    const label = (option?.yAxis as { axisLabel: Record<string, unknown> }).axisLabel;
    expect(label["overflow"]).toBe("break");
    // `truncate` only guards a single word wider than the column.
    expect(label["lineOverflow"]).toBe("truncate");
    expect(label["width"]).toBeTypeOf("number");
    expect(label["width"]).toBeGreaterThanOrEqual(120);
  });
});

/** The golden shape: two counted kinds, one uncomputable, one unregistered zero. */
function summary(): Record<string, unknown> {
  return {
    violations: {
      total: 2,
      byKind: [
        { kind: "task-over-30min", count: 1, computable: true, registered: true, ruleIds: ["work-limit"] },
        { kind: "stale-claim", count: 0, computable: true, registered: false, ruleIds: [] },
        { kind: "over-90min-to-gate", count: 1, computable: true, registered: true, ruleIds: ["first-gate"] },
        { kind: "experiment-no-tests", count: 0, computable: false, registered: false, ruleIds: [] },
        { kind: "continue-after-gate", count: 1, computable: true, registered: true, ruleIds: ["no-continue"] },
      ],
    },
  };
}

/** The option's bars in axis order (bottom to top). */
function barsOf(option: NonNullable<ReturnType<typeof toViolationsOption>>): Array<{
  value: number | null;
  itemStyle: { color: string };
}> {
  const series = option.series as unknown as Array<{
    data: Array<{ value: number | null; itemStyle: { color: string } }>;
  }>;
  return series[0].data;
}

describe("violationsViewOf", () => {
  it("reads an absent block and a block without byKind as null, never as a zero registry", () => {
    expect(violationsViewOf(undefined)).toBeNull();
    expect(violationsViewOf({})).toBeNull();
    expect(violationsViewOf({ violations: { total: 0 } })).toBeNull();
  });

  it("sorts computable first, then registered, then by count, and keeps the block's own total", () => {
    const view = violationsViewOf(summary())!;
    expect(view.total).toBe(2);
    // The three counted kinds tie at one break each, so the sort keeps the
    // payload's own order among them - the legacy comparator was stable too.
    expect(view.entries.map((entry) => entry.kind)).toEqual([
      "task-over-30min",
      "over-90min-to-gate",
      "continue-after-gate",
      "stale-claim",
      "experiment-no-tests",
    ]);
  });
});

describe("toViolationsOption", () => {
  it("returns null without entries, so the caller shows the no-registry sentence", () => {
    expect(toViolationsOption([], TEXTS)).toBeNull();
  });

  it("colors counted kinds by their registry state and draws no bar for an uncomputable one", () => {
    const option = toViolationsOption(violationsViewOf(summary())!.entries, TEXTS);
    const bars = barsOf(option!);

    // The axis reads top-down: the heaviest kind is the last bar in the array.
    const uncomputable = bars[0];
    expect(uncomputable.value).toBeNull();
    expect(uncomputable.itemStyle.color).toBe("#ff9f45");

    const registered = bars[bars.length - 1];
    expect(registered.value).toBe(1);
    expect(registered.itemStyle.color).toBe("#ff6b6b");

    // An unregistered but computable kind draws amber, and a zero count still
    // draws its (empty) red-amber shape rather than disappearing: zero breaks
    // are a fact, not an absence.
    const unregistered = bars[1];
    expect(unregistered.itemStyle.color).toBe("#ff9f45");
    expect(unregistered.value).toBe(0);
  });

  it("labels the axis through the catalogue's kind names, the heavy kind on top", () => {
    const option = toViolationsOption(violationsViewOf(summary())!.entries, TEXTS);
    const categories = (option!.yAxis as { data: string[] }).data;

    expect(categories[categories.length - 1]).toBe("worked over 30 min");
    expect(categories).toHaveLength(5);
  });

  it("prints the kind, its count and its rules in the tooltip, n/a for the uncomputable", () => {
    const option = toViolationsOption(violationsViewOf(summary())!.entries, TEXTS);
    const formatter = (option!.tooltip as { formatter: (params: unknown) => string }).formatter;

    // The tooltip indexes the same reversed order the bars do, so index 0 is
    // the chart's bottom bar - the uncomputable kind. Its head is the n/a
    // word, never a zero standing in for a rule the ledger cannot measure.
    const uncomputable = formatter({ dataIndex: 0 }) as string;
    expect(uncomputable).toContain("<span>n/a</span>");
    expect(uncomputable).toContain("no rule owns this kind");
    expect(uncomputable).not.toContain("<span>0</span>");

    const counted = formatter({ dataIndex: 4 }) as string;
    // The chart's top bar is the heaviest counted kind, with its own rules.
    expect(counted).toContain("worked over 30 min");
    expect(counted).toContain("<span>1</span>");
    expect(counted).toContain("work-limit");
  });
});

describe("the counts of violations", () => {
  it("prints the tooltip head and the count axis through the shared formatter", () => {
    const option = toViolationsOption(
      [{ kind: "task-over-30min", count: 1234, computable: true, registered: true, ruleIds: [] }],
      TEXTS,
    );
    const formatter = (option!.tooltip as { formatter: (params: unknown) => string }).formatter;
    expect(formatter({ dataIndex: 0 })).toContain("<span>1\u00a0234</span>");

    const axis = (option!.xAxis as { axisLabel: { formatter: (value: number) => string } }).axisLabel;
    expect(axis.formatter(1234)).toBe("1\u00a0234");
  });
});
