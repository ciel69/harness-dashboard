// Owner test for the panel's answer (R1, D-6): the catalog goes in, three field
// groups and the runtime-label glue come out.
//
// This is the only file where the two unreachable-in-the-widget branches are
// proven: a catalog that declares no runtime label (R1.6) and a field whose
// only label is `agent` (R3.4, R3.5). The widget reads the module-level
// `seriesMap`, so a synthetic catalog cannot be handed to it; here the catalog
// is an argument.

import { describe, expect, it } from "vitest";

import { seriesMap } from "@/entities/otel";
import type { SeriesEntry, SeriesKey, SeriesMap } from "@/entities/otel";

import { coverageAnswerOf } from "./answer";

/** A catalog over the given entries; the rest of the seven are simply absent. */
function catalog(series: Partial<Record<SeriesKey, SeriesEntry>>): SeriesMap {
  return { measuredAt: "2026-11-29T12:51:12+00:00", runtimes: ["opencode"], series } as SeriesMap;
}

/** A present counter with a name, the given labels and a runtime label. */
function field(labels: string[], runtimeLabel: string | null): SeriesEntry {
  return { name: "fixture_total", type: "counter", labels, runtimeLabel, state: "present" };
}

describe("coverageAnswerOf: the measured catalog", () => {
  it("splits its seven fields into 7 · 1 · 5 · 1", () => {
    const answer = coverageAnswerOf(seriesMap);
    expect(answer.fields).toHaveLength(7);
    expect(answer.attributable).toEqual(["spanCalls"]);
    expect(answer.notAttributable).toEqual([
      "cost",
      "tokens",
      "toolDuration",
      "sessionCount",
      "retryCount",
    ]);
    expect(answer.absent).toEqual(["ttft"]);
    // The three groups partition the fields: nothing counted twice, nothing lost.
    expect(answer.attributable.length + answer.notAttributable.length + answer.absent.length).toBe(
      answer.fields.length,
    );
  });

  it("glues the runtime label once", () => {
    const answer = coverageAnswerOf(seriesMap);
    expect(answer.runtimeLabels).toEqual(["harness_runtime"]);
    expect(answer.runtimeLabelsText).toBe(answer.runtimeLabels.join(", "));
  });
});

describe("coverageAnswerOf: the order of the checks", () => {
  it("puts an entry with both marks into `absent` only", () => {
    // R1.2: a query is not built for a field with no name, so counting it as
    // attributable too would break 1 + 5 + 1 = 7.
    const answer = coverageAnswerOf(catalog({ cost: { ...field(["harness_runtime"], "harness_runtime"), name: null } }));
    expect(answer.absent).toEqual(["cost"]);
    expect(answer.attributable).toEqual([]);
    expect(answer.notAttributable).toEqual([]);
  });

  it("is absent above not-attributable and not-attributable above attributable", () => {
    const answer = coverageAnswerOf(
      catalog({
        cost: field(["currency"], null),
        tokens: field(["harness_runtime"], "harness_runtime"),
        ttft: { ...field([], null), name: null },
      }),
    );
    expect(answer.fields).toEqual(["cost", "tokens", "ttft"]);
    expect(answer.notAttributable).toEqual(["cost"]);
    expect(answer.attributable).toEqual(["tokens"]);
    expect(answer.absent).toEqual(["ttft"]);
  });
});

describe("coverageAnswerOf: what is not a runtime", () => {
  it("does not make a field attributable by its `agent` label", () => {
    // R3.4, R3.5: `agent` is the harness role, not the runtime.
    const answer = coverageAnswerOf(catalog({ cost: field(["agent", "currency"], null) }));
    expect(answer.attributable).toEqual([]);
    expect(answer.notAttributable).toEqual(["cost"]);
  });

  it("collects every distinct label and joins it once", () => {
    const answer = coverageAnswerOf(
      catalog({
        cost: field(["harness_runtime"], "harness_runtime"),
        tokens: field(["runtime"], "runtime"),
        sessionCount: field(["harness_runtime"], "harness_runtime"),
      }),
    );
    expect(answer.runtimeLabels).toEqual(["harness_runtime", "runtime"]);
    expect(answer.runtimeLabelsText).toBe("harness_runtime, runtime");
  });

  it("has no labels at all when neither field declares one (R1.6)", () => {
    // The state the widget can never enter: `missingLabel` is not printed and
    // the `title` of a field name is not printed when this list is empty.
    const answer = coverageAnswerOf(
      catalog({ cost: field(["currency"], null), tokens: field(["agent"], null) }),
    );
    expect(answer.attributable).toEqual([]);
    expect(answer.runtimeLabels).toEqual([]);
    expect(answer.runtimeLabelsText).toBe("");
    expect(answer.notAttributable).toEqual(["cost", "tokens"]);
  });
});
