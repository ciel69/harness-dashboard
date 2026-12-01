// Owner test for the "Обзор" page on `/api/live`, rewritten for the
// redesign-overview composition. The cases:
//
//   * the golden board renders the figures the legacy page rendered, in the
//     new places: one hero figure, four cards, a meta line (requirement 4.1);
//   * the hero names its window in words - both provider counters are month
//     to date and reset on the 1st, so the reset is stated, not left to be
//     misread as lost money, and the next reset comes from the payload clock;
//   * the verdict stands above the first chart and names the failed checks
//     instead of printing their measurements (requirement 5.1, 5.2);
//   * one measurement is printed once on the page - `28.6` appears exactly
//     once before the efficiency panel;
//   * a `yellow` on a thin sample reads `sparse`, a `yellow` with no sample at
//     all reads `unknown` while still printing the figure (requirement 5.4);
//   * the per-merge rate is signed by the count of priced merged tasks it is
//     divided by, and the caption never stands in for the reason (4.4);
//   * a block that never arrived leaves its widget in its own empty state and
//     never crashes the page;
//   * a board with nothing at all stays upright: dashes and empty states.
//
// The store is seeded the way the shell seeds it: `applyBoot`/`applyBlock` -
// a migrated page's data is block data (requirement 7.2).

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";

import golden from "@golden/state.json";
import { useAppState } from "@/entities/app-state";
import { registerMessages, setLanguage, t } from "@/shared/i18n";
import { instanceOf, type EChartsType } from "@/shared/ui/chart";

import OverviewPage from "./OverviewPage.vue";

// Every catalogue on disk, collected and registered the way the app's single
// loader (`app/i18n-register.ts`) does: the same walk, the same winner on a
// shared key.
const CATALOGUES = import.meta.glob("../../**/i18n/*.json", {
  eager: true,
  import: "default",
}) as Record<string, Record<string, string>>;

for (const [file, table] of Object.entries(CATALOGUES).sort(([left], [right]) => left.localeCompare(right))) {
  if (file.endsWith("/en.json") || file.endsWith(".en.json")) registerMessages("en", table);
  if (file.endsWith("/ru.json") || file.endsWith(".ru.json")) registerMessages("ru", table);
}

/** The golden board as a mutable record. */
type Board = Record<string, unknown>;

/** The golden board's `summary`, as a record. */
function summaryOf(board: Board): Board {
  return { ...((board["summary"] as Board | undefined) ?? {}) };
}

/** One slice of the board's `summary`, as a block's `data` would carry it. */
function slice(board: Board, keys: readonly string[]): Board {
  const summary = summaryOf(board);
  const out: Board = {};
  for (const key of keys) if (key in summary) out[key] = summary[key];
  return { summary: out };
}

/**
 * The seven `overview.*` blocks, each carrying the paths the design's registry
 * table gives it, plus `meta.shell` with `sources` and `summary.build`.
 */
function bootOf(board: Board | null): {
  v: 1;
  builtAt: string;
  stale: boolean;
  blocks: Record<string, { revision: number; at: string; data: Board; stale: boolean }>;
} | null {
  if (board === null) return null;
  const at = "2026-11-20T12:00:00Z";
  const summary = summaryOf(board);
  const build = "build" in summary ? { summary: { build: summary["build"] } } : {};
  const blocks: Record<string, { revision: number; at: string; data: Board; stale: boolean }> = {
    "meta.shell": { revision: 1, at, stale: false, data: { ...build, sources: board["sources"] ?? {} } },
    "overview.kpi": {
      revision: 2,
      at,
      stale: false,
      data: slice(board, ["window", "counts", "workP90", "fixShare", "limits"]),
    },
    "overview.violations": { revision: 3, at, stale: false, data: slice(board, ["violations"]) },
    "overview.money": {
      revision: 4,
      at,
      stale: false,
      data: slice(board, ["money", "credits", "cost", "overhead"]),
    },
    "overview.specs": { revision: 5, at, stale: false, data: slice(board, ["specsOnDisk"]) },
    "overview.trend": { revision: 6, at, stale: false, data: slice(board, ["days", "weeks", "spend"]) },
    "overview.activity": { revision: 7, at, stale: false, data: slice(board, ["activity"]) },
    "budget.summary": { revision: 8, at, stale: false, data: slice(board, ["specBudget"]) },
  };
  return { v: 1, builtAt: at, stale: false, blocks };
}

/** The chart instance a mounted widget owns, or null. */
function chartOf(wrapper: VueWrapper, selector: string): EChartsType | null {
  const host = wrapper.find(`${selector} [data-chart-host]`);
  return host.exists() ? instanceOf(host.element as HTMLElement) : null;
}

/** Mounts the page over a freshly seeded store, from the boot block. */
async function mountPage(board: Board | null, skip: readonly string[] = []): Promise<VueWrapper> {
  const store = useAppState();
  const boot = bootOf(board);
  if (boot !== null) {
    for (const id of skip) delete boot.blocks[id];
    store.applyBoot(boot);
  }
  const wrapper = mount(OverviewPage);
  await flushPromises();
  return wrapper;
}

/**
 * The golden board with extra `measured` rows that carry no counter - the
 * session-priced providers a live board can have more than one of
 * (`harness/views/money.py:313-323`). Their amounts are part of the figure, so
 * the board's own `confirmedRub` grows with them.
 */
function withSessionProviders(providers: readonly string[]): Board {
  const summary = summaryOf(golden as unknown as Board);
  const moneyBlock = summary["money"] as Board;
  const extra = providers.map((provider, index) => ({
    amount: (index + 1) * 1.2,
    amountRub: (index + 1) * 100,
    counter: null,
    currency: "RUB",
    gapPct: null,
    kind: "measured",
    provider,
    source: "sessions",
  }));
  const added = extra.reduce((sum, row) => sum + row.amountRub, 0);
  const confirmedRub = (moneyBlock["confirmedRub"] as number) + added;
  return {
    ...(golden as unknown as Board),
    summary: {
      ...summary,
      money: {
        ...moneyBlock,
        rows: [...(moneyBlock["rows"] as Board[]), ...extra],
        confirmedRub,
        upperBoundRub: confirmedRub,
      },
    },
  };
}

/** The rendered HTML up to (not including) the first chart. */
function htmlBeforeFirstChart(wrapper: VueWrapper): string {
  const html = wrapper.html();
  const cut = html.indexOf('data-widget="efficiency"');
  return cut === -1 ? html : html.slice(0, cut);
}

/** How many times `needle` occurs in `haystack`. */
function occurrences(haystack: string, needle: string): number {
  return haystack.split(needle).length - 1;
}

/**
 * The lines the card prints under its figure, read from the DOM rather than
 * from a class allowlist: every paragraph that follows `.money-hero__figure`
 * as a direct child of the card, and nothing inside the disclosure (its body is
 * a `div`, so a line added there can never hide in this count). R4.1 allows at
 * most two of them.
 */
function heroLinesUnderFigure(hero: DOMWrapper<Element>): string[] {
  const children = Array.from(hero.element.children);
  const figureAt = children.findIndex((child) => child.classList.contains("money-hero__figure"));
  return children
    .slice(figureAt + 1)
    .filter((child) => child.tagName === "P")
    .map((child) => (child.textContent ?? "").trim());
}

let wrapper: VueWrapper | null = null;

beforeEach(() => {
  setActivePinia(createPinia());
  setLanguage("en");
  window.localStorage.clear();
  // ECharts carries a development-only guard that rejects a heatmap series
  // without a `visualMap` component - a component this client deliberately
  // does not register. Every bundle this project ships pins
  // `process.env.NODE_ENV` to "production", so the test runs the same way.
  vi.stubEnv("NODE_ENV", "production");
});

afterEach(() => {
  wrapper?.unmount();
  wrapper = null;
  vi.unstubAllEnvs();
});

describe("the golden page, from block frames", () => {
  it("prints one hero figure with its coverage caption, and no upper bound line", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    const hero = wrapper.find("[data-hero]");
    expect(hero.find(".money-hero__figure").text()).toContain("862,48");
    // R4.1: at most two lines under the figure, each at most 80 characters.
    // Counted from the DOM, not from a class list, so a third paragraph cannot
    // slip past the guard by carrying a new class.
    const lines = heroLinesUnderFigure(hero);
    expect(lines.length).toBeLessThanOrEqual(2);
    for (const line of lines) expect(line.length).toBeLessThanOrEqual(80);
    // The reconciliation line the owning spec pins by name is one of them.
    const recon = hero.find("[data-hero-recon]");
    expect(recon.exists()).toBe(true);
    expect(lines).toContain(recon.text());
    // The coverage sentence says what the task part covers.
    expect(hero.find(".money-hero__cohout").text()).toContain("tasks");
    // R4.3: the bound equals the figure here, so the sentence is absent.
    expect(hero.text()).not.toContain("upper bound");
    expect(wrapper.html()).not.toContain("money.heroUpper");
  });

  it("names both parts of the figure, and the reset, on one line", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    const hero = wrapper.find("[data-hero]");
    // The name is the one the `/money` hero prints (requirements 4.6, 7.1): one
    // figure under two names would put two vocabularies on one board. It is
    // true of the total - the providers' counters *and* the session-priced row
    // are the providers' data - and the parts are named under it.
    expect(hero.find(".money-hero__caption").text()).toBe(t("money.heroLabel"));

    // The figure is 862,48 ₽, of which 254,375 ₽ is DeepSeek priced from
    // recorded sessions (`counter: null`, `source: "sessions"`): not a monthly
    // counter, so it is a second part and not part of the counters' sum.
    //   PlusVibe 412,60 + RouterAI 195,50 = 608,10 ₽, reset 01.12.2026.
    // The date is read from the payload clock (the fixture's `at` is
    // 2026-11-20), never the browser's: a client in December must not name
    // November's reset. Two parts, one line - the second line under the figure
    // is the coverage sentence (R4.1, R4.6). This is the `data-hero-recon`
    // line: 608,10 + 254,38 is the figure above it.
    expect(hero.find("[data-hero-recon]").text()).toBe(
      `Counters 608,10\u00a0\u20bd (PlusVibe+RouterAI), reset 01.12.2026 \u00b7 sessions 254,38\u00a0\u20bd`,
    );

    // The Russian copy the owner reads says the same three things.
    setLanguage("ru");
    await flushPromises();
    expect(hero.find(".money-hero__caption").text()).toBe(t("money.heroLabel"));
    expect(hero.find("[data-hero-recon]").text()).toBe(
      `Счётчики 608,10\u00a0\u20bd (PlusVibe+RouterAI), сброс 01.12.2026 \u00b7 сессии 254,38\u00a0\u20bd`,
    );
  });

  it("keeps the reconciliation line under the figure, by the name the spec pins", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    const hero = wrapper.find("[data-hero]");
    // The spec's task 2 says `data-hero-recon` (строка сверки) stays under the
    // figure. Round 2 merged the parts into one line and dropped the element;
    // the pin is the attribute, and it has to sit after the number, in the open.
    const recon = hero.find("[data-hero-recon]");
    expect(recon.exists()).toBe(true);
    expect(recon.element.tagName).toBe("P");

    const children = Array.from(hero.element.children);
    const figureAt = children.findIndex((child) => child.classList.contains("money-hero__figure"));
    expect(figureAt).toBeGreaterThanOrEqual(0);
    expect(children.indexOf(recon.element)).toBeGreaterThan(figureAt);
    // In the open, never behind the disclosure.
    expect(hero.find(".money-hero__more").exists()).toBe(false);
  });

  it("reconciles on the surface: the parts add up to the figure", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    const hero = wrapper.find("[data-hero]");
    // Read what the card prints and add it as the reader would - a label that
    // matches the number is not enough if the numbers underneath do not.
    const rublesIn = (text: string): number[] =>
      (text.match(/\d[\d\u00a0]*,\d+\u00a0\u20bd/g) ?? []).map((value) =>
        Number(value.replace(/[\u00a0\u20bd]/g, "").replace(",", ".")),
      );
    const [counters, sessions] = rublesIn(hero.find("[data-hero-recon]").text());
    expect(counters).toBeCloseTo(608.1, 2);
    expect(sessions).toBeCloseTo(254.38, 2);

    // The two parts add up to the figure above them (862,475 ₽).
    const figure = Number(hero.find(".money-hero__number").text().replace(",", "."));
    expect(counters + sessions).toBeCloseTo(figure, 2);
    expect(figure).toBeCloseTo(862.48, 2);
  });

  it("keeps the line under 80 characters with three session-priced providers", async () => {
    // The live board carries more than one `measured` row without a counter
    // (`harness/views/money.py:313-323`: deepseek, lmstudio, opencode). The old
    // line named every one of them, so its length grew with the payload; the
    // golden fixture has one and never saw it.
    wrapper = await mountPage(withSessionProviders(["lmstudio", "opencode"]));

    const hero = wrapper.find("[data-hero]");
    const lines = heroLinesUnderFigure(hero);
    expect(lines.length).toBeLessThanOrEqual(2);
    for (const line of lines) expect(line.length).toBeLessThanOrEqual(80);

    // Both parts are still named: the line is bounded, not truncated.
    const parts = hero.find("[data-hero-recon]").text();
    expect(parts).toContain("608,10");
    expect(parts).toContain("554,38"); // 254,375 + 100 + 200
  });

  it("caps the providers it lists and counts the rest", async () => {
    // A fourth `measured` row that *does* carry a counter makes three counters.
    // Naming all three would push the line past 80 on its own, so the clause
    // lists what fits and counts the remainder.
    const board = withSessionProviders([]);
    const summary = summaryOf(board);
    const moneyBlock = summary["money"] as Board;
    const rows = [
      ...(moneyBlock["rows"] as Board[]),
      {
        amount: 100,
        amountRub: 100,
        counter: 100,
        currency: "RUB",
        gapPct: null,
        kind: "measured",
        provider: "opencode",
        source: "bill",
      },
    ];
    wrapper = await mountPage({
      ...board,
      summary: { ...summary, money: { ...moneyBlock, rows, confirmedRub: 962.475, upperBoundRub: 962.475 } },
    });

    const hero = wrapper.find("[data-hero]");
    const parts = hero.find("[data-hero-recon]").text();
    expect(parts.length).toBeLessThanOrEqual(80);
    // The sum is the counters' (412,60 + 195,50 + 100) ...
    expect(parts).toContain("708,10");
    // ... the named providers are capped ...
    expect(parts).toMatch(/PlusVibe/);
    // ... and the rest are counted, never listed.
    expect(parts).toMatch(/and \d+ more/);
  });

  it("prints the session part in the open, not behind the disclosure", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    const hero = wrapper.find("[data-hero]");
    // The gate's blocker: 254,375 ₽ of the figure is DeepSeek priced from
    // recorded sessions, and hidden behind the disclosure it left a gap between
    // the counters the caption named and the total above them.
    expect(hero.find(".money-hero__more").exists()).toBe(false);
    expect(hero.find("[data-hero-recon]").text()).toContain("254,38");

    await hero.find(".money-hero__detail").trigger("click");
    // Stated once, where the figure is explained: the disclosure neither
    // repeats it as a caveat nor puts the whole figure back under "confirmed by
    // counters" - the sentence that was the blocker, one click deeper.
    expect(hero.find(".money-hero__more").text()).not.toContain("254,38");
    expect(hero.find(".money-hero__more").text()).not.toContain("recorded sessions");
    expect(hero.find(".money-hero__more").text()).not.toContain("confirmed by counters");
  });

  it("claims no parts for a figure it does not have", async () => {
    // Without `overview.money` there are no rows: nothing is named and no reset
    // is promised. A part line under a dash would explain a number that is not
    // there, and a provider list would be invented.
    wrapper = await mountPage(golden as unknown as Board, ["overview.money"]);

    const hero = wrapper.find("[data-hero]");
    expect(hero.find(".money-hero__figure").text()).toBe("\u2014");
    expect(hero.find("[data-hero-recon]").exists()).toBe(false);
    expect(hero.text()).not.toContain("01.12.2026");
  });

  it("keeps the caveats behind the explicit disclosure", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    const hero = wrapper.find("[data-hero]");
    // D-8: the currency caveat is not in the body; the estimate is not either.
    expect(hero.find(".money-hero__cohout").text()).not.toContain("may differ");
    expect(hero.find(".money-hero__more").exists()).toBe(false);

    const button = hero.find(".money-hero__detail");
    expect(button.exists()).toBe(true);
    expect(button.attributes("aria-expanded")).toBe("false");
    await button.trigger("click");
    expect(hero.find(".money-hero__detail").attributes("aria-expanded")).toBe("true");
    // The disclosure carries the parts the body may not: the unlinked bill and
    // the provider rows of the estimate.
    expect(hero.find(".money-hero__more").text()).toContain("not linked to tasks");
  });

  it("puts the verdict above the first chart, and prints check names instead of values", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    const verdict = wrapper.find("[data-verdict]");
    const efficiency = wrapper.find('[data-widget="efficiency"]');
    expect(verdict.exists()).toBe(true);
    expect(efficiency.exists()).toBe(true);
    // R5.1: the verdict precedes the first chart in document order.
    const position = verdict.element.compareDocumentPosition(efficiency.element);
    expect(position & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // R5.3: one chip, and it is the worst measured status.
    const chip = verdict.find(".chip");
    expect(chip.attributes("data-status")).toBe("red");

    // R5.2: the detail names the checks, never their measurements.
    const detail = verdict.find("[data-verdict-detail]").text();
    expect(detail).toContain("Time per task");
    expect(detail).toContain("Rule breaks");
    expect(detail).not.toContain("28,6");
    expect(detail).not.toContain("2 violation");
    expect(detail).not.toMatch(/\d/);
  });

  it("prints one measurement once before the first chart", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    // R5.2: the design's own acceptance - "28.6" occurs exactly once in the
    // HTML that precedes the efficiency panel.
    expect(occurrences(htmlBeforeFirstChart(wrapper), "28,6")).toBe(1);
  });

  it("reads a thin yellow as sparse and keeps a real zero a real zero", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    // The fixture's `workP90` is `{ n: 4, status: "yellow" }` - under MIN_SAMPLE.
    const work = wrapper.find('[data-kpi="work"]');
    expect(work.find(".kpi-card__value").text()).toContain("28,6");
    expect(work.attributes("data-status")).toBe("sparse");
    expect(work.find(".chip").attributes("data-status")).toBe("sparse");
    expect(work.find(".chip").text()).toBe("few samples");

    // A count is not a measurement: the one merged task prints as `1`.
    expect(wrapper.find('[data-kpi="merged"]').find(".kpi-card__value").text()).toBe("1");

    const violations = wrapper.find('[data-kpi="violations"]');
    expect(violations.find(".kpi-card__value").text()).toBe("2");
    expect(violations.attributes("data-status")).toBe("red");
  });

  it("reads a yellow with no sample at all as unknown, and still prints the figure", async () => {
    const summary = summaryOf(golden as unknown as Board);
    // `n: null` proves neither "near the limit" nor "few samples" (R5.4).
    const workP90 = { ...(summary["workP90"] as Board), n: null };
    wrapper = await mountPage({ ...(golden as unknown as Board), summary: { ...summary, workP90 } });

    const work = wrapper.find('[data-kpi="work"]');
    expect(work.attributes("data-status")).toBe("unknown");
    expect(work.find(".chip").text()).toBe("no data");
    // The measured value is real, so it is printed - not a dash.
    expect(work.find(".kpi-card__value").text()).toContain("28,6");
  });

  it("separates the stats link and the per-merge rate into the meta line", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    // R4.4: the window is signed next to the cards, not in a paragraph below.
    expect(wrapper.find("[data-period]").text()).toContain("05.11 \u2013 19.11.2026");

    // R4.5: the link is its own element, never glued to the figure's text.
    const specs = wrapper.find("[data-specs]");
    expect(specs.text()).toContain("specs on disk: 2, undispatched 1");
    const link = specs.find("a");
    expect(link.attributes("href")).toBe("#/projects");
    expect(link.text()).toBe("Projects");
    // The figure's text node ends before the link's own text begins.
    const contentSpan = specs.find("span");
    expect(contentSpan.text()).not.toContain("Projects");

    // D-4a: the fifth card is a meta link, not a second money figure.
    expect(wrapper.find('[data-kpi="perMerge"]').exists()).toBe(false);
    const perMerge = wrapper.find("[data-per-merge]");
    expect(perMerge.find("a").attributes("href")).toBe("#/money");
    // The fixture's spec total is incomplete, so the rate states the reason.
    expect(perMerge.text()).toContain("Not computed: a spec's total is incomplete");
  });

  it("draws the trend from the daily series when summary.efficiency is absent", async () => {
    // The golden board carries no `summary.efficiency` (nothing produces it),
    // so the panel falls back to `summary.days[].eff`: five measured days of
    // fourteen. The curve, the median line and the direction chip therefore
    // exist today rather than waiting for a block that never arrives.
    wrapper = await mountPage(golden as unknown as Board);

    const efficiency = wrapper.find('[data-widget="efficiency"]');
    expect(efficiency.find(".empty-state--empty").exists()).toBe(false);
    expect(chartOf(wrapper, '[data-widget="efficiency"]')).not.toBeNull();

    const chip = efficiency.find("[data-dir]");
    expect(chip.exists()).toBe(true);
    expect(chip.attributes("data-dir")).toBe("up");
    expect(chip.text()).toContain("p./day");
    // The chip names the window it describes: five days carried a value.
    expect(chip.text()).toContain("over 5 d.");

    for (const selector of ["spend", "activity", "merged-fix", "violations"]) {
      expect(chartOf(wrapper!, `[data-widget="${selector}"]`)).not.toBeNull();
    }
    expect(wrapper.find('[data-widget="activity"]').find("h2").text()).toContain("Active days this year: 6");
  });

  it("draws a widget's own empty state when its block never arrived, and keeps the page up", async () => {
    // `overview.activity` is the one block left out: the heatmap says so, the
    // rest of the page draws (requirement 5.9, the negative).
    wrapper = await mountPage(golden as unknown as Board, ["overview.activity"]);

    const activity = wrapper.find('[data-widget="activity"]');
    expect(activity.find(".empty-state--empty").exists()).toBe(true);
    expect(activity.find("h2").text()).toBe("Activity calendar");
    expect(wrapper.find('[data-kpi="merged"]').find(".kpi-card__value").text()).toBe("1");
    expect(chartOf(wrapper, '[data-widget="spend"]')).not.toBeNull();
  });

  it("prints the dash for a card whose own block never arrived, never a sibling's number", async () => {
    // `overview.kpi` and `overview.money` are the two blocks the hero and the
    // cards read; without them every figure they carry is a dash, while
    // `overview.violations` still answers for its own card.
    wrapper = await mountPage(golden as unknown as Board, ["overview.kpi", "overview.money"]);

    expect(wrapper.find("[data-hero]").find(".money-hero__figure").text()).toBe("\u2014");
    expect(wrapper.find("[data-hero]").find(".money-hero__cohout").text()).toContain("No data");

    // The dash stands alone: a unit glued to it ("\u2014 \u043c\u0438\u043d",
    // "\u2014 %") would claim a measurement that never happened. The three
    // cards whose blocks were dropped, not one - the two that carry a unit are
    // the ones that regressed.
    for (const name of ["merged", "work", "fix"]) {
      const cell = wrapper.find(`[data-kpi="${name}"] .kpi-card__value`);
      expect(cell.text(), `${name} value`).toBe("\u2014");
      expect(cell.find(".unit").exists(), `${name} unit`).toBe(false);
    }

    const work = wrapper.find('[data-kpi="work"]');
    expect(work.attributes("data-status")).toBe("unknown");
    // The verdict keeps the one limit that was measured and names it.
    expect(wrapper.find("[data-verdict]").find(".chip").attributes("data-status")).toBe("red");
    expect(wrapper.find("[data-verdict-detail]").text()).toContain("Rule breaks");
    // The window line needs `overview.kpi`; its own block still counts.
    expect(wrapper.find("[data-period]").text()).toContain("No data yet");
    // `overview.violations` did arrive: its own card keeps its figure.
    expect(wrapper.find('[data-kpi="violations"]').find(".kpi-card__value").text()).toBe("2");
  });

  it("draws no unit on any card when the board carries no blocks at all", async () => {
    // The blank board is the case that must hold for all four cards at once:
    // every value is a dash, so no card may print a unit beside it.
    wrapper = await mountPage(null);

    for (const name of ["merged", "work", "fix", "violations"]) {
      const cell = wrapper.find(`[data-kpi="${name}"] .kpi-card__value`);
      expect(cell.text(), `${name} value`).toBe("\u2014");
      expect(cell.find(".unit").exists(), `${name} unit`).toBe(false);
    }
  });

  it("keeps the unit on a card that did measure its figure", async () => {    // The counterpart of the case above: with the blocks in, the unit is drawn
    // again - the guard is about the value, not about hiding units.
    wrapper = await mountPage(golden as unknown as Board);

    expect(wrapper.find('[data-kpi="work"] .kpi-card__value').text()).toBe("28,6min");
    expect(wrapper.find('[data-kpi="work"] .kpi-card__value .unit').exists()).toBe(true);
    expect(wrapper.find('[data-kpi="fix"] .kpi-card__value').text()).toBe("0,0%");
    expect(wrapper.find('[data-kpi="fix"] .kpi-card__value .unit').exists()).toBe(true);
  });

  it("answers the efficiency stat row from the blocks that carry each figure", async () => {
    // Without `overview.trend` the day series is gone: the median and the last
    // day print the dash and the chart says so, but the rework share (from
    // `overview.kpi`) still reads its own block.
    wrapper = await mountPage(golden as unknown as Board, ["overview.trend"]);

    const efficiency = wrapper.find('[data-widget="efficiency"]');
    expect(efficiency.find(".empty-state--empty").exists()).toBe(true);
    const values = efficiency.findAll(".eff-stat .v").map((cell) => cell.text());
    expect(values[0]).toBe("\u2014"); // median: the day series is gone
    expect(values[1]).toBe("\u2014"); // last day: same series
    expect(values[2]).toBe("0%"); // rework share: overview.kpi answered
    expect(efficiency.findAll(".eff-stat .n")[2].text()).toBe("limit 10%");
  });

  it("prices a merged task in the meta line from the full spec price", async () => {
    // The golden's item is incomplete (conductor unmarked): the reason, not 0.
    wrapper = await mountPage(golden as unknown as Board);
    expect(wrapper.find("[data-per-merge]").text()).toContain("Not computed");
    wrapper.unmount();

    const summary = summaryOf(golden as unknown as Board);
    const item = {
      ...((summary["specBudget"] as Board)["items"] as Board[])[0],
      merged: 4,
      totalComplete: true,
      tasksRub: 6,
      tasksCreditsRub: 1,
      conductorRub: 5,
      totalRub: 12,
    };
    const totals = { tasksRub: 6, tasksCreditsRub: 1, conductorRub: 5, totalRub: 12 };
    wrapper = await mountPage({
      ...(golden as unknown as Board),
      summary: { ...summary, specBudget: { items: [item], totals } },
    });

    const perMerge = wrapper.find("[data-per-merge]");
    expect(perMerge.text()).toContain("Per merged task \u2248 3,00\u00a0\u20bd");
    // The breakdown lives on the line's tooltip, not in a second sentence.
    expect(perMerge.attributes("title")).toBe(
      "tasks 6,00\u00a0\u20bd (ledger) \u00b7 credits 1,00\u00a0\u20bd (estimate) \u00b7 conductor 5,00\u00a0\u20bd (unmarked)",
    );
    // The efficiency stat reads the same figure, not the old task-bill one.
    expect(wrapper.findAll('[data-widget="efficiency"] .eff-stat .v')[3].text()).toBe("\u2248 3,00\u00a0\u20bd");
  });

  it("signs the per-merge rate with the number of priced merged tasks", async () => {
    // R4.4, W-13: the coverage is signed at the figure, not in a paragraph
    // below it - and only beside a rate that was actually computed.
    const summary = summaryOf(golden as unknown as Board);
    const item = {
      ...((summary["specBudget"] as Board)["items"] as Board[])[0],
      merged: 4,
      totalComplete: true,
      tasksRub: 6,
      tasksCreditsRub: 1,
      conductorRub: 5,
      totalRub: 12,
    };
    const totals = { tasksRub: 6, tasksCreditsRub: 1, conductorRub: 5, totalRub: 12 };
    wrapper = await mountPage({
      ...(golden as unknown as Board),
      summary: { ...summary, specBudget: { items: [item], totals } },
    });

    const perMerge = wrapper.find("[data-per-merge]");
    expect(perMerge.text()).toContain("Per merged task \u2248 3,00\u00a0\u20bd");
    expect(perMerge.find(".overview__meta-sub").text()).toBe(
      "task bill over 4 merged task(s) with a price \u00b7 spend outside tasks excluded",
    );
    wrapper.unmount();

    // Without an honest rate the caption is absent: the reason stands alone.
    wrapper = await mountPage(golden as unknown as Board);
    const unknown = wrapper.find("[data-per-merge]");
    expect(unknown.text()).toContain("Not computed");
    expect(unknown.find(".overview__meta-sub").exists()).toBe(false);
  });

  it("gives a figure and its unit two boxes, so no gap can collapse", async () => {
    wrapper = await mountPage(golden as unknown as Board);

    // As one run of inline text the unit's margin collapsed and the page read
    // "38 209,03₽" as a single token. The number and the unit are now siblings
    // in a flex row: the gap between them is layout, not decoration.
    const hero = wrapper.find("[data-hero]");
    const heroNumber = hero.find(".money-hero__number");
    const heroUnit = hero.find(".money-hero__figure .unit");
    expect(heroNumber.text()).toContain("862,48");
    expect(heroUnit.text()).toBe("\u20bd");
    expect(heroNumber.element.nextElementSibling).toBe(heroUnit.element);

    // The same shape on every card that carries a unit.
    for (const name of ["work", "fix"]) {
      const card = wrapper.find(`[data-kpi="${name}"]`);
      const number = card.find(".kpi-card__number");
      const unit = card.find(".kpi-card__value .unit");
      expect(number.exists()).toBe(true);
      expect(unit.exists()).toBe(true);
      expect(number.element.nextElementSibling).toBe(unit.element);
    }
  });

  it("lets a panel shrink to its notice when it has no chart", async () => {
    // The trend block is absent, so the efficiency panel has no series.
    wrapper = await mountPage(golden as unknown as Board, ["overview.trend"]);

    const chart = wrapper.find('[data-widget="efficiency"] .chart');
    // `BaseChart` marks its own root and drops the chart's height: a panel that
    // kept 260 px around one sentence pushed every panel below it down.
    expect(chart.attributes("data-chart-empty")).toBe("empty");
    expect(chart.attributes("style")).toContain("height: auto");
    expect(chart.attributes("style")).not.toContain("var(--chart-height");
  });

  it("says a chart's source is unavailable when its block answered with an error", async () => {
    wrapper = await mountPage(golden as unknown as Board);
    const store = useAppState();
    store.applyError({ type: "error", block: "overview.trend", code: "trend-failed", message: "down" });
    await flushPromises();

    // The three panels that read `overview.trend` say so, and keep the series
    // they already drew rather than blanking the chart (R17.3).
    for (const panel of ["efficiency", "spend", "merged-fix"]) {
      const line = wrapper.find(`[data-overview-panel="${panel}"] .empty-state--unavailable`);
      expect(line.exists()).toBe(true);
      expect(line.text()).toBe("Data unavailable: the source did not answer.");
    }
    // A panel whose block is fine says nothing.
    expect(wrapper.find('[data-overview-panel="activity"] .empty-state--unavailable').exists()).toBe(false);
    expect(chartOf(wrapper!, '[data-widget="spend"]')).not.toBeNull();
  });

  it("keeps the last good figure under an error frame, and the store says why", async () => {
    wrapper = await mountPage(golden as unknown as Board);
    const store = useAppState();
    store.applyError({ type: "error", block: "overview.money", code: "money-failed", message: "no answer" });
    await flushPromises();

    // A block that arrived keeps its value; the error rides along as a line in
    // the store (design.md: the last good value is kept, `has()` stays true).
    expect(store.blockError("overview.money")?.code).toBe("money-failed");
    expect(store.has(["overview.money"])).toBe(true);
    expect(wrapper.find("[data-hero]").find(".money-hero__figure").text()).toContain("862,48");
    expect(wrapper.find("[data-hero] [data-block-error]").attributes("data-block-error")).toBe("money-failed");
  });

  it("names the failed block under a card whose block answered with an error", async () => {
    wrapper = await mountPage(golden as unknown as Board);
    const store = useAppState();
    // A block that never delivered gets no value, so it lands in the store's
    // `missingErrors` and its section prints the code (foundation R17.3).
    store.applyError({ type: "error", block: "overview.violations", code: "viol-failed", message: "down" });
    await flushPromises();

    const line = wrapper.find('[data-kpi="violations"] [data-block-error]');
    expect(line.exists()).toBe(true);
    expect(line.attributes("data-block-error")).toBe("viol-failed");
    expect(line.text()).toContain("The block did not answer: viol-failed");
  });
});

describe("a live frame re-feeds the charts", () => {
  it("patches summary.spend through one block frame onto the SAME spend instance", async () => {
    wrapper = await mountPage(golden as unknown as Board);
    const store = useAppState();
    const before = chartOf(wrapper!, '[data-widget="spend"]')!;
    expect(before).not.toBeNull();
    const setOption = vi.spyOn(before, "setOption");
    const calls = setOption.mock.calls.length;

    // The live path: one `overview.trend` frame carrying the moved spend days.
    const summary = summaryOf(golden as unknown as Board);
    const spend = { ...(summary["spend"] as Board) };
    const days = (spend["days"] as Array<Board>).map((day) => ({ ...day }));
    days[0] = { ...days[0], totalRub: 99.5, rub: 37.5, creditsRub: 0, subscriptionsRub: 62, measured: true };
    spend["days"] = days;
    store.applyBlock({
      type: "block",
      block: "overview.trend",
      revision: 99,
      at: "2026-11-20T12:05:00Z",
      data: { summary: { ...summaryOf(summary), spend } },
    });

    await flushPromises();

    expect(chartOf(wrapper!, '[data-widget="spend"]')).toBe(before);
    expect(setOption.mock.calls.length - calls).toBe(1);
    const option = before.getOption() as { series: Array<{ name?: string; data: Array<unknown> }> };
    const rubles = option.series.find((entry) => entry.name === "rubles")!;
    expect(rubles.data[0]).toBe(37.5);
  });

  it("switches the heatmap's metric on the SAME instance, exactly one setOption", async () => {
    wrapper = await mountPage(golden as unknown as Board);
    const before = chartOf(wrapper!, '[data-widget="activity"]')!;
    expect(before).not.toBeNull();
    const setOption = vi.spyOn(before, "setOption");
    const calls = setOption.mock.calls.length;

    await wrapper.find('[data-metric="actions"]').trigger("click");
    await flushPromises();

    expect(chartOf(wrapper!, '[data-widget="activity"]')).toBe(before);
    expect(setOption.mock.calls.length - calls).toBe(1);
    expect(window.localStorage.getItem("harness.heat")).toBe("actions");
  });

  it("keeps the page upright on a board with no blocks at all", async () => {
    wrapper = await mountPage(null);

    expect(wrapper.find("[data-hero]").find(".money-hero__figure").text()).toBe("\u2014");
    // The verdict's chip says the status; with nothing measured it is `unknown`.
    // The word under it is `verdict.unknown` from the legacy catalogue.
    const chip = wrapper.find("[data-verdict]").find(".chip");
    expect(chip.attributes("data-status")).toBe("unknown");
    expect(chip.text()).toBe("no data");
    expect(wrapper.find('[data-widget="spend"]').find(".empty-state--empty").text()).toBe("No spend data");
    expect(wrapper.find('[data-widget="merged-fix"]').find(".empty-state--empty").exists()).toBe(true);
    expect(wrapper.find("[data-period]").text()).toContain("No data yet");
  });
});
