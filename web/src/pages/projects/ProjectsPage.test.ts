// Owner test for the «Проекты» page (live-dashboard task 15): the index, the
// detail route, the deep route's spec card, and every acceptance negative -
// now on `/api/live`.
//
// The store is seeded the way the shell seeds it: `applyBoot` with the three
// blocks the slice declares (`pages/projects/index.ts`), never a whole
// board document. The board is then mounted behind a real hash router
// with the route the slice declares, so the deep route is exercised exactly as
// the collector will register it (`:repo(.*)?` carrying the whole tail, the
// page splitting the `/spec/` segment). The catalogues are registered with the
// same glob the app's single loader uses, because a page test may not import
// from the `app` layer above it.
//
// Every figure the page prints comes from exactly one block, and one `it` per
// acceptance sentence pins that:
//
//   * the golden index, from the `projects.list` frame: one card, money from
//     priced rows only, the spec count with the undispatched called out (that
//     note is `overview.specs`) and the legacy link shape;
//   * the detail route, from `projects.list` + `overview.specs` + `tasks.rows`:
//     the four KPI cards, both spec tables, the per-day merges chart from the
//     repo's own `ledger` rows;
//   * the deep route `projects/demo-showcase/spec/demo-green` opens the spec
//     card, with the golden's volatile fields read as absent;
//   * a spec the project does not have names itself in the not-found sentence;
//   * an unknown repo shows the legacy empty state;
//   * a repo without dated `tasks.rows` rows draws the chart's empty sentence,
//     not an axis of zeros, and the page stays upright (the acceptance
//     negative: no `tasks.rows` - the repo's row list is empty, no crash);
//   * a board that has not arrived as blocks is not read at all: the page has
//     its quiet state (requirement 5.9 - `store.has`, never `data !== null`).

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick } from "vue";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { createRouter, createWebHashHistory, type Router } from "vue-router";

import { useAppState } from "@/entities/app-state";
import type { StatePayload } from "@/entities/app-state";
import { registerMessages } from "@/shared/i18n";
import type { EChartsType } from "@/shared/ui/chart";
import { ProjectChart } from "@/widgets/money-charts";

import goldenRaw from "@golden/state.json?raw";
import ProjectsPage from "./ProjectsPage.vue";

/** The golden board, parsed once: 200 KB of JSON is data here, not a type. */
const golden = JSON.parse(goldenRaw) as StatePayload;

/** Every catalogue file under `web/src`, as Vite sees it: the same union the
 *  app's single loader registers in production (legacy table and slices). */
const CATALOGUES = import.meta.glob<{ default: Record<string, string> }>("../../**/i18n/*.json", {
  eager: true,
});

/** The locale a catalogue file's name carries, or `null` for any other file. */
function localeOf(file: string): "en" | "ru" | null {
  const base = file.slice(file.lastIndexOf("/") + 1);
  if (base === "en.json" || base.endsWith(".en.json")) return "en";
  if (base === "ru.json" || base.endsWith(".ru.json")) return "ru";
  return null;
}

for (const [file, module] of Object.entries(CATALOGUES).sort(([left], [right]) =>
  left.localeCompare(right),
)) {
  const locale = localeOf(file);
  if (locale !== null) registerMessages(locale, module.default);
}

/** A board slice as a mutable record. */
type Board = Record<string, unknown>;

/** The board's `summary`, as a record. */
function summaryOf(board: Board): Board {
  return { ...((board["summary"] as Board | undefined) ?? {}) };
}

/** The `summary` paths a block carries, as that block's `data`. */
function slice(board: Board, keys: readonly string[]): Board {
  const summary = summaryOf(board);
  const out: Board = {};
  for (const key of keys) if (key in summary) out[key] = summary[key];
  return { summary: out };
}

/**
 * The three blocks the page declares, each cut from the golden board along the
 * `carries` the design's registry table gives it:
 *
 *   * `projects.list` -> `summary.projects`, `summary.specs`;
 *   * `overview.specs` -> `summary.specsOnDisk`;
 *   * `tasks.rows` -> the top-level `ledger`.
 */
const BLOCK_CUTS: ReadonlyArray<readonly [string, (board: Board) => Board]> = [
  ["projects.list", (board) => slice(board, ["projects", "specs"])],
  ["overview.specs", (board) => slice(board, ["specsOnDisk"])],
  ["tasks.rows", (board) => ({ ledger: Array.isArray(board["ledger"]) ? board["ledger"] : [] })],
  ["budget.summary", (board) => slice(board, ["specBudget"])],
];

/** The boot block: every declared block except the ones `skip` names. */
function bootOf(
  board: Board | null,
  skip: readonly string[] = [],
): {
  v: 1;
  builtAt: string;
  stale: boolean;
  blocks: Record<string, { revision: number; at: string; data: Board; stale: boolean }>;
} | null {
  if (board === null) return null;
  const at = "2026-11-20T12:00:00Z";
  const blocks: Record<string, { revision: number; at: string; data: Board; stale: boolean }> = {};
  let revision = 1;
  for (const [id, cut] of BLOCK_CUTS) {
    if (skip.includes(id)) continue;
    blocks[id] = { revision: revision++, at, stale: false, data: cut(board) };
  }
  return { v: 1, builtAt: at, stale: false, blocks };
}

/** The mounted wrappers `afterEach` unmounts, so no store outlives a test. */
const mounted: VueWrapper[] = [];

/**
 * The page over a fresh store and a fresh router at `path`.
 *
 * The store is seeded from block frames (`applyBoot`), the way the shell seeds
 * it in production - a migrated page's data is block data, never a snapshot.
 * The route record is the slice's own declaration (`pages/projects/index.ts`),
 * with the collector's catch-all behind it so the router's initial location
 * has somewhere to be - the same shape the app assembles.
 */
async function mountProjects(
  board: Board | null,
  path: string,
  skip: readonly string[] = [],
): Promise<VueWrapper> {
  const pinia: Pinia = createPinia();
  setActivePinia(pinia);
  const boot = bootOf(board, skip);
  if (boot !== null) useAppState().applyBoot(boot);
  const router: Router = createRouter({
    history: createWebHashHistory(),
    routes: [
      { path: "/projects/:repo(.*)?", name: "projects", component: ProjectsPage },
      { path: "/:pathMatch(.*)*", redirect: "/projects" },
    ],
  });
  await router.push(path);
  await router.isReady();
  const wrapper = mount(ProjectsPage, {
    props: { chartSize: { width: 640, height: 240 } },
    global: { plugins: [pinia, router] },
  });
  mounted.push(wrapper);
  await nextTick();
  return wrapper;
}

/** The live project-chart instance behind the page's own widget. */
function projectChartOf(wrapper: VueWrapper): EChartsType | null {
  const chart = wrapper.getComponent(ProjectChart);
  return (chart.vm as unknown as { getInstance: () => EChartsType | null }).getInstance();
}

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  window.location.hash = "";
});

describe("the index", () => {
  it("shows one card per project, money from priced rows only", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects");

    const cards = wrapper.find("[data-projects-grid]").findAll(".project-card");
    expect(cards).toHaveLength(1);
    const card = cards[0];
    // The legacy link shape: the hash route to the project's own page.
    expect(card.attributes("href")).toBe("#/projects/demo-showcase");
    expect(card.text()).toContain("demo-showcase");
    // Total is a confirmed sum (≈), per-merge is unknown (the dash, not 0).
    expect(card.find(".pc-spend").text()).toBe("\u2248 10.06 \u20bd");
    expect(card.text()).toContain("\u2014");
    expect(card.text()).not.toContain("0.00 \u20bd");
    // Tasks, priced share, the overhead row, the spec note, tokens.
    expect(card.text()).toContain("6");
    expect(card.text()).toContain("0 / 6");
    expect(card.text()).toContain("outside tasks");
    expect(card.text()).toContain("2.75 \u20bd");
    // `specs: 1` is `projects.list`; the "(1 not dispatched)" note is
    // `overview.specs` - the card is cut from two blocks, as the registry has it.
    expect(card.text()).toContain("specs: 1 (1 not dispatched)");
    expect(card.text()).toContain("25.9k");
    // The tooltip spells the parts the total was built from.
    expect(card.attributes("title")).toContain("OpenCode not measured");
    expect(card.attributes("title")).toContain("Kiro \u2248 7.31 \u20bd");
  });

  it("says the ledger has no projects, without inventing a card", async () => {
    const empty = {
      ...(golden as object),
      summary: { ...(golden.summary as object), projects: [] },
    };
    const wrapper = await mountProjects(empty as Board, "/projects");
    expect(wrapper.find("[data-projects-grid]").exists()).toBe(false);
    expect(wrapper.text()).toContain("No project in the ledger yet.");
  });
});

describe("the detail route", () => {
  it("shows the four cards, both spec tables and the per-day merges chart", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects/demo-showcase");

    expect(wrapper.find("[data-project-detail]").exists()).toBe(true);
    expect(wrapper.find("[data-project-title]").text()).toBe("demo-showcase");
    expect(wrapper.find("[data-project-meta]").text()).toBe("6 task(s) \u00b7 1 merged \u00b7 1 spec(s)");

    const cards = wrapper.find("[data-project-kpis]").findAll(".kpi");
    expect(cards).toHaveLength(4);
    expect(cards[0].text()).toContain("Spent in total");
    expect(cards[0].text()).toContain("\u2248 10.06");
    expect(cards[1].text()).toContain("\u2014"); // per-merge unknown: a dash
    expect(cards[2].text()).toContain("6");
    expect(cards[3].text()).toContain("0 of 6 task(s)");

    // The overhead line: rubles, credits and sessions, in the legacy order.
    expect(wrapper.find("[data-project-overhead]").text()).toBe(
      "outside tasks: 2.75 \u20bd \u00b7 1.20 cr \u00b7 2 sessions",
    );

    // The specs in the ledger: the golden's one spec, priced rubles unknown.
    expect(wrapper.find("[data-project-specs-count]").text()).toBe("specs: 1");
    const specRow = wrapper.find("[data-project-specs]").find("tbody tr");
    expect(specRow.text()).toContain("demo-green");
    expect(specRow.text()).toContain("\u2248 5.09"); // total: cost + credits estimate
    expect(specRow.text()).toContain("\u2014"); // per-merge: a dash, never 0
    expect(specRow.find("td:nth-child(6)").text()).toBe("\u2014");

    // The specs on disk: both of the golden's, the volatile mtime a dash.
    expect(wrapper.find("[data-project-specs-disk-count]").text()).toBe("specs: 2");
    const diskRows = wrapper.find("[data-project-specs-disk]").findAll("tbody tr");
    expect(diskRows.map((row) => row.find("td").text())).toEqual(["demo-broken", "demo-green"]);
    expect(diskRows[0].text()).toContain("not dispatched");
    expect(diskRows[1].text()).toContain("stabilize");
    expect(diskRows[1].text()).toContain("0/3");
    expect(diskRows[1].text()).not.toContain("<volatile");

    // The chart: the repo's own `tasks.rows` rows, six days, the merge on the
    // fourteenth.
    const instance = projectChartOf(wrapper);
    expect(instance).not.toBeNull();
    const series = (instance!.getOption() as unknown as {
      series: Array<{ data: Array<{ value: number; day: string }> }>;
    }).series;
    expect(series[0].data.map((point) => point.value)).toEqual([0, 0, 0, 1, 0, 0]);
    expect(series[0].data.map((point) => point.day)).toEqual([
      "2026-11-05",
      "2026-11-07",
      "2026-11-11",
      "2026-11-14",
      "2026-11-17",
      "2026-11-19",
    ]);
    expect(wrapper.find("[data-project-note]").text()).toBe("6 day(s)");
    expect(wrapper.find("[data-project-caption]").text()).toContain("1 of 6 tasks");
  });

  it("shows the chart's empty sentence when the repo has no dated row", async () => {
    const rows = (golden.ledger as Array<Record<string, unknown>>).map((row) => ({
      ...row,
      createdAtParsed: "<volatile>",
    }));
    const board = { ...(golden as object), ledger: rows } as Board;
    const wrapper = await mountProjects(board, "/projects/demo-showcase");

    expect(projectChartOf(wrapper)).toBeNull();
    expect(wrapper.find('[data-widget="money-project"] .empty-state--empty').text()).toBe(
      "No dated task in this project.",
    );
    expect(wrapper.find("[data-project-note]").exists()).toBe(false);
    // The rest of the page is alive: the volatile dates cost nothing but the
    // chart, and nothing renders as a sentinel or a NaN.
    expect(wrapper.text()).not.toContain("NaN");
    expect(wrapper.find("[data-project-specs-disk]").exists()).toBe(true);
  });

  it("prices a spec from `budget.summary`, and leaves the table alone without a row", async () => {
    const item = {
      repo: "demo-showcase", spec: "demo-green", tasksRub: 4, tasksCreditsRub: null, conductorRub: null,
      totalRub: 4, totalComplete: false, merged: 1, perMergeRub: null, conductorStatus: "unmarked",
      runningSince: null, gates: 5, provenance: { tasks: "ledger", credits: "estimate", conductor: "unmarked" },
    };
    const board = { ...(golden as object), summary: { ...summaryOf(golden as Board), specBudget: { items: [item] } } } as Board;
    const wrapper = await mountProjects(board, "/projects/demo-showcase");
    const row = wrapper.find("[data-project-specs]").find("tbody tr");

    expect(row.find("[data-budget-total]").text()).toBe("\u2265 4.00 \u20bd");
    expect(row.find("[data-budget-total]").attributes("title")).toContain("tasks 4.00 \u20bd (ledger)");
    expect(row.find("[data-budget-conductor]").text()).toContain("conductor not marked");
    expect(row.find("[data-budget-loop]").attributes("title")).toContain("5");
    expect(row.find("[data-budget-credits]").text()).toBe("\u2014");

    const none = { ...(golden as object), summary: { ...summaryOf(golden as Board), specBudget: { items: [] } } } as Board;
    const bare = await mountProjects(none, "/projects/demo-showcase");
    expect(bare.find("[data-budget-total]").exists()).toBe(false);
    expect(bare.find("[data-project-specs]").find("tbody tr").text()).toContain("demo-green");
  });

  it("keeps the page upright when `tasks.rows` never arrives", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects/demo-showcase", ["tasks.rows"]);

    // The acceptance negative: without the block, the repo's row list is empty
    // and the chart says so - the page itself still draws everything else.
    expect(projectChartOf(wrapper)).toBeNull();
    expect(wrapper.find('[data-widget="money-project"] .empty-state--empty').text()).toBe(
      "No dated task in this project.",
    );
    expect(wrapper.find("[data-project-title]").text()).toBe("demo-showcase");
    expect(wrapper.find("[data-project-kpis]").findAll(".kpi")).toHaveLength(4);
    expect(wrapper.find("[data-project-specs-disk]").exists()).toBe(true);
    expect(wrapper.text()).not.toContain("NaN");
  });
});

describe("the deep route", () => {
  it("projects/demo-showcase/spec/demo-green opens the spec card", async () => {
    const wrapper = await mountProjects(
      golden as Board,
      "/projects/demo-showcase/spec/demo-green",
    );

    const card = wrapper.find("[data-spec-card]");
    expect(card.exists()).toBe(true);
    expect(wrapper.find("[data-spec-card-name]").text()).toBe("demo-green");
    expect(card.text()).toContain("0/3"); // progress from the disk spec
    expect(card.text()).toContain("stabilize"); // mode
    expect(card.text()).toContain("\u2014"); // mtime is <volatile>: a dash, never a sentinel
    expect(card.text()).not.toContain("<volatile");
    // No marker the payload did not state: staleness is unknown here.
    expect(card.find(".spec-marker").exists()).toBe(false);
    // The ledger's money row for the same spec rides along.
    expect(card.find(".spec-card__money").text()).toContain("6");
    expect(card.find(".spec-card__money").text()).toContain("25.9k");
    expect(card.find(".spec-card__money").text()).toContain("\u2014"); // spent: unknown, a dash

    // The page underneath is the ordinary detail view.
    expect(wrapper.find("[data-project-title]").text()).toBe("demo-showcase");
    expect(wrapper.find("[data-project-specs-disk]").exists()).toBe(true);
  });

  it("names a spec the project does not have, and stays on the page", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects/demo-showcase/spec/nope");

    const card = wrapper.find("[data-spec-card]");
    expect(card.exists()).toBe(true);
    expect(card.find(".empty-cell").text()).toBe('Spec "nope" not found in this project');
    expect(wrapper.find("[data-project-title]").text()).toBe("demo-showcase");
  });

  it("shows the legacy empty state for a repo the ledger does not know", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects/nope");

    expect(wrapper.find("[data-project-detail]").exists()).toBe(false);
    expect(wrapper.find("[data-projects-missing]").text()).toBe(
      "No project named nope in the ledger. Showing all projects.",
    );
    // The empty state is the legacy's: every project stays on screen.
    const cards = wrapper.find("[data-projects-grid]").findAll(".project-card");
    expect(cards).toHaveLength(1);
    expect(cards[0].text()).toContain("demo-showcase");
  });
});

describe("the quiet state", () => {
  it("has a pending sentence before the first block, and nothing else", async () => {
    const wrapper = await mountProjects(null, "/projects");
    expect(wrapper.find("[data-projects-pending]").text()).toBe("Reading the board\u2026");
    expect(wrapper.find("[data-projects-grid]").exists()).toBe(false);
  });

  it("reads no figure from a board that never arrived as blocks", async () => {
    // The same golden document in the store, but no block state: `has()` is
    // false, and the page must not fall back to `data !== null`.
    const pinia: Pinia = createPinia();
    setActivePinia(pinia);
    useAppState().data = golden as StatePayload;
    const router: Router = createRouter({
      history: createWebHashHistory(),
      routes: [{ path: "/projects/:repo(.*)?", name: "projects", component: ProjectsPage }],
    });
    await router.push("/projects");
    await router.isReady();
    const wrapper = mount(ProjectsPage, {
      props: { chartSize: { width: 640, height: 240 } },
      global: { plugins: [pinia, router] },
    });
    mounted.push(wrapper);
    await nextTick();
    expect(wrapper.find("[data-projects-pending]").exists()).toBe(true);
    expect(wrapper.find("[data-projects-grid]").exists()).toBe(false);
  });
});
