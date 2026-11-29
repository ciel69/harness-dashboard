// Owner test for `widgets/otel-retries` (frontend-vue task 14, R8.3, R7.1, R7.3).
//
// Acceptance criteria:
//   - builds `increase` over the catalog's `retryCount` series via `retriesQuery`;
//   - when `retryCount` has nothing to draw - an empty result, or a matrix of
//     zeros because no retry happened in the window - it names the window
//     («За окно 1 ч данных нет», en «No data for 1h»), contains no `0` and
//     never says «ретраев не было» / «no retries occurred»;
//   - 502 / unavailable shows «метрики недоступны» (distinct from empty);
//   - changing `range` keeps the same ECharts instance and calls `setOption` once.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";

import { retriesQuery, seriesMap } from "@/entities/otel";
import { OtelUnavailableError, type OtelQueryResult, type Range } from "@/shared/api";
import * as api from "@/shared/api";
import { setLanguage } from "@/shared/i18n";

import OtelRetries, { toRetriesOption } from "./OtelRetries.vue";

const RANGE_A: Range = { start: 1000, end: 4600, step: 60 };
const RANGE_B: Range = { start: 1000, end: 8200, step: 120 };

/** The window's own name, handed down by the page that owns the control. */
const WINDOW = "1 ч";

async function settle(): Promise<void> {
  await nextTick();
  await Promise.resolve();
  await Promise.resolve();
  await nextTick();
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

describe("OtelRetries: «Ретраи» view (R8.3)", () => {
  it("negative: retryCount with no points names the window, never 0 or «ретраев не было»", async () => {
    const emptyAnswer: OtelQueryResult = {
      status: "success",
      data: { resultType: "matrix", result: [] },
    };
    const spy = vi.spyOn(api, "otelQueryRange").mockResolvedValue(emptyAnswer);

    const wrapper = mount(OtelRetries, {
      props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW },
    });
    await settle();

    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith(retriesQuery(seriesMap, RANGE_A.step), RANGE_A);

    const text = wrapper.text().toLowerCase();
    // The window is named (RANGE_A is one hour) and the sentence carries no
    // figure that could be read as a measurement.
    expect(text).toContain("за окно 1 ч данных нет");
    expect(text).not.toContain("ретраев не было");
    expect(text).not.toMatch(/\b0\b/);
    expect(toRetriesOption([])).toBeNull();
    expect(wrapper.find("svg").exists()).toBe(false);
  });

  it("negative: a matrix of zeros in the window is the same sentence, not a zero line", async () => {
    // Measured on the live stack 2026-11-29: `sum(increase(...[90s]))` over six
    // hours answered 241 zero points, and the panel drew a flat line over an
    // empty grid - which reads as a broken chart.
    const zeros: OtelQueryResult = {
      status: "success",
      data: {
        resultType: "matrix",
        result: [
          {
            metric: {},
            values: [
              [1000, "0"],
              [1060, "0"],
              [1120, "0"],
            ],
          },
        ],
      },
    };
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(zeros);

    const wrapper = mount(OtelRetries, {
      props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW },
    });
    await settle();

    expect(wrapper.find(".empty-state--empty").text()).toBe("За окно 1 ч данных нет");
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(
      (wrapper.vm as unknown as { getInstance: () => unknown }).getInstance(),
    ).toBeNull();
  });

  it("renders unavailable text on 502, distinct from empty", async () => {
    vi.spyOn(api, "otelQueryRange").mockRejectedValue(
      new OtelUnavailableError("/api/otel/query_range answered 502", 502),
    );

    const wrapper = mount(OtelRetries, {
      props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW },
    });
    await settle();

    const text = wrapper.text().toLowerCase();
    expect(text).toContain("метрики недоступны");
    expect(text).not.toContain("нет данных");
  });

  it("draws the retry series and updates the same ECharts instance on range change", async () => {
    const firstAnswer: OtelQueryResult = {
      status: "success",
      data: {
        resultType: "matrix",
        result: [
          {
            metric: {},
            values: [
              [1000, "2"],
              [1060, "5"],
            ],
          },
        ],
      },
    };
    const secondAnswer: OtelQueryResult = {
      status: "success",
      data: {
        resultType: "matrix",
        result: [
          {
            metric: {},
            values: [
              [1000, "3"],
              [1120, "7"],
            ],
          },
        ],
      },
    };
    const spy = vi
      .spyOn(api, "otelQueryRange")
      .mockResolvedValueOnce(firstAnswer)
      .mockResolvedValueOnce(secondAnswer);

    const range = ref<Range>({ ...RANGE_A });
    const wrapper = mount(OtelRetries, {
      props: { range, windowLabel: WINDOW, size: { width: 480, height: 220 } },
    });
    await settle();

    const instance = (wrapper.vm as InstanceType<typeof OtelRetries>).getInstance();
    expect(instance).not.toBeNull();
    const setOptionSpy = vi.spyOn(instance!, "setOption");

    range.value = { ...RANGE_B };
    await settle();

    expect(spy).toHaveBeenCalledTimes(2);
    expect((wrapper.vm as InstanceType<typeof OtelRetries>).getInstance()).toBe(instance);
    expect(setOptionSpy).toHaveBeenCalledTimes(1);
  });
});

