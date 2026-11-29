// Owner test for `pages/session` (frontend-vue task 18, R10.4, R11.1).
//
// One `it` per acceptance sentence:
//
//   * `#/session/<id>` shows the two links the retired drill-down became: the
//     token dashboard with the id bound, and Explore over Tempo with the
//     session's TraceQL - both expected through the entity's own builders,
//     whose grammar is that slice's test, not this one's;
//   * negative: `grafanaBase === null` - both links are hidden, the block
//     says «Grafana недоступна», and the page still works (the id stays);
//   * negative: the tab's own address, with no id, names no session and
//     draws no links.
//
// The router is a local one over this page's own route record, mirroring
// what `app/router.ts` collects from it: a page test may not reach into the
// `app` layer, and does not need to - the record's shape is the contract.

import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createRouter, createWebHashHistory, type Router } from "vue-router";

import { exploreUrl, resetGrafanaBase, tokensDashboardUrl, traceQlBySession } from "@/entities/grafana-link";
import * as api from "@/shared/api";
import { registerMessages, setLanguage } from "@/shared/i18n";

import SessionPage from "./SessionPage.vue";
import { route } from "./index";

const BASE = "http://grafana.local:3000";
const ID = "ses_42";

/**
 * The two sentences this page reuses from the observability slice, registered
 * with the values the catalogue carries: the page prints them by key, and a
 * page test may not import another slice's file (FSD, R2.3) - nor does the app,
 * which registers every catalogue in one walk before the first render.
 */
const FOREIGN = {
  ru: { "obs.tab": "Наблюдаемость", "obs.grafana.down": "Grafana недоступна" },
  en: { "obs.tab": "Observability", "obs.grafana.down": "Grafana is unreachable" },
};
registerMessages("ru", FOREIGN.ru);
registerMessages("en", FOREIGN.en);

/** The page under its own route record, at the path the reader addresses. */
async function mountAt(path: string): Promise<{ wrapper: VueWrapper; router: Router }> {
  const router = createRouter({
    history: createWebHashHistory(),
    routes: [{ path: route.path, name: route.name, component: SessionPage }],
  });
  await router.push(path);
  const wrapper = mount(SessionPage, { global: { plugins: [router] } });
  await flushPromises();
  return { wrapper, router };
}

beforeEach(() => {
  document.body.innerHTML = "";
  window.location.hash = "";
  setLanguage("ru");
  resetGrafanaBase();
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

describe("SessionPage: the two links", () => {
  it("binds both links to the routed session id", async () => {
    vi.spyOn(api, "otelConfig").mockResolvedValue({ grafanaBase: BASE });
    const { wrapper } = await mountAt(`/session/${ID}`);
    await flushPromises();

    expect(wrapper.text()).toContain(`Сессия ${ID}`);

    const links = wrapper.findAll('[data-block="session"] a');
    expect(links).toHaveLength(2);
    expect(links[0]!.attributes("href")).toBe(tokensDashboardUrl(BASE, ID));
    expect(links[1]!.attributes("href")).toBe(
      exploreUrl(BASE, { datasource: "tempo", expr: traceQlBySession(ID) }),
    );
    // The trace card shows its name, not the encoded pane; the TraceQL query
    // it will run is the card's title, where it is still readable.
    expect(links[1]!.text()).toContain("Спаны сессии");
    expect(links[1]!.attributes("title")).toBe(traceQlBySession(ID));
    // R12.2: neither door prints a bare URL as its text - the address is the
    // `href`, where a reader does not have to read it.
    for (const link of links) {
      expect(link.text()).not.toContain("http");
    }
  });

  it("negative: grafanaBase === null hides both links, says «Grafana недоступна», and the id stays", async () => {
    vi.spyOn(api, "otelConfig").mockRejectedValue(new Error("stack down"));
    const { wrapper } = await mountAt(`/session/${ID}`);
    await flushPromises();

    expect(wrapper.text()).toContain("Grafana недоступна");
    expect(wrapper.findAll("a")).toHaveLength(0);
    // Still works: the page says what it was opened for.
    expect(wrapper.text()).toContain(ID);
  });

  it("negative: the route's own address says where sessions are picked, and links to the list", async () => {
    vi.spyOn(api, "otelConfig").mockResolvedValue({ grafanaBase: BASE });
    const { wrapper } = await mountAt("/session");
    await flushPromises();

    // R12.3: the sentence names the list, never the URL syntax.
    expect(wrapper.text()).toContain("Выберите сессию из списка в «Наблюдаемости»");
    expect(wrapper.text()).not.toContain("#/session/");

    // Exactly one door, and it is the session list: no Grafana link exists
    // while nothing is bound (a dashboard without a session would be a lie).
    const links = wrapper.findAll("a");
    expect(links).toHaveLength(1);
    expect(links[0]!.attributes("href")).toBe("#/observability");
    expect(wrapper.find('[data-grafana-link]').exists()).toBe(false);
  });
});
