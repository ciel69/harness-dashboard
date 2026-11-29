// Owner test for frontend-vue item 17: the «Наблюдаемость» page.
//
// Every acceptance sentence is one `it`, mounted end to end: the page runs
// the real widgets, the real `BaseChart`, the real `useMetricRange` and the
// real i18n; only the four `@/shared/api` clients are doubled, through the same
// module seam the widgets import. The negatives the task names:
//
//   * **nothing on the page is typed into**: the owner's second verdict retired
//     the PromQL console (`зачем мне самому что-то писать, если это уже готовый
//     дашборд?`), so the page carries no `input` and no `textarea` at all and
//     every panel asks its own curated question;
//   * a period change makes each window view re-ask exactly once - one round of
//     its own queries - and feed the SAME ECharts instance exactly one more
//     `setOption`. «TTFT» is `absent-by-design` in the measured catalog and asks
//     nothing, which is its own honest behaviour; the literal "every view" case
//     needs the one synthetic catalog entry the page's `catalog` prop exists for
//     (a present TTFT), so every view is alive and counting;
//   * a failing `otelConfig` hides the one remaining card, says «Grafana
//     недоступна», and leaves every view rendered and asking;
//   * a hidden tab stops the auto-refresh - the assertion is on the pending
//     timers, not on a flag, and on the counts not moving.
//
// The clock is Vitest's fake timers: the windows the page derives are exact to
// the second, so "the default is 6h" and «Обновить» moved the window" are reads
// of the calls the page actually issued.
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
  otelQueryRange: vi.fn(),
}));

import { OtelUnavailableError, otelConfig, otelQuery, otelQueryRange } from "@/shared/api";
import type { OtelQueryResult, PromSeries } from "@/shared/api";
import { parseExploreUrl, resetGrafanaBase } from "@/entities/grafana-link";
import { SESSION_SPLIT_LABEL, seriesMap, sessionsInWindowQuery } from "@/entities/otel";
import type { SeriesMap } from "@/entities/otel";
import { registerMessages, setLanguage } from "@/shared/i18n";
import { type EChartsType } from "@/shared/ui/chart";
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
// i18n: the slices' tables, registered the way the app loader will.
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

/** The six window views in spec order; the page mounts exactly these. */
const VIEWS: ReadonlyArray<Component> = [
  OtelCost,
  OtelToolLatency,
  OtelSessions,
  OtelRetries,
  OtelTtft,
  OtelSessionList,
  OtelCoverage,
];

/** The token panel: it reads the window but does not draw over it. */
const TOOLS: ReadonlyArray<Component> = [OtelTokens];

/**
 * The three of them that expose their ECharts instance. «Сессии» and «Ретраи»
 * draw a line through `BaseChart` but expose only `refresh` (the figure is what
 * the caller drives), «Список сессий» is a table and «Покрытие» is a matrix of
 * marks - so the instance assertions walk this list and the round assertions
 * walk `VIEWS`. The two lines are under test in their own panels' tests.
 */
const CHART_VIEWS: ReadonlyArray<Component> = VIEWS.filter(
  (view) => view !== OtelSessionList && view !== OtelCoverage && view !== OtelSessions && view !== OtelRetries,
);

/**
 * One ask per range view, as a query marker and the calls that ask makes.
 *
 * «Задержка» asks four questions (three quantiles over the one histogram series
 * plus the topk split); «Список сессий» asks once, over its own
 * `sum by (session_id)` of the session counter; the two panels that carry a
 * shape ask their line once. «Сессии» and «Ретраи» also ask an instant
 * window-total question, counted on `otelQuery` instead.
 */
const RANGE_ROUNDS: ReadonlyArray<readonly [string, number]> = [
  ["cost_usage_USD_total", 1],
  ["tool_duration_milliseconds_bucket", 4],
  ["session_id", 1],
  ["count(claude_code_session_count_total)", 1],
  ["sum(claude_code_retry_count_total)", 1],
  ["synth_ttft", 3],
];

/**
 * One ask per instant view. «Покрытие» asks its one attributable field and the
 * token counter is asked once; «Сессии» and «Ретраи» ask their window totals.
 */
const INSTANT_ROUNDS: ReadonlyArray<readonly [string, number]> = [
  ["count by (harness_runtime)", 1],
  ["token_usage_tokens_total", 1],
  ["session_count_total", 1],
  ["retry_count_total", 1],
];

/** The measured catalog with the one flip this page's `catalog` prop exists
 *  for: a present TTFT, so all views are alive and counting. */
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

/** One point of an instant answer. */
function point(metric: Record<string, string>, value: string): PromSeries {
  return { metric, value: [T0_SEC, value] };
}

/** A successful matrix answer. */
function matrix(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "matrix", result } };
}

/** A successful instant vector answer. */
function vector(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "vector", result } };
}

/** The answers every range view draws, keyed by the expression's own shape. */
function rangeAnswer(expr: string): OtelQueryResult {
  if (expr.includes("cost_usage_USD_total")) {
    return matrix(
      series({ currency: "USD" }, [[TS[0], "1.5"], [TS[1], "2.5"], [TS[2], "3.5"]]),
      series({ currency: "RUB" }, [[TS[0], "100"], [TS[1], "200"]]),
    );
  }
  // The two shapes under the figures: live sessions (a rising count) and the
  // cumulative retry counter (flat at 8 - the honest picture of "no retries").
  if (expr === "count(claude_code_session_count_total)") {
    return matrix(series({}, [[TS[0], "51"], [TS[1], "68"], [TS[2], "84"]]));
  }
  if (expr === "sum(claude_code_retry_count_total)") {
    return matrix(series({}, [[TS[0], "8"], [TS[1], "8"], [TS[2], "8"]]));
  }
  if (expr.includes("session_id")) {
    return matrix(
      series({ session_id: "ses_a" }, [[TS[0], "1"]]),
      series({ session_id: "ses_b" }, [[TS[1], "1"]]),
    );
  }
  if (expr.includes("topk(")) {
    return matrix(series({ tool_name: "Bash" }, [[TS[0], "800"], [TS[1], "810"]]));
  }
  if (expr.includes("tool_duration_milliseconds_bucket")) {
    return matrix(series({}, [[TS[0], "120"], [TS[1], "125"], [TS[2], "130"]]));
  }
  if (expr.includes("synth_ttft")) {
    return matrix(series({}, [[TS[0], "740"], [TS[1], "750"]]));
  }
  throw new Error(`unexpected range query: ${expr}`);
}

/**
 * The answers the instant views read. Two of them are the real stack's own
 * numbers on 2026-11-29: 39 main and 17 subagent sessions in six hours, and no
 * retry at all - which is a value, not a blank panel.
 */
function instantAnswer(expr: string): OtelQueryResult {
  if (expr.includes("session_count_total")) {
    return vector(
      point({ is_subagent: "false" }, "39"),
      point({ is_subagent: "true" }, "17"),
    );
  }
  if (expr.includes("retry_count_total")) return vector(point({}, "0"));
  if (expr.includes("token_usage")) {
    return vector(
      point({ type: "input" }, "10679861"),
      point({ type: "output" }, "955264"),
      point({ type: "cacheRead" }, "705288842"),
      point({ type: "reasoning" }, "1348238"),
      point({ type: "cacheCreation" }, "0"),
    );
  }
  if (expr.includes("count by (harness_runtime)")) {
    return vector(series({ harness_runtime: "opencode" }, [[T0_SEC, "7"]]));
  }
  throw new Error(`unexpected instant query: ${expr}`);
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
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
  await nextTick();
}

/** The live instance of one mounted chart view, by the accessor it exposes. */
function chartOf(wrapper: VueWrapper, view: Component): EChartsType | null {
  const found = wrapper.findComponent(view);
  const exposed = found.vm as unknown as { getInstance?: () => EChartsType | null };
  return typeof exposed.getInstance === "function" ? exposed.getInstance() : null;
}

/** How many asks of one client carry the marker so far. */
function asks(client: typeof otelQuery | typeof otelQueryRange, marker: string): number {
  return vi.mocked(client).mock.calls.filter(([expr]) => expr.includes(marker)).length;
}

/** Every marker's current count, for growth assertions. */
function roundBaseline(): Record<string, number> {
  return Object.fromEntries(
    [
      ...RANGE_ROUNDS.map(([marker]) => [`range:${marker}`, asks(otelQueryRange, marker)]),
      ...INSTANT_ROUNDS.map(([marker]) => [`instant:${marker}`, asks(otelQuery, marker)]),
    ],
  );
}

/**
 * Each view's ask grew by exactly `rounds` of its own - `1` is the "one new
 * request per view" the task names, `0` is "nothing moved".
 */
function assertRounds(baseline: Record<string, number>, rounds: number): void {
  for (const [marker, perRound] of RANGE_ROUNDS) {
    expect(asks(otelQueryRange, marker), marker).toBe(baseline[`range:${marker}`]! + rounds * perRound);
  }
  for (const [marker, perRound] of INSTANT_ROUNDS) {
    expect(asks(otelQuery, marker), marker).toBe(baseline[`instant:${marker}`]! + rounds * perRound);
  }
}

/**
 * Sets `document.visibilityState` without announcing it.
 *
 * No `visibilitychange` is dispatched here, on purpose. The range views never
 * stop their pollers on unmount (only «Покрытие» does - a finding this task
 * reports, in code this task may not touch), so every unmounted page leaves
 * `visibilitychange` listeners behind, and each dispatch-to-visible revives them
 * into live asks against this test's doubles. Setting the property alone gives
 * every mount the visible document it needs while the ghosts stay asleep.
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
  vi.mocked(otelQuery).mockImplementation(async (expr: string) => instantAnswer(expr));
  vi.mocked(otelConfig).mockResolvedValue({ grafanaBase: GRAFANA_BASE });
});

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  vi.useRealTimers();
  setVisibilityState("visible");
  setLanguage("en");
  vi.mocked(otelQueryRange).mockReset();
  vi.mocked(otelQuery).mockReset();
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

describe("ObservabilityPage: one window, every panel", () => {
  it("mounts the views and the token panel, and nothing asks to be typed into", async () => {
    const wrapper = mountPage();
    await settle();

    for (const view of VIEWS) expect(wrapper.findComponent(view).exists()).toBe(true);
    for (const tool of TOOLS) expect(wrapper.findComponent(tool).exists()).toBe(true);
    // The panels say their own names; «Покрытие» sits inside its frame.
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

    // The owner's rule, and the reason the console was retired: the page is a
    // dashboard, not a query editor. No field, no run button, no expression.
    expect(wrapper.findAll("input, textarea")).toHaveLength(0);
    expect(wrapper.find("form").exists()).toBe(false);
    expect(wrapper.html()).not.toContain("PromQL");

    // The default period is 6h, and its button is the pressed one.
    expect(wrapper.find('[data-period="6h"]').attributes("aria-pressed")).toBe("true");

    // Every range ask went out over the same 6h window: one shared `Range`.
    expect(vi.mocked(otelQueryRange).mock.calls.length).toBe(8);
    for (const [, rangeArg] of vi.mocked(otelQueryRange).mock.calls) {
      expect(rangeArg).toEqual({ start: T0_SEC - 21600, end: T0_SEC, step: 90 });
    }
    // Four instant asks: «Покрытие»'s one attributable field, the token
    // counter, and the two window totals. «TTFT» is absent by design in the
    // measured catalog, so it asked nothing - the honest zero.
    expect(vi.mocked(otelQuery).mock.calls.length).toBe(4);
    expect(asks(otelQueryRange, "synth_ttft")).toBe(0);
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
      '[data-widget="otel-tokens"]',
      "[data-grafana]",
    ]) {
      const node = wrapper.find(selector).element;
      expect(band.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }

    // The reading order: charts, then the two counts of the window, then what a
    // run is made of, then the list, then the quality of the data, then the one
    // door left.
    const order = (selector: string) => wrapper.find(selector).element;
    const sessions = order('[data-widget="otel-sessions"]');
    const retries = order('[data-widget="otel-retries"]');
    const tokens = order('[data-widget="otel-tokens"]');
    const list = order('[data-widget="otel-session-list"]');
    const coverage = order("[data-coverage]");
    const grafana = order("[data-grafana]");
    expect(sessions.compareDocumentPosition(retries) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(retries.compareDocumentPosition(tokens) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(tokens.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(list.compareDocumentPosition(coverage) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(coverage.compareDocumentPosition(grafana) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows the window's counts as numbers, not as «нет данных»", async () => {
    setLanguage("ru");
    const wrapper = mountPage();
    await settle();

    // 39 main + 17 subagent sessions over six hours, from the difference of the
    // counter's totals; no retry at all is `0`, printed as a number.
    const sessions = wrapper.find('[data-widget="otel-sessions"]');
    expect(sessions.find("[data-sessions-total]").text()).toBe("56");
    expect(sessions.text()).toContain("новых сессий за 6 ч");

    const retries = wrapper.find('[data-widget="otel-retries"]');
    expect(retries.find("[data-retries-total]").text()).toBe("0");
    expect(retries.text()).toContain("ретраев за 6 ч");
    // The sentence the owner read on the live page, and the reason for the
    // correction: a window with series in it must not say this.
    expect(retries.text()).not.toContain("данных нет");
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
    // moment the panels could ask.
    expect(wrapper.find('[data-grafana-link="tokens"]').exists()).toBe(false);
    expect(wrapper.find('[data-grafana-link="prom"]').exists()).toBe(false);
    expect(wrapper.find("[data-grafana-note]").exists()).toBe(false);

    // The tokens are a panel now, fed by the same counter the dashboard read.
    const tokens = wrapper.find('[data-widget="otel-tokens"]');
    expect(tokens.exists()).toBe(true);
    expect(tokens.text()).toContain("Tokens by type");
    expect(tokens.text()).toContain("cacheRead");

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

    // The window total is counted over the new span, and asked at its end.
    const sessionCalls = vi
      .mocked(otelQuery)
      .mock.calls.filter(([expr]) => expr.includes("session_count_total"));
    const [expr, at] = sessionCalls[sessionCalls.length - 1]!;
    expect(expr).toBe(sessionsInWindowQuery(seriesMap, 86400, SESSION_SPLIT_LABEL));
    expect(at).toBe(T0_SEC);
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
    // Grafana config is one door, never a dependency of the page.
    for (const view of VIEWS) expect(wrapper.findComponent(view).exists()).toBe(true);
    for (const tool of TOOLS) expect(wrapper.findComponent(tool).exists()).toBe(true);
    expect(asks(otelQueryRange, "cost_usage_USD_total")).toBe(1);
    expect(vi.mocked(otelQuery).mock.calls.length).toBe(4);
  });

  it("stops the auto-refresh on a hidden tab", async () => {
    mountPage(catalogWithTtft());
    await settle();

    const baseline = roundBaseline();

    goHidden();
    // The pollers are cleared, not skipped: nothing is left armed.
    expect(vi.getTimerCount()).toBe(0);

    await vi.advanceTimersByTimeAsync(120_000);
    // Two minutes of hidden time move nothing - no ask, no timer, and the
    // views' own pollers are the whole auto-refresh this page has.
    assertRounds(baseline, 0);
    expect(vi.getTimerCount()).toBe(0);
  });
});
