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
import { setLanguage } from "@/shared/i18n";

import SessionPage from "./SessionPage.vue";
import { route } from "./index";

const BASE = "http://grafana.local:3000";
const ID = "ses_42";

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
    // The trace link shows the query it will run, not the encoded pane.
    expect(links[1]!.text()).toBe(traceQlBySession(ID));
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

  it("negative: the tab's own address names no session and draws no links", async () => {
    vi.spyOn(api, "otelConfig").mockResolvedValue({ grafanaBase: BASE });
    const { wrapper } = await mountAt("/session");
    await flushPromises();

    expect(wrapper.text()).toContain("Сессия не выбрана");
    expect(wrapper.findAll("a")).toHaveLength(0);
  });
});
