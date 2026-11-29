// Owner test for `widgets/otel-retries` (frontend-vue task 14, R8.3, R7.1, R7.3).
//
// The panel's subject is one number - how many retries the window held - and
// these tests hold the three readings apart:
//
//   * a number, `0` included: the retry counter is sparse, and "no retry in six
//     hours" is a measurement, not an absence. Before 2026-11-29 the panel drew
//     `increase(…[90s])`, which answered 241 zero points over six hours and read
//     as a broken chart; the measure is now the same `increase` over the whole
//     window, which is what the data supports - the counter increments, it just
//     rarely increments inside one 90-second step;
//   * `empty`: the answer carried no series at all - the stack has no retry
//     counter (the catalogue calls it `absent-until-event`), and then the panel
//     says so with the window's name;
//   * `unavailable`: 502/504; never the same sentence as either of the above.

import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";

import { retriesInWindowQuery, retriesTotalQuery, seriesMap, type SeriesMap } from "@/entities/otel";
import type { OtelQueryResult, PromSeries, Range } from "@/shared/api";
import * as api from "@/shared/api";
import { setLanguage } from "@/shared/i18n";
import { instanceOf } from "@/shared/ui/chart";

import OtelRetries from "./OtelRetries.vue";

/** The window's end: 12:55 UTC, 15:55 in Moscow - the instant the caption names. */
const END = 1_795_956_900;
const RANGE: Range = { start: END - 3600, end: END, step: 90 };
const SIZE = { width: 480, height: 160 };

/** The window's own name, handed down by the page that owns the control. */
const WINDOW = "1 ч";

const ORIGINAL_TZ = process.env.TZ;

beforeAll(() => {
  process.env.TZ = "Europe/Moscow";
});

afterAll(() => {
  process.env.TZ = ORIGINAL_TZ;
});

function vector(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "vector", result } };
}

function matrix(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "matrix", result } };
}

function point(value: string): PromSeries {
  return { metric: {}, value: [END, value] };
}

/** The cumulative counter as the stack holds it: flat at 8 over the window. */
function flatLine(value = "8"): OtelQueryResult {
  return matrix({
    metric: {},
    values: [
      [END - 3600, value],
      [END - 1800, value],
      [END, value],
    ],
  });
}

async function settle(): Promise<void> {
  await nextTick();
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
  await nextTick();
}

function mountRetries(catalog?: SeriesMap) {
  return mount(OtelRetries, {
    props: {
      range: ref({ ...RANGE }),
      windowLabel: WINDOW,
      size: SIZE,
      ...(catalog ? { catalog } : {}),
    },
  });
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
  // The line's own question: a matrix over the window, flat at 8 on the live
  // stack. Tests that care replace it.
  vi.spyOn(api, "otelQueryRange").mockResolvedValue(flatLine());
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

describe("OtelRetries: retries over the window (R8.3)", () => {
  it("asks for the counter's growth over the whole window, at the window's own end", async () => {
    const spy = vi.spyOn(api, "otelQuery").mockResolvedValue(vector(point("6")));

    const wrapper = mountRetries();
    await settle();

    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith(retriesInWindowQuery(seriesMap, 3600), END);
    // The window, not the step: `increase(…[90s])` answered zero in every point
    // of a six-hour window (measured 2026-11-29).
    expect(spy.mock.calls[0]![0]).toBe(
      "sum(increase(claude_code_retry_count_total[3600s]))",
    );

    expect(wrapper.attributes("data-retries-state")).toBe("ok");
    expect(wrapper.find("[data-retries-total]").text()).toBe("6");
    expect(wrapper.find("[data-retries-caption]").text()).toBe("ретраев за 1 ч · на 15:55");
  });

  it("prints 0 when the window held no retry - a count, not a blank panel", async () => {
    vi.spyOn(api, "otelQuery").mockResolvedValue(vector(point("0")));

    const wrapper = mountRetries();
    await settle();

    expect(wrapper.attributes("data-retries-state")).toBe("ok");
    expect(wrapper.find("[data-retries-total]").text()).toBe("0");
    expect(wrapper.find(".empty-state").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("не отдал счётчик");
    // ...and the line under it is the cumulative counter, flat at 8: a zero
    // window and a standing counter are two readings, each captioned.
    expect(wrapper.find("[data-retries-line-caption]").text()).toBe(
      "накопленный счётчик ретраев · за 1 ч",
    );
  });

  it("names the window when the stack has no retry counter to report", async () => {
    vi.spyOn(api, "otelQuery").mockResolvedValue(vector());

    const wrapper = mountRetries();
    await settle();

    expect(wrapper.attributes("data-retries-state")).toBe("empty");
    expect(wrapper.find(".empty-state--empty").text()).toBe(
      "стек не отдал счётчик ретраев за 1 ч",
    );
    expect(wrapper.find("[data-retries-total]").exists()).toBe(false);
  });

  it("renders the unavailable sentence on 502, distinct from empty", async () => {
    vi.spyOn(api, "otelQuery").mockRejectedValue(
      new api.OtelUnavailableError("/api/otel/query answered 502", 502),
    );

    const wrapper = mountRetries();
    await settle();

    expect(wrapper.attributes("data-retries-state")).toBe("unavailable");
    expect(wrapper.text()).toContain("метрики недоступны");
    expect(wrapper.text()).not.toContain("не отдал счётчик");
  });

  it("negative: a catalog without a retry counter asks nothing", async () => {
    const absent: SeriesMap = {
      ...seriesMap,
      series: {
        ...seriesMap.series,
        retryCount: { ...seriesMap.series.retryCount, state: "absent-by-design", name: null },
      },
    };
    const instant = vi.spyOn(api, "otelQuery").mockResolvedValue(vector(point("1")));
    const range = vi.spyOn(api, "otelQueryRange").mockResolvedValue(flatLine());

    const wrapper = mountRetries(absent);
    await settle();

    expect(instant).not.toHaveBeenCalled();
    expect(range).not.toHaveBeenCalled();
    expect(wrapper.attributes("data-retries-state")).toBe("empty");
  });
});

describe("OtelRetries: the shape under the figure", () => {
  it("draws the cumulative counter, asked through otelQueryRange over the page's window", async () => {
    const range = vi.spyOn(api, "otelQueryRange").mockResolvedValue(flatLine());
    vi.spyOn(api, "otelQuery").mockResolvedValue(vector(point("0")));

    const wrapper = mountRetries();
    await settle();

    // The expression, verbatim: the counter itself, not a rate over a step.
    expect(retriesTotalQuery(seriesMap)).toBe("sum(claude_code_retry_count_total)");
    expect(range).toHaveBeenCalledTimes(1);
    expect(range.mock.calls[0]![0]).toBe("sum(claude_code_retry_count_total)");
    expect(range.mock.calls[0]![1]).toEqual({ start: END - 3600, end: END, step: 90 });
    expect(range.mock.calls[0]![0]).not.toContain("increase(");

    // A flat line is drawn: a shape at rest is still a shape.
    const chart = wrapper.find("[data-retries-line] [data-chart-host]");
    expect(instanceOf(chart.element as HTMLElement)).not.toBeNull();
    // The figure is a zero and the line stands at 8: two captions, two readings,
    // no contradiction on screen.
    expect(wrapper.find("[data-retries-total]").text()).toBe("0");
    expect(wrapper.find("[data-retries-caption]").text()).toBe("ретраев за 1 ч · на 15:55");
    expect(wrapper.find("[data-retries-line-caption]").text()).toBe(
      "накопленный счётчик ретраев · за 1 ч",
    );
  });

  it("says so in one sentence when the line has no points, and keeps the figure", async () => {
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(matrix());
    vi.spyOn(api, "otelQuery").mockResolvedValue(vector(point("3")));

    const wrapper = mountRetries();
    await settle();

    expect(wrapper.find("[data-retries-total]").text()).toBe("3");
    expect(wrapper.find("[data-retries-line] .empty-state").text()).toBe(
      "за 1 ч линия не пришла: точек нет",
    );
  });

  it("keeps the figure when only the line fails", async () => {
    vi.spyOn(api, "otelQueryRange").mockRejectedValue(
      new api.OtelUnavailableError("/api/otel/query_range answered 502", 502),
    );
    vi.spyOn(api, "otelQuery").mockResolvedValue(vector(point("3")));

    const wrapper = mountRetries();
    await settle();

    expect(wrapper.attributes("data-retries-state")).toBe("ok");
    expect(wrapper.find("[data-retries-total]").text()).toBe("3");
    expect(wrapper.find("[data-retries-line]").text()).toContain("метрики недоступны");
  });

  it("pins both captions in English too", async () => {
    setLanguage("en");
    vi.spyOn(api, "otelQuery").mockResolvedValue(vector(point("0")));

    const wrapper = mountRetries();
    await settle();

    expect(wrapper.find("[data-retries-caption]").text()).toBe("retries over 1 ч · at 15:55");
    expect(wrapper.find("[data-retries-line-caption]").text()).toBe(
      "cumulative retry counter · over 1 ч",
    );
  });
});
