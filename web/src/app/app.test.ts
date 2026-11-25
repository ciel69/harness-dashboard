// Owner test for item 12: the application shell - the legacy addresses, the
// collected routes and tabs, and the chrome the board drives.
//
// One `it` per sentence of the item's acceptance:
//
//   * a hash in every legacy shape folds into the router's spelling, and a
//     hash that names no view lands on `overview` (the `#nonsense` case);
//   * the routes and the tab strip come from the page slices, ordered by
//     `order` - the test substitutes synthetic `pages/*` modules, because
//     the real `pages/` stays empty until the page tasks land;
//   * a task hash with an encoded slash decodes to the task key:
//     `#tasks/demo-showcase%2F1.1` is the key `demo-showcase/1.1`, read
//     back through the router the way a page will read it;
//   * the shell renders the golden payload - whose moving blocks are the
//     `<volatile>` sentinel, `summary.build` included - without an
//     exception (Requirement 4.5);
//   * the build banner follows `summary.build.status`: `missing` names the
//     command, `stale` counts its files, `ok` shows nothing, and the pages
//     are never blocked;
//   * the load-error banner and the source-warnings line say what the
//     dictionary says, over the last good board.
//
// `fetch` is a double, as in `store.test.ts`: the shell is the layer above
// the transport, and the board it serves here is the fixture, not the network.

import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent, h } from "vue";

import { type StatePayload } from "@/entities/app-state";
import goldenRaw from "@golden/state.json?raw";

import App from "./App.vue";
import { registerCatalogues } from "./i18n-register";
import { normaliseHash } from "./legacy-hash";
import { collectRoutes, collectTabs, createAppRouter, type PageModules } from "./router";

/** The golden board, parsed once: 200 KB of JSON is data here, not a literal type. */
const golden = JSON.parse(goldenRaw) as StatePayload;

/**
 * Installs a `fetch` that answers every read with one canned board.
 *
 * The status is the whole answer: the store's contract keeps prior data on
 * a non-2xx, which is what the load-error case needs to see.
 */
function serveBoard(body: unknown, status = 200): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(JSON.stringify(body), {
          status,
          headers: { "Content-Type": "application/json" },
        }),
    ),
  );
}

/** Mounts the shell with a fresh board and its own router. */
function mountShell(): VueWrapper {
  const pinia: Pinia = createPinia();
  setActivePinia(pinia);
  return mount(App, { global: { plugins: [pinia, createAppRouter()] } });
}

/** A page slice's view: renderable, but never rendered by these tests. */
const page = defineComponent({ name: "SyntheticPage", render: () => h("section") });

/** Synthetic `pages/*` modules, in a deliberately wrong order for the sort. */
const modules: PageModules = {
  "../../pages/tasks/index.ts": {
    route: { path: "/tasks/:key?", name: "tasks", order: 20, labelKey: "tab.tasks" },
    component: page,
  },
  "../../pages/money/index.ts": {
    route: { path: "/money", name: "money", order: 5, labelKey: "tab.money" },
    component: page,
  },
  "../../pages/overview/index.ts": {
    route: { path: "/overview", name: "overview", order: 10, labelKey: "tab.overview" },
    component: page,
  },
};

beforeEach(() => {
  document.body.innerHTML = "";
  window.location.hash = "";
  // The banner sentences are the dictionary's, not literals duplicated here.
  registerCatalogues();
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

describe("legacy-hash: the old addresses", () => {
  it("folds every legacy shape into the router's spelling, unknown to overview", () => {
    expect(normaliseHash("#tasks/demo-showcase%2F1.1")).toBe("/tasks/demo-showcase%2F1.1");
    expect(normaliseHash("#tasks/demo-showcase/1.1")).toBe("/tasks/demo-showcase/1.1");
    expect(normaliseHash("#projects/harness-dashboard")).toBe("/projects/harness-dashboard");
    expect(normaliseHash("#projects/harness-dashboard/spec/frontend-vue")).toBe(
      "/projects/harness-dashboard/spec/frontend-vue",
    );
    expect(normaliseHash("#session/ses_abc123")).toBe("/session/ses_abc123");
    expect(normaliseHash("#money")).toBe("/money");
    expect(normaliseHash("#overview")).toBe("/overview");
    expect(normaliseHash("#nonsense")).toBe("/overview");
    expect(normaliseHash("")).toBe("/overview");
    expect(normaliseHash("#")).toBe("/overview");
    // The router's own spelling is its own answer: the catch-all owns it.
    expect(normaliseHash("#/tasks/x")).toBe("/tasks/x");
    expect(normaliseHash("#/nonsense")).toBe("/nonsense");
  });
});

describe("router: pages collected, not declared", () => {
  it("sorts the tabs by order and drops the params from a tab's link", () => {
    const tabs = collectTabs(modules);
    expect(tabs.map((tab) => tab.name)).toEqual(["money", "overview", "tasks"]);
    expect(tabs.map((tab) => tab.path)).toEqual(["/money", "/overview", "/tasks"]);
  });

  it("registers one route per page, with the catch-all behind them", () => {
    const routes = collectRoutes(modules);
    expect(routes.map((record) => record.name)).toEqual(["money", "overview", "tasks", undefined]);
    expect((routes[routes.length - 1] as { redirect?: string }).redirect).toBe("/overview");
    // No pages, no catch-all: a redirect to an address no route owns would
    // be an infinite loop, so the empty branch mounts with no routes at all.
    expect(collectRoutes({})).toEqual([]);
  });

  it("decodes a legacy task hash to the task key, and drops an unknown view to overview", async () => {
    const router = createAppRouter(modules);
    // The acceptance's key: the encoded slash is the key's own slash again
    // once the router has matched it, exactly what a task panel awaits.
    await router.push(normaliseHash("#tasks/demo-showcase%2F1.1"));
    expect(router.currentRoute.value.params).toMatchObject({ key: "demo-showcase/1.1" });
    await router.push("/nonsense");
    expect(router.currentRoute.value.path).toBe("/overview");
  });
});

describe("the shell", () => {
  it("renders the golden board whose moving blocks are <volatile> without throwing", async () => {
    serveBoard(golden);
    const wrapper = mountShell();
    await flushPromises();
    expect(wrapper.find("h1").text()).toBe("Harness dashboard");
    expect(wrapper.text()).toContain("Source warnings (1): spec-unreadable:<FIXTURE>");
    // The golden's `summary.build` is itself <volatile>: not 'ok', so the
    // banner names the command rather than trusting a sentinel.
    expect(wrapper.text()).toContain("client bundle is not built");
    wrapper.unmount();
  });

  it("follows summary.build.status: missing and stale name the command, ok names nothing", async () => {
    serveBoard({ summary: { build: { status: "missing" } } });
    let wrapper = mountShell();
    await flushPromises();
    expect(wrapper.text()).toContain("client bundle is not built");
    wrapper.unmount();

    serveBoard({ summary: { build: { status: "stale", changed: ["a.ts", "b.ts"] } } });
    wrapper = mountShell();
    await flushPromises();
    expect(wrapper.text()).toContain("out of date (2");
    wrapper.unmount();

    serveBoard({ summary: { build: { status: "ok" } } });
    wrapper = mountShell();
    await flushPromises();
    expect(wrapper.text()).not.toContain("npm run build");
    wrapper.unmount();
  });

  it("reports a failed read with the server's own message, over an empty board", async () => {
    serveBoard({ error: "store unreachable" }, 500);
    const wrapper = mountShell();
    await flushPromises();
    expect(wrapper.text()).toContain("Cannot load /api/state: store unreachable");
    // No board arrived, so nothing else is reported: the build banner stays
    // hidden until a payload names a build.
    expect(wrapper.text()).not.toContain("not built");
    wrapper.unmount();
  });

  it("spells the source-warnings line from the payload: four, then a count", async () => {
    serveBoard({ warnings: ["w1", "w2", "w3", "w4", "w5", "w6"] });
    const wrapper = mountShell();
    await flushPromises();
    expect(wrapper.text()).toContain("Source warnings (6): w1\nw2\nw3\nw4");
    expect(wrapper.text()).toContain("… 2 more");
    wrapper.unmount();
  });
});
