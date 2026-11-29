// Owner test for the header indicator as it is drawn (R3.1, R3.3, R3.5).
//
// The rule is tested where it lives (`entities/app-state/model/freshness.test.ts`).
// This file answers the questions a picture can ask and a pure function cannot:
//
//   * the badge prints one of the three states, its word and the data's moment,
//     in **both languages**, and carries `[data-boot-stale]` while the value on
//     screen is still boot-derived - never as a name for the state;
//   * the composable re-samples the socket's non-reactive `isOpen()` on its
//     tick, and stops when the component unmounts - the interval is the one
//     piece of state this slice owns.
//
// The moment arrives already formatted as a clock time (`localClock`, pinned in
// `shared/lib/format.test.ts`), so nothing here depends on the host's zone: a
// view with `moment: "15:26"` prints « · 15:26».

import { mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent, h, nextTick } from "vue";

import { registerMessages, setLanguage } from "@/shared/i18n";

import { FreshnessBadge } from "./index";
import { useFreshness, type FreshnessSources, type FreshnessView } from "./useFreshness";

const EN: Record<string, string> = {
  "freshness.connecting": "connecting…",
  "freshness.live": "live data",
  "freshness.moment": " · {time}",
  "freshness.moment.offline": " · snapshot from {time}",
  "freshness.offline": "no connection",
};

const RU: Record<string, string> = {
  "freshness.connecting": "подключение…",
  "freshness.live": "живые данные",
  "freshness.moment": " · {time}",
  "freshness.moment.offline": " · снимок от {time}",
  "freshness.offline": "нет соединения",
};

beforeEach(() => {
  document.body.innerHTML = "";
  window.localStorage.clear();
  registerMessages("en", EN);
  registerMessages("ru", RU);
  setLanguage("en");
});

afterEach(() => {
  vi.useRealTimers();
});

/** The badge over one view, with the design's own shape. */
function viewOf(overrides: Partial<FreshnessView> = {}): FreshnessView {
  return {
    state: "live",
    labelKey: "freshness.live",
    moment: "15:26",
    bootStale: false,
    ...overrides,
  };
}

describe("the indicator: what the badge says", () => {
  it("names the transport and the data's moment, and no state claims a cache", () => {
    const wrapper = mount(FreshnessBadge, { props: { view: viewOf() } });
    expect(wrapper.attributes("data-freshness")).toBe("live");
    expect(wrapper.text()).toContain("live data");
    expect(wrapper.text()).toContain("· 15:26");
    expect(wrapper.attributes("title")).toBe("live data · 15:26");
    // The hook is absent while the value on screen is not boot-derived.
    expect(wrapper.find("[data-boot-stale]").exists()).toBe(false);
    // The word the owner rejected appears in no state, in either language.
    expect(wrapper.text()).not.toContain("cache");
    wrapper.unmount();
  });

  it("calls a closed socket a snapshot rather than a cache, in both languages", () => {
    const offline = viewOf({ state: "offline", labelKey: "freshness.offline", moment: "15:24" });
    const en = mount(FreshnessBadge, { props: { view: offline } });
    expect(en.attributes("data-freshness")).toBe("offline");
    expect(en.text()).toContain("no connection");
    expect(en.text()).toContain("· snapshot from 15:24");
    en.unmount();

    setLanguage("ru");
    const ru = mount(FreshnessBadge, { props: { view: offline } });
    expect(ru.text()).toContain("нет соединения");
    expect(ru.text()).toContain("· снимок от 15:24");
    expect(ru.text()).not.toContain("кэш");
    ru.unmount();

    setLanguage("en");
  });

  it("follows a language switch inside a mounted badge", async () => {
    const live = mount(FreshnessBadge, { props: { view: viewOf() } });
    expect(live.text()).toContain("live data");
    setLanguage("ru");
    await nextTick();
    expect(live.text()).toContain("живые данные");
    expect(live.attributes("title")).toBe("живые данные · 15:26");
    live.unmount();
  });

  it("says only the state when no source can vouch for a moment", () => {
    for (const state of ["connecting", "live", "offline"] as const) {
      const wrapper = mount(FreshnessBadge, {
        props: { view: viewOf({ state, labelKey: `freshness.${state}`, moment: "" }) },
      });
      // No dash after the word: nothing is drawn where there is no moment.
      expect(wrapper.find(".freshness__moment").exists(), `${state} has no moment`).toBe(false);
      expect(wrapper.attributes("title")).toBe(wrapper.find(".freshness__text").text());
      wrapper.unmount();
    }
  });

  it("carries the boot-stale hook while the value is boot-derived, in any state", () => {
    // The hook says "this value came from the build, not from a frame"; the
    // state still says the socket is open.
    const wrapper = mount(FreshnessBadge, { props: { view: viewOf({ bootStale: true }) } });
    expect(wrapper.attributes("data-freshness")).toBe("live");
    expect(wrapper.attributes("data-boot-stale")).toBe("");
    wrapper.unmount();

    const connecting = mount(FreshnessBadge, {
      props: { view: viewOf({ state: "connecting", labelKey: "freshness.connecting", bootStale: true }) },
    });
    expect(connecting.attributes("data-boot-stale")).toBe("");
    connecting.unmount();
  });
});

describe("the indicator: how the composable samples the socket", () => {
  it("re-samples a non-reactive isOpen on its tick, and stops on unmount", async () => {
    vi.useFakeTimers();
    let open = false;
    const sources: FreshnessSources = {
      isOpen: () => open,
      resolve: (socketOpen) => (socketOpen ? "live" : "connecting"),
      moment: () => null,
      stale: () => false,
    };

    const host = defineComponent({
      setup() {
        const freshness = useFreshness(sources);
        return () => h("span", { "data-state": freshness.view.value.state });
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

  it("prints the clock time it was handed, and nothing when there is none", async () => {
    vi.useFakeTimers();
    const sources: FreshnessSources = {
      isOpen: () => true,
      resolve: () => "live",
      moment: () => "2026-11-20T11:59:00Z",
      stale: () => false,
    };

    const host = defineComponent({
      setup() {
        const freshness = useFreshness(sources);
        return () => h(FreshnessBadge, { view: freshness.view.value });
      },
    });

    const wrapper = mount(host);
    // `localClock` of that stamp, whatever the host's zone: the badge prints a
    // clock time and never the raw string.
    expect(wrapper.find(".freshness__moment").text().trim()).toMatch(/^· \d{2}:\d{2}$/);
    expect(wrapper.text()).not.toContain("2026-11-20");
    wrapper.unmount();

    const silent: FreshnessSources = { ...sources, moment: () => null };
    const bare = mount(
      defineComponent({
        setup() {
          const freshness = useFreshness(silent);
          return () => h(FreshnessBadge, { view: freshness.view.value });
        },
      }),
    );
    expect(bare.find(".freshness__moment").exists()).toBe(false);
    expect(bare.text()).toBe("live data");
    bare.unmount();
  });
});
