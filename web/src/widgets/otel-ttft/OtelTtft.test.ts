// Owner test for `widgets/otel-ttft` (frontend-vue task 14, R8.4, R7.1, R7.3).
//
// Acceptance criteria:
//   - with `absent-by-design` (the measured catalog's state), shows one short
//     sentence - «Провайдер не отдаёт TTFT» - and calls `otelQueryRange` ZERO
//     times. The catalog's `note` (repository paths, predicate fields) is data
//     for the next person who edits the collector and never reaches the panel
//     (`docs/frontend.md`, R12.1) - the negative below asserts it stays out;
//   - with a synthetic `present` entry in the catalog, calls `otelQueryRange`
//     with the strings produced by `ttftQuery`;
//   - an empty answer when `present` names the window; a 502 shows
//     «метрики недоступны»;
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

/** The window's own name, handed down by the page that owns the control. */
const WINDOW = "1 ч";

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
  it("negative: with absent-by-design, otelQueryRange is never called and the panel says one short sentence", async () => {
    const spy = vi.spyOn(api, "otelQueryRange");

    const range = ref<Range>({ ...RANGE_A });
    const wrapper = mount(OtelTtft, {
      props: { range, windowLabel: WINDOW },
    });
    await settle();

    // Even changing range must not trigger any request when absent-by-design.
    range.value = { ...RANGE_B };
    await settle();

    expect(spy).not.toHaveBeenCalled();

    const text = wrapper.text();
    expect(text).toContain("Провайдер не отдаёт TTFT");
    // The catalog's `note` is a measurement record, not interface text: it names
    // `ops/otel/predicates.json` and `llm_span.carries.ttft_ms`, and the panel
    // must carry neither (R12.1). This is the deliberate reversal of the old
    // assertion, which required the note on screen.
    expect(text).not.toContain(seriesMap.series.ttft.note!);
    expect(text).not.toContain("ops/otel");
    expect(text).not.toContain("predicates");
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
        windowLabel: WINDOW,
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
        windowLabel: WINDOW,
        catalog: SYNTHETIC_PRESENT_CATALOG,
      },
    });
    await settle();

    expect(wrapper.text().toLowerCase()).toContain("метрики недоступны");
  });
});
