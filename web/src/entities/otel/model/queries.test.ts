// The builders are checked against the real catalog, and against a fixture
// whose shape is dictated by `design.md` lines 155-168 - the fixture exists so
// a test can prove the builders read the *map* rather than a literal, by
// changing the map and watching every query follow.

import { describe, expect, it } from "vitest";

import {
  consoleExampleQuery,
  costQuery,
  coverageQueries,
  retriesQuery,
  sessionListQuery,
  sessionsQuery,
  tokensByTypeQuery,
  toolLatencyByToolQuery,
  toolLatencyQuery,
  ttftQuery,
} from "./queries";
import type { SeriesMap } from "./types";

/** A fixture that mirrors the measured catalog's shape with obvious names. */
const fixture: SeriesMap = {
  measuredAt: "2026-01-01T00:00:00+00:00",
  runtimes: ["opencode", "codex"],
  series: {
    cost: {
      name: "fixture_cost_total",
      type: "counter",
      labels: ["currency"],
      runtimeLabel: null,
      state: "present",
    },
    tokens: {
      name: "fixture_tokens_total",
      type: "counter",
      labels: ["type"],
      runtimeLabel: null,
      state: "present",
    },
    toolDuration: {
      name: "fixture_tool_duration_ms",
      type: "histogram",
      labels: ["tool_name"],
      runtimeLabel: null,
      toolLabel: "tool_name",
      state: "present",
    },
    sessionCount: {
      name: "fixture_sessions_total",
      type: "counter",
      labels: ["agent", "model"],
      runtimeLabel: null,
      state: "present",
    },
    retryCount: {
      name: "fixture_retries_total",
      type: "counter",
      labels: [],
      runtimeLabel: null,
      state: "absent-until-event",
    },
    spanCalls: {
      name: "fixture_spans_total",
      type: "counter",
      labels: ["harness_runtime"],
      runtimeLabel: "harness_runtime",
      state: "present",
    },
    ttft: {
      name: null,
      type: "histogram",
      labels: [],
      runtimeLabel: null,
      state: "absent-by-design",
      note: "producer sends no TTFT",
    },
  },
};

/** The same fixture with every name replaced, to prove nothing is hard-coded. */
const renamed: SeriesMap = {
  ...fixture,
  series: {
    ...fixture.series,
    cost: { ...fixture.series.cost, name: "renamed_cost_total" },
    toolDuration: { ...fixture.series.toolDuration, name: "renamed_tool_ms" },
    sessionCount: { ...fixture.series.sessionCount, name: "renamed_sessions_total" },
    retryCount: { ...fixture.series.retryCount, name: "renamed_retries_total" },
    spanCalls: { ...fixture.series.spanCalls, name: "renamed_spans_total" },
  },
};

describe("costQuery", () => {
  it("builds the exact sum-by-currency increase", () => {
    expect(costQuery(fixture, 15)).toBe(
      "sum by (currency) (increase(fixture_cost_total[15s]))",
    );
  });

  it("always carries by (currency) - summing currencies is forbidden", () => {
    expect(costQuery(fixture, 60)).toContain("by (currency)");
    expect(costQuery(renamed, 300)).toContain("by (currency)");
  });
});

describe("toolLatencyQuery", () => {
  it("builds histogram_quantile over the _bucket series at 5m", () => {
    expect(toolLatencyQuery(fixture, 0.95)).toBe(
      "histogram_quantile(0.95, sum by (le) (rate(fixture_tool_duration_ms_bucket[5m])))",
    );
  });

  it("appends _bucket at build time and never stores it", () => {
    const query = toolLatencyQuery(fixture, 0.5);
    expect(query).toContain("_bucket[");
    expect(fixture.series.toolDuration.name).not.toContain("_bucket");
  });
});

describe("toolLatencyByToolQuery", () => {
  it("builds topk(10, …) split by the tool label", () => {
    expect(toolLatencyByToolQuery(fixture, 300)).toBe(
      "topk(10, histogram_quantile(0.95, sum by (le, tool_name) (rate(fixture_tool_duration_ms_bucket[300s]))))",
    );
  });

  it("is null when the catalog knows no tool label", () => {
    const noTool: SeriesMap = {
      ...fixture,
      series: {
        ...fixture.series,
        toolDuration: { ...fixture.series.toolDuration, toolLabel: null },
      },
    };
    expect(toolLatencyByToolQuery(noTool, 300)).toBeNull();
  });
});

describe("retriesQuery", () => {
  it("builds the plain increase even for absent-until-event", () => {
    expect(retriesQuery(fixture, 60)).toBe("sum(increase(fixture_retries_total[60s]))");
  });
});

describe("tokensByTypeQuery", () => {
  it("reads the counter itself, split by type - never increase or rate", () => {
    // Measured 2026-11-29: `increase` over this counter counted the value before
    // every producer reset again and answered ~5·10⁸ tokens per 90 s against a
    // 7·10⁸ total. The bare counter is the only honest reading.
    expect(tokensByTypeQuery(fixture)).toBe("sum by (type) (fixture_tokens_total)");
    expect(tokensByTypeQuery(fixture)).not.toContain("increase");
    expect(tokensByTypeQuery(fixture)).not.toContain("rate");
  });

  it("takes the name from the catalog, so a rename follows", () => {
    const renamedTokens: SeriesMap = {
      ...fixture,
      series: { ...fixture.series, tokens: { ...fixture.series.tokens, name: "renamed_tokens_total" } },
    };
    expect(tokensByTypeQuery(renamedTokens)).toBe("sum by (type) (renamed_tokens_total)");
  });
});

describe("consoleExampleQuery", () => {
  it("opens on tokens per agent - short, real, and readable in both modes", () => {
    expect(consoleExampleQuery(fixture)).toBe("sum by (agent) (fixture_tokens_total)");
  });

  it("takes the name from the catalog too", () => {
    const renamedTokens: SeriesMap = {
      ...fixture,
      series: { ...fixture.series, tokens: { ...fixture.series.tokens, name: "renamed_tokens_total" } },
    };
    expect(consoleExampleQuery(renamedTokens)).toContain("renamed_tokens_total");
  });
});

describe("ttftQuery", () => {
  it("is null on absent-by-design", () => {
    expect(ttftQuery(fixture, 0.95)).toBeNull();
  });

  it("builds a quantile when the series is present", () => {
    const present: SeriesMap = {
      ...fixture,
      series: {
        ...fixture.series,
        ttft: { ...fixture.series.ttft, name: "fixture_ttft_ms", state: "present" },
      },
    };
    expect(ttftQuery(present, 0.5)).toBe(
      "histogram_quantile(0.5, sum by (le) (rate(fixture_ttft_ms_bucket[5m])))",
    );
  });
});

describe("sessionsQuery", () => {
  it("groups agent over sessionCount", () => {
    expect(sessionsQuery(fixture, "agent", 60)).toBe(
      "sum by (agent) (increase(fixture_sessions_total[60s]))",
    );
  });

  it("groups model over sessionCount", () => {
    expect(sessionsQuery(fixture, "model", 30)).toBe(
      "sum by (model) (increase(fixture_sessions_total[30s]))",
    );
  });

  it("groups runtime over spanCalls, filtered to agent invocations", () => {
    expect(sessionsQuery(fixture, "runtime", 60)).toBe(
      'sum by (harness_runtime) (increase(fixture_spans_total{gen_ai_operation_name="invoke_agent"}[60s]))',
    );
  });

  it("is null for runtime when spanCalls has no runtime label", () => {
    const noRuntime: SeriesMap = {
      ...fixture,
      series: {
        ...fixture.series,
        spanCalls: { ...fixture.series.spanCalls, runtimeLabel: null },
      },
    };
    expect(sessionsQuery(noRuntime, "runtime", 60)).toBeNull();
  });
});

describe("coverageQueries", () => {
  it("splits a runtime-labelled series by its label", () => {
    const spans = coverageQueries(fixture).find((c) => c.field === "spanCalls");
    expect(spans).toEqual({
      field: "spanCalls",
      runtime: "harness_runtime",
      expr: "count by (harness_runtime) (fixture_spans_total)",
    });
  });

  it("is null for a field with no runtime label", () => {
    const cost = coverageQueries(fixture).find((c) => c.field === "cost");
    expect(cost?.expr).toBeNull();
    expect(cost?.runtime).toBe("");
  });
});

describe("sessionListQuery", () => {
  /** The fixture's counter measured with `session_id`, as the live catalog is. */
  const withSessionId: SeriesMap = {
    ...fixture,
    series: {
      ...fixture.series,
      sessionCount: {
        ...fixture.series.sessionCount,
        labels: [...fixture.series.sessionCount.labels, "session_id"],
      },
    },
  };

  it("builds one series per session id over the window", () => {
    expect(sessionListQuery(withSessionId, 90)).toBe(
      "sum by (session_id) (increase(fixture_sessions_total[90s]))",
    );
  });

  it("is null when the counter carries no session_id label", () => {
    // The fixture's counter knows `agent` and `model` only: no list can be built.
    expect(sessionListQuery(fixture, 90)).toBeNull();
  });

  it("is null for an absent counter, whatever labels it claims", () => {
    const absent: SeriesMap = {
      ...fixture,
      series: {
        ...fixture.series,
        sessionCount: { ...withSessionId.series.sessionCount, state: "absent-by-design" },
      },
    };
    expect(sessionListQuery(absent, 90)).toBeNull();
  });
});

describe("hard rules over every builder", () => {
  /** Every string any builder can produce for the fixture. */
  function allQueries(map: SeriesMap): string[] {
    const built = [
      costQuery(map, 15),
      toolLatencyQuery(map, 0.5),
      toolLatencyQuery(map, 0.95),
      toolLatencyQuery(map, 0.99),
      retriesQuery(map, 15),
      sessionsQuery(map, "agent", 60),
      sessionsQuery(map, "model", 60),
      sessionsQuery(map, "runtime", 60),
      sessionListQuery(map, 60),
      toolLatencyByToolQuery(map, 300),
      ttftQuery(map, 0.95),
      ...coverageQueries(map).map((c) => c.expr),
    ];
    return built.filter((q): q is string => q !== null);
  }

  /** The fixture with `session_id` measured, so the list builder has a string. */
  const listable: SeriesMap = {
    ...fixture,
    series: {
      ...fixture.series,
      sessionCount: {
        ...fixture.series.sessionCount,
        labels: [...fixture.series.sessionCount.labels, "session_id"],
      },
    },
  };

  it("never contains vector(0) or or on()", () => {
    for (const map of [fixture, renamed, listable]) {
      for (const query of allQueries(map)) {
        expect(query).not.toContain("vector(0)");
        expect(query).not.toContain("or on()");
      }
    }
  });

  it("uses only names from the catalog", () => {
    const names = Object.values(fixture.series)
      .map((entry) => entry.name)
      .filter((name): name is string => name !== null);
    for (const query of allQueries(fixture).concat(allQueries(listable))) {
      // Every metric identifier in the query is a catalog name (with the
      // histogram's `_bucket` suffix), tested as a prefix match.
      const identifiers = query.match(/[a-z][a-z0-9_]*_total|[a-z][a-z0-9_]*_ms(?:_bucket)?/g) ?? [];
      for (const id of identifiers) {
        const base = id.replace(/_bucket$/, "");
        expect(names).toContain(base);
      }
    }
  });

  it("follows the map: renaming every name changes every query", () => {
    expect(costQuery(renamed, 15)).toContain("renamed_cost_total");
    expect(toolLatencyQuery(renamed, 0.95)).toContain("renamed_tool_ms_bucket");
    expect(retriesQuery(renamed, 15)).toContain("renamed_retries_total");
    expect(sessionsQuery(renamed, "agent", 60)).toContain("renamed_sessions_total");
    expect(sessionsQuery(renamed, "runtime", 60)).toContain("renamed_spans_total");
    expect(
      sessionListQuery(
        {
          ...renamed,
          series: {
            ...renamed.series,
            sessionCount: {
              ...renamed.series.sessionCount,
              labels: [...renamed.series.sessionCount.labels, "session_id"],
            },
          },
        },
        60,
      ),
    ).toContain("renamed_sessions_total");
  });
});
