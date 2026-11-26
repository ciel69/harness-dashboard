// Owner test for `pages/agents` (frontend-vue task 18, R9.7, R10.1-10.3, R11.1).
//
// One `it` per acceptance sentence:
//
//   * the page renders over a payload that carries none of the blocks the old
//     agents screen read - the golden fixture already lacks every one of the
//     four - and no agent-KPI table is anywhere in the DOM, while the banner
//     names the three dropped things on the page itself;
//   * with a Grafana base, the links block carries the token dashboard link;
//   * negative: `grafanaBase === null` - the block says «Grafana недоступна»,
//     no link is drawn, and the page still works (the view still queries);
//   * the window the page hands the view rolls with the clock: six hours,
//     step 90, ending at now.
//
// The board is served through the store the way the shell serves it (a
// stubbed transport, the golden fixture); the OTel calls are spies, as in the
// widget's own test - this page owns what it asks for, not how a chart draws
// an answer, and the URL grammar is `entities/grafana-link`'s own test.

import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAppState, type StatePayload } from "@/entities/app-state";
import { resetGrafanaBase, tokensDashboardUrl } from "@/entities/grafana-link";
import type { OtelQueryResult } from "@/shared/api";
import * as api from "@/shared/api";
import { setLanguage } from "@/shared/i18n";
import goldenRaw from "@golden/state.json?raw";

import AgentsPage from "./AgentsPage.vue";

/** The golden board, parsed once: data here, not a literal type. */
const golden = JSON.parse(goldenRaw) as StatePayload;

const BASE = "http://grafana.local:3000";

/** An answer the stack could have given: a window with nothing in it. */
function emptyMatrix(): OtelQueryResult {
  return { status: "success", data: { resultType: "matrix", result: [] } };
}

/** Answers every transport read with one canned board, as `app.test.ts` does. */
function serveBoard(body: unknown): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(JSON.stringify(body), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    ),
  );
}

/** The board loaded into the store, and the page mounted over it. */
async function mountOverBoard(): Promise<VueWrapper> {
  const pinia = createPinia();
  setActivePinia(pinia);
  const board = useAppState();
  await board.loadAll();
  return mount(AgentsPage, { global: { plugins: [pinia] } });
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
  resetGrafanaBase();
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("AgentsPage: the sessions view, the way in, and what was dropped", () => {
  it("renders over a payload with none of the dropped blocks: the view is there, no KPI table is", async () => {
    serveBoard(golden);
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(emptyMatrix());
    vi.spyOn(api, "otelConfig").mockResolvedValue({ grafanaBase: BASE });

    const wrapper = await mountOverBoard();
    await flushPromises();

    // The sessions view owns the page; the dropped screens own nothing.
    expect(wrapper.find('[data-widget="otel-sessions"]').exists()).toBe(true);
    expect(wrapper.find("table").exists()).toBe(false);
    // The banner names what the release dropped - explicitly, on the page.
    expect(wrapper.text()).toContain("Снято в этом выпуске");
    expect(wrapper.text()).toContain("KPI агентов по рубрике");
    expect(wrapper.text()).toContain("Матрица «агент × проект»");
    expect(wrapper.text()).toContain("Классификация логов провайдера");
  });

  it("carries the token dashboard link when the config answers", async () => {
    vi.spyOn(api, "otelQueryRange").mockResolvedValue(emptyMatrix());
    vi.spyOn(api, "otelConfig").mockResolvedValue({ grafanaBase: BASE });

    const wrapper = mount(AgentsPage);
    await flushPromises();

    const link = wrapper.find('[data-block="grafana"] a');
    expect(link.exists()).toBe(true);
    // The page and the test agree through the entity's public builder: the
    // one dashboard the stack provisions, with no session bound.
    expect(link.attributes("href")).toBe(tokensDashboardUrl(BASE));
    expect(wrapper.text()).toContain("Токены по типам — Grafana");
  });

  it("negative: grafanaBase === null says «Grafana недоступна», hides the links, and the page still works", async () => {
    const query = vi.spyOn(api, "otelQueryRange").mockResolvedValue(emptyMatrix());
    vi.spyOn(api, "otelConfig").mockRejectedValue(new Error("stack down"));

    const wrapper = mount(AgentsPage);
    await flushPromises();

    expect(wrapper.text()).toContain("Grafana недоступна");
    expect(wrapper.find('[data-block="grafana"] a').exists()).toBe(false);
    // Still works: the sessions view went on querying over its own window.
    expect(query).toHaveBeenCalled();
  });

  it("hands the view a six-hour window ending at the clock, at the design's step", async () => {
    const query = vi.spyOn(api, "otelQueryRange").mockResolvedValue(emptyMatrix());
    vi.spyOn(api, "otelConfig").mockResolvedValue({ grafanaBase: BASE });

    mount(AgentsPage);
    await flushPromises();

    const asked = query.mock.calls[0]?.[1];
    expect(asked).toBeDefined();
    expect(asked!.step).toBe(90);
    expect(asked!.end - asked!.start).toBe(6 * 60 * 60);
    expect(Math.abs(asked!.end - Math.floor(Date.now() / 1000))).toBeLessThanOrEqual(5);
  });
});
