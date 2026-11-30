// Owner test for the «Агенты» page (`agents-page` R1.4, R2.x-R5.x as composed,
// R7.3, `testing strategy`: four sections from block fixtures, the window from
// `windowDays`, the empty states).
//
// The board is seeded the way the shell seeds it - `applyBoot` with the page's
// two blocks - and every read below runs through the real store, the real
// `blockState` rule and the real widgets, so what this file asserts is what a
// reader sees on `#/agents`.
//
// One `it` per acceptance sentence:
//
//   * the four sections render, in the design's order, from the two blocks;
//   * the productivity caption is the block's `windowDays` value;
//   * `summary.presence` answering while `summary.agents` does not (and the
//     reverse) leaves the other sections drawing - the design's error table;
//   * an empty journal and an empty matrix say so, and the page never falls
//     into a blank;
//   * a block that answered with an error frame shows its code beside the
//     section instead of replacing the page;
//   * a failure is an answer: two failed blocks draw their sections in the
//     failed state instead of leaving the page waiting on the socket;
//   * before the first block the page is quiet.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick } from "vue";
import { createPinia, setActivePinia, type Pinia } from "pinia";

import { useAppState } from "@/entities/app-state";
import type { Boot } from "@/shared/api";
import { setLanguage } from "@/shared/i18n";

import AgentsPage from "./AgentsPage.vue";

const AT = "2026-11-30T12:00:00Z";

/** `summary.presence` as the merged presence block writes it. */
const PRESENCE = {
  thresholdMinutes: 10,
  rows: [
    {
      agent: "ui-polisher",
      role: "ui",
      runtime: "opencode",
      models: ["opencode-go/deepseek-v4.1-flash"],
      repo: "harness-dashboard",
      spec: "agents-page",
      taskKey: "1",
      ageMinutes: 3,
      active: true,
      liveness: "alive",
      subagent: false,
      parentSessionId: null,
    },
  ],
  matrix: [{ agent: "ui-polisher", repo: "harness-dashboard", sessions: 1200, live: 2 }],
};

/** `summary.agents` as the merged summary block writes it. */
const AGENTS = {
  windowDays: 30,
  roles: [
    {
      name: "ui-polisher",
      dispatches: 40,
      failed: 4,
      p50Minutes: 10.4,
      p90Minutes: 22.8,
      tasks: 12,
      merged: 11,
      rub: 1000,
      credits: 2,
      gates: { approved: 30, total: 40 },
      toolErrorsPerSession: 0.5,
      lastUsed: "2026-11-30T10:00:00Z",
      models: { profile: "opencode-go/deepseek-v4.1-flash", used: "opencode-go/deepseek-v4.1-flash" },
      profiles: [{ path: "opencode.jsonc:agents.ui-polisher", model: "x", skills: ["impeccable"] }],
    },
  ],
};

/** One block's data, as the collector's `data` carries it. */
function summaryData(): Record<string, unknown> {
  return { summary: { agents: AGENTS } };
}
function presenceData(): Record<string, unknown> {
  return { summary: { presence: PRESENCE } };
}

/** A boot document over the blocks the caller lists, in one order. */
function bootOf(blocks: Record<string, Record<string, unknown>>): Boot {
  const entries = Object.entries(blocks).map(([id, data], index) => [
    id,
    { revision: index + 1, at: AT, stale: false, data },
  ]);
  return { v: 1, builtAt: AT, stale: false, blocks: Object.fromEntries(entries) };
}

/** Both blocks, the normal case. */
function fullBoot(): Boot {
  return bootOf({ "agents.summary": summaryData(), "agents.presence": presenceData() });
}

let wrapper: VueWrapper | null = null;
let pinia: Pinia;

function mountPage(boot: Boot | null): VueWrapper {
  pinia = createPinia();
  setActivePinia(pinia);
  const store = useAppState();
  if (boot !== null) store.applyBoot(boot);
  wrapper = mount(AgentsPage, { global: { plugins: [pinia] } });
  return wrapper;
}

/** The store behind the mounted page. */
function boardOf(): ReturnType<typeof useAppState> {
  return useAppState(pinia);
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
});

afterEach(() => {
  wrapper?.unmount();
  wrapper = null;
  document.body.innerHTML = "";
});

describe("the four sections", () => {
  it("renders them from the two blocks, in the design's order", async () => {
    const page = mountPage(fullBoot());
    await nextTick();

    const headings = page.findAll("section.panel h2").map((node) => node.text());
    expect(headings).toEqual([
      "Сейчас работают",
      "Продуктивность",
      "Профили и модели",
      "Карта проектов",
    ]);

    // And in document order, not merely in the array.
    const sections = page.findAll("section.panel");
    for (let index = 1; index < sections.length; index += 1) {
      expect(
        sections[index - 1]!.element.compareDocumentPosition(sections[index]!.element) &
          Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
    }

    // The presence row and the matrix cell are drawn from their own block.
    expect(page.find("[data-presence-agent]").text()).toBe("ui-polisher");
    expect(page.find(".agents-projects__sessions").text()).toBe("1\u00a0200");
    // The productivity table is drawn from the summary block.
    expect(page.find('[data-role="ui-polisher"] [data-cell="failed"]').text()).toBe(
      "4 из 40 · 10 %",
    );
  });

  it("takes the productivity window from `windowDays`, not from a literal", async () => {
    const page = mountPage(fullBoot());
    await nextTick();
    expect(page.find("[data-productivity-window]").text()).toBe("окно: 30 дн.");
    expect(page.text()).not.toContain("30 дней");
  });
});

describe("one block without the other", () => {
  it("draws the presence sections while `summary.agents` has not arrived", async () => {
    const page = mountPage(bootOf({ "agents.presence": presenceData() }));
    await nextTick();

    // Works: the journal's row and the matrix.
    expect(page.find("[data-presence-agent]").text()).toBe("ui-polisher");
    expect(page.find(".agents-projects__sessions").text()).toBe("1\u00a0200");
    // Waits: productivity is in its loading state, and no profile panel exists
    // for a block that has not answered.
    expect(page.find('[data-widget="agents-productivity"]').attributes("data-productivity-state")).toBe(
      "loading",
    );
    expect(page.find('[data-widget="agents-profiles"]').exists()).toBe(false);
  });

  it("draws the productivity sections while `summary.presence` has not arrived", async () => {
    const page = mountPage(bootOf({ "agents.summary": summaryData() }));
    await nextTick();

    expect(page.find('[data-role="ui-polisher"] [data-cell="dispatches"]').text()).toBe("40");
    expect(page.find("[data-widget=\"agents-profiles\"]").exists()).toBe(true);
    // The presence block's two sections are both waiting on it.
    expect(page.find('[data-widget="agents-presence"]').attributes("data-presence-state")).toBe("loading");
    expect(page.find('[data-widget="agents-projects"]').attributes("data-projects-state")).toBe("loading");
  });

  it("keeps the page alive when a block answers with an error frame", async () => {
    const page = mountPage(bootOf({ "agents.presence": presenceData() }));
    await nextTick();

    boardOf().applyError({
      type: "error",
      block: "agents.summary",
      code: "collector_failed",
      message: "boom",
    });
    await nextTick();

    const productivity = page.find('[data-widget="agents-productivity"]');
    expect(productivity.attributes("data-productivity-state")).toBe("failed");
    expect(productivity.text()).toContain("Продуктивность недоступна.");
    expect(productivity.find("[data-block-error]").attributes("data-block-error")).toBe(
      "collector_failed",
    );
    // The other block's sections did not blink.
    expect(page.find("[data-presence-agent]").exists()).toBe(true);
  });

  it("draws the failed sections when both blocks fail, instead of waiting", async () => {
    const page = mountPage(null);
    await nextTick();
    // Nothing has answered: the page is quiet.
    expect(page.find("[data-agents-pending]").exists()).toBe(true);

    boardOf().applyError({
      type: "error",
      block: "agents.summary",
      code: "summary_failed",
      message: "boom",
    });
    boardOf().applyError({
      type: "error",
      block: "agents.presence",
      code: "presence_failed",
      message: "boom",
    });
    await nextTick();

    // A failure is an answer: "not arrived yet" ended, and each section says
    // which block failed and with which code.
    expect(page.find("[data-agents-pending]").exists()).toBe(false);
    expect(page.find('[data-widget="agents-presence"]').attributes("data-presence-state")).toBe("failed");
    expect(page.find('[data-widget="agents-productivity"]').attributes("data-productivity-state")).toBe(
      "failed",
    );
    expect(
      page.find('[data-widget="agents-presence"] [data-block-error]').attributes("data-block-error"),
    ).toBe("presence_failed");
    expect(
      page
        .find('[data-widget="agents-productivity"] [data-block-error]')
        .attributes("data-block-error"),
    ).toBe("summary_failed");
  });

  it("draws a failed block while the other one has still answered nothing", async () => {
    const page = mountPage(null);
    boardOf().applyError({
      type: "error",
      block: "agents.summary",
      code: "summary_failed",
      message: "boom",
    });
    await nextTick();

    expect(page.find("[data-agents-pending]").exists()).toBe(false);
    expect(page.find('[data-widget="agents-productivity"]').attributes("data-productivity-state")).toBe(
      "failed",
    );
    // The presence block has neither arrived nor failed: its sections wait.
    expect(page.find('[data-widget="agents-presence"]').attributes("data-presence-state")).toBe("loading");
    expect(page.find('[data-widget="agents-projects"]').attributes("data-projects-state")).toBe("loading");
  });
});

describe("the empty states", () => {
  it("says the journal is empty and the matrix is empty, instead of a blank", async () => {
    const page = mountPage(
      bootOf({
        "agents.summary": summaryData(),
        "agents.presence": { summary: { presence: { thresholdMinutes: 10, rows: [], matrix: [] } } },
      }),
    );
    await nextTick();

    expect(page.find("[data-presence-empty]").text()).toBe("Журнал пуст: ни одной сессии.");
    expect(page.find("[data-projects-empty]").text()).toBe(
      "Матрица пуста: ни одной пары «агент × проект».",
    );
    expect(page.find('[data-role="ui-polisher"]').exists()).toBe(true);
  });

  it("is quiet before the first block, and shows no section yet", () => {
    const page = mountPage(null);
    expect(page.find("[data-agents-pending]").text()).toBe("Читаю доску…");
    expect(page.find("[data-agents-page]").exists()).toBe(false);
    expect(page.findAll("section.panel")).toHaveLength(0);
  });
});
