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

import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick, ref } from "vue";

import { sessionsQuery, seriesMap, type SeriesMap } from "@/entities/otel";
import type { OtelQueryResult, PromSeries, Range } from "@/shared/api";
import * as api from "@/shared/api";
import { setLanguage } from "@/shared/i18n";
import { BAR_TOP_RADIUS, INK, RAMP } from "@/shared/ui/chart";

import OtelSessions from "./OtelSessions.vue";
import { toSessionsOption } from "./model/to-option";

const RANGE_A: Range = { start: 1000, end: 4600, step: 60 };
const RANGE_B: Range = { start: 1000, end: 8200, step: 120 };

// The axis prints the reader's own clock now, so this file pins the zone in the
// test instead of trusting the machine: `localClock` is the host zone's, and a
// suite that changes meaning with the runner is not a test.
const ORIGINAL_TZ = process.env.TZ;

beforeAll(() => {
  process.env.TZ = "Europe/Moscow";
});

afterAll(() => {
  process.env.TZ = ORIGINAL_TZ;
});

/** The window's own name, handed down by the page that owns the control. */
const WINDOW = "1 ч";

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
      props: { range, windowLabel: WINDOW, catalog: RUNTIMELESS_CATALOG },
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
      props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW, size: { width: 480, height: 220 } },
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
        windowLabel: WINDOW,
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

    // R11.1: the axis prints a local clock time, not thirteen-digit epoch
    // milliseconds. The literals are 00:16-00:18 UTC read in Europe/Moscow
    // (UTC+3), the zone this file pins in `process.env.TZ`.
    const xAxis = option!.xAxis as unknown as { data: string[] };
    expect(xAxis.data).toEqual([
      "03:16",
      "03:17",
      "03:18",
    ]);

    // R11.3: the legend has its own band above the plot, so its labels never
    // land on the axis captions of a short window.
    expect((option!.grid as unknown as { top: number }).top).toBe(44);

    // An empty or absent answer is no chart at all, not an empty axis.
    expect(toSessionsOption([], "harness_runtime")).toBeNull();
    expect(toSessionsOption(null, "harness_runtime")).toBeNull();
  });

  it("paints six runtimes without wrapping the ramp into a second lime", () => {
    // The catalogue declares six runtimes and `runtime` is a dimension of this
    // very chart, so six groups is a Tuesday, not a stress case. `RAMP[0]` is
    // the accent itself: an index that wraps paints a second lime bar with a
    // second lime swatch beside it, which the foundation forbids on one canvas.
    const names = ["a", "b", "c", "d", "e", "f"];
    const seriesList: PromSeries[] = names.map((runtime, index) => ({
      metric: { harness_runtime: runtime },
      values: [[1000 + index, String(index + 1)]],
    }));

    const option = toSessionsOption(seriesList, "harness_runtime");
    expect(option).not.toBeNull();

    type Bar = { name: string; itemStyle: { color: string }; data: unknown[] };
    const bars = option!.series as unknown as Bar[];
    expect(bars).toHaveLength(names.length);

    const colours = bars.map((bar) => bar.itemStyle.color);
    // One lime, and it is the first step: the wrap that would repeat it is gone.
    expect(colours[0]).toBe(INK.accent);
    expect(colours.filter((colour) => colour === INK.accent)).toHaveLength(1);
    expect(colours.slice(1)).not.toContain(INK.accent);

    // The four-step ramp is used once, in order, and never folded onto itself.
    expect(colours.slice(0, 4)).toEqual([...RAMP]);
    expect(new Set(colours.slice(0, 4)).size).toBe(4);

    // Everything past the ramp is the neutral: the tail reads as "the rest"
    // rather than as a fourth identity in a colour the chart does not have.
    expect(colours.slice(4)).toEqual([INK.gray, INK.gray]);
  });

  it("rounds the value end of the outermost segment only, never every part of the stack", () => {
    // Two parts in one bucket: the lower one is covered by the one above it, so
    // its top is flat - a radius there would carve a notch into the joint and
    // turn the column into a chain of pills (foundation, "Радиусы").
    const seriesList: PromSeries[] = [
      { metric: { harness_runtime: "opencode" }, values: [[1000, "2"]] },
      { metric: { harness_runtime: "kiro-cli" }, values: [[1000, "4"]] },
    ];
    const option = toSessionsOption(seriesList, "harness_runtime");
    type Point = number | { value: number; itemStyle: { borderRadius: number[] } } | null;
    type Bar = { name: string; data: Point[] };
    const bars = option!.series as unknown as Bar[];

    const lower = bars.find((bar) => bar.name === "kiro-cli")!.data[0];
    const upper = bars.find((bar) => bar.name === "opencode")!.data[0];

    // `kiro-cli` sorts first, so it is drawn at the bottom of the stack and is
    // covered by `opencode`; only the top of `opencode` takes the radius.
    expect(typeof lower).toBe("number");
    expect(upper).toMatchObject({ value: 2, itemStyle: { borderRadius: BAR_TOP_RADIUS } });
  });

  it("keys an unlabelled part by a stable name and translates only the legend word", () => {
    // The producer leaves `harness_runtime` off some spans. The legend says
    // «без метки»; the key must not, or a language switch would rename the
    // series and split one part into two.
    const seriesList: PromSeries[] = [
      { metric: { harness_runtime: "opencode" }, values: [[1000, "2"]] },
      { metric: {}, values: [[1000, "1"]] },
    ];
    type Bar = { id: string; name: string };
    const barsOf = () => (toSessionsOption(seriesList, "harness_runtime")!.series as unknown as Bar[]);

    setLanguage("ru");
    const russian = barsOf();
    const missing = russian.find((bar) => bar.id === "missing-label");
    expect(missing).toBeDefined();
    expect(missing!.name).toBe("без метки");
    // Sorted by key, so the order is the same in both languages.
    expect(russian.map((bar) => bar.id)).toEqual(["missing-label", "opencode"]);

    setLanguage("en");
    const english = barsOf();
    expect(english.map((bar) => bar.id)).toEqual(["missing-label", "opencode"]);
    expect(english.find((bar) => bar.id === "missing-label")!.name).toBe("unlabeled");
  });

  it("draws no separator border on a single-part stack, and one when there are parts to separate", () => {
    // A 240-bucket window is ~1.5 px a column; a 1 px panel-coloured border on
    // each side paints the column invisible (measured on the cost chart
    // 2026-11-29). One runtime needs no separator.
    type Bar = { itemStyle: { borderWidth: number } };
    const single = toSessionsOption(
      [{ metric: { harness_runtime: "opencode" }, values: [[1000, "2"]] }],
      "harness_runtime",
    )!.series as unknown as Bar[];
    expect(single[0].itemStyle.borderWidth).toBe(0);

    const two = toSessionsOption(
      [
        { metric: { harness_runtime: "opencode" }, values: [[1000, "2"]] },
        { metric: { harness_runtime: "kiro-cli" }, values: [[1000, "1"]] },
      ],
      "harness_runtime",
    )!.series as unknown as Bar[];
    for (const bar of two) expect(bar.itemStyle.borderWidth).toBe(1);
  });
});
