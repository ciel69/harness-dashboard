// Owner test for the «Деньги» page (frontend-vue item 20): the golden board
// rendered end to end, every acceptance negative, and the informer rule.
//
// The board is seeded into the real store (the page is a pure function of
// it), and everything downstream - the guards, `entities/money`, the real
// ECharts instance behind `BaseChart` - runs for real, so "the same instance
// and exactly one `setOption`" is an observation of the live chart. The
// catalogues are registered the way the app's single loader registers them
// (the legacy table plus every slice), collected here with the same glob
// because a page test may not import from the `app` layer above it.
//
// One `it` per acceptance sentence:
//
//   * the golden board renders its key numbers, formatted as the legacy
//     formatted them, with the KPI empty state that is the golden's own
//     truth (no task is priced there) and the reconciliation line byte for
//     byte;
//   * `summary.spend.providers = []` reads "provider: not measured" (ru:
//     «провайдер: не измерено») - the words, never a zero;
//   * a missing `summary.cost` renders dashes and empty states, never a
//     `NaN`, `undefined` or an exception - and a cost block that prices
//     tasks brings the three role cards back;
//   * a `summary.cost` change through the store re-feeds the SAME ECharts
//     instance exactly once, and the grain switch does the same;
//   * the page has a quiet state before the first read.

import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { nextTick } from "vue";
import { createPinia, setActivePinia, type Pinia } from "pinia";

import { useAppState } from "@/entities/app-state";
import type { StatePayload } from "@/entities/app-state";
import { registerMessages, setLanguage } from "@/shared/i18n";
import type { EChartsType } from "@/shared/ui/chart";
import { CostChart } from "@/widgets/money-charts";

import goldenRaw from "@golden/state.json?raw";
import MoneyPage from "./MoneyPage.vue";

/** The golden board, parsed once: 200 KB of JSON is data here, not a type. */
const golden = JSON.parse(goldenRaw) as StatePayload;

/** Every catalogue file under `web/src`, as Vite sees it: the same union the
 *  app's single loader registers in production (legacy table and slices). */
const CATALOGUES = import.meta.glob<{ default: Record<string, string> }>("../../**/i18n/*.json", {
  eager: true,
});

/** The locale a catalogue file's name carries, or `null` for any other file. */
function localeOf(file: string): "en" | "ru" | null {
  const base = file.slice(file.lastIndexOf("/") + 1);
  if (base === "en.json" || base.endsWith(".en.json")) return "en";
  if (base === "ru.json" || base.endsWith(".ru.json")) return "ru";
  return null;
}

for (const [file, module] of Object.entries(CATALOGUES).sort(([left], [right]) =>
  left.localeCompare(right),
)) {
  const locale = localeOf(file);
  if (locale !== null) registerMessages(locale, module.default);
}

/** The mounted wrappers `afterEach` unmounts, so no store outlives a test. */
const mounted: VueWrapper[] = [];

/** A fresh store holding `payload`, and the page mounted over it. */
function mountMoney(payload: StatePayload | null): VueWrapper {
  const pinia: Pinia = createPinia();
  setActivePinia(pinia);
  const board = useAppState();
  if (payload !== null) board.data = payload;
  const wrapper = mount(MoneyPage, {
    props: { chartSize: { width: 640, height: 240 } },
    global: { plugins: [pinia] },
  });
  mounted.push(wrapper);
  return wrapper;
}

/** Lets the mounted computeds and the chart's watchers run. */
async function settle(): Promise<void> {
  await flushPromises();
  await nextTick();
}

/** The live cost-chart instance behind the page's own widget. */
function costChartOf(wrapper: VueWrapper): EChartsType | null {
  const chart = wrapper.getComponent(CostChart);
  return (chart.vm as unknown as { getInstance: () => EChartsType | null }).getInstance();
}

/** The store behind a mounted page: `setActivePinia` in `mountMoney` left it
 *  current, so the patches the acceptance drives "through the store" go to
 *  the very store the page is reading. */
function boardOf(): ReturnType<typeof useAppState> {
  return useAppState();
}

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  setLanguage("en");
});

describe("the golden board", () => {
  it("renders the key numbers, the empty KPI state and the reconciliation line", async () => {
    const wrapper = mountMoney(golden);
    await settle();

    // The hero: the confirmed part, formatted as the legacy formatted it.
    const hero = wrapper.find("[data-money-hero]");
    expect(hero.find(".kpi-value").text()).toContain("862.48");
    // Task bill unknown (null), overhead 1.50, the share of the two printed.
    expect(hero.text()).toContain("No data: tasks");
    expect(hero.text()).toContain("not linked to tasks 1.50 \u20bd");
    expect(hero.text()).toContain("100.0% of the whole bill");
    expect(hero.text()).toContain("sessions 1/2");
    expect(hero.text()).toContain("upper bound 862.48 \u20bd");
    expect(hero.text()).toContain("Kiro \u2248 7.31 \u20bd");

    // The reconciliation line (task 11), byte for byte.
    expect(wrapper.find("[data-money-recon]").text()).toBe(
      "confirmed by counters 862.48 \u20bd \u00b7 estimate: no data \u00b7 no counter: DeepSeek",
    );

    // No task is priced in the golden: the cards give way to the legacy
    // empty state, the note stays away, and the top-10 says the same thing.
    expect(wrapper.find("[data-money-kpis]").text()).toContain("No prices collected yet");
    expect(wrapper.find("[data-money-kpis]").text()).toContain(
      "the bill is unknown rather than zero",
    );
    expect(wrapper.find("[data-roles-caption]").exists()).toBe(false);
    expect(wrapper.find("[data-money-note]").exists()).toBe(false);
    expect(wrapper.find("[data-top-table]").exists()).toBe(false);
    expect(wrapper.text()).toContain("A task without a price is not listed, never shown as 0.");

    // The spend by project: four rows, the golden's own figures.
    expect(wrapper.find("[data-projects-count]").text()).toBe("4 project(s)");
    const cinderhold = wrapper.find("[data-projects-table]").findAll("tbody tr")[2];
    expect(cinderhold.text()).toContain("cinderhold");
    expect(cinderhold.text()).toContain("51.38");
    expect(cinderhold.text()).toContain("measured");
    // The captions of the distribution, from the payload's own arithmetic.
    expect(wrapper.find("[data-projects-alloc]").text()).toBe(
      "PlusVibe bill 412.60 \u20bd \u00b7 window 2026-11 \u00b7 weights: tokens",
    );
    expect(wrapper.find("[data-projects-residual]").text()).toBe(
      "The store cannot see 387.64 \u20bd of 862.48 \u20bd confirmed (kiro-credits-and-bills)",
    );
    expect(wrapper.find("[data-projects-unknown]").text()).toContain("3.50 in 1 session(s)");

    // The specs: one spec, priced rubles unknown, tokens compact.
    expect(wrapper.find("[data-specs-count]").text()).toBe("6 task(s) in 1 spec(s)");
    const specRow = wrapper.find("[data-specs-table]").find("tbody tr");
    expect(specRow.text()).toContain("demo-green");
    expect(specRow.find("td:nth-child(5)").text()).toBe("\u2014"); // costRub is null: a dash
    expect(specRow.text()).toContain("25.9k");

    // The cost chart: no priced bucket in the golden window, so the legacy
    // empty sentence, and no chart at all - not an axis of zeros.
    expect(wrapper.find("[data-widget=\"money-cost\"] .empty-state--empty").text()).toBe(
      "No priced task yet: costReported is 0 everywhere, so there is nothing to plot.",
    );
    expect(costChartOf(wrapper)).toBeNull();

    // The provider caption: the golden's provider list, three lines.
    const provider = wrapper.find("[data-provider-block]").text();
    expect(provider).toContain("PlusVibe: provider 18.40 \u20bd");
    expect(provider).toContain("DeepSeek: attributed 0.00 \u20bd \u00b7 balance 17.62 $");
    expect(provider).toContain("total: provider 18.40 \u20bd + 1 without a daily figure");
  });
});

describe("the acceptance negatives", () => {
  it("reads the words, never a zero, when the provider list is empty", async () => {
    const summary = golden.summary as Record<string, unknown>;
    const spend = { ...(summary.spend as Record<string, unknown>), providers: [] };
    const wrapper = mountMoney({ ...golden, summary: { ...summary, spend } });
    await settle();

    // The words, and no fabricated figure anywhere in the block.
    const block = wrapper.find("[data-provider-block]");
    expect(block.text()).toBe("provider: not measured");
    expect(block.text()).not.toContain("0");

    // The acceptance's own spelling, in the language it quotes.
    setLanguage("ru");
    await settle();
    expect(wrapper.find("[data-provider-block]").text()).toBe("\u043f\u0440\u043e\u0432\u0430\u0439\u0434\u0435\u0440: \u043d\u0435 \u0438\u0437\u043c\u0435\u0440\u0435\u043d\u043e");
  });

  it("renders dashes and empty states when summary.cost is missing", async () => {
    const summary = { ...(golden.summary as Record<string, unknown>) };
    delete summary.cost;
    const wrapper = mountMoney({ ...golden, summary });
    await settle();

    // No exception, no NaN, no undefined: the rest of the page stays alive.
    expect(wrapper.text()).not.toContain("NaN");
    expect(wrapper.text()).not.toContain("undefined");
    expect(wrapper.find("[data-money-hero]").text()).toContain("862.48"); // summary.money survived
    expect(wrapper.find("[data-money-kpis]").text()).toContain("No prices collected yet");
    expect(wrapper.find("[data-widget=\"money-cost\"] .empty-state--empty").exists()).toBe(true);
    expect(wrapper.find("[data-projects-table]").exists()).toBe(true);
    expect(wrapper.find("[data-specs-table]").exists()).toBe(true);
  });

  it("shows the three role cards when the cost block prices tasks", async () => {
    const summary = {
      ...(golden.summary as Record<string, unknown>),
      cost: {
        pricedTasks: 3,
        tasksWithCostField: 3,
        unpricedTasks: 0,
        totalRub: 100,
        workRub: 60,
        gateRoutineRub: 30,
        gateDeepRub: 10,
        deepSharePct: 10,
      },
    };
    const wrapper = mountMoney({ ...golden, summary });
    await settle();

    const cards = wrapper.find("[data-money-kpis]").findAll(".kpi");
    expect(cards).toHaveLength(3);
    expect(cards[0].text()).toContain("Worker time");
    expect(cards[0].text()).toContain("60.00");
    expect(cards[0].find(".kpi-sub").text()).toBe("60% \u00b7 work"); // share of the task bill
    expect(cards[1].text()).toContain("30.00");
    expect(cards[2].text()).toContain("10.00");
    expect(cards[2].find(".kpi-sub").text()).toBe("10% of the bill");
    // The caption over the cards states the coverage.
    expect(wrapper.find("[data-roles-caption]").text()).toContain("priced 3 of 3 ledger rows");
    // The credits note is back, with the golden's own credits figure.
    expect(wrapper.find("[data-money-note]").text()).toContain("Kiro credits: 2.75 cr");
  });
});

describe("the informer rule over the store", () => {
  /** A board whose day buckets carry priced work, so a chart exists. */
  function pricedBoard(): StatePayload {
    const summary = golden.summary as Record<string, unknown>;
    const day = (date: string, cost: number, gate: number): Record<string, unknown> => ({
      key: date.slice(8),
      start: date,
      end: date,
      total: 1,
      merged: 1,
      cost,
      costWork: cost,
      costGate: gate,
      priced: 1,
      pricedMerged: 1,
    });
    return {
      ...golden,
      summary: {
        ...summary,
        days: [day("2026-11-10", 10, 0), day("2026-11-11", 5, 2)],
        weeks: [
          {
            key: "W46",
            start: "2026-11-10",
            end: "2026-11-16",
            total: 2,
            merged: 2,
            cost: 15,
            costWork: 13,
            costGate: 2,
            priced: 2,
            pricedMerged: 2,
          },
        ],
      },
    };
  }

  it("re-feeds the same instance exactly once when summary.cost changes", async () => {
    const wrapper = mountMoney(pricedBoard());
    await settle();

    const before = costChartOf(wrapper);
    expect(before).not.toBeNull();
    const setOption = vi.spyOn(before!, "setOption");
    // The daily buckets are on screen, in stack order - the legacy legend names.
    const series = (before!.getOption() as unknown as { series: Array<Record<string, unknown>> })
      .series;
    expect(series.map((entry) => entry.name)).toEqual(["work", "gates", "\u20bd per merged task"]);
    expect(series[0].data).toEqual([10, 5]);

    // The patch the acceptance names, driven through the store.
    const board = boardOf();
    const summary = board.data!.summary as Record<string, unknown>;
    board.data = {
      ...board.data!,
      summary: { ...summary, cost: { ...(summary.cost as object), totalRub: 42 } },
    };
    await settle();

    // Same instance, one feed - and the page itself moved with the section.
    expect(costChartOf(wrapper)).toBe(before!);
    expect(setOption).toHaveBeenCalledTimes(1);
    expect(setOption).toHaveBeenLastCalledWith(expect.anything(), {
      notMerge: false,
      replaceMerge: ["series"],
    });
    expect(wrapper.find("[data-money-hero]").text()).toContain("tasks 42.00 \u20bd");
  });

  it("re-feeds the same instance once when the grain switch moves to weeks", async () => {
    const wrapper = mountMoney(pricedBoard());
    await settle();

    const before = costChartOf(wrapper)!;
    const setOption = vi.spyOn(before, "setOption");

    await wrapper.find('[data-grain="week"]').trigger("click");
    await settle();

    expect(costChartOf(wrapper)).toBe(before);
    expect(setOption).toHaveBeenCalledTimes(1);
    // The weekly window is one priced bucket: a number, not a trend, so the
    // per-merge line disappears with the series set (replaceMerge).
    const series = (before.getOption() as unknown as { series: Array<Record<string, unknown>> })
      .series;
    expect(series.map((entry) => entry.name)).toEqual(["work", "gates"]);
    expect(series[0].data).toEqual([13]);
  });
});

describe("the quiet state", () => {
  it("has a pending sentence before the first read, and nothing else", () => {
    const wrapper = mountMoney(null);
    expect(wrapper.find("[data-money-pending]").text()).toBe("Reading the board\u2026");
    expect(wrapper.find("[data-money-hero]").exists()).toBe(false);
  });
});
