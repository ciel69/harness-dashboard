// `cellState` is the one place "no data" is kept apart from "not attributable"
// and "unavailable" (R7.5). Each test pins one of the four states and the
// answer that must not be read as another.

import { describe, expect, it } from "vitest";

import type { OtelQueryResult } from "@/shared/api";

import { cellState } from "./coverage";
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

/** A vector answer: one point per labelled runtime. */
function vector(labels: string[]): OtelQueryResult {
  return {
    status: "success",
    data: {
      resultType: "vector",
      result: labels.map((runtime) => ({
        metric: { harness_runtime: runtime },
        value: [1_700_000_000, "7"],
      })),
    },
  };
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
});
