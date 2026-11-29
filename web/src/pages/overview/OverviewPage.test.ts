// Owner test for the "Обзор" page on `/api/live` (live-dashboard task 5): the
// page draws from the six blocks it declares, since the shell subscribes them
// and the store merges their frames. The cases:
//
//   * the golden board, fed as block frames, renders the same key numbers the
//     `frontend-vue` page always rendered (requirement 6.3's content, read
//     through the live path);
//   * a live frame for one block re-feeds the SAME ECharts instance exactly
//     once (the Property-3 discipline, now on the frame path);
//   * a block that never arrived leaves its widget in its own empty state and
//     never crashes the page (requirement 5.9);
//   * a board with nothing at all stays upright: dashes and empty states.
//
// The store is seeded the way the shell seeds it: `applyBoot`/`applyBlock` -
// a migrated page's data is block data (requirement 7.2).

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";

import golden from "@golden/state.json";
import { useAppState } from "@/entities/app-state";
import { registerMessages, setLanguage } from "@/shared/i18n";
import { instanceOf, type EChartsType } from "@/shared/ui/chart";

import OverviewPage from "./OverviewPage.vue";

// Every catalogue on disk, collected and registered the way the app's single
// loader (`app/i18n-register.ts`) does: the same walk, the same winner on a
// shared key. The page's sentences are legacy keys, so the legacy table has to
// be on the board exactly as it is in production.
const CATALOGUES = import.meta.glob("../../**/i18n/*.json", {
  eager: true,
  import: "default",
}) as Record<string, Record<string, string>>;

for (const [file, table] of Object.entries(CATALOGUES).sort(([left], [right]) => left.localeCompare(right))) {
  if (file.endsWith("/en.json") || file.endsWith(".en.json")) registerMessages("en", table);
  if (file.endsWith("/ru.json") || file.endsWith(".ru.json")) registerMessages("ru", table);
}

/** The golden board as a mutable record. */
type Board = Record<string, unknown>;

/** The golden board's `summary`, as a record. */
function summaryOf(board: Board): Board {
  return { ...((board["summary"] as Board | undefined) ?? {}) };
}

/** One slice of the board's `summary`, as a block's `data` would carry it. */
function slice(board: Board, keys: readonly string[]): Board {
  const summary = summaryOf(board);
  const out: Board = {};
  for (const key of keys) if (key in summary) out[key] = summary[key];
  return { summary: out };
}

/**
 * The six `overview.*` blocks, each carrying the paths the design's registry
 * table gives it, plus `meta.shell` with `sources` and `summary.build`.
 */
function bootOf(board: Board | null): {
  v: 1;
  builtAt: string;
  stale: boolean;
  blocks: Record<string, { revision: number; at: string; data: Board; stale: boolean }>;
} | null {
  if (board === null) return null;
  const at = "2026-11-20T12:00:00Z";
  const summary = summaryOf(board);
  const build = "build" in summary ? { summary: { build: summary["build"] } } : {};
  const blocks: Record<string, { revision: number; at: string; data: Board; stale: boolean }> = {
    "meta.shell": { revision: 1, at, stale: false, data: { ...build, sources: board["sources"] ?? {} } },
    "overview.kpi": {
      revision: 2,
      at,
      stale: false,
      data: slice(board, ["window", "counts", "workP90", "fixShare", "limits"]),
    },
    "overview.violations": { revision: 3, at, stale: false, data: slice(board, ["violations"]) },
    "overview.money": {
      revision: 4,
      at,
      stale: false,
      data: slice(board, ["money", "credits", "cost", "overhead"]),
    },
    "overview.specs": { revision: 5, at, stale: false, data: slice(board, ["specsOnDisk"]) },
    "overview.trend": { revision: 6, at, stale: false, data: slice(board, ["days", "weeks", "spend"]) },
    "overview.activity": { revision: 7, at, stale: false, data: slice(board, ["activity"]) },
    "budget.summary": { revision: 8, at, stale: false, data: slice(board, ["specBudget"]) },
  };
  return { v: 1, builtAt: at, stale: false, blocks };
}

/** The chart instance a mounted widget owns, or null. */
function chartOf(wrapper: VueWrapper, selector: string): EChartsType | null {
  const host = wrapper.find(`${selector} [data-chart-host]`);
  return host.exists() ? instanceOf(host.element as HTMLElement) : null;
}

/** Mounts the page over a freshly seeded store, from the boot block. */
async function mountPage(board: Board | null, skip: readonly string[] = []): Promise<VueWrapper> {
  const store = useAppState();
  const boot = bootOf(board);
  if (boot !== null) {
    for (const id of skip) delete boot.blocks[id];
    store.applyBoot(boot);
  }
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

describe("the golden page, from block frames", () => {
  it("shows the board's key numbers, formatted the way the legacy board formatted them", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    // The money headline: the confirmed part only, with the upper bound and
    // the estimate as their own marked lines, never folded into the hero.
    const hero = wrapper.find("[data-hero]");
    expect(hero.find(".kpi-value").text()).toContain("862,48");
    expect(hero.find(".kpi-recon").text()).toContain("862,48");
    const heroLines = hero.findAll(".kpi-lines li").map((line) => line.text());
    expect(heroLines.join(" | ")).toContain("7,31\u00a0\u20bd");
    expect(heroLines.join(" | ")).toContain("upper bound 862,48\u00a0\u20bd");

    // The four counting cards, each with the status the payload carried.
    expect(wrapper.find('[data-kpi="merged"]').find(".kpi-value").text()).toBe("1");
    const work = wrapper.find('[data-kpi="work"]');
    expect(work.find(".kpi-value").text()).toContain("28,6");
    expect(work.attributes("data-status")).toBe("yellow");
    const violations = wrapper.find('[data-kpi="violations"]');
    expect(violations.find(".kpi-value").text()).toBe("2");
    expect(violations.attributes("data-status")).toBe("red");

    // The window line and the specs line, from their own blocks.
    expect(wrapper.find("[data-period]").text()).toContain("05.11 \u2013 19.11.2026");
    expect(wrapper.find("[data-specs]").text()).toContain("specs on disk: 2, undispatched 1");
    expect(wrapper.find("[data-specs]").find("a").attributes("href")).toBe("#/projects");
  });

  it("names the limit the verdict talks about, chip and detail together", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    const panel = wrapper.find("[data-verdict]");
    expect(panel.find(".chip-red").text()).toBe("degrading: a limit is exceeded");
    const detail = panel.find("[data-verdict-detail]").text();
    expect(detail).toContain("28,6 min vs a 30 min target");
    expect(detail).toContain("2 violation(s) vs a target of 0");
  });

  it("leaves the trend empty without summary.efficiency while the other charts live", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    const efficiency = wrapper.find('[data-widget="efficiency"]');
    expect(efficiency.find(".empty-state--empty").exists()).toBe(true);
    for (const selector of ["spend", "activity", "merged-fix", "violations"]) {
      expect(chartOf(wrapper!, `[data-widget="${selector}"]`)).not.toBeNull();
    }
    expect(wrapper.find('[data-widget="activity"]').find("h2").text()).toContain("Active days this year: 6");
  });

  it("draws a widget's own empty state when its block never arrived, and keeps the page up", async () => {
    // `overview.activity` is the one block left out: the heatmap says so, the
    // rest of the page draws (requirement 5.9, the negative).
    wrapper = await mountPage(golden as unknown as Board, ["overview.activity"]);

    const activity = wrapper.find('[data-widget="activity"]');
    expect(activity.find(".empty-state--empty").exists()).toBe(true);
    expect(activity.find("h2").text()).toBe("Activity calendar");
    expect(wrapper.find('[data-kpi="merged"]').find(".kpi-value").text()).toBe("1");
    expect(chartOf(wrapper, '[data-widget="spend"]')).not.toBeNull();
  });

  it("prints the dash for a card whose own block never arrived, never a sibling's number", async () => {
    // `overview.kpi` and `overview.money` are the two blocks the hero, the
    // counted cards and the verdict read; without them every figure they carry
    // is a dash, while `overview.violations` still answers for its own card.
    wrapper = await mountPage(golden as unknown as Board, ["overview.kpi", "overview.money"]);

    expect(wrapper.find("[data-hero]").find(".kpi-value").text()).toBe("\u2014");
    expect(wrapper.find('[data-kpi="merged"]').find(".kpi-value").text()).toBe("\u2014");
    const work = wrapper.find('[data-kpi="work"]');
    expect(work.find(".kpi-value").text()).toContain("\u2014");
    expect(work.attributes("data-status")).toBe("unknown");
    expect(wrapper.find('[data-kpi="perMerge"]').find(".kpi-value").text()).toContain("\u2014");
    // The verdict keeps the one limit that was measured, and prints dashes for
    // the two its blocks never delivered.
    expect(wrapper.find("[data-verdict]").find(".chip-red").text()).toBe("degrading: a limit is exceeded");
    const detail = wrapper.find("[data-verdict-detail]").text();
    expect(detail).toContain("time per task \u2014 min vs a \u2014 min target");
    expect(detail).toContain("violation(s) vs a target of 0");
    // The window line needs `overview.kpi`; its own block still counts.
    expect(wrapper.find("[data-period]").text()).toContain("No data yet");
    expect(wrapper.find('[data-kpi="violations"]').find(".kpi-value").text()).toBe("2");
  });

  it("answers the efficiency stat row from the blocks that carry each figure", async () => {
    // Without `overview.trend` the day series is gone: the median and the last
    // day print the dash and the chart says so, but the rework share (from
    // `overview.kpi`) and the per-merge bill (from `overview.money`) still read
    // their own blocks instead of vanishing with the trend.
    wrapper = await mountPage(golden as unknown as Board, ["overview.trend"]);

    const efficiency = wrapper.find('[data-widget="efficiency"]');
    expect(efficiency.find(".empty-state--empty").exists()).toBe(true);
    const values = efficiency.findAll(".eff-stat .v").map((cell) => cell.text());
    expect(values[0]).toBe("\u2014"); // median: the day series is gone
    expect(values[1]).toBe("\u2014"); // last day: same series
    expect(values[2]).toBe("0%"); // rework share: overview.kpi answered
    expect(values[3]).toBe("\u2014"); // per-merge bill: the fixture has no price
    expect(efficiency.findAll(".eff-stat .n")[2].text()).toBe("limit 10%");
  });

  it("prices a merged task from the full spec price, with a breakdown, and never as zero", async () => {
    // The golden's item is incomplete (conductor unmarked): the dash, not 0.
    wrapper = await mountPage(golden as unknown as Board);
    expect(wrapper.find('[data-kpi="perMerge"] .kpi-value').text()).toBe("\u2014");
    wrapper.unmount();

    const summary = summaryOf(golden as unknown as Board);
    const item = {
      ...((summary["specBudget"] as Board)["items"] as Board[])[0],
      merged: 4,
      totalComplete: true,
      tasksRub: 6,
      tasksCreditsRub: 1,
      conductorRub: 5,
      totalRub: 12,
    };
    const totals = { tasksRub: 6, tasksCreditsRub: 1, conductorRub: 5, totalRub: 12 };
    wrapper = await mountPage({ ...(golden as unknown as Board), summary: { ...summary, specBudget: { items: [item], totals } } });

    const card = wrapper.find('[data-kpi="perMerge"]');
    expect(card.find(".kpi-value").text()).toBe("\u2248 3,00 ₽");
    expect(card.find(".kpi-value").attributes("title")).toBe(
      "tasks 6,00\u00a0\u20bd (ledger) \u00b7 credits 1,00\u00a0\u20bd (estimate) \u00b7 conductor 5,00\u00a0\u20bd (unmarked)",
    );
    // The efficiency stat reads the same figure, not the old task-bill one.
    expect(wrapper.findAll('[data-widget="efficiency"] .eff-stat .v')[3].text()).toBe("\u2248 3,00\u00a0\u20bd");
  });
});

describe("a live frame re-feeds the charts", () => {
  it("patches summary.spend through one block frame onto the SAME spend instance", async () => {
    wrapper = await mountPage(golden as unknown as Board);
    const store = useAppState();
    const before = chartOf(wrapper!, '[data-widget="spend"]')!;
    expect(before).not.toBeNull();
    const setOption = vi.spyOn(before, "setOption");
    const calls = setOption.mock.calls.length;

    // The live path: one `overview.trend` frame carrying the moved spend days.
    const summary = summaryOf(golden as unknown as Board);
    const spend = { ...(summary["spend"] as Board) };
    const days = (spend["days"] as Array<Board>).map((day) => ({ ...day }));
    days[0] = { ...days[0], totalRub: 99.5, rub: 37.5, creditsRub: 0, subscriptionsRub: 62, measured: true };
    spend["days"] = days;
    store.applyBlock({
      type: "block",
      block: "overview.trend",
      revision: 99,
      at: "2026-11-20T12:05:00Z",
      data: { summary: { ...summaryOf(summary), spend } },
    });

    await flushPromises();

    expect(chartOf(wrapper!, '[data-widget="spend"]')).toBe(before);
    expect(setOption.mock.calls.length - calls).toBe(1);
    const option = before.getOption() as { series: Array<{ name?: string; data: Array<unknown> }> };
    const rubles = option.series.find((entry) => entry.name === "rubles")!;
    expect(rubles.data[0]).toBe(37.5);
  });

  it("switches the heatmap's metric on the SAME instance, exactly one setOption", async () => {
    wrapper = await mountPage(golden as unknown as Board);
    const before = chartOf(wrapper!, '[data-widget="activity"]')!;
    expect(before).not.toBeNull();
    const setOption = vi.spyOn(before, "setOption");
    const calls = setOption.mock.calls.length;

    await wrapper.find('[data-metric="actions"]').trigger("click");
    await flushPromises();

    expect(chartOf(wrapper!, '[data-widget="activity"]')).toBe(before);
    expect(setOption.mock.calls.length - calls).toBe(1);
    expect(window.localStorage.getItem("harness.heat")).toBe("actions");
  });

  it("keeps the page upright on a board with no blocks at all", async () => {
    wrapper = await mountPage(null);

    expect(wrapper.find("[data-hero]").find(".kpi-value").text()).toBe("\u2014");
    expect(wrapper.find("[data-verdict]").find(".chip-unknown").text()).toBe("no data yet");
    expect(wrapper.find('[data-widget="spend"]').find(".empty-state--empty").text()).toBe("No spend data");
    expect(wrapper.find('[data-widget="merged-fix"]').find(".empty-state--empty").exists()).toBe(true);
    expect(wrapper.find("[data-period]").text()).toContain("No data yet");
  });
});
