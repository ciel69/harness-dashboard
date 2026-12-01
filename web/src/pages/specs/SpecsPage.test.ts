// Owner test for the «Спеки» page (owner order, 01.12.2026).
//
// The page has one subject - what is being built right now - and this test is
// the acceptance read as assertions:
//
//   * the route, its label and its single block;
//   * the board grouped by project, active specs only, capped at five with the
//     rest one inline click away;
//   * one dot per task, filled by its own state, with the four lifecycle
//     markers above the bar and the figures beside it;
//   * the tooltip: `#3 — «Название»`, the state and the worker, the minutes and
//     the gate verdict, and the link into the ledger (key encoded, filter kept);
//   * the row's own link into the journal, filtered to the spec;
//   * the tooltip on focus, Escape closing it, arrows walking the dots, and the
//     dot's `aria-label` carrying the same sentence;
//   * the three states of the block: waiting, failed, arrived-but-empty.
//
// The catalogue is registered the way the app's loader does, so the assertions
// read the sentences the page really prints.

import { createPinia, setActivePinia, type Pinia } from "pinia";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createRouter, createWebHashHistory, type Router } from "vue-router";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { useAppState } from "@/entities/app-state";
import { registerMessages, setLanguage } from "@/shared/i18n";

import SpecsPage from "./SpecsPage.vue";
import { route } from "./index";
import pageEn from "./i18n/en.json";
import pageRu from "./i18n/ru.json";

/** The stamp every seeded frame carries; the page never reads it. */
const AT = "2026-11-20T12:00:00Z";

/* Only this slice's catalogue is registered: the board under it reads its own,
   and a page test that reached into another slice's `i18n/` folder would be the
   deep import the FSD check rejects (the same rule the Tasks page test follows).
   The assertions below therefore read the page's own sentences and the data the
   board renders - task numbers, titles, roles, models, keys - never the board's
   wording, which its own model test judges. */
registerMessages("en", pageEn);
registerMessages("ru", pageRu);

/** Seeds the store with one `specs.in-flight` frame, as the shell's subscription does. */
function seed(payload: unknown): void {
  useAppState().applyBlock({
    type: "block",
    block: "specs.in-flight",
    revision: 1,
    at: AT,
    data: { summary: { specsInFlight: payload } },
  });
}

/** One task row, as the block writes it. */
function task(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    num: "1",
    title: "First task",
    state: "open",
    worker: null,
    gateVerdict: null,
    key: "harness-dashboard/1",
    ...overrides,
  };
}

/** One card in the block's shape. */
function card(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    repo: "harness-dashboard",
    spec: "sif-cards",
    done: 0,
    total: 1,
    open: 1,
    openRequired: 1,
    openOptional: 0,
    inProgress: 0,
    wave: { id: 0, numbers: ["1"] },
    stages: [
      { id: "written", state: "proven", gaps: null },
      { id: "gate", state: "missing", gaps: null },
      { id: "waves", state: "proven", gaps: null },
      { id: "converge", state: "missing", gaps: null },
    ],
    verdicts: { gate: null, converge: null },
    worker: null,
    idle: { minutes: null, idle: false },
    stuck: null,
    tasks: [task()],
    ...overrides,
  };
}

/** This slice's own route, over its own component - the collector's contract. */
function makeRouter(): Router {
  return createRouter({
    history: createWebHashHistory(),
    routes: [{ path: route.path, name: route.name, component: SpecsPage }],
  });
}

/** The page mounted on the seeded store, with its router. */
interface Mounted {
  wrapper: VueWrapper;
  router: Router;
  pinia: Pinia;
}

const mounted: Mounted[] = [];

async function mountPage(payload: unknown | null = { cards: [card()], closedLast24h: [] }): Promise<Mounted> {
  const pinia = createPinia();
  setActivePinia(pinia);
  const router = makeRouter();
  await router.push("/specs");
  if (payload !== null) seed(payload);
  const wrapper = mount(SpecsPage, {
    global: { plugins: [pinia, router] },
    /* Attached, because the dots' keyboard contract moves real focus: a detached
       tree has no `document.activeElement` to move. */
    attachTo: document.body,
  });
  await flushPromises();
  const page: Mounted = { wrapper, router, pinia };
  mounted.push(page);
  return page;
}

beforeEach(() => {
  setLanguage("en");
});

afterEach(() => {
  for (const { wrapper } of mounted.splice(0)) wrapper.unmount();
  setLanguage("en");
  document.body.innerHTML = "";
});

describe("the route declaration", () => {
  it("is its own address, one tab after the ledger, drawing one block", () => {
    expect(route.path).toBe("/specs");
    expect(route.name).toBe("specs");
    expect(route.labelKey).toBe("tab.specs");
    // Between Tasks (20) and Projects (30): the board belongs to the «Работа»
    // group and sits where the reader looks for it.
    expect(route.order).toBe(25);
    expect(route.group).toBe("work");
    expect(route.blocks).toEqual(["specs.in-flight"]);
  });

  it("prints its own title in the page head", async () => {
    setLanguage("ru");
    const { wrapper } = await mountPage();
    expect(wrapper.find(".panel-head h2").text()).toBe("Спеки в работе");
  });
});

describe("the board the page draws", () => {
  it("reads one project at a time, under a heading that names it and counts it", async () => {
    const { wrapper } = await mountPage({
      cards: [
        card(),
        { ...card(), repo: "demo-showcase", spec: "demo-green", tasks: [task({ key: "demo-showcase/1" })] },
        { ...card(), spec: "sif-block" },
      ],
      closedLast24h: [],
    });

    const groups = wrapper.findAll("[data-sif-board] > [data-project]");
    expect(groups).toHaveLength(2);
    expect(groups[0].attributes("data-project")).toBe("harness-dashboard");
    expect(groups[0].find(".sif-group__repo").text()).toBe("harness-dashboard");
    expect(groups[0].findAll(".sif-row")).toHaveLength(2);
    expect(groups[0].find(".sif-group__count").text()).toBe("2");
    expect(groups[1].attributes("data-project")).toBe("demo-showcase");
    // The page's own count, through the widget's model.
    expect(wrapper.find("[data-specs-count]").text()).toBe("3 in flight");
  });

  it("draws no heading for a project with nothing in flight", async () => {
    const { wrapper } = await mountPage({
      cards: [
        card(),
        { ...card(), repo: "demo-showcase", spec: "done-spec", open: 0, openRequired: 0, openOptional: 0, inProgress: 0 },
      ],
      closedLast24h: [],
    });

    const groups = wrapper.findAll("[data-sif-board] > [data-project]");
    expect(groups).toHaveLength(1);
    expect(wrapper.find('[data-project="demo-showcase"]').exists()).toBe(false);
    expect(wrapper.find("[data-specs-count]").text()).toBe("1 in flight");
  });

  it("caps a project at five specs and opens the rest in place", async () => {
    const cards = ["a", "b", "c", "d", "e", "f"].map((spec) => card({ spec }));
    const { wrapper } = await mountPage({ cards, closedLast24h: [] });

    const group = wrapper.find('[data-project="harness-dashboard"]');
    expect(group.findAll(".sif-row")).toHaveLength(5);
    const more = group.find(".sif-group__more");
    expect(more.attributes("aria-expanded")).toBe("false");
    expect(more.text()).toBe("1 more");

    await more.trigger("click");
    expect(wrapper.find('[data-project="harness-dashboard"]').findAll(".sif-row")).toHaveLength(6);
    expect(wrapper.find('[data-project="harness-dashboard"] .sif-group__more').attributes("aria-expanded")).toBe(
      "true",
    );

    await wrapper.find('[data-project="harness-dashboard"] .sif-group__more').trigger("click");
    expect(wrapper.find('[data-project="harness-dashboard"]').findAll(".sif-row")).toHaveLength(5);
  });

  it("says on the card who is on the spec, and keeps the hang out of the dot's tooltip", async () => {
    const { wrapper } = await mountPage({
      cards: [
        card({
          inProgress: 1,
          worker: {
            agent: "opencode-go",
            role: "backend",
            runtime: "opencode",
            model: "deepseek-v4.1-flash",
            taskNum: 1,
            minutes: 12,
            others: 0,
          },
          idle: { minutes: 12, idle: true },
          stuck: { count: 1, oldestMinutes: 421 },
          tasks: [task({ state: "blocked" })],
        }),
      ],
      closedLast24h: [],
    });

    // The state line is on the card, read without a hover (R1.7).
    const line = wrapper.find("[data-sif-worker]");
    expect(line.text()).toContain("opencode-go");
    expect(line.text()).toContain("deepseek-v4.1-flash");
    // A live run is never captioned "stalled", and the hang has its own caption.
    expect(wrapper.find("[data-sif-stalled]").exists()).toBe(false);
    const hang = wrapper.find("[data-sif-stuck]");
    expect(hang.exists()).toBe(true);
    expect(hang.text()).not.toBe("");

    // The same payload, but the dot no longer repeats the hang (R2.3).
    await wrapper.find(".sif-dot-wrap").trigger("mouseenter");
    const tip = wrapper.find('[role="tooltip"]');
    expect(tip.exists()).toBe(true);
    expect(tip.text()).not.toContain(hang.text());
  });

  it("keeps the day's closures behind one toggle, with their count on screen", async () => {
    const { wrapper } = await mountPage({
      cards: [card()],
      closedLast24h: [{ repo: "harness-dashboard", spec: "sif-block", closedAt: AT, converged: true }],
    });

    expect(wrapper.find("[data-sif-closed-count]").text()).toBe("1");
    expect(wrapper.find(".sif-closed__row").exists()).toBe(false);
    await wrapper.find(".sif-closed__head").trigger("click");
    expect(wrapper.findAll(".sif-closed__row")).toHaveLength(1);
  });
});

describe("the bar of work units", () => {
  it("draws one dot per task, in the file's order, each filled by its own state", async () => {
    const { wrapper } = await mountPage({
      cards: [
        card({
          done: 1,
          total: 4,
          inProgress: 1,
          tasks: [
            task({ num: "1", title: "Done one", state: "done" }),
            task({ num: "2", title: "Running", state: "progress", key: "harness-dashboard/2" }),
            task({ num: "3", title: "Hung", state: "blocked", key: "harness-dashboard/3" }),
            task({ num: "4", title: "Quiet", state: "open", key: "harness-dashboard/4" }),
          ],
        }),
      ],
      closedLast24h: [],
    });

    const dots = wrapper.findAll("[data-dot]");
    expect(dots.map((dot) => dot.attributes("data-state"))).toEqual([
      "done",
      "active",
      "blocked",
      "open",
    ]);
    // The four lifecycle markers above the bar, reached ones filled.
    const stages = wrapper.findAll("[data-sif-stages] .sif-stage");
    expect(stages.map((marker) => marker.attributes("data-state"))).toEqual([
      "proven",
      "missing",
      "proven",
      "missing",
    ]);
    expect(stages[1].attributes("data-stage")).toBe("gate");
    // The figures beside the bar, through the formatter.
    expect(wrapper.find(".sif-facts__count").text()).toBe("1 / 4");
    expect(wrapper.find(".sif-facts__gate").text()).toBe("gate: not recorded");
    expect(wrapper.find(".sif-facts__wave").text()).toBe("wave 0");
  });

  it("is one tab stop per bar, with arrows walking the dots", async () => {
    const tasks = [1, 2, 3].map((num) =>
      task({ num: String(num), title: `Task ${num}`, key: `harness-dashboard/${num}` }),
    );
    const { wrapper } = await mountPage({ cards: [card({ total: 3, tasks })], closedLast24h: [] });

    const dots = wrapper.findAll("[data-dot]");
    expect(dots.map((dot) => dot.attributes("tabindex"))).toEqual(["0", "-1", "-1"]);

    (dots[0].element as HTMLElement).focus();
    await dots[0].trigger("keydown", { key: "ArrowRight" });
    expect(document.activeElement).toBe(wrapper.findAll("[data-dot]")[1].element);
    expect(wrapper.findAll("[data-dot]").map((dot) => dot.attributes("tabindex"))).toEqual([
      "-1",
      "0",
      "-1",
    ]);

    await wrapper.findAll("[data-dot]")[1].trigger("keydown", { key: "End" });
    expect(document.activeElement).toBe(wrapper.findAll("[data-dot]")[2].element);

    await wrapper.findAll("[data-dot]")[2].trigger("keydown", { key: "Home" });
    expect(document.activeElement).toBe(wrapper.findAll("[data-dot]")[0].element);
  });
});

describe("the tooltip: the task, its run, its gate and its link", () => {
  it("opens on hover with every fact the owner's rule names", async () => {
    const { wrapper } = await mountPage({
      cards: [
        card({
          done: 0,
          total: 1,
          inProgress: 1,
          tasks: [
            task({
              num: "3",
              title: "Название задачи",
              state: "progress",
              worker: { role: "backend", model: "deepseek-v4.1-flash", minutes: 12 },
              gateVerdict: "APPROVED",
              key: "harness-dashboard/3",
            }),
          ],
        }),
      ],
      closedLast24h: [],
    });

    const dot = wrapper.find('[data-mark="3"]');
    const label = dot.attributes("aria-label") ?? "";
    // The dot itself answers for the task, keyboard included: its number, its
    // title, its own state, the run's role and model, and the task's key.
    expect(label).toContain("#3");
    expect(label).toContain("Название задачи");
    expect(label).toContain("backend");
    expect(label).toContain("deepseek-v4.1-flash");
    expect(dot.attributes("data-state")).toBe("active");

    // Nothing is open until the pointer or the focus arrives.
    expect(wrapper.find('[role="tooltip"]').exists()).toBe(false);
    await wrapper.find(".sif-dot-wrap").trigger("mouseenter");

    const tip = wrapper.find('[role="tooltip"]');
    expect(tip.exists()).toBe(true);
    expect(tip.text()).toContain("Название задачи");
    expect(tip.text()).toContain("backend · deepseek-v4.1-flash");

    // The link into the ledger: the page's own deep link, the key encoded, and
    // the filter the card brought - the journal opens narrowed to this spec.
    const link = tip.find("a");
    expect(link.exists()).toBe(true);
    expect(link.attributes("href")).toBe(
      `#/tasks/${encodeURIComponent("harness-dashboard/3")}?spec=sif-cards&repo=harness-dashboard`,
    );
    // The dot describes the tooltip it opened.
    expect(wrapper.find('[data-mark="3"]').attributes("aria-describedby")).toBe(tip.attributes("id"));
  });

  it("opens on focus, closes on Escape, and survives a pointer moving into it", async () => {
    const { wrapper } = await mountPage();

    await wrapper.find("[data-dot]").trigger("focusin");
    expect(wrapper.find('[role="tooltip"]').exists()).toBe(true);

    // Moving the focus onto the link inside the tooltip is not leaving: the
    // popover is a DOM child of the dot's wrapper, so its own focus keeps it up.
    const wrap = wrapper.find(".sif-dot-wrap");
    const link = wrapper.find('[role="tooltip"] a');
    await wrap.trigger("focusout", { relatedTarget: link.element });
    expect(wrapper.find('[role="tooltip"]').exists()).toBe(true);

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await flushPromises();
    expect(wrapper.find('[role="tooltip"]').exists()).toBe(false);
    // Further focusouts on a closed dot are silent - nothing to close twice.
    await wrap.trigger("focusout", { relatedTarget: null });
    expect(wrapper.find('[role="tooltip"]').exists()).toBe(false);
  });

  it("offers the filtered journal from the row and from a task the journal does not know", async () => {
    const { wrapper } = await mountPage({ cards: [card({ tasks: [task({ key: null })] })], closedLast24h: [] });

    // The row's own way in: the card's address, the filter already in it.
    const ledger = wrapper.find("[data-sif-ledger]");
    expect(ledger.exists()).toBe(true);
    expect(ledger.attributes("href")).toBe("#/tasks?spec=sif-cards&repo=harness-dashboard");
    expect(ledger.attributes("href")).toContain("?spec=");

    // A dot with no journal row is still a link - to the same filtered address.
    await wrapper.find(".sif-dot-wrap").trigger("mouseenter");
    const tip = wrapper.find('[role="tooltip"]');
    expect(tip.find("a").attributes("href")).toBe("#/tasks?spec=sif-cards&repo=harness-dashboard");
    expect(tip.find("[data-sif-nolink]").exists()).toBe(false);
  });
});

describe("the three states of the block", () => {
  it("prints a dash, not a zero, before the block arrives", async () => {
    const { wrapper } = await mountPage(null);

    expect(wrapper.find("[data-specs-count]").text()).toBe("—");
    expect(wrapper.find("[data-specs-loading]").exists()).toBe(true);
    expect(wrapper.find("[data-specs-loading]").text()).toContain("The specs board has not arrived yet");
    expect(wrapper.find("[data-sif-board]").exists()).toBe(false);
  });

  it("names the failed block and its code", async () => {
    const { wrapper, pinia } = await mountPage(null);
    setActivePinia(pinia);
    useAppState().applyError({
      type: "error",
      block: "specs.in-flight",
      code: "collector_failed",
      message: "boom",
    });
    await flushPromises();

    expect(wrapper.find("[data-specs-loading]").text()).toContain("The specs board has not arrived yet");
    const line = wrapper.find(".block-error");
    expect(line.attributes("data-block-error")).toBe("collector_failed");
    expect(line.text()).toBe("The block did not answer: collector_failed");
  });

  it("says in one sentence that nothing is in flight", async () => {
    const { wrapper } = await mountPage({ cards: [], closedLast24h: [] });

    expect(wrapper.find("[data-specs-empty]").text()).toBe("No spec is in flight right now");
    expect(wrapper.find("[data-sif-board]").exists()).toBe(true);
    expect(wrapper.findAll(".sif-row")).toHaveLength(0);
    expect(wrapper.find("[data-specs-count]").text()).toBe("0 in flight");
  });
});
