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

/** One record of `summary.projects`, with the fields a card reads. */
function projectOf(repo: string, totalRub: number | null, extra: Board = {}): Board {
  return {
    repo,
    totalRub,
    costRub: null,
    creditsRub: null,
    perMergedRub: null,
    overheadRub: null,
    overheadCredits: null,
    merged: 0,
    priced: 0,
    pricedMerged: 0,
    specs: 0,
    tasks: 0,
    tasksWithTokens: 0,
    tokens: 0,
    unpriced: 0,
    ...extra,
  };
}

/** The golden board with its projects replaced, for the index cases. */
function boardWithProjects(records: Board[]): Board {
  return {
    ...(golden as object),
    summary: { ...summaryOf(golden as Board), projects: records },
  } as Board;
}

/** The one `budget.summary` row the fixture prices: `demo-green` of the demo repo. */
const BUDGET_ITEM = {
  repo: "demo-showcase",
  spec: "demo-green",
  tasksRub: 4,
  tasksCreditsRub: null,
  conductorRub: null,
  totalRub: 4,
  totalComplete: false,
  merged: 1,
  perMergeRub: null,
  conductorStatus: "unmarked",
  runningSince: null,
  gates: 5,
  provenance: { tasks: "ledger", credits: "estimate", conductor: "unmarked" },
};

/** The golden board with that row in place. */
function boardWithBudget(): Board {
  return {
    ...(golden as object),
    summary: { ...summaryOf(golden as Board), specBudget: { items: [BUDGET_ITEM] } },
  } as Board;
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
    expect(card.find(".pc-spend").text()).toBe("\u2248 10,06 ₽");
    expect(card.text()).toContain("\u2014");
    expect(card.text()).not.toContain("0,00 ₽");
    // Tasks, priced share, the overhead row, the spec note, tokens.
    expect(card.text()).toContain("6");
    expect(card.text()).toContain("0 / 6");
    expect(card.text()).toContain("outside tasks");
    expect(card.text()).toContain("2,75 ₽");
    // `specs: 1` is `projects.list`; the "(1 not dispatched)" note is
    // `overview.specs` - the card is cut from two blocks, as the registry has it.
    expect(card.text()).toContain("specs: 1 (1 not dispatched)");
    expect(card.text()).toContain("25,9\u00a0тыс.");
    // The tooltip spells the parts the total was built from.
    expect(card.attributes("title")).toContain("OpenCode not measured");
    expect(card.attributes("title")).toContain("Kiro \u2248 7,31 ₽");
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
    expect(cards[0].text()).toContain("\u2248 10,06");
    expect(cards[1].text()).toContain("\u2014"); // per-merge unknown: a dash
    expect(cards[2].text()).toContain("6");
    expect(cards[3].text()).toContain("0 of 6 task(s)");

    // The overhead line: rubles, credits and sessions, in the legacy order.
    expect(wrapper.find("[data-project-overhead]").text()).toBe(
      "outside tasks: 2,75 ₽ \u00b7 1,20 cr \u00b7 2 sessions",
    );

    // The specs in the ledger: the golden's one spec, priced rubles unknown.
    expect(wrapper.find("[data-project-specs-count]").text()).toBe("specs: 1");
    const specRow = wrapper.find("[data-project-specs]").find("tbody tr");
    expect(specRow.text()).toContain("demo-green");
    expect(specRow.text()).toContain("\u2248 5,09"); // total: cost + credits estimate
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
    const table = wrapper.find("[data-project-specs]");
    const row = table.find("tbody tr");
    // The three budget cells live in the row's disclosure now (R10.4), which is
    // a second `<tr>` beside the row, not cells inside it.
    await row.trigger("click");

    expect(table.find("[data-budget-total]").text()).toBe("\u2265 4,00 ₽");
    expect(table.find("[data-budget-total]").attributes("title")).toContain("tasks 4,00 ₽ (ledger)");
    expect(table.find("[data-budget-conductor]").text()).toContain("conductor not marked");
    expect(table.find("[data-budget-loop]").attributes("title")).toContain("5");
    expect(table.find("[data-budget-credits]").text()).toBe("\u2014");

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
    expect(card.find(".spec-card__money").text()).toContain("25,9\u00a0тыс.");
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

describe("the index order", () => {
  it("orders the cards by the figure they print, and states the order", async () => {
    const board = boardWithProjects([
      projectOf("small", 5),
      projectOf("unpriced", null),
      projectOf("big", 500),
      projectOf("mid", 50),
    ]);
    const wrapper = await mountProjects(board, "/projects");

    const repos = wrapper.findAll("[data-project-card]").map((card) => card.find(".pc-name").text());
    // Descending by `totalRub`, and the unmeasured repo last: the number the
    // card leads with is the number the order is built on (R10.1).
    expect(repos).toEqual(["big", "mid", "small", "unpriced"]);

    // The order is stated, not offered: a `p`, with no button to press.
    const sort = wrapper.find("[data-projects-sort]");
    expect(sort.element.tagName).toBe("P");
    expect(sort.text()).toBe("Descending by project spend");
    expect(wrapper.find("[data-projects-sort] button").exists()).toBe(false);
  });

  it("breaks a tie by the repo name in the reader's locale", async () => {
    const board = boardWithProjects([
      projectOf("zeta", 10),
      projectOf("alpha", 10),
      projectOf("mu", 10),
    ]);
    const wrapper = await mountProjects(board, "/projects");

    const repos = wrapper.findAll("[data-project-card]").map((card) => card.find(".pc-name").text());
    expect(repos).toEqual(["alpha", "mu", "zeta"]);
  });

  it("hides the order line when there is no grid to order", async () => {
    const board = boardWithProjects([]);
    const wrapper = await mountProjects(board, "/projects");

    expect(wrapper.find("[data-projects-sort]").exists()).toBe(false);
    expect(wrapper.find(".empty-cell").text()).toBe("No project in the ledger yet.");
  });

  it("leads each card with one figure, prints tokens as a word, and keeps six quiet rows", async () => {
    const board = boardWithProjects([
      projectOf("big-tokens", 5296.3, {
        tasks: 12,
        merged: 4,
        priced: 3,
        specs: 2,
        tokens: 5_296_300_000,
      }),
    ]);
    const wrapper = await mountProjects(board, "/projects");
    const card = wrapper.find("[data-project-card]");

    // One hero number - the same `totalRub` the order reads (R10.2).
    expect(card.findAll(".pc-spend")).toHaveLength(1);
    expect(card.find(".pc-spend").text().startsWith("\u2248")).toBe(true);
    // Six secondary rows: tasks, per merge, priced, overhead, specs, tokens.
    expect(card.findAll(".pc-row")).toHaveLength(6);
    // The word, not the suffix (R10.3): "млрд", never "M" or "k".
    expect(card.text()).toContain("\u043c\u043b\u0440\u0434");
    expect(card.text()).not.toMatch(/\d\s?[kM]\b/);
  });
});

describe("the ledger table", () => {
  it("has seven columns, and keeps the three budget cells behind the row", async () => {
    const wrapper = await mountProjects(boardWithBudget(), "/projects/demo-showcase");
    const table = wrapper.find("[data-project-specs]");

    expect(table.findAll("thead th")).toHaveLength(7);
    const row = table.find("tbody tr");
    // Closed: nothing of the disclosure is in the DOM.
    expect(row.find("[data-budget-total]").exists()).toBe(false);
    expect(row.attributes("aria-expanded")).toBe("false");
    expect(table.find(".spec-row__detail").exists()).toBe(false);

    await row.trigger("click");
    expect(row.attributes("aria-expanded")).toBe("true");
    const detail = table.find(".spec-row__detail");
    expect(detail.exists()).toBe(true);
    expect(detail.find("[data-budget-total]").text()).toBe("\u2265 4,00 ₽");
    expect(detail.find("[data-budget-credits]").text()).toBe("\u2014");
  });

  it("opens the row with the keyboard as well, and closes it again", async () => {
    const wrapper = await mountProjects(boardWithBudget(), "/projects/demo-showcase");
    const table = wrapper.find("[data-project-specs]");
    const row = table.find("tbody tr");

    await row.trigger("keydown", { key: "Enter" });
    expect(row.attributes("aria-expanded")).toBe("true");

    await row.trigger("keydown", { key: " " });
    expect(row.attributes("aria-expanded")).toBe("false");
    expect(table.find(".spec-row__detail").exists()).toBe(false);
  });

  it("is not a disclosure at all when no budget row arrived", async () => {
    const noBudget = {
      ...(golden as object),
      summary: { ...summaryOf(golden as Board), specBudget: { items: [] } },
    } as Board;
    const wrapper = await mountProjects(noBudget, "/projects/demo-showcase");
    const row = wrapper.find("[data-project-specs]").find("tbody tr");

    expect(row.attributes("tabindex")).toBeUndefined();
    expect(row.attributes("aria-expanded")).toBeUndefined();
    expect(wrapper.find("[data-budget-total]").exists()).toBe(false);
  });

  it("keeps the specs on disk under the ledger table", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects/demo-showcase");
    const ledger = wrapper.find("[data-project-specs]").element;
    const disk = wrapper.find("[data-project-specs-disk]").element;

    expect(
      ledger.compareDocumentPosition(disk) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });
});

describe("the spec card's three cells", () => {
  it("shows without a click what the row's disclosure holds", async () => {
    const wrapper = await mountProjects(boardWithBudget(), "/projects/demo-showcase/spec/demo-green");
    const items = wrapper.findAll("[data-spec-card] [data-spec-budget]");
    expect(items).toHaveLength(3);
    expect(items.map((item) => item.attributes("data-spec-budget"))).toEqual([
      "total",
      "conductor",
      "credits",
    ]);

    await wrapper.find("[data-project-specs] tbody tr").trigger("click");
    expect(items[0].text()).toBe(wrapper.find("[data-budget-total]").text());
    expect(wrapper.find("[data-budget-conductor]").text()).toContain(items[1].text().trim());
    expect(items[2].text()).toBe(wrapper.find("[data-budget-credits]").text());
  });

  it("draws none of them without `budget.summary`", async () => {
    const noBudget = {
      ...(golden as object),
      summary: { ...summaryOf(golden as Board), specBudget: { items: [] } },
    } as Board;
    const wrapper = await mountProjects(noBudget, "/projects/demo-showcase/spec/demo-green");
    expect(wrapper.find("[data-spec-card] [data-spec-budget]").exists()).toBe(false);
    // The facts and the ledger's own row are not the budget block: they stay.
    expect(wrapper.find(".spec-card__money").text()).toContain("25,9\u00a0\u0442\u044b\u0441.");
  });
});

describe("the project chart widget", () => {
  it("says the source did not answer when the page hands it an unavailable block", async () => {
    const wrapper = mount(ProjectChart, {
      props: { rows: [], repo: "demo-showcase", merged: null, tasks: null, unavailable: true },
    });
    mounted.push(wrapper);
    await nextTick();

    expect(wrapper.find(".empty-state--unavailable").text()).toBe(
      "Data unavailable: the source did not answer.",
    );
    // The caption and the day count describe a drawn chart; with no chart they
    // would explain nothing (task 2).
    expect(wrapper.find("[data-project-caption]").exists()).toBe(false);
    expect(wrapper.find("[data-project-note]").exists()).toBe(false);
  });

  it("keeps its empty sentence when the repo simply has no dated row", async () => {
    const wrapper = mount(ProjectChart, {
      props: { rows: [], repo: "demo-showcase", merged: null, tasks: null },
    });
    mounted.push(wrapper);
    await nextTick();

    expect(wrapper.find(".empty-state--empty").text()).toBe("No dated task in this project.");
  });
});

describe("the sections' failure states", () => {
  it("stops saying it is reading when the list fails, and names the code", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects", ["projects.list"]);
    useAppState().applyError({
      type: "error",
      block: "projects.list",
      code: "list_failed",
      message: "boom",
    });
    await nextTick();

    expect(wrapper.find("[data-projects-pending]").exists()).toBe(false);
    expect(wrapper.find(".empty-cell").text()).toBe("No project in the ledger yet.");
    expect(wrapper.find('[data-block-error="list_failed"]').exists()).toBe(true);
  });

  it("draws the project's four cards as unknown when the list has not arrived", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects/demo-showcase", ["projects.list"]);

    expect(wrapper.find("[data-project-detail]").exists()).toBe(true);
    expect(wrapper.find("[data-project-title]").text()).toBe("demo-showcase");
    const cards = wrapper.find("[data-project-kpis]").findAll(".kpi");
    expect(cards).toHaveLength(4);
    expect(cards.map((card) => card.attributes("data-status"))).toEqual([
      "unknown",
      "unknown",
      "unknown",
      "unknown",
    ]);
    expect(cards[0].find(".kpi-value").text()).toBe("\u2014");
  });

  it("draws the chart's unavailable state when its own block fails", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects/demo-showcase");
    useAppState().applyError({
      type: "error",
      block: "tasks.rows",
      code: "rows_failed",
      message: "boom",
    });
    await nextTick();

    const panel = wrapper.find('[data-widget="money-project"]');
    expect(panel.find(".empty-state--unavailable").text()).toBe(
      "Data unavailable: the source did not answer.",
    );
    expect(panel.find("[data-project-caption]").exists()).toBe(false);
    expect(panel.find("[data-project-note]").exists()).toBe(false);
    // The rest of the page keeps drawing.
    expect(wrapper.find("[data-project-specs-disk]").exists()).toBe(true);
  });

  it("names a failed budget block inside the spec card", async () => {
    const wrapper = await mountProjects(
      golden as Board,
      "/projects/demo-showcase/spec/demo-green",
      ["budget.summary"],
    );
    useAppState().applyError({
      type: "error",
      block: "budget.summary",
      code: "budget_failed",
      message: "boom",
    });
    await nextTick();

    expect(wrapper.find('[data-spec-card] [data-block-error="budget_failed"]').exists()).toBe(true);
  });

  it("names the failed list beside the unknown repo's cards", async () => {
    const wrapper = await mountProjects(golden as Board, "/projects/nope", ["projects.list"]);
    useAppState().applyError({
      type: "error",
      block: "projects.list",
      code: "list_failed",
      message: "boom",
    });
    await nextTick();

    expect(wrapper.find("[data-projects-missing]").exists()).toBe(true);
    expect(wrapper.find('[data-block-error="list_failed"]').exists()).toBe(true);
  });
});
