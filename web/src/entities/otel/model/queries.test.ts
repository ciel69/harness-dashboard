// The builders are checked against the real catalog, and against a fixture
// whose shape is dictated by `design.md` lines 155-168 - the fixture exists so
// a test can prove the builders read the *map* rather than a literal, by
// changing the map and watching every query follow.

import { describe, expect, it } from "vitest";

import {
  SESSION_SPLIT_LABEL,
  costQuery,
  coverageQueries,
  retriesInWindowQuery,
  sessionListQuery,
  sessionsInWindowQuery,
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

/** The fixture's session counter measured with `is_subagent`, as the live one is. */
const splittable: SeriesMap = {
  ...fixture,
  series: {
    ...fixture.series,
    sessionCount: {
      ...fixture.series.sessionCount,
      labels: [...fixture.series.sessionCount.labels, SESSION_SPLIT_LABEL],
    },
  },
};

const WINDOW = 21_600;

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

describe("retriesInWindowQuery", () => {
  it("measures the counter's growth over the whole window, at the window's end", () => {
    // The retry counter increments; the defect was the *step*, not `increase`:
    // `increase(…[90s])` answered 241 zeros over six hours (measured
    // 2026-11-29) because a 90-second step rarely holds a retry.
    expect(retriesInWindowQuery(fixture, WINDOW)).toBe(
      "sum(increase(fixture_retries_total[21600s]))",
    );
  });

  it("asks over the window, never over one step", () => {
    expect(retriesInWindowQuery(fixture, WINDOW)).toContain("[21600s]");
    expect(retriesInWindowQuery(fixture, WINDOW)).not.toContain("[90s]");
  });

  it("is null when the catalog carries no retry counter at all", () => {
    const absent: SeriesMap = {
      ...fixture,
      series: {
        ...fixture.series,
        retryCount: { ...fixture.series.retryCount, state: "absent-by-design", name: null },
      },
    };
    expect(retriesInWindowQuery(absent, WINDOW)).toBeNull();
  });
});

describe("sessionsInWindowQuery", () => {
  it("counts the series that were not there at the window's start, by set difference", () => {
    // The session counter is one series per session, created at `1` and never
    // incremented, and the producer drops the series when the session ends:
    // `increase` answers 0 always, and a difference of totals nets the sessions
    // that ended against the ones that began (measured: 48 against 102).
    //
    // `unless` and not `-`: vector arithmetic drops a label set with no partner
    // on either side (a group with no series at the start vanished; measured
    // 2026-11-29: 15 against 20) and goes negative on a lookback edge (`-1`,
    // measured twice). A set operation cannot do either.
    expect(sessionsInWindowQuery(fixture, WINDOW)).toBe(
      "count(count_over_time(fixture_sessions_total[21600s]) unless fixture_sessions_total offset 21600s) or vector(0)",
    );
  });

  it("splits by the measured label when the counter carries it", () => {
    expect(sessionsInWindowQuery(splittable, WINDOW, SESSION_SPLIT_LABEL)).toBe(
      "count by (is_subagent) (count_over_time(fixture_sessions_total[21600s]) unless fixture_sessions_total offset 21600s) or (count by (is_subagent) (count_over_time(fixture_sessions_total[21600s])) * 0)",
    );
  });

  it("drops a split the counter does not carry instead of asking for nothing", () => {
    // The fixture's counter knows `agent` and `model` only: an `is_subagent`
    // split would select no series, and a panel of one empty row is not a
    // reading.
    expect(sessionsInWindowQuery(fixture, WINDOW, SESSION_SPLIT_LABEL)).toBe(
      "count(count_over_time(fixture_sessions_total[21600s]) unless fixture_sessions_total offset 21600s) or vector(0)",
    );
  });

  it("never leans on `increase`, which a non-growing counter answers with zero", () => {
    expect(sessionsInWindowQuery(splittable, WINDOW, SESSION_SPLIT_LABEL)).not.toContain("increase");
  });

  it("never subtracts two vectors, so no row can go negative or vanish", () => {
    // The gate's defect, 2026-11-29: `count by (…) (…) - count by (…) (… offset …)`
    // is vector arithmetic. A group absent at the start was dropped (15 against
    // 20), a window with nothing alive at its start answered an empty vector
    // over 70 sessions, and a lookback edge produced a printed `-1`.
    for (const map of [fixture, splittable, renamed]) {
      for (const query of [
        sessionsInWindowQuery(map, WINDOW),
        sessionsInWindowQuery(map, WINDOW, SESSION_SPLIT_LABEL),
      ]) {
        expect(query).not.toBeNull();
        expect(query).toContain("unless");
        expect(query).not.toContain(" - ");
        // The only arithmetic left is the zero fill, and it multiplies by 0.
        expect(query).not.toMatch(/\)\s*-\s*count/);
      }
    }
  });

  it("makes a genuine zero a value, labelled per split group and never phantom", () => {
    // An aggregation over an empty set returns nothing and the panel prints
    // «стек не отдал счётчик сессий», so the count is filled with a zero. The
    // plain total ends in `or vector(0)`; `count(...)` and `vector(0)` are both
    // unlabelled, so `or` matches them exactly and no second series appears.
    expect(sessionsInWindowQuery(fixture, WINDOW)).toContain("or vector(0)");
    // A `by (…)`-aggregation with `or vector(0)` would keep the labelled rows
    // AND an unlabelled one - a phantom «без метки 0» row. The split is filled
    // from the labels the window itself carries instead, each with its own
    // label and value 0.
    const split = sessionsInWindowQuery(splittable, WINDOW, SESSION_SPLIT_LABEL) ?? "";
    expect(split).not.toContain("vector(0)");
    expect(split).toContain(`count by (${SESSION_SPLIT_LABEL}) (count_over_time(`);
    expect(split).toContain(") * 0)");
  });

  it("is null when the catalog has no session counter", () => {
    const absent: SeriesMap = {
      ...fixture,
      series: {
        ...fixture.series,
        sessionCount: { ...fixture.series.sessionCount, state: "absent-by-design", name: null },
      },
    };
    expect(sessionsInWindowQuery(absent, WINDOW)).toBeNull();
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

describe("coverageQueries", () => {
  it("splits a runtime-labelled series by its label, as a value", () => {
    const spans = coverageQueries(fixture).find((c) => c.field === "spanCalls");
    expect(spans).toEqual({
      field: "spanCalls",
      runtime: "harness_runtime",
      expr: "sum by (harness_runtime) (fixture_spans_total)",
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

  it("reads the counter itself, one series per session", () => {
    // Measured 2026-11-29: `increase` over this counter answered 112 series and
    // 6 953 points, not one of them non-zero, because each session's series is
    // created at `1` and never increments.
    expect(sessionListQuery(withSessionId)).toBe(
      "sum by (session_id) (fixture_sessions_total)",
    );
    expect(sessionListQuery(withSessionId)).not.toContain("increase");
  });

  it("is null when the counter carries no session_id label", () => {
    // The fixture's counter knows `agent` and `model` only: no list can be built.
    expect(sessionListQuery(fixture)).toBeNull();
  });

  it("is null for an absent counter, whatever labels it claims", () => {
    const absent: SeriesMap = {
      ...fixture,
      series: {
        ...fixture.series,
        sessionCount: { ...withSessionId.series.sessionCount, state: "absent-by-design" },
      },
    };
    expect(sessionListQuery(absent)).toBeNull();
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
      retriesInWindowQuery(map, WINDOW),
      sessionsInWindowQuery(map, WINDOW),
      sessionsInWindowQuery(map, WINDOW, SESSION_SPLIT_LABEL),
      sessionListQuery(map),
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

  /** The session count's two shapes: the one builder allowed to fill a zero. */
  function sessionQueries(map: SeriesMap): string[] {
    return [
      sessionsInWindowQuery(map, WINDOW),
      sessionsInWindowQuery(map, WINDOW, SESSION_SPLIT_LABEL),
    ].filter((query): query is string => query !== null);
  }

  it("fills a gap with a zero only where a zero is a measurement (R7.2, R8.5)", () => {
    // R7.2: a zero over a money panel would say "you spent nothing" where the
    // stack said "no data". The session count is the single exception - it
    // counts events, so `0` is an answer and an empty vector would be printed
    // as a sentence about the stack over a window where nothing merely started.
    for (const map of [fixture, renamed, listable]) {
      const sessions = sessionQueries(map);
      for (const query of allQueries(map)) {
        if (sessions.includes(query)) continue;
        expect(query).not.toContain("vector(0)");
      }
    }
    expect(sessionsInWindowQuery(fixture, WINDOW)).toContain("or vector(0)");
  });

  it("never contains `or on()`", () => {
    for (const map of [fixture, renamed, listable]) {
      for (const query of allQueries(map)) {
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
    expect(retriesInWindowQuery(renamed, WINDOW)).toContain("renamed_retries_total");
    expect(sessionsInWindowQuery(renamed, WINDOW)).toContain("renamed_sessions_total");
    expect(
      sessionListQuery({
        ...renamed,
        series: {
          ...renamed.series,
          sessionCount: {
            ...renamed.series.sessionCount,
            labels: [...renamed.series.sessionCount.labels, "session_id"],
          },
        },
      }),
    ).toContain("renamed_sessions_total");
  });
});
