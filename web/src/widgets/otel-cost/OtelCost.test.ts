// Owner test for frontend-vue item 13, the "Cost" half: one stacked series per
// currency with no total, a gap that stays a gap, the producer caption in both
// languages, and the two sentences the view must never confuse ("no data" is
// not "metrics unavailable"). `shared/api` is doubled at its module seam, and
// everything downstream (`useRangeQuery`, `BaseChart`, the real ECharts
// instance) runs for real, so "the same instance and exactly one extra
// setOption" is an observation of the live chart. The slice's catalogues are
// registered here the way the app's single loader (`app/i18n-register.ts`,
// task 12) registers them in production; the widget itself never registers.

import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { nextTick, ref, type Ref } from "vue";

import {
  OtelUnavailableError,
  otelQueryRange,
  type OtelQueryResult,
  type PromSeries,
  type Range,
} from "@/shared/api";
import { registerMessages, setLanguage } from "@/shared/i18n";
import { BAR_TOP_RADIUS, type EChartsType } from "@/shared/ui/chart";

import enMessages from "./i18n/en.json";
import ruMessages from "./i18n/ru.json";
import OtelCost from "./OtelCost.vue";
import { toCostOption } from "./model/to-option";

vi.mock("@/shared/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/api")>()),
  otelQueryRange: vi.fn(),
}));

registerMessages("en", enMessages);
registerMessages("ru", ruMessages);

/** The window the view is opened on; the range-change case moves its end. */
const RANGE: Range = { start: 1732000000, end: 1732003600, step: 900 };

/** The window's own name, handed down by the page that owns the control. */
const WINDOW = "1 ч";

/** Three steps every fixture shares, so a missing one is a visible gap. */
const STEPS = [RANGE.start, RANGE.start + 900, RANGE.start + 1800];

function series(currency: string, values: Array<[number, string]>): PromSeries {
  return { metric: { currency }, values };
}

/** The cost matrix the acceptance names: USD across three steps, RUB across two. */
function usdRub(): Array<PromSeries> {
  return [
    series("USD", [[STEPS[0], "1.5"], [STEPS[1], "2.5"], [STEPS[2], "3.5"]]),
    series("RUB", [[STEPS[0], "100"], [STEPS[1], "200"]]),
  ];
}

/** A successful matrix answer carrying `result`. */
function matrix(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "matrix", result } };
}

/** The mounted wrappers `afterEach` unmounts, so no poller outlives a test. */
const mounted: VueWrapper[] = [];

function mountCost(range: Ref<Range>): VueWrapper {
  const wrapper = mount(OtelCost, {
    props: { range, windowLabel: WINDOW, size: { width: 640, height: 320 } },
  });
  mounted.push(wrapper);
  return wrapper;
}

/** Lets the mounted query land and the chart's watchers run. */
async function settle(): Promise<void> {
  await flushPromises();
  await nextTick();
}

/** The live instance through the widget's own accessor. */
function chartOf(wrapper: VueWrapper): EChartsType | null {
  return (wrapper.vm as unknown as { getInstance: () => EChartsType | null }).getInstance();
}

/** The option the live chart holds, narrowed to what the assertions read. */
function seriesOf(wrapper: VueWrapper): Array<Record<string, unknown>> {
  return (chartOf(wrapper)!.getOption() as unknown as { series: Array<Record<string, unknown>> })
    .series;
}

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  setLanguage("en");
  vi.mocked(otelQueryRange).mockReset();
});

describe("otel-cost", () => {
  it("draws one stacked series per currency and no total series", async () => {
    vi.mocked(otelQueryRange).mockResolvedValue(matrix(...usdRub()));

    const wrapper = mountCost(ref({ ...RANGE }));
    await settle();

    // R8.1: the query is the contract's - the catalog's name, split by currency.
    expect(vi.mocked(otelQueryRange).mock.calls[0][0]).toBe(
      "sum by (currency) (increase(claude_code_cost_usage_USD_total[900s]))",
    );

    // Two series, both columns on one stack, and no summed third.
    const all = seriesOf(wrapper);
    expect(all.map((s) => s.name).sort()).toEqual(["RUB", "USD"]);
    for (const s of all) {
      expect(s.type).toBe("bar");
      expect(s.stack).toBe("currency");
    }
  });

  it("keeps a missing point null instead of a zero", async () => {
    vi.mocked(otelQueryRange).mockResolvedValue(matrix(...usdRub()));
    const wrapper = mountCost(ref({ ...RANGE }));
    await settle();

    // RUB has no third point: the gap stays `null` (R7.2), never a zero
    // column standing in for a measurement nobody made (R7.1). The outermost
    // segment of a bucket carries its radius on the data item (foundation,
    // "Радиусы"), so a point may arrive as `{ value }` - the composition is
    // what this test holds.
    const rub = seriesOf(wrapper).find((s) => s.name === "RUB")!;
    const composition = (rub.data as Array<number | { value: number } | null>).map((point) =>
      point === null ? null : typeof point === "number" ? point : point.value,
    );
    expect(composition).toEqual([100, 200, null]);
  });

  it("rounds the value end of the outermost segment only", async () => {
    vi.mocked(otelQueryRange).mockResolvedValue(matrix(...usdRub()));
    const wrapper = mountCost(ref({ ...RANGE }));
    await settle();

    type Point = number | { value: number; itemStyle: { borderRadius: number[] } } | null;
    const bars = seriesOf(wrapper).map((s) => ({
      name: String(s.name),
      data: s.data as Point[],
    }));
    const usd = bars.find((bar) => bar.name === "USD")!;
    const rub = bars.find((bar) => bar.name === "RUB")!;

    // In the first two buckets USD is covered by RUB (the later series stacks
    // above): its point stays a bare number, so no radius can carve a notch into
    // the joint. In the third bucket RUB has no point at all, so USD *is* the
    // top there and takes the radius - the rule is per bucket, not per series.
    expect(typeof usd.data[0]).toBe("number");
    expect(typeof usd.data[1]).toBe("number");
    expect(usd.data[2]).toMatchObject({ itemStyle: { borderRadius: BAR_TOP_RADIUS } });

    // RUB is the top of every bucket it appears in.
    expect(rub.data[0]).toMatchObject({ itemStyle: { borderRadius: BAR_TOP_RADIUS } });
    expect(rub.data[1]).toMatchObject({ itemStyle: { borderRadius: BAR_TOP_RADIUS } });
    expect(rub.data[2]).toBeNull();
  });

  it("carries the producer caption and the title in both languages", async () => {
    vi.mocked(otelQueryRange).mockResolvedValue(matrix(series("USD", [[STEPS[0], "1"]])));

    const wrapper = mountCost(ref({ ...RANGE }));
    await settle();

    setLanguage("ru");
    await nextTick();
    // R7.4 verbatim, both directions.
    expect(wrapper.find("[data-cost-caption]").text()).toBe("по данным продьюсера, не счёт");
    expect(wrapper.find("h2").text()).toBe("Стоимость");

    setLanguage("en");
    await nextTick();
    expect(wrapper.find("[data-cost-caption]").text()).toBe("producer data, not an invoice");
    expect(wrapper.find("h2").text()).toBe("Cost");
  });

  it("says the empty sentence for a successful empty answer and draws nothing", async () => {
    vi.mocked(otelQueryRange).mockResolvedValue(matrix());
    setLanguage("ru");

    const wrapper = mountCost(ref({ ...RANGE }));

    await settle();

    // RANGE is one hour: the sentence names the window instead of a figure.
    expect(wrapper.find(".empty-state--empty").text()).toBe("За окно 1 ч данных нет");
    // No fabricated zero anywhere the user can read: no chart at all, and the
    // sentence itself carries no number.
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(chartOf(wrapper)).toBeNull();
    expect(wrapper.find(".empty-state--empty").text()).not.toContain("0");
  });

  it("treats a window of zeros as empty, not as a chart of flat columns", async () => {
    // Measured on the live stack 2026-11-29: `increase()` over a quiet window
    // answers a full matrix of zeros rather than an empty result.
    vi.mocked(otelQueryRange).mockResolvedValue(
      matrix(series("USD", [[STEPS[0], "0"], [STEPS[1], "0"]])),
    );
    setLanguage("ru");

    const wrapper = mountCost(ref({ ...RANGE }));
    await settle();

    expect(wrapper.find(".empty-state--empty").text()).toBe("За окно 1 ч данных нет");
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(chartOf(wrapper)).toBeNull();
  });

  it("names an unstated currency in words instead of «unknown»", async () => {
    // The live producer reports `currency="unknown"` on its cost series; a
    // legend entry spelled `unknown` is Prometheus's placeholder leaking into
    // the interface.
    vi.mocked(otelQueryRange).mockResolvedValue(
      matrix(series("unknown", [[STEPS[0], "1.5"]]), series("", [[STEPS[0], "2"]])),
    );
    setLanguage("ru");

    const wrapper = mountCost(ref({ ...RANGE }));
    await settle();

    const names = seriesOf(wrapper).map((s) => s.name);
    expect(names).toEqual(["валюта не указана"]);
    expect(names).not.toContain("unknown");
    // Both series were the same unstated currency, so they stack as one column.
    const point = (seriesOf(wrapper)[0].data as Array<number | { value: number } | null>)[0];
    expect(typeof point === "number" ? point : point!.value).toBe(3.5);
  });

  it("keeps the series key stable across a language switch, and translates only the label", async () => {
    // The translated sentence is a *label*, not an identity: if it were the key,
    // switching to English would rename the series, restart its growth and, on a
    // merge, leave two entries for one sum of money.
    vi.mocked(otelQueryRange).mockResolvedValue(matrix(series("unknown", [[STEPS[0], "1.5"]])));
    setLanguage("ru");

    const wrapper = mountCost(ref({ ...RANGE }));
    await settle();

    const before = seriesOf(wrapper)[0];
    expect(before.id).toBe("missing-currency");
    expect(before.name).toBe("валюта не указана");

    setLanguage("en");
    await nextTick();

    const after = seriesOf(wrapper)[0];
    expect(after.id).toBe("missing-currency");
    expect(after.name).toBe("currency not stated");
    // One series either way: the same instance, the same single column.
    expect(seriesOf(wrapper)).toHaveLength(1);
  });

  it("leaves a currency that moved nothing out of the stack and the legend", async () => {
    vi.mocked(otelQueryRange).mockResolvedValue(
      matrix(
        series("USD", [[STEPS[0], "1.5"], [STEPS[1], "2"]]),
        series("RUB", [[STEPS[0], "0"], [STEPS[1], "0"]]),
      ),
    );
    setLanguage("ru");

    const wrapper = mountCost(ref({ ...RANGE }));
    await settle();

    expect(seriesOf(wrapper).map((s) => s.name)).toEqual(["USD"]);
  });

  it("says the unavailable sentence for a 502, which is not the empty one", async () => {
    vi.mocked(otelQueryRange).mockRejectedValue(
      new OtelUnavailableError(
        "/api/otel/query_range answered 502: the metric stack is unavailable",
        502,
      ),
    );
    setLanguage("ru");

    const wrapper = mountCost(ref({ ...RANGE }));
    await settle();

    // R7.3: the stack failing is its own sentence, never "no data".
    expect(wrapper.find(".empty-state--unavailable").text()).toBe("метрики недоступны");
    expect(wrapper.find(".empty-state--unavailable").text()).not.toBe("нет данных");
    expect(wrapper.find(".empty-state--empty").exists()).toBe(false);
    expect(wrapper.find("svg").exists()).toBe(false);
  });

  it("re-feeds the same instance exactly once when the range changes", async () => {
    vi.mocked(otelQueryRange)
      .mockResolvedValueOnce(matrix(series("USD", [[STEPS[0], "1"]])))
      .mockResolvedValueOnce(matrix(series("USD", [[STEPS[1], "2"]])));

    const range = ref<Range>({ ...RANGE });
    const wrapper = mountCost(range);
    await settle();

    const before = chartOf(wrapper)!;
    const setOption = vi.spyOn(before, "setOption");

    range.value = { ...RANGE, end: RANGE.end + 3600 };
    await settle();

    // The window moved: the new answer is fed to the chart that already
    // exists, exactly once, with the contract's merge semantics.
    expect(chartOf(wrapper)).toBe(before);
    expect(setOption).toHaveBeenCalledTimes(1);
    expect(setOption).toHaveBeenLastCalledWith(expect.anything(), {
      notMerge: false,
      replaceMerge: ["series"],
    });
  });
});

describe("the cost axis", () => {
  it("prints the value axis through the money formatter, not a raw float", () => {
    const option = toCostOption(
      [{ metric: { currency: "USD" }, values: [[0, "1234.56"]] }] as unknown as Parameters<typeof toCostOption>[0],
    );
    const axis = (option as unknown as { yAxis: { axisLabel: { formatter: (value: number) => string } } }).yAxis;
    expect(axis.axisLabel.formatter(1234.56)).toBe("1\u00a0234,56");
    // A fraction below one keeps the trio's third decimal.
    expect(axis.axisLabel.formatter(0.5)).toBe("0,500");
  });

  it("prints the tooltip through the same money formatter as the axis under it", () => {
    const option = toCostOption(
      [{ metric: { currency: "USD" }, values: [[0, "1234.56"]] }] as unknown as Parameters<typeof toCostOption>[0],
    );
    const tooltip = (option as unknown as { tooltip: { valueFormatter: (value: unknown) => string } }).tooltip;

    // A lone stack part carries the number itself; a rounded top carries
    // `{ value, itemStyle }`. Both read the way the axis prints them - grouped,
    // comma, U+00A0 - never the raw float the tooltip showed before.
    expect(tooltip.valueFormatter(1234.56)).toBe("1\u00a0234,56");
    expect(tooltip.valueFormatter({ value: 1234.56 })).toBe("1\u00a0234,56");
    expect(tooltip.valueFormatter(0.43)).toBe("0,430");
    // A gap is not a zero: the formatter's dash, and no unit.
    expect(tooltip.valueFormatter(null)).toBe("\u2014");
  });
});
