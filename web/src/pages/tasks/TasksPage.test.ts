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
//   * a filter that arrives in the address (`?spec=…&repo=…`) narrows the table
//     once, at mount, and survives picking a task;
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
    // The live contract (requirement 5.9): the shell subscribes exactly this
    // block and the page reads the ledger from it - no snapshot read, and no
    // second block: the specs board has its own page.
    expect(route.blocks).toEqual(["tasks.rows"]);
  });
});

describe("the way to the specs page", () => {
  it("carries one link and nothing else of that page", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());

    // The board has its own page (owner order, 01.12.2026): this page keeps a
    // single link to it - no board, no stepper, no list of specs.
    const link = wrapper.find("[data-specs-link]");
    expect(link.exists()).toBe(true);
    expect(link.text()).toBe("Specs in flight \u2192");
    expect(link.attributes("href")).toBe("#/specs");
    expect(wrapper.find('[data-widget="specs-in-flight"]').exists()).toBe(false);
    // The ledger is still the whole screen: six rows, its own filters.
    expect(wrapper.findAll("tbody tr")).toHaveLength(6);
    expect(wrapper.find("[data-tasks-filters]").exists()).toBe(true);
  });

  it("keeps one surface, so no tab strip is left behind", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks", twoReposLedger());

    expect(wrapper.findAll('[role="tab"]')).toHaveLength(0);
    expect(wrapper.find('[role="tablist"]').exists()).toBe(false);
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
    // its `≈`.
    expect(wrapper.text()).toContain("≈ 5,09");
    // The claim cell is the task's checkbox, and an age belongs to a task still
    // in work only: the golden's closed row carries 21 720 minutes since its
    // last run, which is fifteen days of nothing, not fifteen days of work
    // (owner's report, 01.12.2026: 115 of 275 merged tasks carried such a
    // number). The glyph stays, the number does not.
    expect(wrapper.text()).not.toContain("21\u00a0720 min");
    const closedClaim = wrapper.find('[data-key="demo-showcase/1.1"] .claim-glyph');
    expect(closedClaim.text()).toBe("●");
    expect(closedClaim.attributes("title")).toBe("done");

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

  it("shows the age only while the claim is still in work", async () => {
    noGrafana();
    const source = golden["ledger"] as Record<string, unknown>[];
    const closed = {
      ...source[0],
      outcome: "closed",
      claim: { ...(source[0]["claim"] as Record<string, unknown>),
               specMarker: "x", minutesSinceStart: 21720 },
    };
    const working = {
      ...source[1],
      outcome: "active",
      claim: { ...(source[1]["claim"] as Record<string, unknown>),
               specMarker: "~", minutesSinceStart: 90, stale: false },
    };
    const { wrapper } = await mountPage("/tasks", [closed, working]);
    const rows = wrapper.findAll("tbody tr");
    const closedRow = rows.find((row) => row.text().includes("1.1"))!;
    const workingRow = rows.find((row) => row.text().includes("1.2"))!;

    // A closed task: the box it left behind, and no age pretending to be work.
    expect(closedRow.find(".claim-glyph").text()).toBe("●");
    expect(closedRow.text()).not.toContain("21\u00a0720 min");

    // A task still in work: the age is what the number is for.
    expect(workingRow.find(".claim-glyph").text()).toBe("◐");
    expect(workingRow.text()).toContain("90 min");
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
      "Claim",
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

describe("the filter the link brings", () => {
  it("opens the ledger already narrowed to the spec and repo in the address", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks?spec=sif-cards&repo=harness-dashboard", twoReposLedger());

    // Two of the six rows are `sif-cards` of `harness-dashboard`; the same spec
    // of the other repo and the other spec are filtered out by the one predicate.
    expect(wrapper.findAll("tbody tr")).toHaveLength(2);
    const texts = wrapper.findAll("tbody tr").map((row) => row.text());
    expect(texts[0]).toContain("2.3");
    expect(texts[1]).toContain("2.1");
    expect(wrapper.find(".head-right .muted").text()).toBe("2 of 6 rows · 0 with a violation");
    // The link's filter is the panel's own state: the chip counts both parts.
    expect(wrapper.find(".filters-toggle .chip").text()).toBe("2");

    await openFilters(wrapper);
    expect((wrapper.find("#f-spec").element as HTMLSelectElement).value).toBe("sif-cards");
    expect((wrapper.find("#f-repo").element as HTMLSelectElement).value).toBe("harness-dashboard");
  });

  it("leaves an empty table and a filled control for a value the ledger does not hold", async () => {
    noGrafana();
    const { wrapper } = await mountPage("/tasks?spec=no-such-spec&repo=demo-showcase", twoReposLedger());

    expect(wrapper.findAll("tbody tr")).toHaveLength(1);
    expect(wrapper.find(".empty-cell").text()).toBe("No task matches these filters.");
    expect(wrapper.find(".head-right .muted").text()).toBe("0 of 6 rows · 0 with a violation");

    // The address's value stays in its own control, so the reader sees what is
    // filtering and the reset is the only way out that is not the address bar.
    await openFilters(wrapper);
    expect((wrapper.find("#f-spec").element as HTMLSelectElement).value).toBe("no-such-spec");
  });

  it("keeps the filter when a task is picked, and when the panel is closed again", async () => {
    noGrafana();
    const { wrapper, router } = await mountPage(
      "/tasks?spec=sif-cards&repo=harness-dashboard",
      twoReposLedger(),
    );

    await wrapper.findAll("tbody tr")[0].trigger("click");
    await flushPromises();
    await nextTick();
    expect(router.currentRoute.value.params["key"]).toContain("2.3");
    expect(router.currentRoute.value.query["spec"]).toBe("sif-cards");
    expect(router.currentRoute.value.query["repo"]).toBe("harness-dashboard");

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await flushPromises();
    await nextTick();
    expect(router.currentRoute.value.params).not.toHaveProperty("key");
    expect(router.currentRoute.value.query["spec"]).toBe("sif-cards");
    // The table is still the filtered one: the filter outlived the selection.
    expect(wrapper.findAll("tbody tr")).toHaveLength(2);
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
    // layer and keeps the offset derived from the band's height. The head is
    // one row since the board moved to its own page.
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
  });

  it("lives on one ladder of numbers, on the page root", () => {
    expect(STYLE).toMatch(/--tasks-band-top:\s*64px/);
    // The head is one row: 8 px of air and a 32 px title row.
    expect(STYLE).toMatch(/--tasks-band-header-h:\s*40px/);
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
