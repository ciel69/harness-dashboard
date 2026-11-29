// Owner test for `widgets/otel-sessions` (frontend-vue task 14, R8.5, R7.1, R7.3).
//
// The panel answers one question - how many sessions **started** in the window -
// and the tests below hold what made it print "no data" before the 2026-11-29
// correction, plus the three defects the gate then found in the first fix:
//
//   * the measurement counts the series that were not there at the window's
//     start (`sessionsInWindowQuery`), asked once at the window's own end, not
//     an `increase` over one step: the live counter is one series per session,
//     created at `1`, never incremented, and dropped when the session ends, so
//     `increase` answered zero and a difference of totals netted 48 against 102
//     sessions that had started;
//   * the count is a **set** difference (`unless`), never vector arithmetic: a
//     subtract drops a split group with no series at the start (measured 15
//     against 20), answers an empty vector when nothing was alive at the start
//     (0 against 70), and printed `-1` on a lookback edge;
//   * a zero is a count and is printed as `0` (`zerosAreData`, and the zero is
//     folded into the expression so an empty aggregation does not turn into the
//     «стек не отдал счётчик» sentence);
//   * the split is the label the counter carries (`is_subagent`), spelled in the
//     interface's language, not a switch over labels the counter never had.

import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";

import { SESSION_SPLIT_LABEL, seriesMap, sessionsInWindowQuery, type SeriesMap } from "@/entities/otel";
import type { OtelQueryResult, PromSeries, Range } from "@/shared/api";
import * as api from "@/shared/api";
import { setLanguage } from "@/shared/i18n";

import OtelSessions from "./OtelSessions.vue";
import { sessionRowsOf, totalOf } from "./model/totals";

/** The window's end is the instant the caption names: 12:55 UTC, 15:55 in Moscow. */
const END = 1_795_956_900;
const RANGE: Range = { start: END - 3600, end: END, step: 90 };

/** The window's own name, handed down by the page that owns the control. */
const WINDOW = "1 ч";

const ORIGINAL_TZ = process.env.TZ;

beforeAll(() => {
  process.env.TZ = "Europe/Moscow";
});

afterAll(() => {
  process.env.TZ = ORIGINAL_TZ;
});

/** A catalog with no session counter at all, for the "cannot be asked" case. */
const NO_SESSIONS_CATALOG: SeriesMap = {
  ...seriesMap,
  series: {
    ...seriesMap.series,
    sessionCount: { ...seriesMap.series.sessionCount, state: "absent-by-design", name: null },
  },
};

function vector(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "vector", result } };
}

/** One instant sample of a split value. */
function point(metric: Record<string, string>, value: string): PromSeries {
  return { metric, value: [END, value] };
}

async function settle(): Promise<void> {
  await nextTick();
  for (let i = 0; i < 6; i += 1) await Promise.resolve();
  await nextTick();
}

function mountSessions(catalog?: SeriesMap) {
  return mount(OtelSessions, {
    props: { range: ref({ ...RANGE }), windowLabel: WINDOW, ...(catalog ? { catalog } : {}) },
  });
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

describe("OtelSessions: new sessions over the window (R8.5)", () => {
  it("asks for the counter's growth over the whole window, at the window's own end", async () => {
    const spy = vi
      .spyOn(api, "otelQuery")
      .mockResolvedValue(
        vector(point({ is_subagent: "false" }, "39"), point({ is_subagent: "true" }, "17")),
      );

    const wrapper = mountSessions();
    await settle();

    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith(
      sessionsInWindowQuery(seriesMap, 3600, SESSION_SPLIT_LABEL),
      END,
    );
    // Not `increase` over one step: that shape answered zero for six hours in
    // which 56 sessions had started (measured 2026-11-29).
    expect(spy.mock.calls[0]![0]).not.toContain("increase(");

    expect(wrapper.attributes("data-sessions-state")).toBe("ok");
    // The figure is the sum of the split: 39 main + 17 subagent.
    expect(wrapper.find("[data-sessions-total]").text()).toBe("56");
    const rows = wrapper.findAll("[data-sessions-split] li");
    expect(rows.map((row) => row.text())).toEqual(["основные39", "субагенты17"]);
    // The caption names what the number is and the moment it is about, in the
    // reader's own zone.
    expect(wrapper.find("[data-sessions-caption]").text()).toBe(
      "новых сессий за 1 ч · на 15:55",
    );
  });

  it("negative: a zero is a count and is printed as 0, not as emptiness", async () => {
    vi.spyOn(api, "otelQuery").mockResolvedValue(
      vector(point({ is_subagent: "false" }, "0"), point({ is_subagent: "true" }, "0")),
    );

    const wrapper = mountSessions();
    await settle();

    // `useRangeQuery` would call an all-zero answer "empty" for a rate panel.
    // This panel counts events, so zero sessions in the window is data.
    expect(wrapper.attributes("data-sessions-state")).toBe("ok");
    expect(wrapper.find("[data-sessions-total]").text()).toBe("0");
    expect(wrapper.find(".empty-state").exists()).toBe(false);
  });

  // The three cases the gate found uncovered on 2026-11-29. All three were
  // vector arithmetic: a label set with no partner on one side was dropped, and
  // a lookback edge subtracted below zero. The expression is now a set
  // operation, so the *answer* cannot carry them; each test pins the shape that
  // cannot, and the number the panel prints for the answer the stack now gives.

  it("counts a split group that had no series at the window's start", async () => {
    // Measured 2026-11-29: the subagent group had no series at one window's
    // start, `count by (…) - count by (…)` dropped it entirely, and the answer
    // read 15 where the session list showed 20 (its split summed to 13).
    // `unless` keeps the group; 18 main + 2 subagent is the list's 20.
    const spy = vi.spyOn(api, "otelQuery").mockResolvedValue(
      vector(point({ is_subagent: "false" }, "18"), point({ is_subagent: "true" }, "2")),
    );

    const wrapper = mountSessions();
    await settle();

    const expr = spy.mock.calls[0]![0];
    expect(expr).toContain("unless");
    expect(expr).not.toContain(" - ");

    expect(wrapper.find("[data-sessions-total]").text()).toBe("20");
    const rows = wrapper.findAll("[data-sessions-split] li");
    expect(rows.map((row) => row.text())).toEqual(["основные18", "субагенты2"]);
  });

  it("answers the true number when nothing was alive at the window's start", async () => {
    // Measured 2026-11-29 over one six-hour window: nothing was live at its
    // start, the subtraction answered an empty vector, and the panel printed
    // «стек не отдал счётчик сессий за 6 ч» while 70 sessions had started in
    // it. The set difference answers 70 (55 main + 15 subagent) - the list's
    // number - and `or vector(0)` is not what produced it: the `unless` kept
    // every series the window saw.
    const spy = vi.spyOn(api, "otelQuery").mockResolvedValue(
      vector(point({ is_subagent: "false" }, "55"), point({ is_subagent: "true" }, "15")),
    );

    const wrapper = mountSessions();
    await settle();

    expect(spy.mock.calls[0]![0]).not.toContain(" - ");
    expect(wrapper.attributes("data-sessions-state")).toBe("ok");
    expect(wrapper.find("[data-sessions-total]").text()).toBe("70");
    expect(wrapper.text()).not.toContain("стек не отдал счётчик сессий");
    expect(wrapper.find(".empty-state").exists()).toBe(false);
  });

  it("prints a count where the subtraction printed -1", async () => {
    // Measured 2026-11-29 at T=1795980119: a session's last sample fell inside
    // the `offset` instant's five-minute lookback but before the window, and
    // the subtraction answered «{-1 main, 1 subagent}» - a figure of -1
    // sessions. The set difference answers «{1 main, 1 subagent}», which is the
    // two sessions the list shows.
    const spy = vi.spyOn(api, "otelQuery").mockResolvedValue(
      vector(point({ is_subagent: "false" }, "1"), point({ is_subagent: "true" }, "1")),
    );

    const wrapper = mountSessions();
    await settle();

    const expr = spy.mock.calls[0]![0];
    expect(expr).not.toMatch(/\)\s*-\s*count/);
    expect(wrapper.attributes("data-sessions-state")).toBe("ok");
    expect(wrapper.find("[data-sessions-total]").text()).toBe("2");
    expect(wrapper.text()).not.toContain("-1");
    const rows = wrapper.findAll("[data-sessions-split] li");
    expect(rows.map((row) => row.text())).toEqual(["основные1", "субагенты1"]);
  });

  it("names the window when the answer carries no series at all", async () => {
    vi.spyOn(api, "otelQuery").mockResolvedValue(vector());

    const wrapper = mountSessions();
    await settle();

    expect(wrapper.attributes("data-sessions-state")).toBe("empty");
    expect(wrapper.find(".empty-state--empty").text()).toContain("за 1 ч");
    expect(wrapper.find("[data-sessions-total]").exists()).toBe(false);
  });

  it("renders the unavailable sentence on a 502, distinct from empty", async () => {
    vi.spyOn(api, "otelQuery").mockRejectedValue(
      new api.OtelUnavailableError("/api/otel/query answered 502", 502),
    );

    const wrapper = mountSessions();
    await settle();

    expect(wrapper.attributes("data-sessions-state")).toBe("unavailable");
    expect(wrapper.text()).toContain("метрики недоступны");
    expect(wrapper.text()).not.toContain("стек не отдал счётчик сессий");
  });

  it("negative: a catalog without a session counter asks nothing", async () => {
    const spy = vi
      .spyOn(api, "otelQuery")
      .mockResolvedValue(vector(point({ is_subagent: "false" }, "1")));

    const wrapper = mountSessions(NO_SESSIONS_CATALOG);
    await settle();

    expect(spy).not.toHaveBeenCalled();
    expect(wrapper.attributes("data-sessions-state")).toBe("noSeries");
    expect(wrapper.text()).toContain("в каталоге нет счётчика сессий");
  });

  it("prints one row when the counter carries no split label", async () => {
    const noSplit: SeriesMap = {
      ...seriesMap,
      series: {
        ...seriesMap.series,
        sessionCount: {
          ...seriesMap.series.sessionCount,
          labels: seriesMap.series.sessionCount.labels.filter(
            (label) => label !== SESSION_SPLIT_LABEL,
          ),
        },
      },
    };
    const spy = vi.spyOn(api, "otelQuery").mockResolvedValue(vector(point({}, "7")));

    const wrapper = mountSessions(noSplit);
    await settle();

    // Without the measured label the question is the plain total...
    expect(spy.mock.calls[0]![0]).toBe(sessionsInWindowQuery(noSplit, 3600, SESSION_SPLIT_LABEL));
    expect(spy.mock.calls[0]![0]).not.toContain("by (");
    // ...and one row is not a split: the figure stands alone.
    expect(wrapper.find("[data-sessions-total]").text()).toBe("7");
    expect(wrapper.find("[data-sessions-split]").exists()).toBe(false);
  });
});

describe("OtelSessions: the model behind the figure", () => {
  it("adds every row up and keeps a zero row", () => {
    const rows = sessionRowsOf(
      [
        point({ is_subagent: "false" }, "39"),
        point({ is_subagent: "true" }, "0"),
      ],
      "is_subagent",
    );
    expect(rows).toEqual([
      { key: "false", count: 39 },
      { key: "true", count: 0 },
    ]);
    expect(totalOf(rows)).toBe(39);
  });

  it("drops a series whose value is not a number", () => {
    const rows = sessionRowsOf(
      [
        point({ is_subagent: "false" }, "NaN"),
        point({ is_subagent: "true" }, "3"),
      ],
      "is_subagent",
    );
    expect(rows).toEqual([{ key: "true", count: 3 }]);
  });

  it("has no total when there is no row", () => {
    expect(totalOf([])).toBeNull();
  });
});
