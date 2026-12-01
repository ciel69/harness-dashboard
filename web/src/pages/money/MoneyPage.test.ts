// Owner test for the «Деньги» page on `/api/live` (live-dashboard task 16):
// the golden board rendered end to end from block frames, every acceptance
// negative, and the slow lane's arrival rule.
//
// The board is seeded the way the shell seeds it - `applyBoot` with the page's
// five blocks plus `meta.shell` (requirement 7.2) - and
// everything downstream (the guards, `entities/money`, the real ECharts
// instance behind `BaseChart`) runs for real, so "the same instance and
// exactly one `setOption`" is an observation of the live chart. The catalogues
// are registered the way the app's single loader registers them (the legacy
// table plus every slice), collected here with the same glob because a page
// test may not import from the `app` layer above it.
//
// One `it` per acceptance sentence:
//
//   * the golden board renders its key numbers, formatted as the legacy
//     formatted them, with the KPI empty state that is the golden's own truth
//     (no task is priced there) and the reconciliation line byte for byte;
//   * the slow `money.by-project` is not on the first paint: the rest of the
//     page draws and the project block shows its own empty state, which then
//     fills in from the frame (requirement 7.4/7.6);
//   * `summary.spend.providers = []` reads "provider: not measured" (ru:
//     «провайдер: не измерено») - the words, never a zero;
//   * a missing `overview.money` renders dashes and empty states, never a
//     `NaN`, `undefined` or an exception - and a cost block that prices tasks
//     brings the three role cards back;
//   * a live frame re-feeds the SAME ECharts instance exactly once, and the
//     grain switch does the same;
//   * the page has a quiet state before its first block.

import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { nextTick } from "vue";
import { createPinia, setActivePinia, type Pinia } from "pinia";

import { useAppState } from "@/entities/app-state";
import type { StatePayload } from "@/entities/app-state";
import type { Boot } from "@/shared/api";
import { registerMessages, setLanguage } from "@/shared/i18n";
import type { EChartsType } from "@/shared/ui/chart";
import { CostChart } from "@/widgets/money-charts";

import goldenRaw from "@golden/state.json?raw";
import MoneyPage from "./MoneyPage.vue";

/** The golden board, parsed once: 200 KB of JSON is data here, not a type. */
const golden = JSON.parse(goldenRaw) as StatePayload;

/** A board as a mutable record (the golden is one; so is every variant). */
type Board = Record<string, unknown>;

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

/** The board's `summary`, as a record. */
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
 * The page's five blocks plus `meta.shell`, each carrying the paths the
 * design's registry table gives it (`design.md`, "Реестр блоков").
 */
function bootOf(board: Board | null): Boot | null {
  if (board === null) return null;
  const at = "2026-11-20T12:00:00Z";
  const summary = summaryOf(board);
  const build = "build" in summary ? { summary: { build: summary["build"] } } : {};
  const blocks: Boot["blocks"] = {
    "meta.shell": {
      revision: 1,
      at,
      stale: false,
      data: { ...build, allowRun: board["allowRun"] ?? false, sources: board["sources"] ?? {} },
    },
    "overview.money": {
      revision: 2,
      at,
      stale: false,
      data: slice(board, ["money", "credits", "cost", "overhead"]),
    },
    "overview.trend": {
      revision: 3,
      at,
      stale: false,
      data: slice(board, ["days", "weeks", "spend"]),
    },
    "projects.list": { revision: 4, at, stale: false, data: slice(board, ["specs", "projects"]) },
    "money.by-project": {
      revision: 5,
      at,
      stale: false,
      data: slice(board, ["spendByProject"]),
    },
    "tasks.rows": {
      revision: 6,
      at,
      stale: false,
      data: { ledger: board["ledger"] ?? [] },
    },
    "budget.summary": { revision: 7, at, stale: false, data: slice(board, ["specBudget"]) },
  };
  return { v: 1, builtAt: at, stale: false, blocks };
}

/** The mounted wrappers `afterEach` unmounts, so no store outlives a test. */
const mounted: VueWrapper[] = [];

/**
 * A fresh store seeded from block frames (the shell's boot path), and the page
 * mounted over it. `skip` names the blocks the harness leaves out, which is
 * how a not-yet-arrived block is spelled here.
 */
function mountMoney(board: Board | null, skip: readonly string[] = []): VueWrapper {
  const pinia: Pinia = createPinia();
  setActivePinia(pinia);
  const store = useAppState();
  const boot = bootOf(board);
  if (boot !== null) {
    for (const id of skip) delete boot.blocks[id];
    store.applyBoot(boot);
  }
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
 *  current, so the frames the acceptance drives go to the very store the page
 *  is reading. */
function boardOf(): ReturnType<typeof useAppState> {
  return useAppState();
}

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  setLanguage("en");
});

describe("the golden board, from block frames", () => {
  it("renders the key numbers, the empty KPI state and the reconciliation line", async () => {
    const wrapper = mountMoney(golden);
    await settle();

    // The hero: the confirmed part, formatted as the legacy formatted it, and
    // one coverage sentence in the open - no caveat in the body (D-8).
    const hero = wrapper.find("[data-money-hero]");
    expect(hero.find(".money-hero__figure").text()).toContain("862,48");
    // The golden has no task bill, so there is no coverage to state: printing
    // "priced 0 of 0 rows" beside a dash is a zero nobody measured (R7.5), the
    // same rule the page's tables follow. The reason line keeps the class for its
    // type, so it is excluded from this selector.
    expect(hero.find(".money-hero__cohout:not(.is-missing)").exists()).toBe(false);
    expect(hero.text()).not.toContain("0 of 0");
    expect(hero.text()).not.toContain("upper bound");
    expect(hero.text()).not.toContain("Kiro");
    expect(hero.text()).not.toContain("ledger");
    expect(hero.text()).not.toContain("may differ");
    expect(hero.text()).not.toContain("может отличаться");
    // The label is the key's own value: the total across what the providers
    // report, never a claim that every provider answered.
    expect(hero.find(".money-hero__caption").text()).toBe("Total across the providers' data");
    expect(hero.find(".money-hero__caption").text()).not.toMatch(/all providers|reported/i);

    // Closed, the disclosure is absent from the DOM entirely.
    expect(hero.find("[data-hero-detail]").exists()).toBe(false);

    await hero.find(".money-hero__detail").trigger("click");
    await settle();

    // Open, the disclosure carries the provider rows, the unlinked part, the
    // estimate and the reconciliation line, byte for byte.
    const detail = wrapper.find("[data-hero-detail]");
    expect(detail.exists()).toBe(true);
    // The unlinked part, with the base of its share and the sessions it covers.
    // With no task bill the share has no honest denominator, so it is not printed
    // (the old page said "100,0% of the whole bill" beside a figure of another sum).
    expect(detail.text()).toContain("not linked to tasks 1,50\u00a0\u20bd");
    expect(detail.text()).toContain("sessions 1/2");
    expect(detail.text()).toContain("not linked to tasks 1,50\u00a0\u20bd \u00b7 sessions 1/2");
    expect(detail.text()).not.toContain("100,0%");
    expect(detail.text()).toContain("Kiro \u2248 7,31\u00a0\u20bd");
    // R7.7: one row per provider, each saying how its figure was arrived at.
    expect(detail.text()).toContain("DeepSeek: 254,38\u00a0\u20bd");
    expect(detail.text()).toContain("PlusVibe: 412,60\u00a0\u20bd");
    // Both readings say the printed figure is in rubles: the counter is already
    // one, the sessions are converted from their own currency.
    expect(detail.text()).toContain("the provider's current-month counter, in rubles");
    expect(detail.text()).toContain(
      "the sum of recorded sessions, converted to rubles from USD",
    );

    // A session bill recorded in rubles says that, instead of "converted from RUB".
    const moneyBlock = (golden.summary as Board)["money"] as Board;
    const rubBoard = mountMoney({
      ...golden,
      summary: {
        ...(golden.summary as Board),
        money: {
          ...moneyBlock,
          rows: [...(moneyBlock["rows"] as Board[]), { provider: "lmstudio", amountRub: 1, currency: "RUB" }],
        },
      },
    });
    await settle();
    await rubBoard.find(".money-hero__detail").trigger("click");
    await settle();
    expect(rubBoard.find("[data-hero-detail]").text()).toContain(
      "LM Studio: 1,00\u00a0\u20bd \u00b7 the sum of recorded sessions, in rubles",
    );
    expect(wrapper.find("[data-money-recon]").text()).toBe(
      "confirmed by counters 862,48\u00a0\u20bd \u00b7 estimate: no data \u00b7 no counter: DeepSeek",
    );

    // No task is priced in the golden: the cards give way to the legacy
    // empty state, the note stays away, and the top-10 says the same thing.
    expect(wrapper.find("[data-money-kpis]").text()).toContain("No prices collected yet");
    expect(wrapper.find("[data-money-kpis]").text()).toContain(
      "the bill is unknown rather than zero",
    );
    expect(wrapper.find("[data-roles-caption]").exists()).toBe(false);
    expect(wrapper.find("[data-top-table]").exists()).toBe(false);
    expect(wrapper.text()).toContain("A task without a price is not listed, never shown as 0.");

    // The spend by project: four rows, the golden's own figures.
    expect(wrapper.find("[data-projects-count]").text()).toBe("4 project(s)");
    const cinderhold = wrapper.find("[data-projects-table]").findAll("tbody tr")[2];
    expect(cinderhold.text()).toContain("cinderhold");
    expect(cinderhold.text()).toContain("51,38");
    expect(cinderhold.text()).toContain("measured");
    // The captions of the distribution, from the payload's own arithmetic. The
    // payload's identifiers are said in the interface's words (R8.2).
    expect(wrapper.find("[data-projects-alloc]").text()).toBe(
      "PlusVibe bill 412,60\u00a0\u20bd \u00b7 window 2026-11 \u00b7 weights: by tokens",
    );
    expect(wrapper.find("[data-projects-residual]").text()).toBe(
      "The store cannot see 387,64\u00a0\u20bd of 862,48\u00a0\u20bd confirmed (Kiro credits and bills)",
    );
    expect(wrapper.find("[data-projects-unknown]").text()).toContain("3,50 in 1 session(s)");

    // The specs are a summary now, not a table (R9.1): the count, the average
    // over priced specs, and a link that is not glued to the number.
    expect(wrapper.find("[data-specs-count]").text()).toBe("6 task(s) in 1 spec(s)");
    expect(wrapper.find("[data-specs-table]").exists()).toBe(false);
    expect(wrapper.find("[data-specs-note]").text()).toContain("Price is known for 0 of 1 spec(s)");
    const link = wrapper.find('a[href="#/projects"]');
    expect(link.exists()).toBe(true);
    expect(link.text()).toBe("Projects");
    expect(wrapper.find("[data-specs-count]").text()).not.toContain("Projects");

    // The cost chart: no priced bucket in the golden window, so the legacy
    // empty sentence, and no chart at all - not an axis of zeros.
    expect(wrapper.find("[data-widget=\"money-cost\"] .empty-state--empty").text()).toBe(
      "No priced task yet: costReported is 0 everywhere, so there is nothing to plot.",
    );
    expect(costChartOf(wrapper)).toBeNull();

    // The provider caption: the golden's provider list, three lines.
    const provider = wrapper.find("[data-provider-block]").text();
    expect(provider).toContain("PlusVibe: provider 18,40 ₽");
    expect(provider).toContain("DeepSeek: attributed 0,00 ₽ \u00b7 balance 17,62 $");
    expect(provider).toContain("total: provider 18,40 ₽ + 1 without a daily figure");
  });

  it("lays the sections out in the design's order", async () => {
    const wrapper = mountMoney(golden);
    await settle();

    // Task 1's order: hero, band, spec total, chart - asserted by position in
    // the document, not by the template's text.
    const order = [
      "[data-money-hero]",
      "[data-money-kpis]",
      "[data-spec-total]",
      '[data-widget="money-cost"]',
    ];
    for (let index = 1; index < order.length; index += 1) {
      const before = wrapper.find(order[index - 1]).element;
      const after = wrapper.find(order[index]).element;
      expect(
        before.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
    }
  });

  it("draws the rest of the page while the slow money.by-project is still in flight", async () => {
    // The slow lane's block is the one left out: the distribution keeps its
    // own empty state, everything else is already on screen (requirement 7.4).
    const wrapper = mountMoney(golden, ["money.by-project"]);
    await settle();

    const section = wrapper
      .findAll("section.panel")
      .find((panel) => panel.find("h2").exists() && panel.find("h2").text() === "Spend by project");
    expect(section).toBeDefined();
    expect(section!.find(".empty-cell").text()).toBe("No sessions priced by project yet.");
    expect(section!.find("[data-projects-table]").exists()).toBe(false);
    expect(wrapper.find("[data-projects-count]").exists()).toBe(false);
    expect(wrapper.find("[data-projects-alloc]").exists()).toBe(false);

    // The rest of the page: hero, the specs summary, the chart's own sentence.
    expect(wrapper.find("[data-money-hero]").find(".money-hero__figure").text()).toContain("862,48");
    expect(wrapper.find("[data-specs-count]").exists()).toBe(true);
    expect(wrapper.find("[data-widget=\"money-cost\"] .empty-state--empty").exists()).toBe(true);
  });

  it("fills the distribution in when the money.by-project frame lands", async () => {
    const wrapper = mountMoney(golden, ["money.by-project"]);
    await settle();
    expect(wrapper.find("[data-projects-table]").exists()).toBe(false);

    // The live path: the slow block's own frame, carrying its one path.
    const summary = summaryOf(golden as Board);
    boardOf().applyBlock({
      type: "block",
      block: "money.by-project",
      revision: 41,
      at: "2026-11-20T12:05:00Z",
      data: { summary: { spendByProject: summary["spendByProject"] } },
    });
    await settle();

    expect(wrapper.find("[data-projects-count]").text()).toBe("4 project(s)");
    expect(wrapper.find("[data-projects-table]").findAll("tbody tr")).toHaveLength(4);
  });
});

describe("the acceptance negatives", () => {
  it("reads the words, never a zero, when the provider list is empty", async () => {
    const summary = golden.summary as Board;
    const spend = { ...(summary.spend as Board), providers: [] };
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

  it("renders dashes and empty states when the overview.money block is missing", async () => {
    const wrapper = mountMoney(golden, ["overview.money"]);
    await settle();

    // No exception, no NaN, no undefined: the rest of the page stays alive.
    expect(wrapper.text()).not.toContain("NaN");
    expect(wrapper.text()).not.toContain("undefined");
    // R7.5: a dash that explains itself - the missing parts are named.
    const hero = wrapper.find("[data-money-hero]");
    expect(hero.find(".money-hero__figure").text()).toBe("\u2014");
    expect(hero.text()).toContain("No data: tasks, not linked to tasks");
    // No block, no disclosure to open.
    expect(hero.find(".money-hero__detail").exists()).toBe(false);
    // A missing figure has nothing to cover: the coverage sentence would print
    // "priced 0 of 0 rows" beside a dash, which is a zero nobody measured. The
    // reason line keeps the same class for its type, so it is excluded here.
    expect(hero.find(".money-hero__cohout:not(.is-missing)").exists()).toBe(false);
    expect(wrapper.find("[data-money-kpis]").text()).toContain("No prices collected yet");
    expect(wrapper.find("[data-widget=\"money-cost\"] .empty-state--empty").exists()).toBe(true);
    expect(wrapper.find("[data-projects-table]").exists()).toBe(true);
    expect(wrapper.find("[data-specs-count]").exists()).toBe(true);
  });

  it("keeps the way to the specs table when the summary is empty, and says the payload's ids in words", async () => {
    const summary = { ...(golden.summary as Board), specs: [] };
    const wrapper = mountMoney({ ...golden, summary });
    await settle();

    // Zero rows: the empty cell, no count, and the pointer still there (task 9).
    expect(wrapper.find("[data-specs-count]").exists()).toBe(false);
    expect(wrapper.find(".money__specs .empty-cell").text()).toBe("No spec in the ledger yet.");
    expect(wrapper.find('a[href="#/projects"]').exists()).toBe(true);

    // R8.2: the identifiers the payload carries are said in the interface's words.
    expect(wrapper.find("[data-projects-residual]").text()).toContain("Kiro credits and bills");
    expect(wrapper.find("[data-projects-alloc]").text()).toContain("weights: by tokens");
  });

  it("keeps the projects table's empty cell when its block answers with an error", async () => {
    const wrapper = mountMoney(golden, ["money.by-project"]);
    await settle();
    boardOf().applyError({
      type: "error",
      block: "money.by-project",
      code: "spend_failed",
      message: "boom",
    });
    await settle();

    // The cell of the requirements' table: the notice stays, the code stands
    // beside it, and the rest of the page keeps drawing (task 8).
    const panel = wrapper.find(".money__projects");
    expect(panel.find("[data-projects-table]").exists()).toBe(false);
    expect(panel.find(".empty-cell").text()).toBe("No sessions priced by project yet.");
    expect(panel.find('[data-block-error="spend_failed"]').exists()).toBe(true);
    expect(wrapper.find("[data-money-hero]").find(".money-hero__figure").text()).toContain("862,48");
  });

  it("keeps the top-10's empty cell when its block answers with an error", async () => {
    const wrapper = mountMoney(golden, ["tasks.rows"]);
    await settle();
    boardOf().applyError({
      type: "error",
      block: "tasks.rows",
      code: "ledger_failed",
      message: "boom",
    });
    await settle();

    const panel = wrapper.find(".money__top");
    expect(panel.find("[data-top-table]").exists()).toBe(false);
    expect(panel.find(".empty-cell").text()).toBe("No prices collected yet");
    expect(panel.find('[data-block-error="ledger_failed"]').exists()).toBe(true);
  });

  it("prints the base of the unlinked share, and drops the share when the base collapses", async () => {
    const summary = golden.summary as Board;
    const wrapper = mountMoney({
      ...golden,
      summary: {
        ...summary,
        cost: { ...(summary.cost as Board), totalRub: 100 },
        overhead: { ...(summary.overhead as Board), totalRub: 25 },
      },
    });
    await settle();
    await wrapper.find(".money-hero__detail").trigger("click");
    await settle();

    // 25 of 100 + 25 is 20 % - and the sentence names that 125, because it is
    // neither the hero figure nor any other number on the page.
    expect(wrapper.find("[data-hero-detail]").text()).toContain(
      "not linked to tasks 25,00\u00a0\u20bd \u00b7 20,0% of the tasks-plus-unlinked bill (125,00\u00a0\u20bd) \u00b7 sessions 1/2",
    );
  });

  it("prints the specs task count as unknown when one spec hides its own", async () => {
    const summary = golden.summary as Board;
    const specs = (summary.specs as Board[]).map((spec, index) =>
      index === 0 ? { ...spec, tasks: null } : spec,
    );
    const wrapper = mountMoney({ ...golden, summary: { ...summary, specs } });
    await settle();

    // An unknown count is not a smaller count: the sentence prints the dash.
    expect(wrapper.find("[data-specs-count]").text()).toBe("\u2014 task(s) in 1 spec(s)");

    const known = mountMoney(golden);
    await settle();
    expect(known.find("[data-specs-count]").text()).toBe("6 task(s) in 1 spec(s)");
  });

  it("explains a dash in the hero and an error frame beside it", async () => {
    const wrapper = mountMoney(golden, ["overview.money"]);
    await settle();
    // A block that never arrived but answered with a failure: the code is
    // shown, the section keeps its own empty state.
    boardOf().applyError({
      type: "error",
      block: "overview.money",
      code: "collector_failed",
      message: "boom",
    });
    await settle();
    expect(wrapper.find("[data-money-hero] [data-block-error]").attributes("data-block-error")).toBe(
      "collector_failed",
    );
  });

  it("shows the budget error in the page flow when the spec total has no section", async () => {
    const wrapper = mountMoney(golden, ["budget.summary"]);
    await settle();
    expect(wrapper.find("[data-spec-total]").exists()).toBe(false);

    boardOf().applyError({
      type: "error",
      block: "budget.summary",
      code: "collector_failed",
      message: "boom",
    });
    await settle();

    // Still no empty frame (the section does not exist without its block), and
    // the code is not swallowed: it stands where the section would have been.
    expect(wrapper.find("[data-spec-total]").exists()).toBe(false);
    const codes = wrapper
      .findAll("[data-block-error]")
      .map((node) => node.attributes("data-block-error"));
    expect(codes).toContain("collector_failed");
  });

  it("shows the four cards of the band when the cost block prices tasks", async () => {
    const summary = {
      ...(golden.summary as Board),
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
    // R7.3: one grid of four cells, no empty one - the credits fill the fourth.
    expect(cards).toHaveLength(4);
    expect(cards[0].attributes("data-kpi")).toBe("work");
    expect(cards[0].text()).toContain("Worker time");
    expect(cards[0].text()).toContain("60,00");
    expect(cards[0].find(".kpi-sub").text()).toBe("60% \u00b7 work"); // share of the task bill
    expect(cards[1].text()).toContain("30,00");
    expect(cards[2].text()).toContain("10,00");
    expect(cards[2].find(".kpi-sub").text()).toBe("10% of the bill");

    // R7.4: the credits are their own unit, never a ruble figure.
    const credits = wrapper.find('[data-kpi="credits"]');
    expect(credits.text()).not.toContain("\u20bd");
    expect(credits.text()).toContain("2,75");
    expect(credits.find(".unit").text()).toBe("cr");
    expect(credits.find(".kpi-sub").text()).toBe(
      "Kiro credits: a separate unit, never added to rubles.",
    );

    // R7.6: no card of the band prints a bare "tasks".
    for (const card of cards) {
      expect(card.text().toLowerCase()).not.toContain("tasks");
    }

    // The caption over the cards states the coverage.
    expect(wrapper.find("[data-roles-caption]").text()).toContain("priced 3 of 3 ledger rows");
  });

  it("sums the four parts of the spec total, with the dash for an unknown one and the mark for an incomplete total", async () => {
    // The golden's one item is incomplete: the conductor was never marked.
    const wrapper = mountMoney(golden);
    await settle();
    const part = (name: string) => wrapper.find(`[data-spec-total-part="${name}"]`);
    expect(part("conductor").find(".money-spec-total__value").text()).toBe("\u2014");
    expect(part("tasks").find(".money-spec-total__label").text()).toBe("Spec tasks");
    expect(part("total").find(".money-spec-total__value").text()).toBe("\u2248 0,00\u20bd");
    expect(wrapper.find("[data-spec-total] .money-spec-total__meta").text()).toBe(
      "at least: a part is not known yet",
    );
    // R7.1: the one line that says why the total is smaller than the hero.
    expect(wrapper.find("[data-spec-total-why]").text()).toBe(
      "Smaller than the main figure: only spend tied to specs \u2014 spec tasks, the credit estimate, the conductor.",
    );

    // A complete item prints the plain total; the credit estimate is one of its
    // addends, so it is on the row in rubles - a reader can size the sum.
    const complete = (golden.summary as Board)["specBudget"] as Board;
    const item = { ...((complete["items"] as Board[])[0]), conductorRub: 2, totalRub: 6, tasksRub: 3, tasksCreditsRub: 1, totalComplete: true };
    const full = mountMoney({
      ...golden,
      summary: { ...(golden.summary as Board), specBudget: { items: [item], totals: { tasksRub: 3, tasksCreditsRub: 1, conductorRub: 2, totalRub: 6 } } },
    });
    await settle();
    expect(full.findAll("[data-spec-total-part]")).toHaveLength(4);
    expect(full.find('[data-spec-total-part="credits"]').find(".money-spec-total__label").text()).toBe(
      "Credits (estimate)",
    );
    expect(full.find('[data-spec-total-part="credits"] .money-spec-total__value').text()).toBe("1,00\u20bd");
    expect(full.find('[data-spec-total-part="total"] .money-spec-total__value').text()).toBe("6,00\u20bd");
    // The honest caption: what the total includes, without a completeness claim.
    expect(full.find('[data-spec-total-part="total"] .money-spec-total__note').text()).toBe(
      "Includes spec tasks, the credit estimate and the conductor.",
    );
    const addends = ["tasks", "credits", "conductor"].map((name) =>
      full.find(`[data-spec-total-part="${name}"] .money-spec-total__value`).text(),
    );
    expect(addends).toEqual(["3,00\u20bd", "1,00\u20bd", "2,00\u20bd"]);
    expect(mountMoney(golden, ["budget.summary"]).find("[data-spec-total]").exists()).toBe(false);
  });

  it("prints no credit addend when the payload has none, and keeps the row's claims consistent", async () => {
    // The ordinary provider-only spec: the server keeps "no Kiro work" as
    // `null` - never `0` - and adds nothing for it, while the row is complete.
    // A dash with "not measured" beside a total that calls every part known is
    // the contradiction this case forbids.
    const base = (golden.summary as Board)["specBudget"] as Board;
    const item = { ...((base["items"] as Board[])[0]), tasksRub: 20, tasksCreditsRub: null, conductorRub: 0, totalRub: 20, totalComplete: true };
    const wrapper = mountMoney({
      ...golden,
      summary: {
        ...(golden.summary as Board),
        specBudget: {
          items: [item],
          totals: { tasksRub: 20, tasksCreditsRub: null, conductorRub: 0, totalRub: 20 },
        },
      },
    });
    await settle();

    // Three parts: the missing addend is not printed at all - no dash, no "not
    // measured", and no "≈" on a total whose every printed part is known.
    const panel = wrapper.find("[data-spec-total]");
    expect(wrapper.find('[data-spec-total-part="credits"]').exists()).toBe(false);
    expect(wrapper.findAll("[data-spec-total-part]")).toHaveLength(3);
    expect(panel.find('[data-spec-total-part="total"] .money-spec-total__value').text()).toBe("20,00\u20bd");
    expect(panel.find(".money-spec-total__meta").text()).toBe("every part of the total is known");
    expect(panel.find('[data-spec-total-part="total"] .money-spec-total__note').text()).toBe(
      "Includes spec tasks and the conductor.",
    );
    expect(panel.text()).not.toContain("Credits");
    expect(panel.text()).not.toContain("\u2248");

    // The same numbers with the payload's flag down: a running or partially
    // measured conductor keeps a figure while the sum is still a lower bound, so
    // the row keeps its `≈` and the caption says a part is not known. Printed
    // numbers alone are not a complete total.
    const running = mountMoney({
      ...golden,
      summary: {
        ...(golden.summary as Board),
        specBudget: {
          items: [{ ...item, totalComplete: false }],
          totals: { tasksRub: 20, tasksCreditsRub: null, conductorRub: 0, totalRub: 20 },
        },
      },
    });
    await settle();
    expect(
      running.find('[data-spec-total-part="total"] .money-spec-total__value').text(),
    ).toBe("\u2248 20,00\u20bd");
    expect(running.find("[data-spec-total] .money-spec-total__meta").text()).toBe(
      "at least: a part is not known yet",
    );
  });

  it("names the two task figures differently, so the page never prints one bare «tasks»", async () => {
    const summary = {
      ...(golden.summary as Board),
      cost: {
        pricedTasks: 3,
        tasksWithCostField: 3,
        unpricedTasks: 0,
        totalRub: 3432.59,
        workRub: 2064.99,
        gateRoutineRub: 533.47,
        gateDeepRub: 834.13,
        deepSharePct: 24,
      },
    };
    const wrapper = mountMoney({ ...golden, summary });
    await settle();

    // The hero's part is «tasks» (money.heroPartTasks), the spec total's is
    // «Spec tasks» (money.specTasks) - two numbers, two names (R7.6).
    expect(wrapper.find("[data-money-hero]").text()).toContain("tasks 3\u00a0432,59");
    expect(wrapper.find('[data-spec-total-part="tasks"]').text()).toContain("Spec tasks");
    expect(wrapper.find('[data-spec-total-part="tasks"]').text()).toContain("0,00");
  });

  it("says the chart is unavailable, with the error code, when its block fails", async () => {
    const wrapper = mountMoney(golden);
    await settle();
    boardOf().applyError({
      type: "error",
      block: "overview.trend",
      code: "collector_failed",
      message: "boom",
    });
    await settle();

    const cost = wrapper.find('[data-widget="money-cost"]');
    expect(cost.find(".empty-state--unavailable").text()).toBe(
      "Data unavailable: the source did not answer.",
    );
    expect(cost.find("[data-block-error]").attributes("data-block-error")).toBe("collector_failed");
    expect(costChartOf(wrapper)).toBeNull();
  });
});

describe("the informer rule over the store", () => {
  /** A board whose day buckets carry priced work, so a chart exists. */
  function pricedBoard(): Board {
    const summary = golden.summary as Board;
    const day = (date: string, cost: number, gate: number): Board => ({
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
        // One unlinked day, so the stack has its third part and the chart
        // legend prints the catalogue's name for it.
        overhead: {
          ...(summary.overhead as Board),
          perDay: [{ at: "2026-11-10", sessionRub: 2, residualRub: 0 }],
        },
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

  it("re-feeds the same instance exactly once when a block frame moves summary.cost", async () => {
    const wrapper = mountMoney(pricedBoard());
    await settle();

    const before = costChartOf(wrapper);
    expect(before).not.toBeNull();
    const setOption = vi.spyOn(before!, "setOption");
    // The daily buckets are on screen, in stack order - the legacy legend names.
    // The third part is the unlinked overhead, and its name is the interface's
    // word for it in both catalogues (the English one used to say "overhead").
    const series = (before!.getOption() as unknown as { series: Array<Record<string, unknown>> })
      .series;
    expect(series.map((entry) => entry.name)).toEqual([
      "work",
      "gates",
      "not linked to tasks",
      "\u20bd per merged task",
    ]);
    // A stack's outermost segment carries its radius as `{ value, itemStyle }`;
    // the reading rule is about the number, so the decoration is dropped here.
    const values = (series[0].data as Array<number | { value: number }>).map((item) =>
      typeof item === "number" ? item : item.value,
    );
    expect(values).toEqual([10, 5]);

    // The patch the acceptance names, as the socket delivers it: one
    // `overview.money` frame carrying the moved cost block.
    const summary = summaryOf(pricedBoard());
    boardOf().applyBlock({
      type: "block",
      block: "overview.money",
      revision: 42,
      at: "2026-11-20T12:05:00Z",
      data: { summary: { cost: { ...(summary.cost as Board), totalRub: 42 } } },
    });
    await settle();

    // Same instance, one feed - and the page itself moved with the frame.
    expect(costChartOf(wrapper)).toBe(before!);
    expect(setOption).toHaveBeenCalledTimes(1);
    expect(setOption).toHaveBeenLastCalledWith(expect.anything(), {
      notMerge: false,
      replaceMerge: ["series"],
    });
    expect(wrapper.find("[data-money-hero]").text()).toContain("tasks 42,00\u00a0\u20bd");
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
    expect(series.map((entry) => entry.name)).toEqual(["work", "gates", "not linked to tasks"]);
    expect(series[0].data).toEqual([13]);
  });
});

describe("the quiet state", () => {
  it("has a pending sentence before its first block, and nothing else", () => {
    const wrapper = mountMoney(null);
    expect(wrapper.find("[data-money-pending]").text()).toBe("Reading the board\u2026");
    expect(wrapper.find("[data-money-hero]").exists()).toBe(false);
  });
});

describe("the project counters inside a sentence group through the shared formatter", () => {
  /** The golden's `spendByProject`, with its rows replaced by `count` copies. */
  function projectBoard(count: number, unpriced: number): Board {
    const summary = summaryOf(golden);
    const spend = (summary["spendByProject"] ?? {}) as Board;
    const rows = Array.from({ length: count }, (_, index) => ({
      project: `project-${index}`,
      kind: "measured",
      sessions: 2,
      unpricedSessions: unpriced,
      rub: 1,
      tokens: 1000,
      parts: { RUB: 1 },
    }));
    return { ...golden, summary: { ...summary, spendByProject: { ...spend, rows } } };
  }

  it("prints a four-digit project count as `1 234` and the unpriced title grouped", async () => {
    const wrapper = mountMoney(projectBoard(1234, 1234));
    await settle();

    // The count arrives at `t("money.projCount")` as the formatter's string, so
    // the caption reads `1 234 project(s)`, never `1234 project(s)`.
    expect(wrapper.find("[data-projects-count]").text()).toBe("1\u00a0234 project(s)");
    // The sessions cell's title is the same sentence form: the count is grouped
    // before it is substituted.
    const title = wrapper
      .find("[data-projects-table]")
      .findAll("tbody tr")[0]
      .find("td.num")
      .attributes("title");
    expect(title).toBe("1\u00a0234 session(s) without a price");
  });
});
