// Owner test for `widgets/otel-sessions` (frontend-vue task 14, R8.5, R7.1, R7.3).
//
// Acceptance criteria:
//   - the dimension switch is `agent | model | runtime`; the `runtime`
//     dimension queries `spanCalls` through `sessionsQuery`, and `agent` /
//     `model` are disabled without their label in the catalog, reason shown;
//   - negative: with `runtimeLabel === null` the `runtime` button is
//     `disabled` with the reason visible, and no request is made;
//   - negative: a dimension switch keeps the same ECharts instance and calls
//     `setOption` exactly once (the old data is never regrouped by the new
//     label while the new answer is in flight);
//   - the bars stack by label value, and a missing point stays `null`, never
//     a fabricated `0` (R7.2).

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick, ref } from "vue";

import { sessionsQuery, seriesMap, type SeriesMap } from "@/entities/otel";
import type { OtelQueryResult, PromSeries, Range } from "@/shared/api";
import * as api from "@/shared/api";
import { setLanguage } from "@/shared/i18n";

import OtelSessions from "./OtelSessions.vue";
import { toSessionsOption } from "./model/to-option";

const RANGE_A: Range = { start: 1000, end: 4600, step: 60 };
const RANGE_B: Range = { start: 1000, end: 8200, step: 120 };

/** The measured catalog with `spanCalls` stripped of its runtime label. */
const RUNTIMELESS_CATALOG: SeriesMap = {
  ...seriesMap,
  series: {
    ...seriesMap.series,
    spanCalls: { ...seriesMap.series.spanCalls, runtimeLabel: null },
  },
};

/**
 * A catalog whose session counter was measured with `agent` and `model` labels,
 * so a second and third dimension exist to switch between.
 */
const LABELED_SESSIONS_CATALOG: SeriesMap = {
  ...seriesMap,
  series: {
    ...seriesMap.series,
    sessionCount: {
      ...seriesMap.series.sessionCount,
      labels: [...seriesMap.series.sessionCount.labels, "agent", "model"],
    },
  },
};

function matrix(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "matrix", result } };
}

function dimButton(wrapper: VueWrapper, dim: string) {
  return wrapper.find(`button[data-dim="${dim}"]`);
}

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

describe("OtelSessions: «Сессии» view (R8.5)", () => {
  it("negative: runtime with runtimeLabel === null is disabled with a reason, and no query is made", async () => {
    const spy = vi.spyOn(api, "otelQueryRange");

    const range = ref<Range>({ ...RANGE_A });
    const wrapper = mount(OtelSessions, {
      props: { range, catalog: RUNTIMELESS_CATALOG },
    });
    await settle();
    // Even changing range must not produce a query for a labelless dimension.
    range.value = { ...RANGE_B };
    await settle();

    expect(spy).not.toHaveBeenCalled();
    expect((dimButton(wrapper, "runtime").element as HTMLButtonElement).disabled).toBe(true);
    expect((dimButton(wrapper, "agent").element as HTMLButtonElement).disabled).toBe(true);
    expect((dimButton(wrapper, "model").element as HTMLButtonElement).disabled).toBe(true);

    const text = wrapper.text();
    expect(text).toContain("рантайм");
    // R11.4: the reason is in the interface's language ("the producer does not
    // record this split"), never the catalogue's words ("no label in the catalog").
    expect(text).toContain("продьюсер не записывает этот разрез");
    expect(text).not.toContain("нет метки в каталоге");
    expect(wrapper.find("svg").exists()).toBe(false);
  });

  it("queries spanCalls through sessionsQuery for runtime; agent and model stay disabled without their labels", async () => {
    const answer = matrix(
      { metric: { harness_runtime: "opencode" }, values: [[1000, "3"], [1060, "4"]] },
      { metric: { harness_runtime: "kiro-cli" }, values: [[1000, "1"], [1060, "2"]] },
    );
    const spy = vi.spyOn(api, "otelQueryRange").mockResolvedValue(answer);

    const wrapper = mount(OtelSessions, {
      props: { range: ref({ ...RANGE_A }), size: { width: 480, height: 220 } },
    });
    await settle();

    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith(sessionsQuery(seriesMap, "runtime", RANGE_A.step), RANGE_A);

    // The measured `sessionCount` carries no `agent` or `model` label, so those
    // dimensions cannot be answered; runtime can.
    expect((dimButton(wrapper, "agent").element as HTMLButtonElement).disabled).toBe(true);
    expect((dimButton(wrapper, "model").element as HTMLButtonElement).disabled).toBe(true);
    expect((dimButton(wrapper, "runtime").element as HTMLButtonElement).disabled).toBe(false);
    expect(wrapper.text()).toContain("продьюсер не записывает этот разрез");

    // A live chart: the answer had series, so an instance is mounted.
    const instance = (wrapper.vm as InstanceType<typeof OtelSessions>).getInstance();
    expect(instance).not.toBeNull();
    expect(wrapper.find("svg").exists()).toBe(true);
  });

  it("negative: a dimension switch keeps the same ECharts instance and calls setOption exactly once", async () => {
    const agentAnswer = matrix(
      { metric: { agent: "demo" }, values: [[1000, "5"], [1060, "6"]] },
    );
    const runtimeAnswer = matrix(
      { metric: { harness_runtime: "opencode" }, values: [[1000, "2"], [1060, "3"]] },
    );
    const spy = vi
      .spyOn(api, "otelQueryRange")
      .mockResolvedValueOnce(agentAnswer)
      .mockResolvedValueOnce(runtimeAnswer);

    const wrapper = mount(OtelSessions, {
      props: {
        range: ref({ ...RANGE_A }),
        catalog: LABELED_SESSIONS_CATALOG,
        size: { width: 480, height: 220 },
      },
    });
    await settle();

    // The default dimension is the first enabled one: `agent`, answered by a
    // query over the session counter.
    expect(spy).toHaveBeenCalledWith(
      sessionsQuery(LABELED_SESSIONS_CATALOG, "agent", RANGE_A.step),
      RANGE_A,
    );
    const instance = (wrapper.vm as InstanceType<typeof OtelSessions>).getInstance();
    expect(instance).not.toBeNull();
    const setOptionSpy = vi.spyOn(instance!, "setOption");

    await dimButton(wrapper, "runtime").trigger("click");
    await settle();

    // The new dimension is answered by its own query over `spanCalls`...
    expect(spy).toHaveBeenCalledTimes(2);
    expect(spy).toHaveBeenLastCalledWith(
      sessionsQuery(LABELED_SESSIONS_CATALOG, "runtime", RANGE_A.step),
      RANGE_A,
    );
    // ...on the same instance, with exactly one new option: the old data is
    // never regrouped by the new label while the answer is in flight.
    expect((wrapper.vm as InstanceType<typeof OtelSessions>).getInstance()).toBe(instance);
    expect(setOptionSpy).toHaveBeenCalledTimes(1);
  });

  it("stacks one bar per label value and keeps a missing point null, never a 0", () => {
    const seriesList: PromSeries[] = [
      { metric: { harness_runtime: "opencode" }, values: [[1000, "2"], [1120, "5"]] },
      { metric: { harness_runtime: "kiro-cli" }, values: [[1060, "1"]] },
    ];
    const option = toSessionsOption(seriesList, "harness_runtime");
    expect(option).not.toBeNull();

    const bars = option!.series as unknown as {
      name: string;
      stack: string;
      data: (number | { value: number } | null)[];
    }[];
    expect(bars.map((bar) => bar.name).sort()).toEqual(["kiro-cli", "opencode"]);
    for (const bar of bars) {
      expect(bar.stack).toBe("sessions");
    }

    // The outermost segment of a bucket carries its radius on the data item
    // (foundation, "Радиусы": a stack is rounded at the value end only), so a
    // point may arrive as `{ value }`. The composition is what this test holds.
    const composition = (bar: (typeof bars)[number]) =>
      bar.data.map((point) => (point === null ? null : typeof point === "number" ? point : point.value));

    // 1060 is a gap for opencode: null, not a fabricated 0 (R7.2).
    const opencode = bars.find((bar) => bar.name === "opencode")!;
    expect(composition(opencode)).toEqual([2, null, 5]);

    // R11.1: the axis prints a UTC date and time, not thirteen-digit epoch
    // milliseconds. The literals are UTC, so the assertion holds on a machine
    // in any zone - `toISOString` and `shortTime` are both zone-free.
    const xAxis = option!.xAxis as unknown as { data: string[] };
    expect(xAxis.data).toEqual([
      "1970-01-01 00:16",
      "1970-01-01 00:17",
      "1970-01-01 00:18",
    ]);

    // R11.3: the legend has its own band above the plot, so its labels never
    // land on the axis captions of a short window.
    expect((option!.grid as unknown as { top: number }).top).toBe(44);

    // An empty or absent answer is no chart at all, not an empty axis.
    expect(toSessionsOption([], "harness_runtime")).toBeNull();
    expect(toSessionsOption(null, "harness_runtime")).toBeNull();
  });
});
