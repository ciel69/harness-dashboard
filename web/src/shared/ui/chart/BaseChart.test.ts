// Owner test for item 7: `BaseChart` and `EmptyState`, the only road to ECharts.
//
// The behaviours under test are the item's acceptance and the `BaseChartProps`
// contract in `design.md`, one `it` per sentence: a new option reference is fed
// to the *same* instance exactly once; the same reference is not fed at all; a
// shorter series list really is shorter; each of the four states renders what
// it says and no chart; `size` pins the box; `updateOptions` reaches
// `setOption` unchanged; `getInstance()` returns the live instance; unmounting
// disposes (seen on the instance, not inferred from the absence of an error);
// two charts in a group share the echarts connection; and the registered
// component list is the contract's list, no more and no less. The last one is
// what keeps a page from paying for every chart type in the library by accident.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick } from "vue";

import BaseChart from "./BaseChart.vue";
import { DEFAULT_UPDATE_OPTIONS } from "./contract";
import { REGISTERED, REGISTERED_NAMES, echarts, instanceOf } from "./echarts-setup";
import type { EChartsOption } from "./echarts-setup";

beforeEach(() => {
  document.body.innerHTML = "";
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

/** A minimal option: one series whose data length is visible in `getOption()`. */
function lineOption(...series: string[]): EChartsOption {
  return {
    xAxis: { type: "category", data: ["a", "b"] },
    yAxis: { type: "value" },
    series: series.map((name) => ({ name, type: "line" as const, data: [1, 2] })),
  };
}

/** A zoomable option, for the `echarts.connect` cases. */
function zoomOption(): EChartsOption {
  return {
    xAxis: { type: "category", data: ["a", "b"] },
    yAxis: { type: "value" },
    dataZoom: [{ type: "inside" }],
    series: [{ type: "line", data: [1, 2] }],
  };
}

/** The mounted instance through the contract's own accessor, not a global. */
function chartOf(wrapper: VueWrapper): ReturnType<typeof instanceOf> {
  const el = wrapper.find("[data-chart-host]").element as HTMLElement;
  return instanceOf(el);
}

describe("BaseChart: the one road to ECharts", () => {
  it("registers exactly the component list the contract names", () => {
    // The contract's list, in its order, and nothing else. Compared against
    // the array the `use()` call is built from, so a dropped or added entry
    // is red here rather than visible only as a bundle that grew.
    expect(REGISTERED_NAMES).toEqual([
      "line",
      "bar",
      "heatmap",
      "calendar",
      "tooltip",
      "legend",
      "grid",
      "dataZoom",
      "markLine",
      "svg",
    ]);
    for (const entry of REGISTERED) expect(typeof entry.install).toBe("function");
  });

  it("registers nothing beyond that list - the full build is not pulled in", () => {
    // The list is only half the contract; the other half is that `echarts.use`
    // put those ten in and nothing else. A chart type the full package carries
    // and this list does not name is refused at `setOption`, which is what
    // would not happen if the import were `from "echarts"`.
    const el = document.createElement("div");
    document.body.appendChild(el);
    const chart = echarts.init(el);
    const errors: string[] = [];
    const spy = vi.spyOn(console, "error").mockImplementation((...args) => {
      errors.push(args.join(" "));
    });

    chart.setOption({ series: [{ type: "boxplot", data: [[1, 2]] }] });

    expect(errors.join(" ")).toContain("Series boxplot is used but not imported");
    // And the unregistered series left no model behind.
    expect(((chart.getOption() ?? {}) as { series?: unknown[] }).series ?? []).toEqual([]);
    spy.mockRestore();
    chart.dispose();
  });

  it("mounts one instance and feeds a new option to the same object exactly once", async () => {
    const first = lineOption("tasks");
    const wrapper = mount(BaseChart, { props: { option: first, state: "ok" } });
    await nextTick();

    const instance = chartOf(wrapper);
    expect(instance).not.toBeNull();
    expect(wrapper.find("svg").exists()).toBe(true);

    const setOption = vi.spyOn(instance!, "setOption");
    const dispose = vi.spyOn(instance!, "dispose");

    await wrapper.setProps({ option: lineOption("tasks") });
    await nextTick();

    // The same object: not a second chart, and the call was made on it.
    expect(instanceOf(wrapper.find("[data-chart-host]").element as HTMLElement)).toBe(instance);
    expect(setOption).toHaveBeenCalledTimes(1);
    expect(setOption).toHaveBeenCalledWith(expect.anything(), {
      notMerge: false,
      replaceMerge: ["series"],
    });
    expect(dispose).not.toHaveBeenCalled();

    wrapper.unmount();
  });

  it("feeds nothing when the option reference is unchanged", async () => {
    const option = lineOption("tasks");
    const wrapper = mount(BaseChart, { props: { option, state: "ok" } });
    await nextTick();

    const instance = chartOf(wrapper);
    const setOption = vi.spyOn(instance!, "setOption");

    // A re-render with the same object - which is what an unrelated store
    // change causes - must not re-lay out the chart.
    await wrapper.setProps({ option });
    await wrapper.setProps({ informer: "12" });
    await nextTick();

    expect(setOption).not.toHaveBeenCalled();
    expect(wrapper.find(".chart__informer").text()).toBe("12");

    wrapper.unmount();
  });

  it("replaces the series set, so two series going to one leaves one", async () => {
    const wrapper = mount(BaseChart, {
      props: { option: lineOption("merged", "fix"), state: "ok" },
    });
    await nextTick();
    const instance = chartOf(wrapper)!;
    expect(instance.getOption()).toMatchObject({ series: [{ name: "merged" }, { name: "fix" }] });

    await wrapper.setProps({ option: lineOption("merged") });
    await nextTick();

    expect((instance.getOption() as { series: unknown[] }).series).toHaveLength(1);

    wrapper.unmount();
  });

  it("renders the reason and no chart at all when the state is empty", async () => {
    const wrapper = mount(BaseChart, {
      props: {
        option: null,
        state: "empty",
        emptyText: "За этот день задач нет",
        unavailableText: "Леджер недоступен",
      },
    });
    await nextTick();

    // Asserted on the rendered DOM, not on the component tree: what the user
    // sees is the sentence, and what must not be there is anything ECharts
    // draws. A `findComponent` alone would pass over a hidden axes pair.
    expect(wrapper.find(".empty-state").text()).toBe("За этот день задач нет");
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(wrapper.find("canvas").exists()).toBe(false);
    // No chart container is on screen either: the node may stay for a live
    // instance, but with no instance it is hidden.
    const host = wrapper.find("[data-chart-host]");
    expect(host.exists() === false || (host.element as HTMLElement).style.display === "none").toBe(true);

    // The same "no data" answer with an option in hand: the state decides, not
    // a non-null option, so a page cannot draw axes over an empty ledger.
    await wrapper.setProps({ option: lineOption("tasks") });
    await nextTick();
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(wrapper.find("canvas").exists()).toBe(false);
    expect(wrapper.find(".empty-state").text()).toBe("За этот день задач нет");

    wrapper.unmount();
  });

  it("renders the unavailable reason under its own kind, and no chart", async () => {
    const wrapper = mount(BaseChart, {
      props: { option: null, state: "unavailable", unavailableText: "Леджер недоступен" },
    });
    await nextTick();

    expect(wrapper.find(".empty-state--unavailable").text()).toBe("Леджер недоступен");
    expect(wrapper.find(".empty-state--empty").exists()).toBe(false);
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(wrapper.find("canvas").exists()).toBe(false);

    wrapper.unmount();
  });

  it("renders loading with neither a chart nor the empty sentence", async () => {
    // The fourth state. Without it, `useRangeQuery`'s first state has nowhere
    // to go: a null option would read as "empty" before the answer arrived.
    const wrapper = mount(BaseChart, {
      props: {
        option: null,
        state: "loading",
        emptyText: "За этот день задач нет",
        unavailableText: "Леджер недоступен",
        loadingText: "Загружаем",
      },
    });
    await nextTick();

    expect(wrapper.find("svg").exists()).toBe(false);
    expect(wrapper.find("canvas").exists()).toBe(false);
    expect(wrapper.find(".empty-state--loading").text()).toBe("Загружаем");
    // Neither of the two "we have an answer" sentences is on screen.
    expect(wrapper.text()).not.toContain("За этот день задач нет");
    expect(wrapper.text()).not.toContain("Леджер недоступен");

    wrapper.unmount();
  });

  it("keeps the live instance across a loading refresh", async () => {
    // A refresh is not a teardown: the chart shows the previous data while the
    // next answer is in flight, and cannot be rebuilt under a loading state.
    const wrapper = mount(BaseChart, { props: { option: lineOption("tasks"), state: "ok" } });
    await nextTick();
    const instance = chartOf(wrapper)!;
    const dispose = vi.spyOn(instance, "dispose");

    await wrapper.setProps({ state: "loading" });
    await nextTick();

    expect(dispose).not.toHaveBeenCalled();
    expect(wrapper.find("svg").exists()).toBe(true);
    expect(wrapper.find(".empty-state").exists()).toBe(false);

    wrapper.unmount();
  });

  it("pins the host to size when a test asks for one", async () => {
    const wrapper = mount(BaseChart, {
      props: { option: lineOption("tasks"), state: "ok", size: { width: 320, height: 180 } },
    });
    await nextTick();

    const host = wrapper.find(".chart").element as HTMLElement;
    expect(host.style.width).toBe("320px");
    expect(host.style.height).toBe("180px");
    // Production has no `size`: the host takes the component's own default box.
    // A chart mounted into a zero-height element draws nothing, which is exactly
    // how this dashboard once shipped blank, so the default is asserted here.
    const bare = mount(BaseChart, { props: { option: lineOption("tasks"), state: "ok" } });
    await nextTick();
    expect((bare.find(".chart").element as HTMLElement).style.width).toBe("100%");
    // The default box, handed through a custom property so a page can lower it
    // without reaching into this component (--chart-height); 260 px is what an
    // unstyled host falls back to.
    expect((bare.find(".chart").element as HTMLElement).style.height).toBe("var(--chart-height, 260px)");
    expect(bare.find("svg").exists()).toBe(true);

    wrapper.unmount();
    bare.unmount();
  });

  it("drops the chart box and marks itself when it has no chart", async () => {
    // The component owns this half of the rule: a chart's height is a promise
    // of a chart, and holding it around one sentence leaves a void that pushes
    // every sibling below down. The page that wraps a panel cannot reach in
    // here, so the component says it in its own markup: `data-chart-empty`
    // plus a root that is exactly as tall as its notice.
    for (const state of ["empty", "unavailable", "loading"] as const) {
      const wrapper = mount(BaseChart, { props: { option: null, state } });
      await nextTick();
      const root = wrapper.find(".chart");
      expect(root.attributes("data-chart-empty"), state).toBe(state);
      expect((root.element as HTMLElement).style.height, state).toBe("auto");
      expect(root.text(), state).not.toBe("");
      wrapper.unmount();
    }

    // A chart that is drawn keeps the height, and carries no marker.
    const drawn = mount(BaseChart, { props: { option: lineOption("tasks"), state: "ok" } });
    await nextTick();
    expect(drawn.find(".chart").attributes("data-chart-empty")).toBeUndefined();
    expect((drawn.find(".chart").element as HTMLElement).style.height).toBe("var(--chart-height, 260px)");
    drawn.unmount();
  });

  it("feeds the caller's updateOptions when given, defaults otherwise", async () => {
    // The contract names the default explicitly, so it is quoted from the
    // component rather than restated here.
    expect(DEFAULT_UPDATE_OPTIONS).toEqual({ notMerge: false, replaceMerge: ["series"] });

    const wrapper = mount(BaseChart, { props: { option: lineOption("tasks"), state: "ok" } });
    await nextTick();
    const instance = chartOf(wrapper)!;
    const setOption = vi.spyOn(instance, "setOption");

    await wrapper.setProps({ option: lineOption("tasks", "fix") });
    await nextTick();
    expect(setOption).toHaveBeenLastCalledWith(expect.anything(), {
      notMerge: false,
      replaceMerge: ["series"],
    });

    // An override reaches `setOption` unchanged - it is the caller's call.
    const overridden = { notMerge: true, lazyUpdate: true };
    await wrapper.setProps({ updateOptions: overridden, option: lineOption("tasks") });
    await nextTick();
    expect(setOption).toHaveBeenLastCalledWith(expect.anything(), overridden);

    wrapper.unmount();
  });

  it("exposes the instance through getInstance", async () => {
    const wrapper = mount(BaseChart, { props: { option: lineOption("tasks"), state: "ok" } });
    await nextTick();

    // The contract's accessor returns the live instance, and the same one the
    // DOM lookup finds - not a wrapper object around it.
    const exposed = (wrapper.vm as unknown as { getInstance: () => ReturnType<typeof instanceOf> });
    expect(exposed.getInstance()).toBe(chartOf(wrapper));

    wrapper.unmount();
  });

  it("disposes the instance on unmount", async () => {
    const wrapper = mount(BaseChart, { props: { option: lineOption("tasks"), state: "ok" } });
    await nextTick();
    const instance = chartOf(wrapper)!;
    const dispose = vi.spyOn(instance, "dispose");

    wrapper.unmount();

    // Seen on the object itself, and the library agrees the DOM is free: a
    // test that only checked "nothing threw" would pass over a leaked chart.
    expect(dispose).toHaveBeenCalledTimes(1);
    expect(instance.isDisposed()).toBe(true);
  });

  it("tears the chart down when the option goes back to null", async () => {
    const wrapper = mount(BaseChart, { props: { option: lineOption("tasks"), state: "ok" } });
    await nextTick();
    const instance = chartOf(wrapper)!;
    const dispose = vi.spyOn(instance, "dispose");

    await wrapper.setProps({ option: null });
    await nextTick();

    expect(dispose).toHaveBeenCalledTimes(1);
    expect(instance.isDisposed()).toBe(true);
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(wrapper.find(".empty-state").exists()).toBe(true);

    // And a fresh reference builds a fresh instance rather than reviving the
    // disposed one.
    await wrapper.setProps({ option: lineOption("tasks") });
    await nextTick();
    const revived = chartOf(wrapper);
    expect(revived).not.toBeNull();
    expect(revived).not.toBe(instance);

    wrapper.unmount();
  });

  it("connects two charts that share a group", async () => {
    // A dataZoom component is what makes a connection observable: with two
    // charts in one connected group, a zoom action dispatched on one is
    // replayed on the other by echarts itself. That is the behaviour
    // `echarts.connect` buys, seen without reaching into a private registry.
    const option = zoomOption;
    const left = mount(BaseChart, { props: { option: option(), state: "ok", group: "activity" } });
    const right = mount(BaseChart, { props: { option: option(), state: "ok", group: "activity" } });
    await nextTick();

    const leftChart = chartOf(left)!;
    const rightChart = chartOf(right)!;
    expect(leftChart.group).toBe("activity");
    expect(rightChart.group).toBe("activity");

    let replayed = 0;
    rightChart.on("datazoom", () => {
      replayed += 1;
    });
    leftChart.dispatchAction({ type: "dataZoom", start: 0, end: 50 });
    // The replay is synchronous inside dispatchAction in 6.1.0, but a macrotask
    // keeps the assertion from depending on that.
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(replayed).toBeGreaterThan(0);

    left.unmount();
    right.unmount();
  });

  it("does not connect a chart that has no group", async () => {
    const option = zoomOption;
    const left = mount(BaseChart, { props: { option: option(), state: "ok" } });
    const right = mount(BaseChart, { props: { option: option(), state: "ok" } });
    await nextTick();

    expect(chartOf(left)!.group).toBeUndefined();
    let replayed = 0;
    chartOf(right)!.on("datazoom", () => {
      replayed += 1;
    });
    chartOf(left)!.dispatchAction({ type: "dataZoom", start: 0, end: 50 });
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(replayed).toBe(0);

    left.unmount();
    right.unmount();
  });
});


