// Owner test for `widgets/otel-sessions` (frontend-vue task 14, R8.5, R7.1, R7.3).
//
// The panel answers one question - how many sessions **started** in the window -
// and the tests below hold the three things that made it print "no data" before
// the 2026-11-29 correction:
//
//   * the measurement counts the series that were not there at the window's
//     start (`sessionsInWindowQuery`), asked once at the window's own end, not
//     an `increase` over one step: the live counter is one series per session,
//     created at `1`, never incremented, and dropped when the session ends, so
//     `increase` answered zero and a difference of totals netted 48 against 102
//     sessions that had started;
//   * a zero is a count and is printed as `0` (`zerosAreData`) - the empty
//     sentence belongs to an answer that carried no series at all;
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
