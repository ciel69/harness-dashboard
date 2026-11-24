// Owner test for item 7: `BaseChart` and `EmptyState`, the only road to ECharts.
//
// The behaviours under test are the item's acceptance, one `it` per sentence:
// a new option reference is fed to the *same* instance exactly once; the same
// reference is not fed at all; a shorter series list really is shorter; `empty`
// draws a reason and no axes; unmounting disposes (seen on the instance, not
// inferred from the absence of an error); two charts in a group share the
// echarts connection; and the registered component list is the contract's list,
// no more and no less. The last one is what keeps a page from paying for every
// chart type in the library by accident.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick } from "vue";

import BaseChart from "./BaseChart.vue";
import EmptyState from "./EmptyState.vue";
import { REGISTERED, REGISTERED_NAMES, echarts, instanceOf } from "./echarts-setup";

beforeEach(() => {
  document.body.innerHTML = "";
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

/** A minimal option: one series whose data length is visible in `getOption()`. */
function lineOption(...series: string[]) {
  return {
    xAxis: { type: "category", data: ["a", "b"] },
    yAxis: { type: "value" },
    series: series.map((name) => ({ name, type: "line", data: [1, 2] })),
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

  it("renders the reason and no axes when the state is empty", async () => {
    const wrapper = mount(BaseChart, {
      props: {
        option: null,
        state: "empty",
        emptyText: "Р—Р° СЌС‚РѕС‚ РґРµРЅСЊ Р·Р°РґР°С‡ РЅРµС‚",
        unavailableText: "Р›РµРґР¶РµСЂ РЅРµРґРѕСЃС‚СѓРїРµРЅ",
      },
    });
    await nextTick();

    expect(wrapper.findComponent(EmptyState).exists()).toBe(true);
    expect(wrapper.find(".empty-state").text()).toBe("Р—Р° СЌС‚РѕС‚ РґРµРЅСЊ Р·Р°РґР°С‡ РЅРµС‚");
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(wrapper.find("[data-chart-host]").exists()).toBe(false);

    // The same "no data" answer with an option in hand: the state decides, not
    // a non-null option, so a page cannot draw axes over an empty ledger.
    await wrapper.setProps({ option: lineOption("tasks") });
    await nextTick();
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(wrapper.find(".empty-state").exists()).toBe(true);

    wrapper.unmount();
  });

  it("renders the unavailable reason under its own kind", async () => {
    const wrapper = mount(BaseChart, {
      props: { option: null, state: "unavailable", unavailableText: "Р›РµРґР¶РµСЂ РЅРµРґРѕСЃС‚СѓРїРµРЅ" },
    });
    await nextTick();

    expect(wrapper.find(".empty-state--unavailable").text()).toBe("Р›РµРґР¶РµСЂ РЅРµРґРѕСЃС‚СѓРїРµРЅ");
    expect(wrapper.find("svg").exists()).toBe(false);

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
    const option = () => ({
      xAxis: { type: "category", data: ["a", "b"] },
      yAxis: { type: "value" },
      dataZoom: [{ type: "inside" }],
      series: [{ type: "line", data: [1, 2] }],
    });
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
    const option = () => ({
      xAxis: { type: "category", data: ["a", "b"] },
      yAxis: { type: "value" },
      dataZoom: [{ type: "inside" }],
      series: [{ type: "line", data: [1, 2] }],
    });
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


