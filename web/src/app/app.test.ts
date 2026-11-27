// Owner test for live-dashboard task 5: the shell on `/api/live`.
//
// One `it` per sentence of the task's shell contract:
//
//   * the open route's declared blocks are subscribed on one socket -
//     `meta.shell` plus the page's own ids, and nothing else;
//   * a navigation is the difference of the two id sets: the dropped blocks are
//     unsubscribed, the shared `meta.shell` is not re-subscribed;
//   * a route that declares no `blocks` at all is still on `/api/state`: the
//     shell reads the whole board with `loadAll()` and subscribes only
//     `meta.shell`. After tasks 11-17 every page on disk declares `blocks`, so
//     that branch is reached only through a synthetic route here - task 20
//     removes it together with `/api/state`;
//   * a route that declares `blocks: []` (the `/api/otel/*` pages) wants only
//     `meta.shell` and reads no board at all (live-dashboard task 17);
//   * the boot-stale banner (`app.bootStale`) is up while a block is the boot
//     version the server flagged, and the first live frame takes it down;
//   * the build banner and the source-warnings line still follow the board -
//     the warnings now being the union of the subscribed blocks' own.
//
// The socket is a fake in the global scope: the shell creates its client from
// the real `WebSocket`, exactly as the browser does, so the double has to stand
// where the browser's constructor stands. `fetch` stays a double: the legacy
// branch is the one place it is still read from.

import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent, h } from "vue";

import { type Boot } from "@/shared/api";
import { type StatePayload, useAppState } from "@/entities/app-state";
import { liveIdsFor } from "@/features/live";
import { MONEY_BLOCKS } from "@/pages/money";
import { OVERVIEW_BLOCKS } from "@/pages/overview";
import goldenRaw from "@golden/state.json?raw";

import App from "./App.vue";
import { registerCatalogues } from "./i18n-register";
import { normaliseHash } from "./legacy-hash";
import { collectRoutes, collectTabs, createAppRouter, pageModules, type PageModules } from "./router";

/** The golden board, parsed once: 200 KB of JSON is data here, not a literal type. */
const golden = JSON.parse(goldenRaw) as StatePayload;

/** The fake socket: open/close, and the frames it was sent. */
class FakeSocket {
  static readonly made: FakeSocket[] = [];

  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  readonly sent: string[] = [];

  constructor(readonly url: string) {
    FakeSocket.made.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.readyState = 3;
  }

  open(): void {
    this.readyState = 1;
    this.onopen?.();
  }

  push(frame: unknown): void {
    this.onmessage?.({ data: JSON.stringify(frame) });
  }

  /** Every block id this socket was asked to subscribe/unsubscribe. */
  blocksOf(op: string): string[] {
    return this.sent
      .map((item) => JSON.parse(item) as { op: string; blocks: Array<{ id: string }> })
      .filter((item) => item.op === op)
      .flatMap((item) => item.blocks.map((block) => block.id));
  }
}

/** The latest socket the shell opened. */
function lastSocket(): FakeSocket {
  return FakeSocket.made[FakeSocket.made.length - 1];
}

/** Installs a `fetch` that answers every read with one canned board. */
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

/**
 * Mounts the shell over the real page glob, optionally starting on `path`
 * (pushed before the mount, so the first render is already that route). A
 * `pages` set replaces the glob's routes for the mount.
 */
async function mountShell(
  path?: string,
  pages?: PageModules,
): Promise<{ wrapper: VueWrapper; pinia: Pinia }> {
  const pinia: Pinia = createPinia();
  setActivePinia(pinia);
  const router = createAppRouter(pages);
  if (path !== undefined) await router.push(path);
  const wrapper = mount(App, { global: { plugins: [pinia, router] } });
  await flushPromises();
  return { wrapper, pinia };
}

/** A boot block carrying the named blocks; everything else is empty. */
function bootOf(blocks: Boot["blocks"] | undefined): Boot {
  return { v: 1, builtAt: new Date().toISOString(), stale: false, blocks: blocks ?? {} };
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

/**
 * The pages the shell tests navigate between, declaring exactly what the real
 * `pages/*` slices declare (the ids are the slices' own exports, not copies),
 * so the expected id set is derived from the pages the test mounts.
 */
const livePages: PageModules = {
  "../../pages/overview/index.ts": {
    route: {
      path: "/overview",
      name: "overview",
      order: 10,
      labelKey: "tab.overview",
      blocks: [...OVERVIEW_BLOCKS],
    },
    component: page,
  },
  "../../pages/money/index.ts": {
    route: {
      path: "/money",
      name: "money",
      order: 30,
      labelKey: "tab.money",
      blocks: [...MONEY_BLOCKS],
    },
    component: page,
  },
};

/**
 * A page that has not migrated: it declares no `blocks` at all, which is the
 * only shape that still reads the whole board. Every page on disk declares
 * `blocks` after tasks 11-17, so this branch is reachable only through a
 * synthetic route - task 20 removes it together with `/api/state`.
 */
const unmigrated: PageModules = {
  "../../pages/legacy/index.ts": {
    route: { path: "/legacy", name: "legacy", order: 1, labelKey: "tab.overview" },
    component: page,
  },
};

/** The id set a page of `pages` declares: `meta.shell` plus its own blocks. */
function wantedBy(pages: PageModules, name: string): string[] {
  const found = Object.values(pages).find((module) => module.route.name === name);
  if (found === undefined) throw new Error(`no page named ${name}`);
  return liveIdsFor(found.route.blocks);
}

beforeEach(() => {
  document.body.innerHTML = "";
  window.location.hash = "";
  FakeSocket.made.length = 0;
  vi.stubGlobal("WebSocket", FakeSocket);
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

describe("the shell on /api/live", () => {
  it("subscribes meta.shell plus the overview page's six blocks on one socket", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const { wrapper } = await mountShell("/overview");

    // One socket, one subscription per id, and no `/api/state` read at all.
    expect(FakeSocket.made).toHaveLength(1);
    expect(fetchSpy).not.toHaveBeenCalled();
    const socket = lastSocket();
    socket.open();
    expect(socket.blocksOf("subscribe")).toEqual(["meta.shell", ...OVERVIEW_BLOCKS]);
    expect(wrapper.find("h1").text()).toBe("Harness dashboard");
    wrapper.unmount();
  });

  it("navigates as the difference of the two id sets, never re-subscribing the shell", async () => {
    const { wrapper } = await mountShell("/overview", livePages);
    const socket = lastSocket();
    socket.open();
    socket.sent.length = 0;

    // overview -> money: both pages are on `/api/live` now (tasks 14-16), so
    // the difference is computed from the two declarations, not guessed.
    const from = wantedBy(livePages, "overview");
    const to = wantedBy(livePages, "money");
    const dropped = from.filter((id) => !to.includes(id));
    const arrived = to.filter((id) => !from.includes(id));
    expect(dropped.length).toBeGreaterThan(0);
    expect(arrived.length).toBeGreaterThan(0);

    const router = wrapper.vm.$router as unknown as { push: (path: string) => Promise<void> };
    await router.push("/money");
    await flushPromises();

    expect(socket.blocksOf("unsubscribe")).toEqual(dropped);
    expect(socket.blocksOf("subscribe")).toEqual(arrived);
    // `meta.shell` is wanted by both routes: it is never re-subscribed.
    expect(socket.blocksOf("subscribe")).not.toContain("meta.shell");
    expect(FakeSocket.made).toHaveLength(1);
    wrapper.unmount();
  });

  it("reads the whole board only for a route that declares no blocks", async () => {
    const fetchSpy = vi.fn(
      async (path: string) =>
        new Response(
          JSON.stringify(
            String(path).includes("/api/otel/config")
              ? { grafanaBase: "http://grafana.test" }
              : { summary: { build: { status: "ok" } } },
          ),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
    );
    vi.stubGlobal("fetch", fetchSpy);

    // No `blocks` declared at all: the shell reads the whole board, once.
    const { wrapper } = await mountShell("/legacy", unmigrated);
    await flushPromises();

    const boardReads = () =>
      fetchSpy.mock.calls.filter(([path]) => String(path).startsWith("/api/state"));
    expect(boardReads()).toHaveLength(1);
    // The page declares no blocks, so the shell wants only the shell block.
    const socket = lastSocket();
    socket.open();
    expect(socket.blocksOf("subscribe")).toEqual(["meta.shell"]);
    wrapper.unmount();

    // `blocks: []` is the other side of the rule: a live page with no board
    // data (`/session` reads `/api/otel/*`) loads no snapshot at all.
    fetchSpy.mockClear();
    const live = await mountShell("/session");
    await flushPromises();
    expect(boardReads()).toHaveLength(0);
    live.wrapper.unmount();
  });

  it("subscribes only meta.shell on a `blocks: []` route and loads no snapshot", async () => {
    // live-dashboard task 17: observability, agents and session read
    // `/api/otel/*` instead of the board, so each of them declares an empty
    // block list - the declaration, not the page's own code, is what the shell
    // follows.
    const declared = new Map(
      Object.values(pageModules()).map((page) => [page.route.name, page.route.blocks]),
    );
    expect(declared.get("observability")).toEqual([]);
    expect(declared.get("agents")).toEqual([]);
    expect(declared.get("session")).toEqual([]);

    // The page still asks the server for the dashboard's address - that is
    // `/api/otel/config`, not a board read - so `fetch` answers it and the
    // assertion is about which paths were asked, not about `fetch` being idle.
    const fetchSpy = vi.fn(
      async (_path: string) =>
        new Response(JSON.stringify({ grafanaBase: "http://grafana.test" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchSpy);
    const { wrapper } = await mountShell("/session");
    await flushPromises();

    expect(FakeSocket.made).toHaveLength(1);
    const socket = lastSocket();
    socket.open();
    expect(socket.blocksOf("subscribe")).toEqual(["meta.shell"]);
    const asked = fetchSpy.mock.calls.map((call) => String(call[0]));
    expect(asked.some((path) => path.startsWith("/api/state"))).toBe(false);
    expect(wrapper.find('[data-block="session"]').exists()).toBe(true);
    wrapper.unmount();
  });

  it("shows the boot-stale banner and takes it down on the first live frame", async () => {
    const { wrapper, pinia } = await mountShell("/overview");
    const store = useAppState(pinia);
    // A boot block whose `meta.shell` is the version the server flagged stale.
    store.applyBoot(
      bootOf({
        "meta.shell": {
          revision: 1,
          at: "2026-11-20T12:00:00Z",
          data: { sources: {} },
          stale: true,
        },
      }),
    );
    await flushPromises();
    expect(wrapper.find("[data-boot-stale]").exists()).toBe(true);

    const socket = lastSocket();
    socket.open();
    socket.push({
      type: "block",
      block: "meta.shell",
      revision: 2,
      at: "2026-11-20T12:00:01Z",
      data: { sources: {} },
    });
    await flushPromises();
    expect(wrapper.find("[data-boot-stale]").exists()).toBe(false);
    wrapper.unmount();
  });

  it("spells the source-warnings line from the subscribed blocks' union", async () => {
    const { wrapper, pinia } = await mountShell("/overview");
    const store = useAppState(pinia);
    store.applyBlock({
      type: "block",
      block: "overview.kpi",
      revision: 3,
      at: "2026-11-20T12:00:00Z",
      data: { summary: { counts: {} } },
      warnings: ["spec-unreadable:<FIXTURE>"],
    });
    await flushPromises();
    expect(wrapper.text()).toContain("Source warnings (1): spec-unreadable:<FIXTURE>");
    wrapper.unmount();
  });

  it("lists the first four warnings and counts the rest, over the subscribed blocks", async () => {
    // Requirement 5.4: the banner is the union of the open page's block
    // warnings. Six distinct ones across two blocks - four spelled out, the
    // remaining two as the counter - and a repeat never doubles the count.
    const { wrapper, pinia } = await mountShell("/overview");
    const store = useAppState(pinia);
    store.applyBlock({
      type: "block",
      block: "overview.kpi",
      revision: 3,
      at: "2026-11-20T12:00:00Z",
      data: { summary: { counts: {} } },
      warnings: ["w-one", "w-two", "w-three", "w-four"],
    });
    // The same warning again in a sibling block stays one line, not two.
    store.applyBlock({
      type: "block",
      block: "overview.money",
      revision: 4,
      at: "2026-11-20T12:00:01Z",
      data: { summary: { money: {} } },
      warnings: ["w-four", "w-five", "w-six"],
    });
    await flushPromises();

    const banner = wrapper.findAll(".banner-warn").map((node) => node.text()).join("\n");
    expect(banner).toContain("Source warnings (6)");
    expect(banner).toContain("w-one\nw-two\nw-three\nw-four");
    expect(banner).toContain("\u2026 2 more");
    expect(banner).not.toContain("w-five\n");
    wrapper.unmount();
  });

  it("follows summary.build.status from the shell block: missing and stale name the command", async () => {
    const { wrapper, pinia } = await mountShell("/overview");
    const store = useAppState(pinia);

    store.applyBlock({
      type: "block",
      block: "meta.shell",
      revision: 1,
      at: "2026-11-20T12:00:00Z",
      data: { summary: { build: { status: "missing" } } },
    });
    await flushPromises();
    expect(wrapper.text()).toContain("client bundle is not built");
    wrapper.unmount();

    const second = await mountShell("/overview");
    useAppState(second.pinia).applyBlock({
      type: "block",
      block: "meta.shell",
      revision: 1,
      at: "2026-11-20T12:00:00Z",
      data: { summary: { build: { status: "stale", changed: ["a.ts", "b.ts"] } } },
    });
    await flushPromises();
    expect(second.wrapper.text()).toContain("out of date (2");
    second.wrapper.unmount();
  });

  it("reports a failed legacy read with the server's own message, over an empty board", async () => {
    serveBoard({ error: "store unreachable" }, 500);
    const { wrapper } = await mountShell("/legacy", unmigrated);
    await flushPromises();
    expect(wrapper.text()).toContain("Cannot load /api/state: store unreachable");
    wrapper.unmount();
  });
});

// The golden board still parses into a payload a legacy page can render: the
// shell's chrome is the same one, fed by `/api/state` on the routes that have
// not migrated. Asserting it here keeps the legacy branch honest; every page on
// disk has migrated, so the route is the synthetic one.
describe("the shell on the legacy board", () => {
  it("renders the golden board on a legacy route without throwing", async () => {
    serveBoard(golden);
    const { wrapper } = await mountShell("/legacy", unmigrated);
    await flushPromises();
    expect(wrapper.find("h1").text()).toBe("Harness dashboard");
    wrapper.unmount();
  });
});
