// Owner test for the «Покрытие» view (otel-coverage, task 15): the runtime ×
// field matrix, its four marks and its one legend.
//
// Every acceptance sentence is one `it`, mounted end to end: the widget runs
// against the real catalog (`seriesMap`), the real `EmptyState` and the real
// `t()`; only `otelQuery` is doubled, through the same `@/shared/api` surface
// the widget imports, with the real error class kept so a 502 reaches the
// widget as a genuine `OtelUnavailableError`. The negatives are the ones the
// task names:
//
//   - an empty cell is a hollow mark, not `0` - not in the text and not in any
//     count;
//   - a series without a runtime label is hatched, a third shape distinct from
//     the hollow one;
//   - a 502 replaces the matrix with one sentence - it does not repeat it in
//     forty-two cells;
//   - a period change re-asks every field exactly once and the new counts land
//     in the same marks;
//   - the sentence of a state is printed once (in the legend) and carried by
//     every cell as its title and its accessible name.
//
// i18n: the slice's own tables are registered into the real registry, the
// same mechanism `app/i18n-register.ts` will use. Key-set parity between `en`
// and `ru` is owned by `web/tests/i18n-parity.test.ts`, which globs these
// files, so it is not re-asserted here.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";
import type { Ref } from "vue";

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

import OtelCoverage from "./OtelCoverage.vue";
import { fieldsOf } from "./model/grid";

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
/** Its expression, for the test that refuses this one field and keeps the rest. */
const FIELD_EXPR = ATTRIBUTABLE[0].expr;
/** The label the answers split by (`harness_runtime` in the measured catalog). */
const RUNTIME_LABEL = ATTRIBUTABLE[0].runtime;
/** Every expr the widget may ask; anything else fails the test, not silently. */
const EXPRS = new Set(ATTRIBUTABLE.map((query) => query.expr));

/** The first field the catalog cannot split by runtime. */
const NOT_ATTRIBUTABLE_FIELD = (Object.keys(seriesMap.series) as SeriesKey[]).find(
  (key) => (seriesMap.series[key].runtimeLabel ?? null) === null,
) as SeriesKey;

/** Every cell of the matrix: six runtimes × seven fields, as the catalog has them. */
const CELL_COUNT = seriesMap.runtimes.length * fieldsOf(seriesMap).length;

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

/** The cell for one field and runtime, as the table draws it. */
function cellOf(
  wrapper: ReturnType<typeof mountCoverage>,
  field: SeriesKey | string,
  runtime: string,
) {
  return wrapper.find(`[data-field="${field}"][data-runtime="${runtime}"]`);
}

/** The text a cell actually shows: the mark's own contents, never its name. */
function visibleTextOf(cell: ReturnType<typeof cellOf>): string {
  return cell.find(".otel-coverage__mark").text();
}

/**
 * The name a cell carries for a screen reader: its contents, reading the
 * visually hidden sentence and skipping the `aria-hidden` mark. `cell.text()`
 * is not that - it includes the count the mark draws, which AT never hears.
 */
function nameOf(cell: ReturnType<typeof cellOf>): string {
  return cell.find(".otel-coverage__sr").text();
}

/**
 * The fill strength a mark was *rendered* with: the `--strength` custom
 * property the component writes into the mark's own `style` attribute.
 *
 * Read from the rendered attribute and not from `strengthOf`, so the assertion
 * follows the number the browser is actually handed: a model that ramps and a
 * template that drops the value would fail here even though the model's own
 * test passed. `NaN` when the mark carries no value - every comparison below
 * is false against it, so a missing property fails the case instead of passing
 * it vacuously.
 */
function strengthShown(cell: ReturnType<typeof cellOf>): number {
  const style = cell.find(".otel-coverage__mark").attributes("style") ?? "";
  const match = /--strength:\s*(-?[0-9.]+)/.exec(style);
  return match === null ? Number.NaN : Number(match[1]);
}

/** Lets the doubled query, the computeds and the render settle. */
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
    expect(wrapper.findAll("td.otel-coverage__cell")).toHaveLength(CELL_COUNT);

    wrapper.unmount();
  });

  it("reads a covered runtime as data with its series count", async () => {
    mockAnswers(() => vector(["opencode", "opencode"]));
    const wrapper = mountCoverage();
    await settle();

    const cell = cellOf(wrapper, FIELD, "opencode");
    expect(cell.exists()).toBe(true);
    expect(cell.attributes("data-mark")).toBe("data");
    // The count is what the cell shows, and the sentence is what it says.
    expect(cell.find(".otel-coverage__count").text()).toBe("2");
    expect(visibleTextOf(cell)).toBe("2");
    expect(nameOf(cell)).toBe("данные (2)");
    expect(cell.attributes("title")).toBe("данные (2)");

    wrapper.unmount();
  });
});

describe("OtelCoverage: the marks", () => {
  it("draws three states as three different marks, not as three sentences", async () => {
    mockAnswers(() => vector(["opencode", "opencode"]));
    const wrapper = mountCoverage();
    await settle();

    const covered = cellOf(wrapper, FIELD, "opencode");
    const empty = cellOf(wrapper, FIELD, "codex");
    const notAttributable = cellOf(wrapper, NOT_ATTRIBUTABLE_FIELD, "codex");

    // Three cells, three distinct marks - and three distinct shapes, so the
    // state is legible without colour (R7.5).
    expect(covered.find(".otel-coverage__mark").classes()).toContain("otel-coverage__mark--data");
    expect(empty.find(".otel-coverage__mark").classes()).toContain("otel-coverage__mark--no-data");
    expect(notAttributable.find(".otel-coverage__mark").classes()).toContain(
      "otel-coverage__mark--not-attributable",
    );

    // None of them prints its sentence: that was thirty-odd identical plaques.
    expect(visibleTextOf(empty)).toBe("");
    expect(visibleTextOf(notAttributable)).toBe("");

    wrapper.unmount();
  });

  it("prints the count only inside a data cell, and never a zero", async () => {
    mockAnswers(() => vector(["opencode", "opencode"]));
    const wrapper = mountCoverage();
    await settle();

    // The only visible text in the whole matrix is the count of the one
    // covered cell: no sentence in a cell, and no `0` anywhere.
    const visible = wrapper
      .findAll("td.otel-coverage__cell")
      .map((cell) => visibleTextOf(cell))
      .filter((text) => text !== "");
    expect(visible).toEqual(["2"]);
    expect(visible.join("")).not.toContain("0");

    wrapper.unmount();
  });

  it("names a cell by its sentence while the cell itself prints no visible text", async () => {
    mockAnswers(() => vector(["opencode"]));
    const wrapper = mountCoverage();
    await settle();

    const notAttributable = cellOf(wrapper, NOT_ATTRIBUTABLE_FIELD, "codex");

    // Accessible name (the cell's contents) and tooltip both carry the
    // sentence; the mark carries nothing.
    expect(nameOf(notAttributable)).toBe("не определяется по рантайму");
    expect(notAttributable.attributes("title")).toBe("не определяется по рантайму");
    expect(visibleTextOf(notAttributable)).toBe("");

    const empty = cellOf(wrapper, FIELD, "codex");
    expect(nameOf(empty)).toBe("нет данных");
    expect(empty.attributes("title")).toBe("нет данных");
    expect(visibleTextOf(empty)).toBe("");

    wrapper.unmount();
  });

  it("writes each state's sentence once, in the legend under the matrix", async () => {
    mockAnswers(() => vector(["opencode"]));
    const wrapper = mountCoverage();
    await settle();

    const entries = wrapper.findAll(".otel-coverage__legend-item");
    expect(entries.map((entry) => entry.attributes("data-mark"))).toEqual([
      "data",
      "no-data",
      "not-attributable",
      "unavailable",
    ]);
    expect(entries.map((entry) => entry.text())).toEqual([
      "данные (N)",
      "нет данных",
      "не определяется по рантайму",
      "метрики недоступны",
    ]);

    // Each entry draws the very mark the matrix draws.
    for (const entry of entries) {
      const mark = entry.find(".otel-coverage__mark");
      expect(mark.classes()).toContain(`otel-coverage__mark--${entry.attributes("data-mark")}`);
    }

    // The sentence a reader meets most often is printed once: thirty-six
    // cells carry it as their accessible name, none of them as text.
    const printed = wrapper
      .findAll(".otel-coverage__legend-text")
      .filter((node) => node.text() === "не определяется по рантайму");
    expect(printed).toHaveLength(1);

    wrapper.unmount();
  });

  it("keeps the counts coming from the same answers as the marks", async () => {
    // Three series for `opencode`, one for `codex`: two data marks, two counts,
    // and the counts are the answer's, not the mark's.
    mockAnswers(() => {
      const answer = vector(["opencode", "opencode", "opencode", "codex"]);
      return answer;
    });
    const wrapper = mountCoverage();
    await settle();

    expect(cellOf(wrapper, FIELD, "opencode").find(".otel-coverage__count").text()).toBe("3");
    expect(cellOf(wrapper, FIELD, "codex").find(".otel-coverage__count").text()).toBe("1");

    wrapper.unmount();
  });

  it("ramps a data mark's fill with its series count, above the quiet state and below opaque", async () => {
    // 40 series for `opencode` (enough to reach the clamp), 1 for `codex` (the
    // floor), none for `hermes` (the quiet state the floor must stay above).
    // On live data every runtime carries a single series, so this ramp is
    // invisible in the browser: the test is the only place it can be proven.
    const many = Array.from({ length: 40 }, () => "opencode");
    mockAnswers(() => vector([...many, "codex"]));
    const wrapper = mountCoverage();
    await settle();

    const strongest = strengthShown(cellOf(wrapper, FIELD, "opencode"));
    const weakest = strengthShown(cellOf(wrapper, FIELD, "codex"));
    const quiet = strengthShown(cellOf(wrapper, FIELD, "hermes"));

    // (1) More series reads stronger - strictly, not merely different.
    expect(strongest).toBeGreaterThan(weakest);

    // (2) The ceiling leaves the cell translucent: the count sits *inside* the
    // fill in `--bg` ink, so a fully opaque mark would swallow the one place it
    // prints. 0.96 is the documented maximum (`strengthOf`, design.md).
    expect(strongest).toBeLessThanOrEqual(0.96);
    expect(strongest).toBeLessThan(1);

    // (3) The floor is above the quiet state's own strength: a cell with one
    // series must never read like a cell with none.
    expect(weakest).toBeGreaterThanOrEqual(0.6);
    expect(weakest).toBeGreaterThan(quiet);

    wrapper.unmount();
  });
});

describe("OtelCoverage: the negatives the task names", () => {
  it("reads an empty cell as «нет данных» - never 0, on screen or in the grid", async () => {
    // The answer covers `opencode` only: every other runtime is an empty cell.
    mockAnswers(() => vector(["opencode"]));
    const wrapper = mountCoverage();
    await settle();

    const empty = cellOf(wrapper, FIELD, "codex");
    expect(empty.exists()).toBe(true);
    expect(empty.attributes("data-mark")).toBe("no-data");
    expect(nameOf(empty)).toBe("нет данных");
    // Not zero on screen...
    expect(visibleTextOf(empty)).toBe("");
    expect(nameOf(empty)).not.toContain("0");
    // ...and the covered cell is the only one carrying a count.
    expect(wrapper.findAll(".otel-coverage__count")).toHaveLength(1);

    wrapper.unmount();
  });

  it("reads a field with no runtime label as a hatch - a third state, distinct from empty", async () => {
    mockAnswers(() => vector(["opencode"]));
    const wrapper = mountCoverage();
    await settle();

    // Same row: the only difference between these two cells is the field's
    // attributability, so the two marks are two states, not one.
    const notAttributable = cellOf(wrapper, NOT_ATTRIBUTABLE_FIELD, "codex");
    const empty = cellOf(wrapper, FIELD, "codex");

    expect(notAttributable.attributes("data-mark")).toBe("not-attributable");
    expect(notAttributable.find(".otel-coverage__mark").classes()).toContain(
      "otel-coverage__mark--not-attributable",
    );
    expect(nameOf(notAttributable)).not.toBe(nameOf(empty));
    expect(notAttributable.attributes("data-mark")).not.toBe(empty.attributes("data-mark"));

    // And no query was built for the field: the calls are the attributable
    // ones only, all of them for a runtime-split series.
    expect(vi.mocked(otelQuery)).toHaveBeenCalledTimes(ATTRIBUTABLE.length);

    wrapper.unmount();
  });

  it("replaces the matrix with one sentence, not forty-two, when the stack answers 502", async () => {
    const rejection = () =>
      Promise.reject(
        new OtelUnavailableError("/api/otel/query answered 502: the metric stack is unavailable", 502),
      );
    mockAnswers(rejection);
    const wrapper = mountCoverage();
    await settle();

    // The board says it once (R3.6) - and draws no matrix at all, because a
    // dead stack is one fact about the panel, not a state of every cell.
    expect(wrapper.find(".empty-state--unavailable").text()).toBe("метрики недоступны");
    expect(wrapper.find(".empty-state--empty").exists()).toBe(false);
    expect(wrapper.find("table").exists()).toBe(false);
    expect(wrapper.find('[data-widget="otel-coverage"]').attributes("data-coverage-state")).toBe(
      "unavailable",
    );

    wrapper.unmount();
  });

  it("keeps a refused field dashed while the other columns keep their answers", async () => {
    // One field's query is refused (a 4xx body), the rest answer: that is a
    // cell marked `unavailable`, not a dead board.
    vi.mocked(otelQuery).mockImplementation(async (expr: string) => {
      if (!EXPRS.has(expr)) throw new Error(`unexpected query: ${expr}`);
      if (expr === FIELD_EXPR) return { status: "error", error: "bad query" };
      return vector(["opencode"]);
    });
    const wrapper = mountCoverage();
    await settle();

    expect(wrapper.find(".empty-state--unavailable").exists()).toBe(false);
    expect(wrapper.findAll("td.otel-coverage__cell")).toHaveLength(CELL_COUNT);

    const refused = cellOf(wrapper, FIELD, "opencode");
    expect(refused.attributes("data-mark")).toBe("unavailable");
    expect(refused.find(".otel-coverage__mark").classes()).toContain(
      "otel-coverage__mark--unavailable",
    );
    expect(refused.text()).toBe("метрики недоступны");
    expect(visibleTextOf(refused)).toBe("");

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
    // No cells to read yet: the grid never guesses a state before an answer.
    expect(wrapper.find("table").exists()).toBe(false);

    resolveAnswer(vector(["opencode", "opencode"]));
    await pending;
    await settle();

    expect(wrapper.find("table").exists()).toBe(true);
    expect(nameOf(wrapper.find(`[data-field="${FIELD}"][data-runtime="opencode"]`))).toBe(
      "данные (2)",
    );

    wrapper.unmount();
  });
});

describe("OtelCoverage: the window", () => {
  it("re-asks every field exactly once on a period change, and the new counts land", async () => {
    const first = vector(["opencode", "opencode"]);
    const second = vector(["opencode", "opencode", "opencode"]);
    let current = first;
    mockAnswers(() => current);

    const range = ref<Range>({ ...RANGE });
    const wrapper = mountCoverage(range);
    await settle();

    expect(visibleTextOf(cellOf(wrapper, FIELD, "opencode"))).toBe("2");
    expect(nameOf(cellOf(wrapper, FIELD, "opencode"))).toBe("данные (2)");
    const callsBefore = vi.mocked(otelQuery).mock.calls.length;

    current = second;
    range.value = { start: 0, end: 86400, step: 360 };
    await settle();

    // One question per field, and the same cells answer it.
    expect(vi.mocked(otelQuery).mock.calls.length).toBe(callsBefore + ATTRIBUTABLE.length);
    expect(nameOf(cellOf(wrapper, FIELD, "opencode"))).toBe("данные (3)");
    expect(cellOf(wrapper, FIELD, "opencode").find(".otel-coverage__count").text()).toBe("3");

    wrapper.unmount();
  });
});
