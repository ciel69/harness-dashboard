// Owner test for the "Обзор" page (frontend-vue item 19): the golden board on
// screen with its key numbers, the honest absences a golden payload actually
// carries (no `summary.efficiency` -> an empty trend beside four live charts,
// `<volatile>` figures read as no figure), and the Property-3 discipline
// observed on the live chart - a `summary.spend` patch through the store
// re-feeds the SAME ECharts instance exactly once, and so does the heatmap's
// own toggle.
//
// The catalogues are registered the way the app's single loader registers
// them - the legacy tables plus this slice's pair - because that is the
// production shape: the page's sentences are legacy keys.
//
// The store is seeded directly: the page is a reader of the board, and the
// shell owns the fetching.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";

import golden from "@golden/state.json";
import { useAppState } from "@/entities/app-state";
import { registerMessages, setLanguage } from "@/shared/i18n";
import { instanceOf, type EChartsType } from "@/shared/ui/chart";

import OverviewPage from "./OverviewPage.vue";

// Every catalogue on disk, collected and registered the way the app's single
// loader (`app/i18n-register.ts`, task 12) does: the same walk, the same
// winner on a shared key. The page's sentences are legacy keys, so the legacy
// table has to be on the board exactly as it is in production.
const CATALOGUES = import.meta.glob("../../**/i18n/*.json", {
  eager: true,
  import: "default",
}) as Record<string, Record<string, string>>;

for (const [file, table] of Object.entries(CATALOGUES).sort(([left], [right]) => left.localeCompare(right))) {
  if (file.endsWith("/en.json") || file.endsWith(".en.json")) registerMessages("en", table);
  if (file.endsWith("/ru.json") || file.endsWith(".ru.json")) registerMessages("ru", table);
}

/** A payload the tests can carve: the golden board, copied shallowly. */
function payload(): Record<string, unknown> {
  return { ...(golden as unknown as Record<string, unknown>) };
}

/** The chart instance a mounted widget owns, or null. */
function chartOf(wrapper: VueWrapper, selector: string): EChartsType | null {
  const host = wrapper.find(`${selector} [data-chart-host]`);
  return host.exists() ? instanceOf(host.element as HTMLElement) : null;
}

/** Mounts the page over a freshly seeded store. */
async function mountPage(data: Record<string, unknown> | null): Promise<VueWrapper> {
  const store = useAppState();
  store.data = data;
  const wrapper = mount(OverviewPage);
  await flushPromises();
  return wrapper;
}

let wrapper: VueWrapper | null = null;

beforeEach(() => {
  setActivePinia(createPinia());
  setLanguage("en");
  window.localStorage.clear();
  // ECharts carries a development-only guard that rejects a heatmap series
  // without a `visualMap` component - a component this client deliberately
  // does not register (its registration list is the contract, and the cells
  // color themselves per item). Every bundle this project ships pins
  // `process.env.NODE_ENV` to "production" (`vite.config.ts`), so the guard
  // never fires in the product; the test runs the same way the bundle does.
  vi.stubEnv("NODE_ENV", "production");
});

afterEach(() => {
  wrapper?.unmount();
  wrapper = null;
  vi.unstubAllEnvs();
});

describe("the golden page", () => {
  it("shows the board's key numbers, formatted the way the legacy board formatted them", async () => {
    wrapper = await mountPage(payload());

    // The money headline: the confirmed part only, with the upper bound and
    // the estimate as their own marked lines, never folded into the hero.
    const hero = wrapper.find("[data-hero]");
    expect(hero.find(".kpi-value").text()).toContain("862.48");
    expect(hero.find(".kpi-recon").text()).toContain("862.48");
    const heroLines = hero.findAll(".kpi-lines li").map((line) => line.text());
    expect(heroLines.join(" | ")).toContain("7.31 \u20bd");
    expect(heroLines.join(" | ")).toContain("upper bound 862.48 \u20bd");
    expect(heroLines.join(" | ")).toContain("No data: tasks");

    // The four counting cards, each with the status the payload carried.
    expect(wrapper.find('[data-kpi="merged"]').find(".kpi-value").text()).toBe("1");
    const work = wrapper.find('[data-kpi="work"]');
    expect(work.find(".kpi-value").text()).toContain("28.6");
    expect(work.attributes("data-status")).toBe("yellow");
    const fix = wrapper.find('[data-kpi="fix"]');
    expect(fix.find(".kpi-value").text()).toContain("0.0");
    expect(fix.attributes("data-status")).toBe("yellow");
    const violations = wrapper.find('[data-kpi="violations"]');
    expect(violations.find(".kpi-value").text()).toBe("2");
    expect(violations.attributes("data-status")).toBe("red");
    // The kinds the ledger counted, heaviest first, figures in the tabular face.
    expect(violations.find(".kpi-sub").text()).toContain("worked over 30 min");
    // No priced merge yet: the rate is the dash with its unit, not a zero bill
    // - the exact string the legacy card printed for a missing rate.
    expect(wrapper.find('[data-kpi="perMerge"]').find(".kpi-value").text()).toContain("\u2014 \u20bd");

    // The window line and the specs line - the `<volatile>` stale figure read
    // as no figure, so the plain (non-stale) sentence is the one that shows.
    expect(wrapper.find("[data-period]").text()).toContain("05.11 \u2013 19.11.2026");
    expect(wrapper.find("[data-specs]").text()).toContain("specs on disk: 2, undispatched 1");
    expect(wrapper.find("[data-specs]").find("a").attributes("href")).toBe("#/projects");
  });

  it("names the limit the verdict talks about, chip and detail together", async () => {
    wrapper = await mountPage(payload());

    const panel = wrapper.find("[data-verdict]");
    expect(panel.find(".chip-red").text()).toBe("degrading: a limit is exceeded");
    const detail = panel.find("[data-verdict-detail]").text();
    expect(detail).toContain("28.6 min vs a 30 min target");
    expect(detail).toContain("2 violation(s) vs a target of 0");
    expect(panel.find("[data-verdict-limits]").text()).toContain("30 min");
    expect(panel.find("[data-verdict-limits]").attributes("title")).toContain("30");
  });

  it("leaves the trend empty without summary.efficiency while the other four charts live", async () => {
    // The golden payload carries no `summary.efficiency` at all: the trend is
    // the empty state with its own sentence, and the stat row beside it stays
    // alive on the day-level series (Requirement 9.7).
    wrapper = await mountPage(payload());

    const efficiency = wrapper.find('[data-widget="efficiency"]');
    expect(efficiency.find(".empty-state--empty").exists()).toBe(true);
    expect(efficiency.find(".empty-state--empty").text()).toBe(
      "No efficiency data yet: the payload carries no rubric series to draw.",
    );
    expect(efficiency.find("[data-eff-median]").text()).toContain("100");
    const stats = efficiency.findAll(".eff-stat .v").map((stat) => stat.text());
    expect(stats[0]).toBe("100%");

    // The rest of the page: live charts, each with a real instance.
    for (const selector of ["spend", "activity", "merged-fix", "violations"]) {
      expect(chartOf(wrapper!, `[data-widget="${selector}"]`)).not.toBeNull();
    }
    expect(wrapper.find('[data-widget="violations"]').find(".muted.mono").text()).toBe("2 total");
    expect(wrapper.find('[data-widget="activity"]').find("h2").text()).toContain("Active days this year: 6");
  });
});

describe("the store re-feeds the charts", () => {
  it("patches summary.spend through the store onto the SAME spend instance, exactly one setOption", async () => {
    wrapper = await mountPage(payload());
    const store = useAppState();
    const before = chartOf(wrapper!, '[data-widget="spend"]')!;
    expect(before).not.toBeNull();
    const setOption = vi.spyOn(before, "setOption");
    const calls = setOption.mock.calls.length;

    // A section patch the way `refreshSections` folds one: a new board object,
    // the rest of the summary untouched, only the spend days moved.
    const summary = { ...(store.data?.["summary"] as Record<string, unknown>) };
    const spend = { ...(summary["spend"] as Record<string, unknown>) };
    const days = (spend["days"] as Array<Record<string, unknown>>).map((day) => ({ ...day }));
    days[0] = { ...days[0], totalRub: 99.5, rub: 37.5, creditsRub: 0, subscriptionsRub: 62, measured: true };
    spend["days"] = days;
    summary["spend"] = spend;
    store.data = { ...store.data, summary } as typeof store.data;

    await flushPromises();

    // The instance is the one that already existed, disposed never, and the
    // new option went in exactly once with the contract's merge semantics.
    expect(chartOf(wrapper!, '[data-widget="spend"]')).toBe(before);
    expect(setOption.mock.calls.length - calls).toBe(1);
    expect(setOption).toHaveBeenLastCalledWith(expect.anything(), {
      notMerge: false,
      replaceMerge: ["series"],
    });
    // And the new figure is on the axis the instance holds.
    const option = before.getOption() as { series: Array<{ name?: string; data: Array<unknown> }> };
    const rubles = option.series.find((entry) => entry.name === "rubles")!;
    expect(rubles.data[0]).toBe(37.5);
  });

  it("switches the heatmap's metric on the SAME instance, exactly one setOption", async () => {
    wrapper = await mountPage(payload());
    const before = chartOf(wrapper!, '[data-widget="activity"]')!;
    expect(before).not.toBeNull();
    const setOption = vi.spyOn(before, "setOption");
    const calls = setOption.mock.calls.length;

    await wrapper.find('[data-metric="actions"]').trigger("click");
    await flushPromises();

    expect(chartOf(wrapper!, '[data-widget="activity"]')).toBe(before);
    expect(setOption.mock.calls.length - calls).toBe(1);
    // The preference the legacy view stored, stored the same way.
    expect(window.localStorage.getItem("harness.heat")).toBe("actions");
    expect(wrapper.find('[data-heat-legend]').text()).toContain("actions");
  });

  it("keeps the page upright on a board with no summary at all", async () => {
    wrapper = await mountPage(null);

    // Dashes and empty states, never a render error: the hero prints the
    // dash, the verdict says it has no data, every chart shows its sentence.
    expect(wrapper.find("[data-hero]").find(".kpi-value").text()).toBe("\u2014");
    expect(wrapper.find("[data-verdict]").find(".chip-unknown").text()).toBe("no data yet");
    expect(wrapper.find('[data-widget="spend"]').find(".empty-state--empty").text()).toBe("No spend data");
    expect(wrapper.find('[data-widget="merged-fix"]').find(".empty-state--empty").exists()).toBe(true);
    expect(wrapper.find("[data-period]").text()).toContain("No data yet");
  });
});
