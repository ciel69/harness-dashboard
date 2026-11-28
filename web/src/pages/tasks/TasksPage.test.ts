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
  const wrapper = mount(TasksPage, { global: { plugins: [pinia, router] } });
  await flushPromises();
  await nextTick();
  const page: Mounted = { wrapper, router, pinia };
  mounted.push(page);
  return page;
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
});

describe("the route declaration", () => {
  it("owns the legacy address and declares the one block it draws from", () => {
    // The collector's contract: the deep link is `#/tasks/<key>` with the key
    // optional, and the tab drops the param to address `/tasks`.
    expect(route.path).toBe("/tasks/:key?");
    expect(route.name).toBe("tasks");
    expect(route.labelKey).toBe("tab.tasks");
    // Tasks sat second in the legacy strip, between overview and money; the
    // ten-point scale leaves every later page a slot of its own.
    expect(route.order).toBe(20);
    // The live contract (requirement 5.9): the shell subscribes this block and
    // the page reads the ledger from it - no snapshot read for this route.
    expect(route.blocks).toEqual(["tasks.rows"]);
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

    // The violating row carries the warn mark with its reason.
    const violating = rows.find((row) => row.text().includes("1.3"));
    expect(violating!.find(".warn-mark").attributes("aria-label")).toBe(
      "worked over 30 min, continued without a review",
    );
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
    // the legacy view before its first payload (requirement 5.9's negative).
    const { wrapper } = await mountPage("/tasks", null);

    expect(wrapper.find(".panel-head h2").text()).toBe("Tasks");
    expect(wrapper.findAll(".seg button")).toHaveLength(2);
    expect(wrapper.find("table").exists()).toBe(false);
    expect(wrapper.findAll("tbody tr")).toHaveLength(0);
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
    expect(href).toContain("span.harness.task_key");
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
