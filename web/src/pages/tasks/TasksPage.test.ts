// Owner test for frontend-vue item 21's page half, on the live path
// (live-dashboard task 11): the ledger table reads the `tasks.rows` block the
// shell subscribes for this route. One `it` per sentence of the item's
// acceptance:
//
//   * the route declares the one block the page draws from;
//   * six rows on the golden board, with the legacy numbers formatted the
//     legacy way - and a ledger that arrived recursively frozen renders the
//     same six rows while its own rows gain no keys (the Requirement 4.6
//     negative: derived fields are computed, never written back);
//   * the column set is the legacy one: six columns compact, twenty-three
//     full, and the density switch moves between them;
//   * a filter that matches nothing leaves one empty-state row;
//   * a header click sorts, missing values last;
//   * a row click selects, the URL carries the key, Escape closes - and the
//     deep link `#/tasks/<key>` opens the panel cold;
//   * the selected row's panel carries the Tempo trace link with the
//     predicate and the key - and no Grafana base means no link, with the
//     panel working (the acceptance's negative);
//   * without the block at all the page keeps its existing blank state.
//
// The ledger is fed the way the shell feeds it: one `tasks.rows` block frame
// through `applyBlock`, never a snapshot request. The Grafana base comes
// through a doubled `otelConfig` - that is the OTel path, not the board - and
// no real network is touched. The router is built from this slice's own route
// declaration, so the test judges exactly the contract the collector sees.

import fs from "node:fs";
import path from "node:path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { nextTick } from "vue";
import { createRouter, createWebHashHistory, type Router } from "vue-router";

import { useAppState, type StatePayload } from "@/entities/app-state";
import { resetGrafanaBase } from "@/entities/grafana-link";
import { otelConfig } from "@/shared/api";
import { registerMessages, setLanguage } from "@/shared/i18n";

import goldenRaw from "@golden/state.json?raw";

import TasksPage from "./TasksPage.vue";
import { route } from "./index";
import pageEn from "./i18n/en.json";
import pageRu from "./i18n/ru.json";

vi.mock("@/shared/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/api")>()),
  otelConfig: vi.fn(),
}));

/** The golden board, parsed once; a frozen copy is made per negative test. */
const golden = JSON.parse(goldenRaw) as StatePayload;

/** The stamp every seeded frame carries; the page never reads it. */
const AT = "2026-11-20T12:00:00Z";

/**
 * This slice's catalogue, registered the way the app's single loader does.
 *
 * The panel widget mounted underneath reads its *own* catalogue, which this
 * page's test deliberately does not register: a slice's owner test judges its
 * sentences, the loader judges the union, and a page test that reached into
 * another slice's `i18n/` folder would be a deep import the FSD check rejects.
 * The panel's labels fall back to their keys here, and nothing this file
 * asserts reads them.
 */
registerMessages("en", pageEn);
registerMessages("ru", pageRu);

/** Seeds the store with one `tasks.rows` frame, as the shell's subscription does. */
function seedRows(ledger: unknown): void {
  useAppState().applyBlock({
    type: "block",
    block: "tasks.rows",
    revision: 1,
    at: AT,
    data: { ledger },
  });
}

/** Seeds the specs board the same way: its own frame, its own block id. */
function seedSpecs(payload: unknown): void {
  useAppState().applyBlock({
    type: "block",
    block: "specs.in-flight",
    revision: 1,
    at: AT,
    data: { summary: { specsInFlight: payload } },
  });
}

/** A ledger with two repositories and two specs: the filter has room to act. */
function twoReposLedger(): Record<string, unknown>[] {
  const source = golden["ledger"] as Record<string, unknown>[];
  const [first, second, third, fourth, fifth, sixth] = source;
  return [
    { ...first, repo: "demo-showcase", spec: ".opencode/specs/demo-green/tasks.md" },
    { ...second, repo: "demo-showcase", spec: ".opencode/specs/demo-green/tasks.md" },
    { ...third, repo: "demo-showcase", spec: ".opencode/specs/demo-green/tasks.md" },
    { ...fourth, repo: "demo-showcase", spec: ".opencode/specs/sif-cards/tasks.md" },
    { ...fifth, repo: "harness-dashboard", spec: ".opencode/specs/sif-cards/tasks.md" },
    { ...sixth, repo: "harness-dashboard", spec: ".opencode/specs/sif-cards/tasks.md" },
  ];
}

/** One card in the block's own shape, for the spec the click selects. */
const CARD = {
  repo: "harness-dashboard",
  spec: "sif-cards",
  mode: "stabilize",
  done: 0,
  total: 1,
  wave: { id: 0, numbers: ["1"] },
  stages: [
    { id: "written", state: "proven", gaps: null },
    { id: "gate", state: "missing", gaps: null },
    { id: "waves", state: "proven", gaps: null },
    { id: "converge", state: "missing", gaps: null },
  ],
  verdicts: { gate: null, converge: null },
  worker: null,
  stuck: null,
  idle: { minutes: 41, idle: true },
  lastEventAt: "2026-11-30T09:12:00Z",
};

/** Freezes a board all the way down, the way a guarded transport could. */
function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === "object") {
    for (const key of Object.keys(value as Record<string, unknown>)) {
      deepFreeze((value as Record<string, unknown>)[key]);
    }
    Object.freeze(value);
  }
  return value;
}

/** This slice's own route, over its own component - the collector's contract. */
function makeRouter(): Router {
  return createRouter({
    history: createWebHashHistory(),
    routes: [{ path: route.path, name: route.name, component: TasksPage }],
  });
}

/** The page mounted on the seeded store, and the pieces its assertions read. */
interface Mounted {
  wrapper: VueWrapper;
  router: Router;
  pinia: Pinia;
}

/**
 * Mounts the page at the address the caller names, after seeding the ledger
 * block. `null` seeds no block at all - the "frame has not arrived" case.
 */
async function mountPage(initial = "/tasks", ledger: unknown | null = golden["ledger"]): Promise<Mounted> {
  const pinia = createPinia();
  setActivePinia(pinia);
  const router = makeRouter();
  await router.push(initial);
  if (ledger !== null) seedRows(ledger);
  const wrapper = mount(TasksPage, {
    global: {
      plugins: [pinia, router],
      // The detail overlay teleports to `body` in the app; here it renders in
      // place, so the assertions below keep addressing it through the wrapper.
      stubs: { teleport: true },
    },
  });
  await flushPromises();
  await nextTick();
  const page: Mounted = { wrapper, router, pinia };
  mounted.push(page);
  return page;
}

/** Opens the folded filters: the search is on screen, the other seven are not. */
async function openFilters(wrapper: VueWrapper): Promise<void> {
  if (wrapper.find(".filters-more").exists()) return;
  await wrapper.find(".filters-toggle").trigger("click");
  await nextTick();
}

/** The Grafana base is absent for every test that does not name one. */
function noGrafana(): void {
  vi.mocked(otelConfig).mockRejectedValue(new Error("no grafana"));
}

const mounted: Mounted[] = [];

beforeEach(() => {
  resetGrafanaBase();
  window.localStorage.removeItem("harness.density");
});

afterEach(() => {
  for (const { wrapper } of mounted.splice(0)) wrapper.unmount();
  setLanguage("en");
  vi.mocked(otelConfig).mockReset();
  resetGrafanaBase();
  document.body.innerHTML = "";
  window.location.hash = "";
  // The band reads the window's own scroll; a test that moved it puts it back.
  Object.defineProperty(window, "scrollY", { value: 0, configurable: true });
});

describe("the route declaration", () => {
  it("owns the legacy address and declares the blocks it draws from", () => {
    // The collector's contract: the deep link is `#/tasks/<key>` with the key
    // optional, and the tab drops the param to address `/tasks`.
    expect(route.path).toBe("/tasks/:key?");
    expect(route.name).toBe("tasks");
    expect(route.labelKey).toBe("tab.tasks");
    // Tasks sat second in the legacy strip, between overview and money; the
    // ten-point scale leaves every later page a slot of its own.
    expect(route.order).toBe(20);
    // The live contract (requirement 5.9): the shell subscribes these blocks and
    // the page reads the ledger and the specs board from them - no snapshot read.
    expect(route.blocks).toEqual(["tasks.rows", "specs.in-flight"]);
  });
});

describe("the specs board above the ledger", () => {
  it("stands above the table without moving it", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());
    seedSpecs({ cards: [CARD], closedLast24h: [] });
    await nextTick();

    const board = wrapper.find('[data-widget="specs-in-flight"]');
    const table = wrapper.find("table");
    expect(board.exists()).toBe(true);
    expect(table.exists()).toBe(true);
    // The board precedes the table in the document: "above", not "instead of".
    expect(
      board.element.compareDocumentPosition(table.element) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    // The table is still the ledger's: six rows, its own filters and panel.
    expect(wrapper.findAll("tbody tr")).toHaveLength(6);
    expect(wrapper.find("[data-tasks-filters]").exists()).toBe(true);
    expect(board.text()).toContain("1 in flight");
  });

  it("filters the existing table by the card's spec and repository after a click", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());
    seedSpecs({ cards: [CARD], closedLast24h: [] });
    await nextTick();
    await openFilters(wrapper);

    const card = wrapper.find('[data-widget="specs-in-flight"] .sif-card');
    expect(card.exists()).toBe(true);
    await card.trigger("click");
    await flushPromises();
    await nextTick();

    // The spec and the repository, through the page's own filter object: the
    // card's values are the ones the table filters by (`specName`, `repo`).
    expect((wrapper.find("#f-spec").element as HTMLSelectElement).value).toBe("sif-cards");
    expect((wrapper.find("#f-repo").element as HTMLSelectElement).value).toBe("harness-dashboard");

    const kept = wrapper.findAll("tbody tr").map((row) => row.attributes("data-key"));
    expect(kept).toHaveLength(2);
    // The one `sif-cards` row in the other repository is not part of this card.
    expect(kept).not.toContain("demo-showcase/1.3");
    expect(wrapper.find(".head-right .muted").text()).toContain("2 of 6 rows");
  });

  it("draws nothing when its own block has not arrived", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());

    // The ledger arrived, the specs board did not: the page keeps its table and
    // grows no empty frame above it (design.md, error handling).
    expect(wrapper.find("table").exists()).toBe(true);
    expect(wrapper.find('[data-widget="specs-in-flight"]').exists()).toBe(false);
  });

  it("folds its plates away and keeps the count that answers for them", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());
    seedSpecs({ cards: [CARD], closedLast24h: [] });
    await nextTick();

    expect(wrapper.findAll(".sif-card")).toHaveLength(1);
    await wrapper.find(".sif__toggle").trigger("click");
    await nextTick();
    // Folded: no plate, and the head still says how much is in flight.
    expect(wrapper.findAll(".sif-card")).toHaveLength(0);
    expect(wrapper.find("[data-sif-count]").text()).toBe("1 in flight");

    await wrapper.find(".sif__toggle").trigger("click");
    await nextTick();
    expect(wrapper.findAll(".sif-card")).toHaveLength(1);
  });

  it("reads the board one project at a time, under a heading that names it", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());
    seedSpecs({
      cards: [
        CARD,
        { ...CARD, repo: "demo-showcase", spec: "demo-green" },
        { ...CARD, spec: "sif-block" },
      ],
      closedLast24h: [],
    });
    await nextTick();

    // Two repositories, two headings, never one flat run of three plates.
    const groups = wrapper.findAll("[data-sif-board] > [data-project]");
    expect(groups).toHaveLength(2);
    expect(groups[0].attributes("data-project")).toBe("harness-dashboard");
    expect(groups[0].find(".sif-group__repo").text()).toBe("harness-dashboard");
    expect(groups[0].findAll(".sif-card")).toHaveLength(2);
    expect(groups[1].attributes("data-project")).toBe("demo-showcase");
    expect(groups[1].findAll(".sif-card")).toHaveLength(1);
    // The heading carries the project's own count, formatted.
    expect(groups[0].find(".sif-group__count").text()).toBe("2");
  });

  it("draws one mark per task, with the stages riding the same bar", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());
    seedSpecs({
      cards: [{ ...CARD, done: 1, total: 4, inProgress: 1, stuck: { count: 1, oldestMinutes: 9 } }],
      closedLast24h: [],
    });
    await nextTick();

    // One mark per task, coloured by that task's own state (owner rule,
    // 01.12.2026): done, in progress, blocked, then not started.
    const marks = wrapper.findAll('[data-widget="specs-in-flight"] .sif-bar__mark');
    expect(marks.map((mark) => mark.attributes("data-state"))).toEqual([
      "done",
      "active",
      "blocked",
      "open",
    ]);
    // Every mark is focusable and carries its own detail: no fetch, no tooltip
    // layer - `title` for the pointer and `aria-label` for the keyboard reader.
    for (const mark of marks) {
      expect(mark.attributes("tabindex")).toBe("0");
      expect(mark.attributes("title")).toContain("gate: not recorded");
      expect(mark.attributes("aria-label")).toBe(mark.attributes("title"));
    }
    expect(marks[2].attributes("title")).toContain("blocked 1 of 1");
    expect(marks[2].attributes("title")).toContain("stuck 1, oldest 9 min");

    // The four stages ride the same bar as markers of their own, each with the
    // state and the words the block gave it.
    const stages = wrapper.find('[data-widget="specs-in-flight"] [data-sif-stages]');
    expect(stages.attributes("role")).toBe("group");
    expect(stages.attributes("aria-label")).toContain("gate: not recorded");
    expect(stages.findAll(".sif-bar__seg").map((seg) => seg.attributes("data-state"))).toEqual([
      "proven",
      "missing",
      "proven",
      "missing",
    ]);
    // The counts are the block's own figures, printed beside the bar.
    expect(wrapper.find(".sif-progress__count").text()).toBe("1 / 4");
    expect(wrapper.find(".sif-card__standing").text()).toBe("gate: not recorded");
    // The rejected pattern is gone: no stage labels in a row of ticks.
    expect(wrapper.find(".sif-steps").exists()).toBe(false);
  });

  it("caps a project's plates and opens the rest in place", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());
    seedSpecs({
      cards: [
        CARD,
        { ...CARD, spec: "spec-a" },
        { ...CARD, spec: "spec-b" },
        { ...CARD, spec: "spec-c" },
        { ...CARD, spec: "spec-d" },
        { ...CARD, repo: "demo-showcase", spec: "demo-green" },
      ],
      closedLast24h: [],
    });
    await nextTick();

    // Five specs in one project, three plates on screen: the next project is
    // still within the first screen of the board.
    const group = wrapper.find('[data-project="harness-dashboard"]');
    expect(group.findAll(".sif-card")).toHaveLength(3);
    expect(wrapper.find('[data-project="demo-showcase"] .sif-card').exists()).toBe(true);

    const more = group.find(".sif-group__more");
    expect(more.attributes("aria-expanded")).toBe("false");
    expect(more.text()).toBe("show 2 more");

    await more.trigger("click");
    await nextTick();
    // Expanded in place: the same heading, five plates, and the way back.
    expect(wrapper.find('[data-project="harness-dashboard"]').findAll(".sif-card")).toHaveLength(5);
    const less = wrapper.find('[data-project="harness-dashboard"] .sif-group__more');
    expect(less.attributes("aria-expanded")).toBe("true");
    expect(less.text()).toBe("show fewer");

    await less.trigger("click");
    await nextTick();
    expect(wrapper.find('[data-project="harness-dashboard"]').findAll(".sif-card")).toHaveLength(3);
  });

  it("draws no heading for a project with nothing in flight", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());
    seedSpecs({
      cards: [
        CARD,
        {
          ...CARD,
          repo: "demo-showcase",
          spec: "demo-green",
          done: 2,
          total: 2,
          openRequired: 0,
          openOptional: 0,
          inProgress: 0,
        },
      ],
      closedLast24h: [],
    });
    await nextTick();

    // One project is in flight; the finished one is history, not a heading with
    // its rows under it.
    expect(wrapper.findAll("[data-sif-board] > [data-project]")).toHaveLength(1);
    expect(wrapper.find('[data-project="demo-showcase"]').exists()).toBe(false);
    expect(wrapper.find("[data-sif-count]").text()).toBe("1 in flight");
  });

  it("keeps the day's closures behind one toggle, with their count on screen", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());
    seedSpecs({
      cards: [CARD],
      closedLast24h: [
        { repo: "harness-dashboard", spec: "sif-block", closedAt: AT, converged: true },
      ],
    });
    await nextTick();

    // History is folded by default; the count answers for it.
    expect(wrapper.find("[data-sif-closed-count]").text()).toBe("1");
    expect(wrapper.find(".sif-closed__row").exists()).toBe(false);

    const head = wrapper.find(".sif-closed__head");
    expect(head.attributes("aria-expanded")).toBe("false");
    await head.trigger("click");
    await nextTick();
    expect(wrapper.findAll(".sif-closed__row")).toHaveLength(1);
    expect(wrapper.find(".sif-closed__head").attributes("aria-expanded")).toBe("true");
  });
});

describe("the page's two surfaces", () => {
  it("opens on the board, with the ledger one tab away", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());

    const tabs = wrapper.findAll('[role="tab"]');
    expect(tabs.map((tab) => tab.text())).toEqual(["In flight", "Journal"]);
    expect(tabs[0].attributes("aria-selected")).toBe("true");
    expect(tabs[1].attributes("aria-selected")).toBe("false");
    // Both panels are in the document (the project's tab pattern keeps them
    // mounted), and only the selected one is on screen.
    expect(wrapper.find('[role="tabpanel"]#tasks-panel-board').attributes("hidden")).toBeUndefined();
    expect(wrapper.find('[role="tabpanel"]#tasks-panel-ledger').attributes("hidden")).toBeDefined();

    await tabs[1].trigger("click");
    await nextTick();
    expect(wrapper.find("#tasks-panel-ledger").attributes("hidden")).toBeUndefined();
    expect(wrapper.find("#tasks-panel-board").attributes("hidden")).toBeDefined();
  });

  it("switches to the ledger when a card asks for its spec", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());
    seedSpecs({ cards: [CARD], closedLast24h: [] });
    await nextTick();
    await openFilters(wrapper);

    expect(wrapper.find("#tasks-panel-ledger").attributes("hidden")).toBeDefined();
    await wrapper.find('[data-widget="specs-in-flight"] .sif-card').trigger("click");
    await flushPromises();
    await nextTick();

    // The click filters the ledger, so the screen has to be the ledger: a filter
    // nobody can see is not an action.
    expect(wrapper.find("#tasks-panel-ledger").attributes("hidden")).toBeUndefined();
    expect(wrapper.findAll('[role="tab"]')[1].attributes("aria-selected")).toBe("true");
    expect((wrapper.find("#f-spec").element as HTMLSelectElement).value).toBe("sif-cards");
  });

  it("opens the ledger on a deep link, because the address names a row", async () => {
    noGrafana();
    const { wrapper } = await mountPage(`/tasks/${encodeURIComponent("demo-showcase/1.2")}`);

    // The panel's row lives in the ledger; a key in the address always means it.
    expect(wrapper.findAll('[role="tab"]')[1].attributes("aria-selected")).toBe("true");
    expect(wrapper.find(".task-panel h2").text()).toContain("1.2");
  });

  it("drops the selection when the board is opened", async () => {
    noGrafana();
    const { wrapper, router } = await mountPage();

    await wrapper.findAll("tbody tr")[0].trigger("click");
    await flushPromises();
    await nextTick();
    expect(router.currentRoute.value.params).toMatchObject({ key: "demo-showcase/2.3" });

    await wrapper.findAll('[role="tab"]')[0].trigger("click");
    await flushPromises();
    await nextTick();

    // The board has no selected row: the panel closes and the address follows,
    // instead of a panel floating over a surface whose rows are not on screen.
    expect(wrapper.find(".task-panel").exists()).toBe(false);
    expect(router.currentRoute.value.params).not.toHaveProperty("key");
  });
});

describe("the ledger table on the golden board", () => {
  it("renders six rows with the legacy numbers and the newest first", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    const rows = wrapper.findAll("tbody tr");
    expect(rows).toHaveLength(6);
    // The default sort is the legacy one: created, newest first.
    expect(rows[0].text()).toContain("2.3");
    expect(rows[5].text()).toContain("1.1");

    // The count line says what the legacy line said.
    expect(wrapper.find(".head-right .muted").text()).toBe("6 of 6 rows · 1 with a violation");

    // Key numbers of the golden, formatted the legacy way, in the compact
    // columns a scan actually opens: the estimated row's combined price under
    // its `≈`, and the claim's minutes since start.
    expect(wrapper.text()).toContain("≈ 5,09");
    expect(wrapper.text()).toContain("21\u00a0720 min");

    // The violating row carries the marker with its reason as a word, not as
    // a wedge: the chip's text, its tooltip and its label all say the kinds.
    const violating = rows.find((row) => row.text().includes("1.3"));
    const badge = violating!.find(".warn-badge");
    expect(badge.text()).toBe("worked over 30 min, continued without a review");
    expect(badge.attributes("aria-label")).toBe("worked over 30 min, continued without a review");
    expect(badge.attributes("title")).toBe("worked over 30 min, continued without a review");
    // The legacy mark is gone, and the row carries its key as a hook.
    expect(wrapper.find("svg.warn-mark").exists()).toBe(false);
    expect(violating!.attributes("data-key")).toBe("demo-showcase/1.3");
  });

  it("renders a frozen ledger without a throw, and the ledger rows gain no keys", async () => {
    const frozen = deepFreeze(JSON.parse(goldenRaw) as StatePayload);
    const ledgerRows = frozen["ledger"] as Record<string, unknown>[];
    const before = Object.keys(ledgerRows[0]);
    noGrafana();
    const { wrapper } = await mountPage("/tasks", ledgerRows);

    expect(wrapper.findAll("tbody tr")).toHaveLength(6);
    // Requirement 4.6: the payload stays exactly as the server wrote it.
    expect(Object.keys(ledgerRows[0])).toEqual(before);
    expect("isPriced" in ledgerRows[0]).toBe(false);
    expect("specName" in ledgerRows[0]).toBe(false);
    expect("costGateRub" in ledgerRows[0]).toBe(false);
  });

  it("keeps the legacy column set: six compact, twenty-three full", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    // Compact density keeps the legacy six; the default sort shows its own
    // arrow on the "Created" column.
    expect(wrapper.findAll("thead th").map((th) => th.text())).toEqual([
      "Task",
      "Repo",
      "Outcome",
      "In work",
      "Cost, ₽",
      "Created▼",
    ]);

    await wrapper.findAll(".seg button")[1].trigger("click");
    await nextTick();
    expect(wrapper.findAll("thead th")).toHaveLength(23);

    await wrapper.findAll(".seg button")[0].trigger("click");
    await nextTick();
    expect(wrapper.findAll("thead th")).toHaveLength(6);
  });

  it("sorts by a clicked header, keeping missing values last", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    // "Longest attempt" exists only in full density; switch there first.
    await wrapper.findAll(".seg button")[1].trigger("click");
    await nextTick();
    const header = wrapper.findAll("thead th").find((th) => th.text().startsWith("Longest attempt"));
    await header!.trigger("click");
    await nextTick();

    // A num column starts descending, and the arrow says so.
    expect(header!.text()).toContain("▼");
    // Descending work minutes: 31,5 first; the two rows without the value
    // stay last, in the ledger's own order - the sort runs over the filtered
    // list, not over the previously sorted one.
    const texts = wrapper.findAll("tbody tr").map((row) => row.text());
    expect(texts[0]).toContain("31,5");
    expect(texts[3]).toContain("1.2");
    expect(texts[4]).toContain("2.2");
    expect(texts[5]).toContain("2.3");
  });

  it("leaves one empty-state row for a filter that matches nothing", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    await wrapper.find("#f-q").setValue("no-such-task-anywhere");
    await nextTick();

    expect(wrapper.findAll("tbody tr")).toHaveLength(1);
    expect(wrapper.find(".empty-cell").text()).toBe("No task matches these filters.");
    expect(wrapper.find(".head-right .muted").text()).toBe("0 of 6 rows · 0 with a violation");

    // The reset button puts the whole ledger back.
    await wrapper.find(".filters .reset").trigger("click");
    await nextTick();
    expect(wrapper.findAll("tbody tr")).toHaveLength(6);
  });

  it("narrows by the outcome the way the legacy filter did", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    await openFilters(wrapper);
    await wrapper.find("#f-outcome").setValue("merged");
    await nextTick();

    const rows = wrapper.findAll("tbody tr");
    expect(rows).toHaveLength(1);
    // Compact density carries the outcome chip, not the verdict column.
    expect(rows[0].text()).toContain("2.1");
    expect(rows[0].find(".chip-green").text()).toBe("merged");
  });

  it("keeps its existing blank state until the block arrives", async () => {
    noGrafana();
    // No `tasks.rows` frame: the page is upright, titled, and draws no table -
    // the section says which block it is waiting for, and prints no count.
    const { wrapper } = await mountPage("/tasks", null);

    expect(wrapper.find(".panel-head h2").text()).toBe("Tasks");
    expect(wrapper.findAll(".seg button")).toHaveLength(2);
    expect(wrapper.find("table").exists()).toBe(false);
    expect(wrapper.findAll("tbody tr")).toHaveLength(0);
    const empty = wrapper.find("[data-tasks-empty]");
    expect(empty.exists()).toBe(true);
    expect(empty.text()).toContain("The task ledger has not arrived yet");
    // A count over an unknown ledger is not a zero.
    expect(wrapper.find(".head-right .muted").text()).toBe("—");
    expect(wrapper.find("[data-block-error]").exists()).toBe(false);
  });

  it("says which block failed, with its code, and names no table", async () => {
    noGrafana();
    const { wrapper, pinia } = await mountPage("/tasks", null);
    setActivePinia(pinia);
    useAppState().applyError({
      type: "error",
      block: "tasks.rows",
      code: "collector_failed",
      message: "boom",
    });
    await nextTick();

    expect(wrapper.find("table").exists()).toBe(false);
    expect(wrapper.find("[data-tasks-empty]").text()).toContain(
      "The task ledger has not arrived yet",
    );
    const line = wrapper.find(".block-error");
    expect(line.attributes("data-block-error")).toBe("collector_failed");
    expect(line.text()).toBe("The ledger did not answer: collector_failed");
  });
});

describe("selection: the URL is the panel", () => {
  it("selects a row on click, and Escape closes it", async () => {
    noGrafana();
    const { wrapper, router } = await mountPage();

    expect(wrapper.find(".task-panel").exists()).toBe(false);
    await wrapper.findAll("tbody tr")[0].trigger("click");
    await flushPromises();
    await nextTick();

    // The address carries the key, the panel names the task, the row is the
    // selected one - one state, three places, no copy of it anywhere.
    expect(router.currentRoute.value.params).toMatchObject({ key: "demo-showcase/2.3" });
    expect(wrapper.find(".task-panel h2").text()).toContain("2.3");
    expect(wrapper.find("tbody tr.selected").text()).toContain("2.3");

    // Escape closes the panel by leaving the key out of the address.
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await flushPromises();
    await nextTick();
    expect(wrapper.find(".task-panel").exists()).toBe(false);
    expect(router.currentRoute.value.params).not.toHaveProperty("key");
  });

  it("opens the panel cold from the deep link, encoded slash and all", async () => {
    noGrafana();
    const { wrapper } = await mountPage(`/tasks/${encodeURIComponent("demo-showcase/1.2")}`);

    expect(wrapper.find(".task-panel h2").text()).toContain("1.2");
    expect(wrapper.find("tbody tr.selected").text()).toContain("1.2");
  });

  it("closes the panel when the filters hide the selected row", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    // The violating row is `closed`; filtering to `active` hides it.
    await wrapper.findAll("tbody tr")[3].trigger("click");
    await flushPromises();
    await nextTick();
    expect(wrapper.find(".task-panel h2").text()).toContain("1.3");

    await openFilters(wrapper);
    await wrapper.find("#f-outcome").setValue("active");
    await flushPromises();
    await nextTick();
    // The legacy rule: a selected row the filters hide closes the panel.
    expect(wrapper.find(".task-panel").exists()).toBe(false);
  });
});

describe("the trace link in the panel", () => {
  it("carries the Tempo predicate and the row key when the base exists", async () => {
    vi.mocked(otelConfig).mockResolvedValue({ grafanaBase: "http://grafana.test:3000" });
    const { wrapper } = await mountPage();

    await wrapper.findAll("tbody tr")[0].trigger("click");
    await flushPromises();
    await nextTick();

    const link = wrapper.find("a.task-trace");
    expect(link.exists()).toBe(true);
    const href = link.attributes("href") ?? "";
    expect(href).toContain("http://grafana.test:3000/explore?");
    expect(href).toContain(".harness.task_key");
    expect(href).toContain("demo-showcase%2F2.3");
  });

  it("renders no link without a Grafana base, and the panel still works", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    await wrapper.findAll("tbody tr")[0].trigger("click");
    await flushPromises();
    await nextTick();

    // No base is a sentence, not an error: the panel carries on without the
    // link, which is the acceptance's negative.
    expect(wrapper.find("a.task-trace").exists()).toBe(false);
    expect(wrapper.find(".task-panel h2").text()).toContain("2.3");
  });
});

describe("language", () => {
  it("speaks Russian when the language is Russian", async () => {
    noGrafana();
    setLanguage("ru");
    const { wrapper } = await mountPage();

    expect(wrapper.find(".panel-head h2").text()).toBe("Задачи");
    expect(wrapper.find(".head-right .muted").text()).toBe("строк 6 из 6 · с нарушением 1");
  });
});

describe("one scroll: the table lives in the page", () => {
  it("carries no box of its own for the rows to scroll inside", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    const shell = wrapper.find(".tasks-table-wrap");
    expect(shell.exists()).toBe(true);
    // No inline height, no second scroller: the page is the only one (R6.1).
    expect(shell.attributes("style") ?? "").not.toContain("max-height");
    const tables = fs.readFileSync(
      path.join(import.meta.dirname, "..", "..", "app", "styles", "tables.css"),
      "utf8",
    );
    expect(tables).not.toMatch(/max-height\s*:/);
    // Twenty-three columns are still twenty-three, and the wrapper says so.
    await wrapper.findAll(".seg button")[1].trigger("click");
    await nextTick();
    expect(wrapper.find('table[data-density="full"]').exists()).toBe(true);
    expect(wrapper.find('table[data-density="full"]').attributes("data-density")).toBe("full");
  });
});

describe("the folded filters", () => {
  it("shows the search and hides the other seven until the button is pressed", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    // Default: folded. The search never folds away.
    expect(wrapper.find("#f-q").exists()).toBe(true);
    expect(wrapper.find(".filters-more").exists()).toBe(false);
    expect(wrapper.find(".filters-toggle").attributes("aria-expanded")).toBe("false");

    await wrapper.find(".filters-toggle").trigger("click");
    await nextTick();
    expect(wrapper.find(".filters-more").exists()).toBe(true);
    expect(wrapper.find("#f-outcome").exists()).toBe(true);
    expect(wrapper.find(".filters-toggle").attributes("aria-expanded")).toBe("true");
    expect(wrapper.find("[data-tasks-band]").attributes("data-filters-open")).toBe("true");
  });

  it("counts the folded fields on the button, the search excluded", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    // The search is on screen, so it is not one of the hidden fields.
    await wrapper.find("#f-q").setValue("2.1");
    await nextTick();
    expect(wrapper.find(".filters-toggle .chip").exists()).toBe(false);

    await openFilters(wrapper);
    await wrapper.find("#f-outcome").setValue("merged");
    await wrapper.find("#f-maxMax").setValue("40");
    await nextTick();
    expect(wrapper.find(".filters-toggle .chip").text()).toBe("2");
  });

  it("disables the bar and says why before the block arrives", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", null);

    const filters = wrapper.find("[data-tasks-filters]");
    expect(filters.attributes("aria-disabled")).toBe("true");
    expect(filters.attributes("title")).toBe("The task ledger has not arrived yet");
    expect(wrapper.find("#f-q").attributes("disabled")).toBeDefined();
    expect(wrapper.find(".filters-toggle").attributes("disabled")).toBeDefined();
  });

  it("stamps the failure code on the same bar", async () => {
    noGrafana();
    const { wrapper, pinia } = await mountPage("/tasks", null);
    setActivePinia(pinia);
    useAppState().applyError({
      type: "error",
      block: "tasks.rows",
      code: "collector_failed",
      message: "boom",
    });
    await nextTick();

    const filters = wrapper.find("[data-tasks-filters]");
    expect(filters.attributes("data-block-error")).toBe("collector_failed");
    expect(filters.attributes("aria-disabled")).toBe("true");
  });
});

describe("the violation marker", () => {
  it("prints the first kind and a count when a row breaks three rules", async () => {
    noGrafana();
    const ledger = JSON.parse(goldenRaw).ledger as Record<string, unknown>[];
    const three = ledger.map((row, index) =>
      index === 3
        ? {
            ...row,
            violationKinds: ["task-over-30min", "continue-after-gate", "over-90min-to-gate"],
          }
        : row,
    );
    const { wrapper } = await mountPage("/tasks", three);

    const badge = wrapper.find(".warn-badge");
    expect(badge.text()).toBe("worked over 30 min +2");
    expect(badge.attributes("title")).toBe(
      "worked over 30 min, continued without a review, waited over 90 min for review",
    );
    expect(badge.attributes("aria-label")).toBe(badge.attributes("title"));
  });

  it("leaves a clean row without a marker", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    const clean = wrapper.findAll("tbody tr").find((row) => row.text().includes("2.3"));
    expect(clean!.find(".warn-badge").exists()).toBe(false);
  });
});

describe("a key the ledger does not know", () => {
  it("names it, keeps the registry, and opens no panel", async () => {
    noGrafana();
    const { wrapper, router } = await mountPage("/tasks/no-such-task");

    const note = wrapper.find("[data-unknown-key]");
    expect(note.exists()).toBe(true);
    expect(note.text()).toContain("No task no-such-task in the ledger");
    expect(wrapper.find("[data-task-panel]").exists()).toBe(false);
    // The ledger is still there: the bookmark is wrong, the page is not empty.
    expect(wrapper.findAll("tbody tr")).toHaveLength(6);

    await note.find("button").trigger("click");
    await flushPromises();
    await nextTick();
    expect(router.currentRoute.value.params).not.toHaveProperty("key");
    expect(wrapper.find("[data-unknown-key]").exists()).toBe(false);
  });
});

describe("the sticky band", () => {
  /** The page's own `<style scoped>`: the band is a rule, not a runtime. */
  const SFC = fs.readFileSync(path.join(import.meta.dirname, "TasksPage.vue"), "utf8");
  const STYLE = SFC.slice(SFC.indexOf("<style scoped>"));

  it("pins exactly two layers, each with its own opaque fill", () => {
    // The header and the filters stick; the table's own head is the third
    // layer and keeps the offset derived from the band's height. The tab strip
    // is the head's second row, so it is pinned with the head, not beside it.
    expect((STYLE.match(/position:\s*sticky/g) ?? []).length).toBe(2);
    expect(STYLE).toMatch(/\.panel-head\s*\{[^}]*position:\s*sticky[^}]*top:\s*var\(--tasks-band-top\)/s);
    expect(STYLE).toMatch(
      /\.filters\s*\{[^}]*position:\s*sticky[^}]*top:\s*calc\(var\(--tasks-band-top\) \+ var\(--tasks-band-header-h\)\)/s,
    );
    expect(STYLE).toMatch(
      /thead th\s*\{[^}]*top:\s*calc\(var\(--tasks-band-top\) \+ var\(--tasks-band-h\)\)/s,
    );
    // Opaque on both surfaces: a translucent band would let rows read through.
    expect((STYLE.match(/background:\s*var\(--panel\);/g) ?? []).length).toBe(2);
    expect(STYLE).not.toMatch(/background:\s*rgba\(/);
    expect(STYLE).not.toMatch(/background:\s*color-mix\(/);
    expect(STYLE).not.toMatch(/background:\s*transparent/);
    // The tab cells sit on the head's fill: no fill at rest, a raised one when
    // open, a recessed wash under the pointer - and never a colour of their own.
    expect(STYLE).toMatch(/\.tasks-tabs__tab\s*\{[^}]*background:\s*none/s);
    expect(STYLE).toMatch(/\.tasks-tabs__tab\[aria-selected="true"\]\s*\{[^}]*background:\s*var\(--raised\)/s);
  });

  it("lives on one ladder of numbers, on the page root", () => {
    expect(STYLE).toMatch(/--tasks-band-top:\s*64px/);
    // The head is two rows now: 8 px of air, a 32 px title row and a 33 px tab
    // strip (32 px cells on the strip's 1 px rule).
    expect(STYLE).toMatch(/--tasks-band-header-h:\s*73px/);
    expect(STYLE).toMatch(/--tasks-band-filters-h:\s*44px/);
    expect(STYLE).toMatch(
      /--tasks-band-h:\s*calc\(var\(--tasks-band-header-h\) \+ var\(--tasks-band-filters-h\)\)/,
    );
    expect(STYLE).toMatch(
      /\[data-filters-open="true"\]\s*\{[^}]*--tasks-band-filters-h:\s*124px/s,
    );
    // The open band is its content plus a 12 px foot at every width: four
    // field columns need two rows (124 px), three need three (164 px), two
    // need four (204 px). None of the three is a guess, and none carries air
    // that belongs to no element.
    expect(STYLE).toMatch(/max-width: 1079px\)\s*\{[^@]*?--tasks-band-filters-h:\s*164px/s);
    expect(STYLE).toMatch(/max-width: 639px\)\s*\{[^@]*?--tasks-band-filters-h:\s*204px/s);
    // The head parks under the band, not under the application bar.
    expect(STYLE).not.toMatch(/thead th\s*\{[^}]*top:\s*var\(--top-bar-h\)/s);
  });

  it("raises its hairline only once the page has scrolled", async () => {
    noGrafana();
    const { wrapper } = await mountPage();

    const band = () => wrapper.find("[data-tasks-band]").attributes("data-band-stuck");
    expect(band()).toBe("false");

    Object.defineProperty(window, "scrollY", { value: 600, configurable: true });
    window.dispatchEvent(new Event("scroll"));
    await vi.waitFor(() => expect(band()).toBe("true"));

    Object.defineProperty(window, "scrollY", { value: 0, configurable: true });
    window.dispatchEvent(new Event("scroll"));
    await vi.waitFor(() => expect(band()).toBe("false"));

    // The hairline is a rule of the stuck state, not a border of the panel.
    expect(STYLE).toMatch(
      /\[data-band-stuck="true"\]\s*\[data-tasks-filters\]\s*\{[^}]*box-shadow:[^}]*var\(--line\)/s,
    );
  });
});

describe("the count line groups through the shared formatter", () => {
  it("prints a four-digit ledger as `1 001`, never `1001`", async () => {
    noGrafana();
    const base = (golden["ledger"] as Record<string, unknown>[])[0];
    const ledger = Array.from({ length: 1001 }, (_, index) => ({
      ...base,
      key: `bench-task-${index}`,
    }));
    const { wrapper } = await mountPage("/tasks", ledger);
    expect(wrapper.find(".tasks-count").text()).toContain("1\u00a0001 of 1\u00a0001 rows");
  });
});
