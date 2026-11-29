// Owner test for the «Покрытие» view (otel-coverage, task 15): the runtime ×
// field heatmap and its three cell states.
//
// Every acceptance sentence is one `it`, mounted end to end: the widget runs
// against the real catalog (`seriesMap`), the real `BaseChart` and the real
// `t()`; only `otelQuery` is doubled, through the same `@/shared/api` surface
// the widget imports, with the real error class kept so a 502 reaches the
// widget as a genuine `OtelUnavailableError`. The negatives are the ones the
// task names:
//
//   - an empty cell reads «нет данных» and is not `0` - neither in the text
//     nor in `option.series[0].data`;
//   - a series without a runtime label reads «не определяется по рантайму»
//     and differs from the empty one;
//   - a 502 makes every cell read «метрики недоступны»;
//   - a period change feeds the same ECharts instance exactly one more
//     `setOption`.
//
// i18n: the slice's own tables are registered into the real registry, the
// same mechanism `app/i18n-register.ts` will use. Key-set parity between `en`
// and `ru` is owned by `web/tests/i18n-parity.test.ts`, which globs these
// files, so it is not re-asserted here.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";
import type { Ref } from "vue";

// ECharts' dev-mode heatmap guard ("Heatmap must use with visualMap",
// HeatmapView.render) fires whenever `process.env.NODE_ENV !== 'production'`,
// for every cartesian heatmap, whether or not a `visualMap` component exists.
// The shipped bundle never meets it: `web/vite.config.ts` pins
// `process.env.NODE_ENV` to `"production"`, and there the guard is compiled
// out - the heatmap renders from the data items' own `itemStyle`, which is
// this widget's design. Stubbing the env here runs the widget under exactly
// the condition the app ships; it is not a way around a behaviour under test.
//
// The gap the guard names is real but not this slice's to fix: the chart
// layer registers no `VisualMapComponent` (task 7's contract list), so a
// *dev-mode* `vite dev` run of any heatmap currently mounts no chart. That
// belongs to `web/src/shared/ui/chart/echarts-setup.ts` and its owner test's
// `REGISTERED_NAMES` list - reported to the coordinator, not patched here.
vi.stubEnv("NODE_ENV", "production");

vi.mock("@/shared/api", async (importOriginal) => {
  // Only the instant client is doubled; the real error class, the shapes and
  // everything else stay, so the widget is exercised against the true module.
  const actual = await importOriginal<typeof import("@/shared/api")>();
  return { ...actual, otelQuery: vi.fn() };
});

import { OtelUnavailableError, otelQuery } from "@/shared/api";
import type { OtelQueryResult, Range } from "@/shared/api";
import { coverageQueries, seriesMap } from "@/entities/otel";
import type { SeriesKey } from "@/entities/otel";
import { lang, registerMessages } from "@/shared/i18n";
import { instanceOf } from "@/shared/ui/chart";

import OtelCoverage from "./OtelCoverage.vue";
import { fieldsOf, toOption } from "./model/to-option";

// ---------------------------------------------------------------------------
// The catalog, read the way the widget reads it: nothing is invented here, a
// catalog change moves the fixtures with it instead of redding a hardcode.
// ---------------------------------------------------------------------------

/** The fields the catalog can split by runtime, in catalog order. */
const ATTRIBUTABLE = coverageQueries(seriesMap).filter(
  (query): query is { field: string; runtime: string; expr: string } => query.expr !== null,
);

if (ATTRIBUTABLE.length === 0) {
  throw new Error("the catalog has no runtime-attributable field; the fixture is wrong");
}

/** The first attributable field - the column the answer fixture speaks to. */
const FIELD = ATTRIBUTABLE[0].field as SeriesKey;
/** The label the answers split by (`harness_runtime` in the measured catalog). */
const RUNTIME_LABEL = ATTRIBUTABLE[0].runtime;
/** Every expr the widget may ask; anything else fails the test, not silently. */
const EXPRS = new Set(ATTRIBUTABLE.map((query) => query.expr));

/** The first field the catalog cannot split by runtime. */
const NOT_ATTRIBUTABLE_FIELD = (Object.keys(seriesMap.series) as SeriesKey[]).find(
  (key) => (seriesMap.series[key].runtimeLabel ?? null) === null,
) as SeriesKey;

/** Column/row indexes of the fixtures, derived from the same catalog order. */
const COL = fieldsOf(seriesMap).indexOf(FIELD);
const ROW_OPENCODE = seriesMap.runtimes.indexOf("opencode");
const ROW_CODEX = seriesMap.runtimes.indexOf("codex");

// ---------------------------------------------------------------------------
// i18n: register the shipped tables, as the app's loader will.
// ---------------------------------------------------------------------------

const tables = import.meta.glob("./i18n/*.json", { eager: true }) as Record<
  string,
  { default: Record<string, string> }
>;

function tableOf(locale: "en" | "ru"): Record<string, string> {
  // The slice's files are `en.json` / `ru.json` (the locale is the whole
  // basename), so the match is on the file name, not on a `.en.json` suffix.
  const found = Object.entries(tables).find(([path]) => path.endsWith(`/${locale}.json`));
  if (!found) throw new Error(`i18n/${locale}.json was not collected`);
  return found[1].default;
}

registerMessages("en", tableOf("en"));
registerMessages("ru", tableOf("ru"));

// ---------------------------------------------------------------------------
// Fixtures: one doubled instant query, answers shaped as Prometheus vectors.
// ---------------------------------------------------------------------------

/** A vector answer: one result series per entry of `labels`. */
function vector(labels: string[]): OtelQueryResult {
  return {
    status: "success",
    data: {
      resultType: "vector",
      result: labels.map((runtime) => ({
        metric: { [RUNTIME_LABEL]: runtime },
        value: [1_700_000_000, "1"],
      })),
    },
  };
}

const RANGE: Range = { start: 0, end: 21600, step: 90 };

/** Points the doubled client at an answer (or a rejection) factory. */
function mockAnswers(make: () => OtelQueryResult | Promise<never>): void {
  vi.mocked(otelQuery).mockImplementation(async (expr: string) => {
    if (!EXPRS.has(expr)) throw new Error(`unexpected query: ${expr}`);
    return make();
  });
}

function mountCoverage(range: Ref<Range> = ref<Range>({ ...RANGE })) {
  return mount(OtelCoverage, { props: { range } });
}

/** Lets the doubled query, the computeds and the chart watchers settle. */
async function settle(): Promise<void> {
  await nextTick();
  await Promise.resolve();
  await Promise.resolve();
  await nextTick();
}

beforeEach(() => {
  lang.value = "ru";
  mockAnswers(() => vector(["opencode", "opencode"]));
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("OtelCoverage: the query seam", () => {
  it("asks one instant query per attributable field, from coverageQueries", async () => {
    const wrapper = mountCoverage();
    await settle();

    // Every call went to the instant client with a catalog expr; the count is
    // the catalog's, so a field that gains a runtime label is asked too.
    expect(vi.mocked(otelQuery)).toHaveBeenCalledTimes(ATTRIBUTABLE.length);
    for (const call of vi.mocked(otelQuery).mock.calls) {
      expect(EXPRS.has(call[0])).toBe(true);
      expect(call[0]).toContain(`count by (${RUNTIME_LABEL})`);
    }

    wrapper.unmount();
  });
});

describe("OtelCoverage: the matrix", () => {
  it("builds the grid from the catalog: runtimes as rows, fields as columns", async () => {
    mockAnswers(() => vector(["opencode"]));
    const wrapper = mountCoverage();
    await settle();

    const headers = wrapper.findAll("th.otel-coverage__colhead");
    expect(headers.map((header) => header.text())).toEqual([
      "стоимость",
      "токены",
      "задержка инструментов",
      "сессии",
      "ретраи",
      "вызовы спанов",
      "TTFT",
    ]);

    const rowHeads = wrapper.findAll("th.otel-coverage__rowhead");
    expect(rowHeads.map((head) => head.text())).toEqual(seriesMap.runtimes);

    // The option's axes carry the same two lists, as a heatmap.
    const option = toOption(seriesMap, { [FIELD]: vector(["opencode"]) });
    expect((option.yAxis as { data?: string[] }).data).toEqual(seriesMap.runtimes);
    const series = option.series as Array<{ type?: string }>;
    expect(series[0]?.type).toBe("heatmap");

    wrapper.unmount();
  });

  it("reads a covered runtime as data with its series count", async () => {
    mockAnswers(() => vector(["opencode", "opencode"]));
    const wrapper = mountCoverage();
    await settle();

    const cell = wrapper.find(`[data-field="${FIELD}"][data-runtime="opencode"]`);
    expect(cell.exists()).toBe(true);
    expect(cell.text()).toBe("данные (2)");
    expect(cell.classes()).toContain("otel-coverage__cell--data");

    wrapper.unmount();
  });
});

describe("OtelCoverage: the negatives the task names", () => {
  it("reads an empty cell as «нет данных» - never 0, in the text or in the data", async () => {
    // The answer covers `opencode` only: every other runtime is an empty cell.
    const answer = vector(["opencode"]);
    mockAnswers(() => answer);
    const wrapper = mountCoverage();
    await settle();

    const empty = wrapper.find(`[data-field="${FIELD}"][data-runtime="codex"]`);
    expect(empty.exists()).toBe(true);
    expect(empty.text()).toBe("нет данных");
    // Not zero in the text...
    expect(empty.text()).not.toContain("0");
    expect(empty.classes()).toContain("otel-coverage__cell--no-data");

    // ...and not zero in the option: a point exists only for the covered cell.
    const option = toOption(seriesMap, { [FIELD]: answer });
    const series = option.series as Array<{ data?: Array<{ value: number[] }> }>;
    const values = (series[0]?.data ?? []).map((point) => point.value);
    expect(values).toEqual([[COL, ROW_OPENCODE, 1]]);
    expect(values.some((value) => value[2] === 0)).toBe(false);
    expect(values.some((value) => value[0] === COL && value[1] === ROW_CODEX)).toBe(false);

    wrapper.unmount();
  });

  it("reads a field with no runtime label as «не определяется по рантайму» - a third state, distinct from empty", async () => {
    mockAnswers(() => vector(["opencode"]));
    const wrapper = mountCoverage();
    await settle();

    // Same row: the only difference between these two cells is the field's
    // attributability, so the two sentences are two states, not one.
    const notAttributable = wrapper.find(
      `[data-field="${NOT_ATTRIBUTABLE_FIELD}"][data-runtime="codex"]`,
    );
    const empty = wrapper.find(`[data-field="${FIELD}"][data-runtime="codex"]`);

    expect(notAttributable.text()).toBe("не определяется по рантайму");
    expect(notAttributable.classes()).toContain("otel-coverage__cell--not-attributable");
    expect(notAttributable.text()).not.toBe(empty.text());
    expect(notAttributable.classes()).not.toEqual(empty.classes());

    // And no query was built for the field: the calls are the attributable
    // ones only, all of them for a runtime-split series.
    expect(vi.mocked(otelQuery)).toHaveBeenCalledTimes(ATTRIBUTABLE.length);

    wrapper.unmount();
  });

  it("reads every cell as «метрики недоступны» when the stack answers 502", async () => {
    const rejection = () =>
      Promise.reject(
        new OtelUnavailableError("/api/otel/query answered 502: the metric stack is unavailable", 502),
      );
    mockAnswers(rejection);
    const wrapper = mountCoverage();
    await settle();

    // No chart over a dead stack (R3.6): the block says it once...
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(wrapper.find(".empty-state--unavailable").text()).toBe("метрики недоступны");
    expect(wrapper.find(".empty-state--empty").exists()).toBe(false);

    // ...and every cell of the matrix says it, not-attributable columns
    // included - the task pins the sentence per cell.
    const cells = wrapper.findAll("td.otel-coverage__cell");
    expect(cells).toHaveLength(seriesMap.runtimes.length * fieldsOf(seriesMap).length);
    for (const cell of cells) {
      expect(cell.text()).toBe("метрики недоступны");
      expect(cell.classes()).toContain("otel-coverage__cell--unavailable");
    }

    wrapper.unmount();
  });

  it("feeds the same instance exactly one more setOption when the period changes", async () => {
    const first = vector(["opencode", "opencode"]);
    const second = vector(["opencode", "opencode", "opencode"]);
    let current = first;
    mockAnswers(() => current);

    const range = ref<Range>({ ...RANGE });
    const wrapper = mountCoverage(range);
    await settle();

    const el = wrapper.find("[data-chart-host]").element as HTMLElement;
    const instance = instanceOf(el);
    expect(instance).not.toBeNull();
    const setOption = vi.spyOn(instance!, "setOption");
    const dispose = vi.spyOn(instance!, "dispose");
    const callsBefore = vi.mocked(otelQuery).mock.calls.length;

    current = second;
    range.value = { start: 0, end: 86400, step: 360 };
    await settle();

    // The same ECharts object, fed exactly once, never torn down.
    expect(instanceOf(el)).toBe(instance);
    expect(setOption).toHaveBeenCalledTimes(1);
    expect(setOption.mock.calls[0][1]).toEqual({ notMerge: false, replaceMerge: ["series"] });
    expect(dispose).not.toHaveBeenCalled();

    // The period really re-asked, and the new option is the new answer.
    expect(vi.mocked(otelQuery).mock.calls.length).toBe(callsBefore + ATTRIBUTABLE.length);
    const fed = setOption.mock.calls[0][0] as { series?: Array<{ data?: Array<{ value: number[] }> }> };
    expect((fed.series ?? [])[0]?.data?.map((point) => point.value)).toEqual([
      [COL, ROW_OPENCODE, 3],
    ]);

    wrapper.unmount();
  });
});

describe("OtelCoverage: the first load", () => {
  it("shows the loading sentence and no grid until the first answer lands", async () => {
    let resolveAnswer!: (value: OtelQueryResult) => void;
    const pending = new Promise<OtelQueryResult>((resolve) => {
      resolveAnswer = resolve;
    });
    vi.mocked(otelQuery).mockImplementation(async (expr: string) => {
      if (!EXPRS.has(expr)) throw new Error(`unexpected query: ${expr}`);
      return pending;
    });

    const wrapper = mountCoverage();
    await settle();

    expect(wrapper.find(".empty-state--loading").text()).toBe("загрузка…");
    expect(wrapper.find("svg").exists()).toBe(false);
    // No cells to read yet: the grid never guesses a state before an answer.
    expect(wrapper.find("table").exists()).toBe(false);

    resolveAnswer(vector(["opencode", "opencode"]));
    await pending;
    await settle();

    expect(wrapper.find("svg").exists()).toBe(true);
    expect(wrapper.find(`[data-field="${FIELD}"][data-runtime="opencode"]`).text()).toBe("данные (2)");

    wrapper.unmount();
  });
});
