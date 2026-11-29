// `cellState` is the one place "no data" is kept apart from "not attributable"
// and "unavailable" (R7.5). `cutRows` is the one place a runtime group's value
// is computed. Each test pins one rule and the answer that must not be read as
// another.

import { describe, expect, it } from "vitest";

import type { OtelQueryResult } from "@/shared/api";

// The barrel, not the module: both predicates are part of the slice's public
// contract, and importing them here proves the export line (R2.3).
import { cellState, coverageCell, cutRows, isOutsideCatalog, isUnlabeled } from "@/entities/otel";
import type { SeriesEntry } from "./types";

/** A series that splits by runtime. */
const attributable: SeriesEntry = {
  name: "fixture_spans_total",
  type: "counter",
  labels: ["harness_runtime"],
  runtimeLabel: "harness_runtime",
  state: "present",
};

/** A series with no runtime label at all (e.g. the cost counter). */
const notAttributable: SeriesEntry = {
  name: "fixture_cost_total",
  type: "counter",
  labels: ["currency"],
  runtimeLabel: null,
  state: "present",
};

/** The catalog's declared runtimes, without the value the live answer carries. */
const DECLARED = ["opencode", "claude-code", "codex", "kiro-cli", "kiro-ide", "hermes"];

/** One series sample per `[label value, value]` pair; `null` = no label value. */
function answer(entries: Array<[string | null, string]>): OtelQueryResult {
  return {
    status: "success",
    data: {
      resultType: "vector",
      result: entries.map(([runtime, value]) => {
        const metric: Record<string, string> = runtime === null ? {} : { harness_runtime: runtime };
        return { metric, value: [1_700_000_000, value] };
      }),
    },
  };
}

/** A vector answer: one point per labelled runtime, value `7` each. */
function vector(labels: string[]): OtelQueryResult {
  return answer(labels.map((runtime): [string, string] => [runtime, "7"]));
}

describe("cellState", () => {
  it("reads data when the answer carries a point for that runtime", () => {
    expect(cellState(attributable, "opencode", vector(["opencode", "codex"]))).toBe("data");
  });

  it("reads no-data when the answer is empty for that runtime", () => {
    expect(cellState(attributable, "hermes", vector(["opencode", "codex"]))).toBe("no-data");
  });

  it("reads no-data for a successful answer with no series at all", () => {
    expect(cellState(attributable, "opencode", { status: "success", data: { resultType: "vector", result: [] } })).toBe(
      "no-data",
    );
  });

  it("reads not-attributable for a series with no runtime label", () => {
    expect(cellState(notAttributable, "opencode", vector(["opencode"]))).toBe("not-attributable");
  });

  it("reads unavailable for a Prometheus error answer", () => {
    expect(cellState(attributable, "opencode", { status: "error", error: "bad query" })).toBe(
      "unavailable",
    );
  });

  it("reads unavailable when nothing was asked yet", () => {
    expect(cellState(attributable, "opencode", null)).toBe("unavailable");
  });

  it("keeps not-attributable above unavailable - no query was possible", () => {
    expect(cellState(notAttributable, "opencode", null)).toBe("not-attributable");
  });

  it("keeps a group that summed to zero as data - a zero is a measurement", () => {
    // R4.4: the group is there and answered `0`; "no data" would claim the
    // producer stayed silent where it in fact measured nothing.
    expect(cellState(attributable, "hermes", answer([["hermes", "0"]]))).toBe("data");
  });

  it("reads the group with no label value as data when the answer carries it", () => {
    // R4.5: `undefined === ""` is false, so the empty group needs the named
    // predicate rather than a plain equality.
    expect(cellState(attributable, "", answer([[null, "4"]]))).toBe("data");
  });
});

describe("coverageCell", () => {
  it("carries the group's total, not the number of series", () => {
    const cell = coverageCell(attributable, "spanCalls", "opencode", answer([["opencode", "1"], ["opencode", "2"]]));
    expect(cell).toEqual({ field: "spanCalls", runtime: "opencode", state: "data", value: 3 });
  });

  it("carries zero for a measured group", () => {
    const cell = coverageCell(attributable, "spanCalls", "hermes", answer([["hermes", "0"]]));
    expect(cell.state).toBe("data");
    expect(cell.value).toBe(0);
  });

  it("sums the series with no label value under the empty group", () => {
    const cell = coverageCell(attributable, "spanCalls", "", answer([[null, "7"], [null, "3"]]));
    expect(cell.state).toBe("data");
    expect(cell.value).toBe(10);
  });

  it("has no value outside the data state", () => {
    const cell = coverageCell(attributable, "spanCalls", "hermes", answer([["opencode", "1"]]));
    expect(cell.state).toBe("no-data");
    expect(cell.value).toBeNull();
  });
});

describe("isUnlabeled", () => {
  it("is true when the label value is absent, not when it is a value", () => {
    expect(isUnlabeled(undefined)).toBe(true);
    expect(isUnlabeled(null)).toBe(true);
    expect(isUnlabeled("")).toBe(true);
    expect(isUnlabeled("0")).toBe(false);
    expect(isUnlabeled("opencode")).toBe(false);
  });
});

describe("isOutsideCatalog", () => {
  it("is true for a value the catalog does not declare", () => {
    // `fact` 29.11.2026: the stack answers `kiro`, the catalog names `kiro-cli`
    // and `kiro-ide`.
    expect(isOutsideCatalog("kiro", DECLARED)).toBe(true);
  });

  it("is false for a declared value and for the empty group", () => {
    expect(isOutsideCatalog("opencode", DECLARED)).toBe(false);
    expect(isOutsideCatalog("", DECLARED)).toBe(false);
  });
});

describe("cutRows", () => {
  it("sums the series of one group and never counts them", () => {
    const rows = cutRows(attributable, answer([["opencode", "1"], ["opencode", "2"]]), DECLARED);
    expect(rows).toEqual([
      { runtime: "opencode", value: 3, unlabeled: false, outsideCatalog: false },
    ]);
  });

  it("orders by descending value, the unlabeled group last whatever its value", () => {
    const rows = cutRows(
      attributable,
      answer([["opencode", "781"], ["hermes", "41535"], ["kiro", "2"], [null, "34802"]]),
      DECLARED,
    );
    expect(rows.map((row) => row.runtime)).toEqual(["hermes", "opencode", "kiro", ""]);
    expect(rows[3].unlabeled).toBe(true);
  });

  it("breaks a tie by label so two answers of one window agree", () => {
    const rows = cutRows(attributable, answer([["opencode", "5"], ["hermes", "5"]]), DECLARED);
    expect(rows.map((row) => row.runtime)).toEqual(["hermes", "opencode"]);
  });

  it("prints a zero group as a row", () => {
    const rows = cutRows(attributable, answer([["opencode", "0"]]), DECLARED);
    expect(rows).toHaveLength(1);
    expect(rows[0].value).toBe(0);
  });

  it("marks a value the catalog does not declare", () => {
    const rows = cutRows(attributable, answer([["kiro", "2"]]), DECLARED);
    expect(rows[0]).toMatchObject({ runtime: "kiro", outsideCatalog: true, unlabeled: false });
  });

  it("draws no row for a declared runtime the answer did not carry", () => {
    const rows = cutRows(attributable, answer([["opencode", "1"]]), DECLARED);
    expect(rows.map((row) => row.runtime)).toEqual(["opencode"]);
  });

  it("is empty for a refused answer and for a field with no runtime label", () => {
    expect(cutRows(attributable, { status: "error", error: "bad query" }, DECLARED)).toEqual([]);
    expect(cutRows(attributable, null, DECLARED)).toEqual([]);
    expect(cutRows(notAttributable, answer([["opencode", "1"]]), DECLARED)).toEqual([]);
  });
});
