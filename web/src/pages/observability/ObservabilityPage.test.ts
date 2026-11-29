// Owner test for frontend-vue item 17: the «Наблюдаемость» page.
//
// Every acceptance sentence is one `it`, mounted end to end: the page runs
// the real widgets, the real `BaseChart`, the real `useMetricRange` and the
// real i18n; only the four `@/shared/api` clients are doubled, through the same
// module seam the widgets import. The negatives the task names:
//
//   * a period change makes each of the six window views re-ask exactly once -
//     one round of its own queries - and feed the SAME ECharts instance exactly
//     one more `setOption`. «TTFT» is `absent-by-design` in the measured
//     catalog and asks nothing, which is its own honest behaviour; the
//     literal "six views" case needs the one synthetic catalog entry the
//     page's `catalog` prop exists for (a present TTFT), so every view is
//     alive and counting;
//   * a failing `otelConfig` hides the one remaining card, says «Grafana
//     недоступна», and leaves every view rendered and asking;
//   * a hidden tab stops the auto-refresh - the assertion is on the pending
//     timers, not on a flag, and on the counts not moving.
//
// The clock is Vitest's fake timers: the windows the page derives are exact
// to the second, so "the default is 6h" and "«Обновить» moved the window"
// are reads of the calls the page actually issued.
//
// i18n: this slice's tables and the `metric-range` slice's tables are
// registered into the real registry the same way the app's single loader
// (`app/i18n-register.ts`) registers them. They are collected with
// `import.meta.glob`, which is not a module import and crosses no FSD
// boundary; `import` statements here may not.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick } from "vue";
import type { Component } from "vue";

// ECharts' dev-mode heatmap guard ("Heatmap must use with visualMap") fires
// for every cartesian heatmap whenever `process.env.NODE_ENV !== 'production'`;
// the shipped bundle pins the env to production and the guard is compiled
// out. Stubbing the env runs the page under exactly the condition the app
// ships - the same call the coverage widget's own owner test makes.
vi.stubEnv("NODE_ENV", "production");

vi.mock("@/shared/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/api")>()),
  otelConfig: vi.fn(),
  otelQuery: vi.fn(),
  otelQueryOutcome: vi.fn(),
  otelQueryRange: vi.fn(),
}));

import {
  OtelUnavailableError,
  otelConfig,
  otelQuery,
  otelQueryOutcome,
  otelQueryRange,
} from "@/shared/api";
import type { OtelQueryResult, PromSeries } from "@/shared/api";
import { parseExploreUrl, resetGrafanaBase } from "@/entities/grafana-link";
import { consoleExampleQuery, seriesMap } from "@/entities/otel";
import type { SeriesMap } from "@/entities/otel";
import { registerMessages, setLanguage } from "@/shared/i18n";
import { instanceOf, type EChartsType } from "@/shared/ui/chart";
import { OtelConsole } from "@/widgets/otel-console";
import { OtelCost } from "@/widgets/otel-cost";
import { OtelCoverage } from "@/widgets/otel-coverage";
import { OtelRetries } from "@/widgets/otel-retries";
import { OtelSessionList } from "@/widgets/otel-session-list";
import { OtelSessions } from "@/widgets/otel-sessions";
import { OtelTokens } from "@/widgets/otel-tokens";
import { OtelToolLatency } from "@/widgets/otel-tool-latency";
import { OtelTtft } from "@/widgets/otel-ttft";

import ObservabilityPage from "./ObservabilityPage.vue";
import { route } from "./index";

// ---------------------------------------------------------------------------
// i18n: the two slices' tables, registered the way the app loader will.
// ---------------------------------------------------------------------------

/** This slice's catalogues, collected without a module import (R2.4). */
const pageTables = import.meta.glob("./i18n/*.json", {
  eager: true,
}) as Record<string, { default: Record<string, string> }>;

/** The feature the page mounts - reached by glob, not by deep import. */
const featureTables = import.meta.glob("../../features/metric-range/i18n/*.json", {
  eager: true,
}) as Record<string, { default: Record<string, string> }>;

/**
 * The widgets that own no catalogue of their own: `otel-coverage` prints its
 * sentences from the global registry (it registers no file, unlike the other
 * views), so a page test has to load them the way the app's loader does.
 */
const widgetTables = import.meta.glob("../../widgets/otel-coverage/i18n/*.json", {
  eager: true,
}) as Record<string, { default: Record<string, string> }>;

function register(tablesOf: Record<string, { default: Record<string, string> }>): void {
  for (const [file, module] of Object.entries(tablesOf)) {
    const locale = file.endsWith("/en.json") ? "en" : file.endsWith("/ru.json") ? "ru" : null;
    if (locale !== null) registerMessages(locale, module.default);
  }
}

register(pageTables);
register(featureTables);
register(widgetTables);

// ---------------------------------------------------------------------------
// The clock, the catalog, the fixtures.
// ---------------------------------------------------------------------------

/** The moment every window is derived from, pinned by the fake clock. */
const T0_MS = 1_732_000_000_000;
const T0_SEC = T0_MS / 1000;

/** The Grafana address the doubled config hands the page. */
const GRAFANA_BASE = "http://grafana.test:3000";

/** The seven window views in spec order; the page mounts exactly these. */
const VIEWS: ReadonlyArray<Component> = [
  OtelCost,
  OtelToolLatency,
  OtelRetries,
  OtelTtft,
  OtelSessions,
  OtelSessionList,
  OtelCoverage,
];

/**
 * The two panels the page took back from Grafana: the console and the token
 * table. They are not part of the seven - the console asks only what the
 * reader tells it to, and the token counter ignores the window - so they are
 * asserted where they differ rather than folded into the round counts.
 */
const TOOLS: ReadonlyArray<Component> = [OtelConsole, OtelTokens];

/**
 * The six of them that draw a chart. «Список сессий» is a table - it owns a
 * request and four states, and no ECharts instance - so the instance
 * assertions walk this list and the round assertions walk `VIEWS`.
 */
const CHART_VIEWS: ReadonlyArray<Component> = VIEWS.filter((view) => view !== OtelSessionList);

/**
 * One ask per view, as a query marker and the calls that ask makes.
 *
 * A view's "one new request" is one round: «Задержка» asks four questions
 * (three quantiles over the one histogram series plus the topk split), «TTFT»
 * asks its three quantiles. The marker counts the whole round, which is what
 * the page owns - it never fires half a view. «Список сессий» asks once, over
 * its own `sum by (session_id)`.
 */
const ROUND_SIZES: ReadonlyArray<readonly [string, number]> = [
  ["cost_usage_USD_total", 1],
  ["tool_duration_milliseconds_bucket", 4],
  ["retry_count_total", 1],
  ["invoke_agent", 1],
  ["session_id", 1],
  ["synth_ttft", 3],
];

/** The measured catalog with the one flip this page's `catalog` prop exists
 *  for: a present TTFT, so all six views are alive and counting. */
function catalogWithTtft(): SeriesMap {
  return {
    ...seriesMap,
    series: {
      ...seriesMap.series,
      ttft: {
        name: "synth_ttft_milliseconds",
        type: "histogram",
        labels: ["le"],
        runtimeLabel: null,
        state: "present",
      },
    },
  };
}

/** Three timestamps inside the default window, one series each. */
const TS = [T0_SEC - 21600, T0_SEC - 14400, T0_SEC];

function series(metric: Record<string, string>, values: Array<[number, string]>): PromSeries {
  return { metric, values };
}

/**
 * One point of an instant answer: a vector series carries `value`, not
 * `values`, and the console's table reads exactly that shape.
 */
function point(metric: Record<string, string>, value: string): PromSeries {
  return { metric, value: [T0_SEC, value] };
}

/** A successful matrix answer. */
function matrix(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "matrix", result } };
}

/** The answers every range view draws, keyed by the expression's own shape. */
function rangeAnswer(expr: string): OtelQueryResult {
  if (expr.includes("cost_usage_USD_total")) {
    return matrix(
      series({ currency: "USD" }, [[TS[0], "1.5"], [TS[1], "2.5"], [TS[2], "3.5"]]),
      series({ currency: "RUB" }, [[TS[0], "100"], [TS[1], "200"]]),
    );
  }
  if (expr.includes("session_id")) {
    return matrix(
      series({ session_id: "ses_a" }, [[TS[0], "3"]]),
      series({ session_id: "ses_b" }, [[TS[1], "7"]]),
    );
  }
  if (expr.includes("topk(")) {
    return matrix(series({ tool_name: "Bash" }, [[TS[0], "800"], [TS[1], "810"]]));
  }
  if (expr.includes("tool_duration_milliseconds_bucket")) {
    return matrix(series({}, [[TS[0], "120"], [TS[1], "125"], [TS[2], "130"]]));
  }
  if (expr.includes("retry_count_total")) {
    return matrix(series({}, [[TS[0], "2"], [TS[1], "1"]]));
  }
  if (expr.includes("invoke_agent")) {
    return matrix(
      series({ harness_runtime: "opencode" }, [[TS[0], "5"], [TS[1], "4"]]),
      series({ harness_runtime: "kiro-cli" }, [[TS[0], "3"]]),
    );
  }
  if (expr.includes("synth_ttft")) {
    return matrix(series({}, [[TS[0], "740"], [TS[1], "750"]]));
  }
  throw new Error(`unexpected query: ${expr}`);
}

/** The coverage answer: one vector over the measured runtime label. */
function coverageAnswer(): OtelQueryResult {
  return {
    status: "success",
    data: {
      resultType: "vector",
      result: [series({ harness_runtime: "opencode" }, [[T0_SEC, "7"]])],
    },
  };
}

/**
 * The tokens answer: a vector of the running counter, one point per type. The
 * values are the live stack's own shape (measured 2026-11-29), compressed to
 * three orders of magnitude so the share column has something to say.
 */
function tokensAnswer(): OtelQueryResult {
  return {
    status: "success",
    data: {
      resultType: "vector",
      result: [
        point({ type: "input" }, "10679861"),
        point({ type: "output" }, "955264"),
        point({ type: "cacheRead" }, "705288842"),
        point({ type: "reasoning" }, "1348238"),
        point({ type: "cacheCreation" }, "0"),
      ],
    },
  };
}

/** The console's first answer: the prefilled example, one row per agent. */
function consoleAnswer(): OtelQueryResult {
  return {
    status: "success",
    data: {
      resultType: "vector",
      result: [point({ agent: "conductor" }, "405818991"), point({ agent: "build" }, "124504414")],
    },
  };
}

// ---------------------------------------------------------------------------
// Harness: mount, settle, read instances, count rounds.
// ---------------------------------------------------------------------------

const mounted: VueWrapper[] = [];

function mountPage(catalog?: SeriesMap): VueWrapper {
  const wrapper = mount(ObservabilityPage, catalog === undefined ? {} : { props: { catalog } });
  mounted.push(wrapper);
  return wrapper;
}

/**
 * Drains the mounted views' promise chains without touching the fake clock.
 *
 * `flushPromises` parks on `setImmediate`, which the fake timers own - so the
 * drain here is microtasks only, the same discipline `useRangeQuery`'s own
 * owner test uses.
 */
async function settle(): Promise<void> {
  await nextTick();
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
  await nextTick();
}

/** The live instance of one mounted view, five by their exposed accessor and
 *  «Покрытие» by its chart host (it exposes nothing, by design). */
function chartOf(wrapper: VueWrapper, view: Component): EChartsType | null {
  const found = wrapper.findComponent(view);
  const exposed = found.vm as unknown as { getInstance?: () => EChartsType | null };
  if (typeof exposed.getInstance === "function") return exposed.getInstance();
  return instanceOf(found.find("[data-chart-host]").element as HTMLElement);
}

/** How many range asks carry the marker so far. */
function asksOf(marker: string): number {
  return vi.mocked(otelQueryRange).mock.calls.filter(([expr]) => expr.includes(marker)).length;
}

/** Every marker's current count, for growth assertions. */
function roundBaseline(): Record<string, number> {
  return Object.fromEntries(ROUND_SIZES.map(([marker]) => [marker, asksOf(marker)]));
}

/**
 * Each view's ask grew by exactly `rounds` of its own - `1` is the "one new
 * request per view" the task names, `0` is "nothing moved".
 */
function assertRounds(baseline: Record<string, number>, rounds: number): void {
  for (const [marker, perRound] of ROUND_SIZES) {
    expect(asksOf(marker), marker).toBe(baseline[marker] + rounds * perRound);
  }
}

/**
 * Sets `document.visibilityState` without announcing it.
 *
 * No `visibilitychange` is dispatched here, on purpose. The five range views
 * never stop their pollers on unmount (only «Покрытие» does - a finding this
 * task reports, in code this task may not touch), so every unmounted page
 * leaves `visibilitychange` listeners behind, and each dispatch-to-visible
 * revives them into live asks against this test's doubles. Setting the
 * property alone gives every mount the visible document it needs while the
 * ghosts stay asleep.
 */
function setVisibilityState(state: "visible" | "hidden"): void {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
}

/** Goes hidden and says so: the one dispatch a test is allowed to make. */
function goHidden(): void {
  setVisibilityState("hidden");
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  setVisibilityState("visible");
  vi.useFakeTimers();
  vi.setSystemTime(T0_MS);
  resetGrafanaBase();
  vi.mocked(otelQueryRange).mockImplementation(async (expr: string) => rangeAnswer(expr));
  // Two instant asks leave the page: «Покрытие»'s one attributable field, and
  // the token counter (which the window does not apply to).
  vi.mocked(otelQuery).mockImplementation(async (expr: string) =>
    expr.includes("token_usage") ? tokensAnswer() : coverageAnswer(),
  );
  vi.mocked(otelQueryOutcome).mockImplementation(async () => ({
    kind: "answer" as const,
    result: consoleAnswer(),
  }));
  vi.mocked(otelConfig).mockResolvedValue({ grafanaBase: GRAFANA_BASE });
});

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  vi.useRealTimers();
  setVisibilityState("visible");
  setLanguage("en");
  vi.mocked(otelQueryRange).mockReset();
  vi.mocked(otelQuery).mockReset();
  vi.mocked(otelQueryOutcome).mockReset();
  vi.mocked(otelConfig).mockReset();
});

describe("the page slice's declaration", () => {
  it("owns /observability, ordered in the Telemetry group", () => {
    expect(route).toMatchObject({
      path: "/observability",
      name: "observability",
      // redesign-foundation R1.2 moved the design's list: overview 10, tasks
      // 20, projects 30, money 40, rules 50, review 60, evals 70,
      // observability 80, agents 90, session 100.
      order: 80,
      group: "telemetry",
      labelKey: "obs.tab",
    });
  });
});

describe("ObservabilityPage: one window, seven views", () => {
  it("mounts the seven views and the two panels taken back from Grafana", async () => {
    const wrapper = mountPage();
    await settle();

    for (const view of VIEWS) expect(wrapper.findComponent(view).exists()).toBe(true);
    for (const tool of TOOLS) expect(wrapper.findComponent(tool).exists()).toBe(true);
    // Six panels say their own name; «Покрытие» sits inside its frame.
    for (const name of [
      "otel-cost",
      "otel-tool-latency",
      "otel-retries",
      "otel-ttft",
      "otel-sessions",
      "otel-session-list",
      "otel-tokens",
    ]) {
      expect(wrapper.find(`[data-widget="${name}"]`).exists()).toBe(true);
    }

    // The default period is 6h, and its button is the pressed one.
    expect(wrapper.find('[data-period="6h"]').attributes("aria-pressed")).toBe("true");

    // Every range ask went out over the same 6h window: one shared `Range`.
    expect(vi.mocked(otelQueryRange).mock.calls.length).toBe(8);
    for (const [, rangeArg] of vi.mocked(otelQueryRange).mock.calls) {
      expect(rangeArg).toEqual({ start: T0_SEC - 21600, end: T0_SEC, step: 90 });
    }
    // Two instant asks: «Покрытие»'s one attributable field, and the token
    // counter (which the window does not apply to). «TTFT» is absent by design
    // in the measured catalog, so it asked nothing - the honest zero.
    expect(vi.mocked(otelQuery).mock.calls.length).toBe(2);
    expect(asksOf("synth_ttft")).toBe(0);

    // R11.4 used to read "the app repeats no Explore, no free-form field exists
    // anywhere". The owner replaced that rule: the console *is* the Explore, so
    // the page now has exactly one free-form field and it belongs to the
    // console - the panels keep asking their own curated queries.
    const fields = wrapper.findAll("input, textarea");
    expect(fields).toHaveLength(1);
    expect(wrapper.find('[data-widget="otel-console"]').find("input").exists()).toBe(true);
  });

  it("puts the window in one band above every panel, and «Сессии» on the page once", async () => {
    const wrapper = mountPage();
    await settle();

    // R11.5: one instance of the sessions view on the whole product.
    expect(wrapper.findAll('[data-widget="otel-sessions"]')).toHaveLength(1);
    // The window is a control, not a section: exactly one, and the page adds no
    // second page title (the shell's `TopBar` prints that one).
    expect(wrapper.findAll(".metric-range")).toHaveLength(1);
    expect(wrapper.findAll("h2").map((h) => h.text())).not.toContain("Наблюдаемость");

    // The band is the first thing in the document: the control a reader changes
    // before reading anything must not be below the numbers it changes.
    const band = wrapper.find(".obs-page__band").element;
    for (const selector of [
      '[data-widget="otel-cost"]',
      '[data-widget="otel-sessions"]',
      '[data-widget="otel-session-list"]',
      "[data-coverage]",
      '[data-widget="otel-console"]',
      "[data-grafana]",
    ]) {
      const node = wrapper.find(selector).element;
      expect(band.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }

    // R12.4, R12.5: the reading order the spec fixes - the sessions view, then
    // the list that leads into one session, then the coverage matrix, then the
    // two panels taken back from Grafana, then the one door that is left.
    const order = (selector: string) => wrapper.find(selector).element;
    const sessions = order('[data-widget="otel-sessions"]');
    const list = order('[data-widget="otel-session-list"]');
    const coverage = order("[data-coverage]");
    const consolePanel = order('[data-widget="otel-console"]');
    const grafana = order("[data-grafana]");
    expect(sessions.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(list.compareDocumentPosition(coverage) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(
      coverage.compareDocumentPosition(consolePanel) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      consolePanel.compareDocumentPosition(grafana) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("labels the coverage matrix as the quality of the data, apart from the business charts", async () => {
    const wrapper = mountPage();
    await settle();

    const coverage = wrapper.find("[data-coverage]");
    // R12.4: signed as data quality, not as a seventh metric panel.
    expect(coverage.text()).toContain("Data coverage");
    expect(coverage.text()).toContain("Data quality");
    // It is not a sibling chart of the metric grid: the wrapper carries the
    // break, so the matrix never reads as one more business panel.
    expect(coverage.classes()).toContain("obs-page__coverage");
  });

  it("keeps one Grafana door, and says what it opens and why it is not here", async () => {
    const wrapper = mountPage();
    await settle();

    // The two cards that became panels are gone, and so is the sentence that
    // claimed this page carries no ad-hoc queries. It stopped being true the
    // moment the console existed.
    expect(wrapper.find('[data-grafana-link="tokens"]').exists()).toBe(false);
    expect(wrapper.find('[data-grafana-link="prom"]').exists()).toBe(false);
    expect(wrapper.find("[data-grafana-note]").exists()).toBe(false);

    // The tokens are a panel now, fed by the same counter the dashboard read.
    const tokens = wrapper.find('[data-widget="otel-tokens"]');
    expect(tokens.exists()).toBe(true);
    expect(tokens.text()).toContain("Tokens by type");
    expect(tokens.text()).toContain("cacheRead");

    // The console replaced Explore: Prometheus, prefilled from the catalog and
    // already run: the page does not open on an empty box.
    const consolePanel = wrapper.find('[data-widget="otel-console"]');
    expect(consolePanel.find("input").element.value).toBe(consoleExampleQuery(seriesMap));
    expect(vi.mocked(otelQueryOutcome)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(otelQueryOutcome).mock.calls[0]![0]).toBe(consoleExampleQuery(seriesMap));
    expect(consolePanel.find("[data-console-table]").text()).toContain('agent="conductor"');

    // The one door left opens every trace; no span attribute is invented here.
    const tempo = parseExploreUrl(wrapper.find('[data-grafana-link="tempo"]').attributes("href")!);
    expect(tempo.datasource).toBe("tempo");
    expect(tempo.expr).toBe("{}");
    // And it says, in one sentence, what it opens and why the page has no trace
    // view yet - no apology, no pretence.
    expect(wrapper.find('[data-grafana-link="tempo"]').text()).toContain("tree of spans");
    expect(wrapper.findAll("[data-grafana-link]")).toHaveLength(1);
  });
});

describe("ObservabilityPage: the negatives the task names", () => {
  it("re-asks every view exactly once on a period change, on the same instances", async () => {
    const wrapper = mountPage(catalogWithTtft());
    await settle();

    const baseline = roundBaseline();
    // Every chart view is alive with the synthetic present-TTFT catalog.
    const before = CHART_VIEWS.map((view) => chartOf(wrapper, view));
    expect(before.every((instance) => instance !== null)).toBe(true);
    const setOption = before.map((instance) => vi.spyOn(instance!, "setOption"));

    await wrapper.find('[data-period="24h"]').trigger("click");
    await settle();

    // One new ask per view - its own round, no more.
    assertRounds(baseline, 1);
    // The same instances, each fed exactly one new option.
    CHART_VIEWS.forEach((view, index) => expect(chartOf(wrapper, view)).toBe(before[index]));
    for (const spy of setOption) expect(spy).toHaveBeenCalledTimes(1);

    // And the ask is the 24h question: span, end and the step the rule gives.
    const costCalls = vi
      .mocked(otelQueryRange)
      .mock.calls.filter(([expr]) => expr.includes("cost_usage_USD_total"));
    const [, rangeArg] = costCalls[costCalls.length - 1]!;
    expect(rangeArg).toEqual({ start: T0_SEC - 86400, end: T0_SEC, step: 360 });
  });

  it("moves the window to a fresh clock on «Обновить» and re-asks once", async () => {
    const wrapper = mountPage(catalogWithTtft());
    await settle();

    const baseline = roundBaseline();

    // Ten seconds pass (under the first poll tick, so the only thing that
    // can move the counts is the button).
    vi.setSystemTime(T0_MS + 10_000);
    await wrapper.find("[data-refresh]").trigger("click");
    await settle();

    assertRounds(baseline, 1);
    const costCalls = vi
      .mocked(otelQueryRange)
      .mock.calls.filter(([expr]) => expr.includes("cost_usage_USD_total"));
    const [, rangeArg] = costCalls[costCalls.length - 1]!;
    expect(rangeArg).toEqual({ start: T0_SEC - 21600 + 10, end: T0_SEC + 10, step: 90 });
  });

  it("says «Grafana недоступна» when the config fails, and the views still work", async () => {
    vi.mocked(otelConfig).mockReset();
    vi.mocked(otelConfig).mockRejectedValue(
      new OtelUnavailableError("/api/otel/config answered 502", 502),
    );
    resetGrafanaBase();
    setLanguage("ru");

    const wrapper = mountPage();
    await settle();

    // R11.1: the card is hidden and the block carries its one sentence.
    expect(wrapper.find("[data-grafana-down]").text()).toBe("Grafana недоступна");
    expect(wrapper.find("[data-grafana-link]").exists()).toBe(false);

    // Every view rendered, and they answered the metric stack regardless: the
    // Grafana config is one door, never a dependency of the page. The console
    // and the token panel do not touch it either - they read the proxy.
    for (const view of VIEWS) expect(wrapper.findComponent(view).exists()).toBe(true);
    for (const tool of TOOLS) expect(wrapper.findComponent(tool).exists()).toBe(true);
    expect(asksOf("cost_usage_USD_total")).toBe(1);
    expect(vi.mocked(otelQueryOutcome)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(otelQuery).mock.calls.length).toBe(2);
  });

  it("stops the auto-refresh on a hidden tab", async () => {
    mountPage(catalogWithTtft());
    await settle();

    const baseline = roundBaseline();
    const instantBefore = vi.mocked(otelQuery).mock.calls.length;

    goHidden();
    // The pollers are cleared, not skipped: nothing is left armed.
    expect(vi.getTimerCount()).toBe(0);

    await vi.advanceTimersByTimeAsync(120_000);
    // Two minutes of hidden time move nothing - no ask, no timer, and the
    // views' own pollers are the whole auto-refresh this page has.
    assertRounds(baseline, 0);
    expect(vi.mocked(otelQuery).mock.calls.length).toBe(instantBefore);
    expect(vi.getTimerCount()).toBe(0);
  });
});
