// Owner test for the shell on `/api/live`: one socket, the open route's ids,
// and no other way for a page to get its data.
//
// One `it` per sentence of the shell contract:
//
//   * every page slice on disk declares `route.blocks` - that declaration is
//     the only thing the shell follows (task 20: the branch for a page that
//     declared none, and with it the snapshot read, is gone);
//   * the open route's declared blocks are subscribed on one socket -
//     `meta.shell` plus the page's own ids, and nothing else, with no board
//     read on any route;
//   * a navigation is the difference of the two id sets: the dropped blocks are
//     unsubscribed, the shared `meta.shell` is not re-subscribed;
//   * a route that declares `blocks: []` (the `/api/otel/*` pages) wants only
//     `meta.shell` and reads no board at all (live-dashboard task 17);
//   * the boot-stale banner (`app.bootStale`) is up while a block is the boot
//     version the server flagged, and the first live frame takes it down;
//   * the build banner and the source-warnings line still follow the board -
//     the warnings now being the union of the subscribed blocks' own.
//
// The socket is a fake in the global scope: the shell creates its client from
// the real `WebSocket`, exactly as the browser does, so the double has to stand
// where the browser's constructor stands. `fetch` stays a double: a board read
// anywhere here would be the defect this task removed (`/api/otel/config` is
// the one request a page still makes).

import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent, h } from "vue";

import { type Boot } from "@/shared/api";
import { useAppState } from "@/entities/app-state";
import { liveIdsFor } from "@/features/live";
import { t } from "@/shared/i18n";
import { MONEY_BLOCKS } from "@/pages/money";
import { OVERVIEW_BLOCKS } from "@/pages/overview";

import App from "./App.vue";
import { registerCatalogues } from "./i18n-register";
import { normaliseHash } from "./legacy-hash";
import { collectRoutes, collectTabs, createAppRouter, NAV_GROUPS, pageModules, type PageModules } from "./router";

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

/** The id set a page of `pages` declares: `meta.shell` plus its own blocks. */
function wantedBy(pages: PageModules, name: string): string[] {
  const found = Object.values(pages).find((module) => module.route.name === name);
  if (found === undefined) throw new Error(`no page named ${name}`);
  return liveIdsFor(found.route.blocks);
}

/** A `fetch` double that answers the one request a page may still make. */
function otelConfigOnly(): ReturnType<typeof vi.fn> {
  const spy = vi.fn(
    async () =>
      new Response(JSON.stringify({ grafanaBase: "http://grafana.test" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
  );
  vi.stubGlobal("fetch", spy);
  return spy;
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
    // A page that declares no group is still a tab, and says so: no `group`.
    expect(tabs.every((tab) => tab.group === undefined)).toBe(true);
  });

  it("skips a hidden tab and a redirect, and carries the group through", () => {
    const declared: PageModules = {
      "../../pages/overview/index.ts": {
        route: { path: "/overview", name: "overview", order: 10, labelKey: "tab.overview", group: "overview" },
        component: page,
      },
      "../../pages/session/index.ts": {
        route: { path: "/session/:id?", name: "session", order: 90, labelKey: "session.tab", nav: false },
        component: page,
      },
      "../../pages/agents/index.ts": {
        route: { path: "/agents", name: "agents", order: 40, labelKey: "tab.agents", redirect: "/observability" },
        component: page,
      },
      "../../pages/observability/index.ts": {
        route: { path: "/observability", name: "observability", order: 80, labelKey: "obs.tab", group: "telemetry" },
        component: page,
      },
    };

    // `nav: false` and `redirect` produce no tab; the routes still exist.
    const tabs = collectTabs(declared);
    expect(tabs.map((tab) => tab.name)).toEqual(["overview", "observability"]);
    expect(tabs.map((tab) => tab.group)).toEqual(["overview", "telemetry"]);

    const routes = collectRoutes(declared);
    // The redirect record is a forward with no component, even though the
    // slice carries one: a component here would mount the old view.
    const agents = routes.find((record) => record.name === "agents");
    expect(agents).toEqual({ path: "/agents", name: "agents", redirect: "/observability" });
    expect(agents).not.toHaveProperty("component");
    // The hidden page keeps its route and its view.
    expect(routes.find((record) => record.name === "session")).toHaveProperty("component");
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

  it("lays the real pages out in the design's order, with the groups it names", () => {
    // Requirement 1.1/1.2 over the slices on disk: overview first, four groups
    // in `NAV_GROUPS` order, and the two exception pages absent from the strip
    // while their routes stay.
    const tabs = collectTabs(pageModules());
    expect(tabs.map((tab) => tab.name)).toEqual([
      "overview",
      "tasks",
      "specs",
      "projects",
      "money",
      "rules",
      "review",
      "evals",
      "observability",
      "agents",
    ]);
    expect(tabs.map((tab) => tab.group)).toEqual([
      "overview",
      "work",
      "work",
      "work",
      "work",
      "harness",
      "harness",
      "harness",
      "telemetry",
      "telemetry",
    ]);
    // `NAV_GROUPS` is the one ordered list, and the pages do not invent keys.
    const known = new Set(NAV_GROUPS.map((group) => group.key));
    for (const tab of tabs) expect(known.has(tab.group as never)).toBe(true);

    // Every tab's label is a sentence the loaded catalogue really has - the
    // specs page included, whose label is the owner's own word.
    for (const tab of tabs) expect(t(tab.labelKey)).not.toBe(tab.labelKey);
    expect(t("tab.specs")).toBe("Specs");

    // The hidden page keeps its route, and «Агенты» is a page again: the record
    // carries a component and no redirect (agents-page R1.1, D-2).
    const routes = collectRoutes(pageModules());
    expect(routes.find((record) => record.name === "session")).toHaveProperty("component");
    const agents = routes.find((record) => record.name === "agents");
    expect(agents).toMatchObject({ path: "/agents", name: "agents" });
    expect(agents).toHaveProperty("component");
    expect(agents).not.toHaveProperty("redirect");
  });

  it("sends #/agents to its own page, not to the observability forward", async () => {
    const router = createAppRouter(pageModules());
    await router.push(normaliseHash("#/agents"));
    expect(router.currentRoute.value.path).toBe("/agents");
  });
});

describe("the shell on /api/live", () => {
  it("every page on disk declares its blocks - the only source the shell follows", () => {
    // Task 20's contract: with the snapshot path gone there is no page left to
    // read a board for, so every slice names its ids (`[]` for `/api/otel/*`).
    const pages = pageModules();
    expect(Object.keys(pages).length).toBeGreaterThan(0);
    for (const [file, module] of Object.entries(pages)) {
      expect(Array.isArray(module.route.blocks), `${file} declares route.blocks`).toBe(true);
    }
  });

  it("subscribes meta.shell plus the overview page's six blocks on one socket", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const { wrapper } = await mountShell("/overview");

    // One socket, one subscription per id, and no board read at all.
    expect(FakeSocket.made).toHaveLength(1);
    expect(fetchSpy).not.toHaveBeenCalled();
    const socket = lastSocket();
    socket.open();
    expect(socket.blocksOf("subscribe")).toEqual(["meta.shell", ...OVERVIEW_BLOCKS]);
    // The page's name is the shell's `h2`; the application's name moved out of
    // the markup into `document.title` and the header's `aria-label`.
    expect(wrapper.find("h1").exists()).toBe(false);
    expect(wrapper.find("h2[data-view-title]").text()).toBe("Overview");
    expect(wrapper.find(".top-bar").attributes("aria-label")).toBe("Harness dashboard");
    wrapper.unmount();
  });

  it("navigates as the difference of the two id sets, never re-subscribing the shell", async () => {
    const { wrapper } = await mountShell("/overview", livePages);
    const socket = lastSocket();
    socket.open();
    socket.sent.length = 0;

    // overview -> money: both pages are on `/api/live`, so the difference is
    // computed from the two declarations, not guessed.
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

  it("reads no board on any route: the socket is the only source", async () => {
    // The negative this task owns: navigating the whole tab strip makes no
    // request for a board document - the only reads allowed are a page's own
    // `/api/otel/*` calls.
    const fetchSpy = otelConfigOnly();
    const { wrapper } = await mountShell("/overview");
    await flushPromises();

    const router = wrapper.vm.$router as unknown as { push: (path: string) => Promise<void> };
    for (const path of ["/money", "/tasks", "/projects", "/rules", "/review", "/evals", "/observability", "/agents", "/session"]) {
      await router.push(path);
      await flushPromises();
    }

    const asked = fetchSpy.mock.calls.map((call) => String(call[0]));
    // Whatever the pages asked for, none of it is a board document.
    expect(asked.filter((path) => path.includes("/state"))).toEqual([]);
    wrapper.unmount();
  });

  it("subscribes only meta.shell on a `blocks: []` route and loads no snapshot", async () => {
    // live-dashboard task 17: observability and session read `/api/otel/*`
    // instead of the board, so each of them declares an empty block list - the
    // declaration, not the page's own code, is what the shell follows. «Агенты»
    // is not one of them any more: it names the two blocks it draws
    // (agents-page R1.2, R7.2).
    const declared = new Map(
      Object.values(pageModules()).map((page) => [page.route.name, page.route.blocks]),
    );
    expect(declared.get("observability")).toEqual([]);
    expect(declared.get("agents")).toEqual(["agents.summary", "agents.presence"]);
    expect(declared.get("session")).toEqual([]);

    // The page still asks the server for the dashboard's address - that is
    // `/api/otel/config`, not a board read - so `fetch` answers it and the
    // assertion is about which paths were asked, not about `fetch` being idle.
    const fetchSpy = otelConfigOnly();
    const { wrapper } = await mountShell("/session");
    await flushPromises();

    expect(FakeSocket.made).toHaveLength(1);
    const socket = lastSocket();
    socket.open();
    expect(socket.blocksOf("subscribe")).toEqual(["meta.shell"]);
    const asked = fetchSpy.mock.calls.map((call) => String(call[0]));
    expect(asked.some((path) => path.includes("/state"))).toBe(false);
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
    // The build failure is an `error`: the strip takes it, with `banner-error`.
    expect(second.wrapper.find(".status-strip .banner-error").exists()).toBe(true);
    expect(second.wrapper.find(".status-strip .banner-warn").exists()).toBe(false);
    second.wrapper.unmount();
  });
});

describe("the shell's own chrome", () => {
  it("draws both navigations, four groups in the rail, and no tab strip of the old kind", async () => {
    const { wrapper } = await mountShell("/overview");
    // Both are mounted; the stylesheet decides which one is visible at a
    // width, so a DOM test can see both without emulating a media query.
    expect(wrapper.find("aside.nav-rail").exists()).toBe(true);
    expect(wrapper.find("nav.nav-strip").exists()).toBe(true);
    expect(wrapper.find("nav.tabs").exists()).toBe(false);

    // Four groups in `NAV_GROUPS` order, each with its caption from the catalogue.
    const captions = wrapper.findAll(".nav-rail .nav-group__label").map((node) => node.text());
    expect(captions).toEqual(NAV_GROUPS.map((group) => t(group.labelKey)));

    // Every tab the collector produced has exactly one link in the rail, and
    // the open page is the one marked.
    const tabs = collectTabs(pageModules());
    expect(wrapper.findAll(".nav-rail .nav-item")).toHaveLength(tabs.length);
    expect(wrapper.find('.nav-rail .nav-item[aria-selected="true"]').text()).toContain("Overview");
    wrapper.unmount();
  });

  it("names the open page in an h2 above the view, and draws no h1", async () => {
    const { wrapper } = await mountShell("/overview");
    expect(wrapper.find("h1").exists()).toBe(false);
    expect(wrapper.find("h2[data-view-title]").text()).toBe("Overview");
    // The title follows the route.
    const router = wrapper.vm.$router as unknown as { push: (path: string) => Promise<void> };
    await router.push("/money");
    await flushPromises();
    expect(wrapper.find("h2[data-view-title]").text()).toBe("Money");
    wrapper.unmount();
  });

  it("reports the transport from its three states, and the strip only for warn/error", async () => {
    const { wrapper, pinia } = await mountShell("/overview");
    const store = useAppState(pinia);
    const badge = wrapper.find(".freshness");
    expect(badge.exists()).toBe(true);
    // No boot document yet, socket not open: connecting, no hook, no moment.
    expect(badge.attributes("data-freshness")).toBe("connecting");
    expect(badge.find("[data-boot-stale]").exists()).toBe(false);
    // Nothing to report: the strip is absent, not empty.
    expect(wrapper.find(".status-strip").exists()).toBe(false);

    // A boot document older than the server's own 300 s mark. The socket opens,
    // so the transport is live - even though the only value on screen is the
    // boot one, which the hook marks. Nothing calls that a cache any more.
    store.applyBoot({
      v: 1,
      builtAt: new Date(Date.now() - 400_000).toISOString(),
      stale: true,
      blocks: {
        "meta.shell": {
          revision: 1,
          at: "2026-11-20T12:00:00Z",
          data: { sources: {}, summary: { build: { status: "ok" } } },
          stale: true,
        },
      },
    });
    lastSocket().open();
    await flushPromises();
    expect(wrapper.find(".freshness").attributes("data-freshness")).toBe("live");
    expect(wrapper.find(".freshness[data-boot-stale]").exists()).toBe(true);
    expect(wrapper.find(".freshness").text()).not.toContain("кэш");
    // An indicator is never `warn`: the strip stays empty for it (R2.1).
    expect(wrapper.find(".status-strip").exists()).toBe(false);
    wrapper.unmount();
  });
});
