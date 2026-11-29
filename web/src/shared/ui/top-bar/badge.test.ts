// Owner test for the header indicator as it is drawn (R3.1, R3.3, R3.5).
//
// The rule is tested where it lives (`entities/app-state/model/freshness.test.ts`).
// This file answers the two questions a picture can ask and a pure function
// cannot:
//
//   * the badge prints one of the four states, the word and the moment, and
//     carries `[data-boot-stale]` **only** in `cache`;
//   * the composable re-samples the socket's non-reactive `isOpen()` on its
//     tick, and stops when the component unmounts - the interval is the one
//     piece of state this slice owns.

import { mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent, h, nextTick, ref } from "vue";

import { registerMessages } from "@/shared/i18n";

import { FreshnessBadge } from "./index";
import { useFreshness, type FreshnessSources, type FreshnessView } from "./useFreshness";

const EN: Record<string, string> = {
  "freshness.connecting": "connecting…",
  "freshness.live": "live data",
  "freshness.cache": "from the server cache ({age} s)",
  "freshness.offline": "no connection",
};

beforeEach(() => {
  document.body.innerHTML = "";
  window.localStorage.clear();
  registerMessages("en", EN);
});

afterEach(() => {
  vi.useRealTimers();
});

/** The badge over one view, with the design's own shape. */
function viewOf(overrides: Partial<FreshnessView> = {}): FreshnessView {
  return {
    state: "live",
    moment: "20.11 11:59",
    age: "—",
    labelKey: "freshness.live",
    bootStale: false,
    ...overrides,
  };
}

describe("the indicator: what the badge says", () => {
  it("prints the state, its word and the moment", () => {
    const wrapper = mount(FreshnessBadge, { props: { view: viewOf() } });
    expect(wrapper.attributes("data-freshness")).toBe("live");
    expect(wrapper.text()).toContain("live data");
    expect(wrapper.find(".freshness__moment").text()).toBe("20.11 11:59");
    // `[data-boot-stale]` is absent while the socket is live.
    expect(wrapper.find("[data-boot-stale]").exists()).toBe(false);
    wrapper.unmount();
  });

  it("carries the boot-stale hook only in cache, and names the age there", () => {
    const cache = mount(FreshnessBadge, {
      props: {
        view: viewOf({ state: "cache", labelKey: "freshness.cache", bootStale: true, age: "149" }),
      },
    });
    expect(cache.attributes("data-boot-stale")).toBe("");
    expect(cache.text()).toContain("from the server cache (149 s)");
    cache.unmount();

    for (const state of ["connecting", "live", "offline"] as const) {
      const other = mount(FreshnessBadge, {
        props: { view: viewOf({ state, labelKey: `freshness.${state}`, bootStale: false }) },
      });
      expect(other.find("[data-boot-stale]").exists(), `${state} has no hook`).toBe(false);
      other.unmount();
    }
  });
});

describe("the indicator: how the composable samples the socket", () => {
  it("re-samples a non-reactive isOpen on its tick, and stops on unmount", async () => {
    vi.useFakeTimers();
    let open = false;
    const sources: FreshnessSources = {
      isOpen: () => open,
      resolve: (socketOpen) => (socketOpen ? "live" : "connecting"),
      moment: () => "2026-11-20T11:59:00Z",
      ageSeconds: () => null,
    };

    const host = defineComponent({
      setup() {
        const freshness = useFreshness(sources);
        return () => h("span", { "data-state": freshness.view.value.state }, freshness.view.value.moment);
      },
    });

    const wrapper = mount(host);
    expect(wrapper.attributes("data-state")).toBe("connecting");

    // The socket opens: nothing reactive moved, so the tick is what notices.
    open = true;
    vi.advanceTimersByTime(1000);
    await nextTick();
    expect(wrapper.attributes("data-state")).toBe("live");

    wrapper.unmount();
    // A tick after unmount must not run: the interval was cleared with the scope.
    open = false;
    vi.advanceTimersByTime(5000);
    await nextTick();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("prints the dash, never a zero, when there is no moment and no age", async () => {
    vi.useFakeTimers();
    const boot = ref<{ builtAt: string; stale: boolean } | null>(null);
    const sources: FreshnessSources = {
      isOpen: () => false,
      resolve: () => "connecting",
      moment: () => (boot.value === null ? null : boot.value.builtAt),
      ageSeconds: () => null,
    };

    const host = defineComponent({
      setup() {
        const freshness = useFreshness(sources);
        return () => h(FreshnessBadge, { view: freshness.view.value });
      },
    });

    const wrapper = mount(host);
    expect(wrapper.find(".freshness__moment").text()).toBe("—");
    expect(wrapper.text()).not.toContain("0 s");
    wrapper.unmount();
  });
});
