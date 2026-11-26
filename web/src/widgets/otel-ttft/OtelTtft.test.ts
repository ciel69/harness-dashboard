// Owner test for `widgets/otel-ttft` (frontend-vue task 14, R8.4, R7.1, R7.3).
//
// Acceptance criteria:
//   - with `absent-by-design` (the measured catalog's state), shows
//     «продьюсер не отдаёт TTFT» together with the catalog's `note` and
//     calls `otelQueryRange` ZERO times;
//   - with a synthetic `present` entry in the catalog, calls `otelQueryRange`
//     with the strings produced by `ttftQuery`;
//   - empty answer when `present` shows «нет данных», 502 shows «метрики недоступны»;
//   - changing `range` when `present` keeps the same ECharts instance.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";

import { seriesMap, ttftQuery, type SeriesMap } from "@/entities/otel";
import { OtelUnavailableError, type OtelQueryResult, type Range } from "@/shared/api";
import * as api from "@/shared/api";
import { setLanguage } from "@/shared/i18n";

import OtelTtft, { TTFT_QUANTILES } from "./OtelTtft.vue";

const RANGE_A: Range = { start: 1000, end: 4600, step: 60 };
const RANGE_B: Range = { start: 1000, end: 8200, step: 120 };

const SYNTHETIC_PRESENT_CATALOG: SeriesMap = {
  ...seriesMap,
  series: {
    ...seriesMap.series,
    ttft: {
      name: "synthetic_ttft_milliseconds",
      type: "histogram",
      labels: ["le"],
      runtimeLabel: null,
      state: "present",
    },
  },
};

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

describe("OtelTtft: «TTFT» view (R8.4)", () => {
  it("negative: with absent-by-design, otelQueryRange is never called and the reason + catalog note are visible", async () => {
    const spy = vi.spyOn(api, "otelQueryRange");

    const range = ref<Range>({ ...RANGE_A });
    const wrapper = mount(OtelTtft, {
      props: { range },
    });
    await settle();

    // Even changing range must not trigger any request when absent-by-design.
    range.value = { ...RANGE_B };
    await settle();

    expect(spy).not.toHaveBeenCalled();

    const text = wrapper.text();
    expect(text).toContain("продьюсер не отдаёт TTFT");
    expect(text).toContain(seriesMap.series.ttft.note!);
    expect(wrapper.find("svg").exists()).toBe(false);
  });

  it("calls otelQueryRange with ttftQuery quantiles for a synthetic present catalog entry", async () => {
    const answer: OtelQueryResult = {
      status: "success",
      data: {
        resultType: "matrix",
        result: [
          {
            metric: {},
            values: [
              [1000, "120"],
              [1060, "145"],
            ],
          },
        ],
      },
    };
    const spy = vi.spyOn(api, "otelQueryRange").mockResolvedValue(answer);

    const range = ref<Range>({ ...RANGE_A });
    const wrapper = mount(OtelTtft, {
      props: {
        range,
        catalog: SYNTHETIC_PRESENT_CATALOG,
        size: { width: 480, height: 220 },
      },
    });
    await settle();

    const expectedQueries = TTFT_QUANTILES.map(({ q }) => ttftQuery(SYNTHETIC_PRESENT_CATALOG, q));
    expect(spy).toHaveBeenCalledTimes(TTFT_QUANTILES.length);
    for (const expr of expectedQueries) {
      expect(expr).not.toBeNull();
      expect(spy).toHaveBeenCalledWith(expr!, RANGE_A);
    }

    const instance = (wrapper.vm as InstanceType<typeof OtelTtft>).getInstance();
    expect(instance).not.toBeNull();
    const setOptionSpy = vi.spyOn(instance!, "setOption");

    range.value = { ...RANGE_B };
    await settle();

    expect((wrapper.vm as InstanceType<typeof OtelTtft>).getInstance()).toBe(instance);
    expect(setOptionSpy).toHaveBeenCalledTimes(1);
  });

  it("renders unavailable text on 502 when present", async () => {
    vi.spyOn(api, "otelQueryRange").mockRejectedValue(
      new OtelUnavailableError("/api/otel/query_range answered 502", 502),
    );

    const wrapper = mount(OtelTtft, {
      props: {
        range: ref({ ...RANGE_A }),
        catalog: SYNTHETIC_PRESENT_CATALOG,
      },
    });
    await settle();

    expect(wrapper.text().toLowerCase()).toContain("метрики недоступны");
  });
});
