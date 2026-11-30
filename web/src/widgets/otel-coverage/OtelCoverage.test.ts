// Owner test for the «Покрытие» view (otel-coverage): the catalog answer, the
// one runtime cut and the folded runtime × field matrix.
//
// Every acceptance sentence is one `it`, mounted end to end: the widget runs
// against the real catalog (`seriesMap`), the real `EmptyState` and the real
// `t()`; only `otelQuery` is doubled, through the same `@/shared/api` surface
// the widget imports, with the real error class kept so a 502 reaches the
// widget as a genuine `OtelUnavailableError`. The negatives are the ones the
// task names:
//
//   - the answer is counted from the catalog, not from the stack, and stays on
//     screen while the stack is loading or down;
//   - the cut prints the group's value and never a group the answer did not
//     carry; the unlabeled group is last and a value outside the catalog is
//     marked, not hidden;
//   - the matrix is a closed `details`, and its rows are the union of catalog,
//     answer and the unlabeled group;
//   - an empty cell is a hollow mark, not `0` - not in the text and not in any
//     count;
//   - a 502 replaces the cut and the matrix with one sentence;
//   - a period change re-asks every field exactly once and the new values land
//     in the same marks.
//
// i18n: the slice's own tables are registered into the real registry, the
// same mechanism `app/i18n-register.ts` will use. Key-set parity between `en`
// and `ru` is owned by `web/tests/i18n-parity.test.ts`, which globs these
// files, so it is not re-asserted here.

import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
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
import { lang, registerMessages, t } from "@/shared/i18n";

import OtelCoverage from "./OtelCoverage.vue";
import { fieldsOf, rowsOf } from "./model/grid";
import type { CoverageAnswers } from "./model/grid";

const ORIGINAL_TZ = process.env.TZ;

beforeAll(() => {
  // The caption prints the local clock, so the zone is pinned (R6.4) the way
  // `OtelSessions.test.ts` pins it for its own time text.
  process.env.TZ = "Europe/Moscow";
});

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

/** One result series per `[label value, value]` pair; `null` = no label value. */
function answerWith(entries: Array<[string | null, string]>): OtelQueryResult {
  return {
    status: "success",
    data: {
      resultType: "vector",
      result: entries.map(([runtime, value]) => ({
        metric: runtime === null ? {} : { [RUNTIME_LABEL]: runtime },
        value: [1_700_000_000, value],
      })),
    },
  };
}

/** A vector answer: one result series per entry of `labels`, value `1` each. */
function vector(labels: string[]): OtelQueryResult {
  return answerWith(labels.map((label): [string, string] => [label, "1"]));
}

/**
 * The answer every attributable field gets: the one value the stack measured
 * on 29.11.2026 - `opencode 781`, `hermes 41 535`, `kiro 2`, unlabeled 34 802.
 */
const LIVE = answerWith([
  ["opencode", "781"],
  ["hermes", "41535"],
  ["kiro", "2"],
  [null, "34802"],
]);

const RANGE: Range = { start: 0, end: 21600, step: 90 };

/** The answers this widget would hold for one fixture answer. */
function answersFor(
  answer: OtelQueryResult,
  overrides: CoverageAnswers = {},
): CoverageAnswers {
  const out: CoverageAnswers = {};
  for (const query of ATTRIBUTABLE) out[query.field as SeriesKey] = answer;
  return { ...out, ...overrides };
}

/** The cell count expected for a set of answers: rows × columns, never a constant. */
function cellsFor(answers: CoverageAnswers): number {
  return rowsOf(seriesMap, answers).length * fieldsOf(seriesMap).length;
}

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

afterAll(() => {
  process.env.TZ = ORIGINAL_TZ;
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
      expect(call[0]).toContain(`sum by (${RUNTIME_LABEL})`);
    }

    wrapper.unmount();
  });
});

describe("OtelCoverage: the answer, counted from the catalog", () => {
  it("prints 7 · 1 · 5 · 1 on the measured catalog", async () => {
    const wrapper = mountCoverage();
    await settle();

    expect(wrapper.find("[data-coverage-counts]").text()).toBe(
      "полей в каталоге: 7 · по рантайму раскладывается: 1 · не определяется по рантайму: 5 · не объявлено в OTel: 1",
    );

    wrapper.unmount();
  });

  it("names the attributable field and the label it carries", async () => {
    const wrapper = mountCoverage();
    await settle();

    expect(wrapper.find("[data-coverage-attributable]").text()).toBe(
      "по рантайму раскладывается: вызовы спанов",
    );
    // R1.5: one substitution, one glue - the label is named once, in one row.
    expect(wrapper.find("[data-coverage-missing]").text()).toBe(
      "у этих полей нет метки harness_runtime",
    );

    wrapper.unmount();
  });

  it("names the five non-attributable fields by their catalog names", async () => {
    const wrapper = mountCoverage();
    await settle();

    const row = wrapper.find("[data-coverage-not-attrib]");
    const text = row.text();
    for (const label of ["стоимость", "токены", "задержка инструментов", "сессии", "ретраи"]) {
      expect(text).toContain(label);
    }
    // R1.3: localized names, never the catalog keys they come from.
    for (const key of ["cost", "tokens", "toolDuration", "sessionCount", "retryCount"]) {
      expect(text).not.toContain(key);
    }

    wrapper.unmount();
  });

  it("puts one field's own labels into the title of its name, not into the row", async () => {
    const wrapper = mountCoverage();
    await settle();

    const names = wrapper.findAll("[data-coverage-not-attrib] span[data-field-title]");
    expect(names).toHaveLength(5);

    const title = names
      .map((name) => name.attributes("title") ?? "")
      .find((value) => value.startsWith("несёт метки: currency, is_subagent"));
    expect(title).toBe(
      "несёт метки: currency, is_subagent, project_id, session_id; метки harness_runtime нет",
    );

    // R3.2: the row cannot carry five different label lists, so it carries none.
    expect(wrapper.find("[data-coverage-not-attrib]").attributes("title")).toBeUndefined();

    wrapper.unmount();
  });

  it("says the absent field is not in OTel, and never quotes the catalog note", async () => {
    const wrapper = mountCoverage();
    await settle();

    const absent = wrapper.find("[data-coverage-absent]");
    expect(absent.text()).toBe("в OTel не объявлено ни одной серии: TTFT");
    expect(absent.attributes("title")).toBe(
      "продьюсер OTel не несёт эти поля; отсутствие серии в OTel не значит, что измерения нет вовсе",
    );
    // R3.3: the catalogue note is not printed - its second half is refuted by
    // the store. The needle is read from the catalogue, so the check names the
    // very sentence that must stay off the panel instead of copying it.
    const ttftNoteLead = (seriesMap.series.ttft.note ?? "").split(":")[0];
    expect(ttftNoteLead).not.toBe("");
    expect(wrapper.text()).not.toContain(ttftNoteLead);
    wrapper.unmount();
  });

  it("stays on screen while the stack is loading and while it is down", async () => {
    const pending = new Promise<OtelQueryResult>(() => undefined);
    vi.mocked(otelQuery).mockImplementation(async (expr: string) => {
      if (!EXPRS.has(expr)) throw new Error(`unexpected query: ${expr}`);
      return pending;
    });
    const loading = mountCoverage();
    await settle();
    expect(loading.find("[data-coverage-answer]").exists()).toBe(true);
    expect(loading.find("[data-coverage-counts]").text()).toContain("7");
    loading.unmount();

    mockAnswers(() => Promise.reject(new OtelUnavailableError("answered 502", 502)));
    const down = mountCoverage();
    await settle();
    expect(down.find("[data-coverage-answer]").exists()).toBe(true);
    expect(down.find("[data-coverage-counts]").text()).toContain("7");
    down.unmount();
  });
});

describe("OtelCoverage: the cut", () => {
  it("prints one row per group the answer carried, the unlabeled group last", async () => {
    mockAnswers(() => LIVE);
    const wrapper = mountCoverage();
    await settle();

    const rows = wrapper.findAll("[data-coverage-cut] tbody tr");
    expect(rows).toHaveLength(4);
    expect(rows.map((row) => row.findAll("th")[0].text())).toEqual([
      "hermes",
      "opencode",
      "kiro вне каталога",
      "без метки",
    ]);
    // R2.3: only the unlabeled row carries the attribute - a blanket one would
    // match the whole `<tbody>`.
    expect(rows[3].attributes()).toHaveProperty("data-cut-unlabeled");
    expect(rows[3].attributes("data-cut-unlabeled")).toBe("");
    expect(rows[0].attributes()).not.toHaveProperty("data-cut-unlabeled");
    expect(rows[3].findAll("td")[0].text()).toBe("34802");

    wrapper.unmount();
  });

  it("orders rows by descending value, whatever order the answer came in", async () => {
    mockAnswers(() => LIVE);
    const wrapper = mountCoverage();
    await settle();

    expect(
      wrapper.findAll("[data-coverage-cut] tbody tr td.otel-coverage__value").map((cell) => cell.text()),
    ).toEqual(["41535", "781", "2", "34802"]);

    wrapper.unmount();
  });

  it("marks a runtime the catalog does not declare, and titles that row", async () => {
    mockAnswers(() => LIVE);
    const wrapper = mountCoverage();
    await settle();

    const outside = wrapper.find("[data-coverage-cut] tr[data-cut-outside]");
    expect(outside.exists()).toBe(true);
    expect(outside.attributes("data-cut-outside")).toBe("");
    expect(outside.find("span.otel-coverage__outside").text()).toBe("вне каталога");
    expect(outside.find("th[scope='row']").attributes("title")).toBe(
      "kiro пришёл из данных; в каталоге этого рантайма нет",
    );
    // The value is printed by the row head, never by a `tr` hook.
    expect(outside.attributes("title")).toBeUndefined();
    expect(wrapper.findAll("[data-coverage-cut] tr[data-cut-outside]")).toHaveLength(1);

    wrapper.unmount();
  });

  it("prints a zero group as a number and draws no empty cut", async () => {
    mockAnswers(() => answerWith([["opencode", "0"]]));
    const wrapper = mountCoverage();
    await settle();

    const rows = wrapper.findAll("[data-coverage-cut] tbody tr");
    expect(rows).toHaveLength(1);
    expect(rows[0].findAll("td")[0].text()).toBe("0");
    expect(wrapper.find("[data-coverage-cut]").text()).not.toContain("стек не отдал ни одной серии");

    wrapper.unmount();
  });

  it("answers an empty success with one phrase carrying the label", async () => {
    mockAnswers(() => ({ status: "success", data: { resultType: "vector", result: [] } }));
    const wrapper = mountCoverage();
    await settle();

    expect(wrapper.find("[data-coverage-cut]").text()).toBe(
      "стек не отдал ни одной серии по harness_runtime",
    );
    expect(wrapper.find("[data-coverage-cut] table").exists()).toBe(false);

    wrapper.unmount();
  });

  it("keeps the cut with the unavailable phrase when the one field was refused", async () => {
    vi.mocked(otelQuery).mockImplementation(async (expr: string) => {
      if (!EXPRS.has(expr)) throw new Error(`unexpected query: ${expr}`);
      return { status: "error", error: "bad query" };
    });
    const wrapper = mountCoverage();
    await settle();

    const cut = wrapper.find("[data-coverage-cut]");
    expect(cut.exists()).toBe(true);
    expect(cut.text()).toBe("метрики недоступны");
    expect(wrapper.text()).not.toContain("стек не отдал ни одной серии");
    expect(cut.find("table").exists()).toBe(false);

    wrapper.unmount();
  });

  it("labels its two columns as runtime and calls", async () => {
    mockAnswers(() => LIVE);
    const wrapper = mountCoverage();
    await settle();

    expect(
      wrapper.findAll("[data-coverage-cut] thead th").map((head) => head.text()),
    ).toEqual(["рантайм", "вызовов"]);

    wrapper.unmount();
  });
});

describe("OtelCoverage: the matrix", () => {
  it("builds the grid from the catalog: fields as columns, the union as rows", async () => {
    mockAnswers(() => LIVE);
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

    // R5.4: the answer's runtimes first (by value), then the declared ones it
    // did not answer, then the group with no label value.
    const rowHeads = wrapper.findAll("th.otel-coverage__rowhead");
    expect(rowHeads.map((head) => head.text())).toEqual([
      "hermes",
      "opencode",
      "kiro вне каталога",
      "claude-code",
      "codex",
      "kiro-cli",
      "kiro-ide",
      "без метки",
    ]);
    expect(wrapper.findAll("td.otel-coverage__cell")).toHaveLength(cellsFor(answersFor(LIVE)));

    wrapper.unmount();
  });

  it("is a closed detail whose summary names the whole board", async () => {
    mockAnswers(() => vector(["opencode"]));
    const wrapper = mountCoverage();
    await settle();

    const details = wrapper.find("details[data-coverage-matrix]");
    expect(details.exists()).toBe(true);
    // R5.2: closed by default; no test may lean on `open`.
    expect(details.attributes("open")).toBeUndefined();
    expect(details.find("summary").text()).toBe("все клетки: рантайм × поле");

    wrapper.unmount();
  });

  it("marks the row outside the catalog and leaves the declared rows unmarked", async () => {
    mockAnswers(() => LIVE);
    const wrapper = mountCoverage();
    await settle();

    const marked = wrapper.findAll("th.otel-coverage__rowhead").filter((head) =>
      head.find("span.otel-coverage__outside").exists(),
    );
    expect(marked).toHaveLength(1);
    expect(marked[0].text()).toBe("kiro вне каталога");
    expect(marked[0].attributes("title")).toBe(
      "kiro пришёл из данных; в каталоге этого рантайма нет",
    );
    expect(marked[0].find("span.otel-coverage__outside").text()).toBe("вне каталога");

    for (const runtime of seriesMap.runtimes) {
      const head = wrapper.findAll("th.otel-coverage__rowhead").find((node) => node.text() === runtime);
      expect(head?.attributes("title")).toBeUndefined();
      expect(head?.find("span.otel-coverage__outside").exists()).toBe(false);
    }

    wrapper.unmount();
  });

  it("reads a covered runtime as data with the group's value", async () => {
    mockAnswers(() => answerWith([["opencode", "3"]]));
    const wrapper = mountCoverage();
    await settle();

    const cell = cellOf(wrapper, FIELD, "opencode");
    expect(cell.exists()).toBe(true);
    expect(cell.attributes("data-mark")).toBe("data");
    // The value is what the cell shows, and the sentence is what it says.
    expect(cell.find(".otel-coverage__count").text()).toBe("3");
    expect(visibleTextOf(cell)).toBe("3");
    expect(nameOf(cell)).toBe("данные (3)");
    expect(cell.attributes("title")).toBe("данные (3)");

    wrapper.unmount();
  });

  it("prints no number for a group that measured zero, and still calls it data", async () => {
    mockAnswers(() => answerWith([["opencode", "0"]]));
    const wrapper = mountCoverage();
    await settle();

    const cell = cellOf(wrapper, FIELD, "opencode");
    expect(cell.attributes("data-mark")).toBe("data");
    expect(cell.find(".otel-coverage__count").exists()).toBe(false);
    expect(visibleTextOf(cell)).toBe("");
    expect(nameOf(cell)).toBe("данные");
    expect(cell.attributes("title")).toBe("данные");
    expect(cell.attributes("title")).not.toContain("0");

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

  it("prints the value only inside a data cell, and never a zero", async () => {
    mockAnswers(() => vector(["opencode", "opencode"]));
    const wrapper = mountCoverage();
    await settle();

    // The only visible text in the whole matrix is the value of the one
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

    // The sentence a reader meets most often is printed once: every cell
    // carries it as its accessible name, none of them as text.
    const printed = wrapper
      .findAll(".otel-coverage__legend-text")
      .filter((node) => node.text() === "не определяется по рантайму");
    expect(printed).toHaveLength(1);

    wrapper.unmount();
  });

  it("keeps the values coming from the same answers as the marks", async () => {
    // Three calls for `opencode`, one for `codex`: two data marks, two values,
    // and the values are the answer's, not the mark's.
    mockAnswers(() => answerWith([["opencode", "3"], ["codex", "1"]]));
    const wrapper = mountCoverage();
    await settle();

    expect(cellOf(wrapper, FIELD, "opencode").find(".otel-coverage__count").text()).toBe("3");
    expect(cellOf(wrapper, FIELD, "codex").find(".otel-coverage__count").text()).toBe("1");

    wrapper.unmount();
  });

  it("ramps a data mark's fill with the group's value, above the quiet state and below opaque", async () => {
    // 40 calls for `opencode` (enough to reach the clamp), 1 for `codex` (the
    // floor), none for `kiro-cli` (the quiet state the floor must stay above).
    mockAnswers(() => answerWith([["opencode", "40"], ["codex", "1"]]));
    const wrapper = mountCoverage();
    await settle();

    const strongest = strengthShown(cellOf(wrapper, FIELD, "opencode"));
    const weakest = strengthShown(cellOf(wrapper, FIELD, "codex"));
    const quiet = strengthShown(cellOf(wrapper, FIELD, "kiro-cli"));

    // (1) A larger group reads stronger - strictly, not merely different.
    expect(strongest).toBeGreaterThan(weakest);

    // (2) The ceiling leaves the cell translucent: the value sits *inside* the
    // fill in `--bg` ink, so a fully opaque mark would swallow the one place it
    // prints. 0.96 is the documented maximum (`strengthOf`, design.md).
    expect(strongest).toBeLessThanOrEqual(0.96);
    expect(strongest).toBeLessThan(1);

    // (3) The floor is above the quiet state's own strength: a cell with one
    // call must never read like a cell with none.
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
    // ...and the covered cell is the only one carrying a value.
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

  it("replaces the cut and the matrix with one sentence when the stack answers 502", async () => {
    const rejection = () =>
      Promise.reject(
        new OtelUnavailableError("/api/otel/query answered 502: the metric stack is unavailable", 502),
      );
    mockAnswers(rejection);
    const wrapper = mountCoverage();
    await settle();

    // The board says it once (R3.6) - and draws no cut and no matrix at all,
    // because a dead stack is one fact about the panel, not a state of every
    // cell. The catalog answer above it stays (R1.7).
    expect(wrapper.findAll(".empty-state--unavailable")).toHaveLength(1);
    expect(wrapper.find(".empty-state--unavailable").text()).toBe("метрики недоступны");
    expect(wrapper.find(".empty-state--empty").exists()).toBe(false);
    expect(wrapper.findAll("td.otel-coverage__cell")).toHaveLength(0);
    expect(wrapper.find("table").exists()).toBe(false);
    expect(wrapper.find("[data-coverage-cut]").exists()).toBe(false);
    expect(wrapper.find("details[data-coverage-matrix]").exists()).toBe(false);
    expect(wrapper.find("[data-coverage-caption]").exists()).toBe(false);
    expect(wrapper.find("[data-coverage-answer]").exists()).toBe(true);
    expect(wrapper.find('[data-widget="otel-coverage"]').attributes("data-coverage-state")).toBe(
      "unavailable",
    );

    wrapper.unmount();
  });

  it("keeps a refused field dashed while the other columns keep their answers", async () => {
    // One field's query is refused (a 4xx body), the rest answer: that is a
    // cell marked `unavailable`, not a dead board.
    const refused: OtelQueryResult = { status: "error", error: "bad query" };
    vi.mocked(otelQuery).mockImplementation(async (expr: string) => {
      if (!EXPRS.has(expr)) throw new Error(`unexpected query: ${expr}`);
      if (expr === FIELD_EXPR) return refused;
      return vector(["opencode"]);
    });
    const wrapper = mountCoverage();
    await settle();

    expect(wrapper.find(".empty-state--unavailable").exists()).toBe(false);
    expect(wrapper.findAll("td.otel-coverage__cell")).toHaveLength(
      cellsFor(answersFor(vector(["opencode"]), { [FIELD]: refused })),
    );

    const refusedCell = cellOf(wrapper, FIELD, "opencode");
    expect(refusedCell.attributes("data-mark")).toBe("unavailable");
    expect(refusedCell.find(".otel-coverage__mark").classes()).toContain(
      "otel-coverage__mark--unavailable",
    );
    expect(refusedCell.text()).toBe("метрики недоступны");
    expect(visibleTextOf(refusedCell)).toBe("");

    wrapper.unmount();
  });
});

describe("OtelCoverage: the order of the surfaces", () => {
  it("draws the answer, then the cut, then the folded matrix, then the caption", async () => {
    mockAnswers(() => vector(["opencode"]));
    const wrapper = mountCoverage();
    await settle();

    const nodes = [
      "[data-coverage-answer]",
      "[data-coverage-cut]",
      "details[data-coverage-matrix]",
      "[data-coverage-caption]",
    ].map((selector) => {
      const node = wrapper.find(selector);
      expect(node.exists()).toBe(true);
      return node.element;
    });

    // R5.1: the order is the contract, so it is asserted by position, not by
    // presence alone.
    for (let index = 1; index < nodes.length; index += 1) {
      expect(
        nodes[index - 1].compareDocumentPosition(nodes[index]) & Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
    }

    wrapper.unmount();
  });
});

describe("OtelCoverage: the first load", () => {
  it("shows the loading sentence until the first answer lands, with the answer block already there", async () => {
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
    // R1.7: the catalog answer is not a stack answer, so it is already here.
    expect(wrapper.find("[data-coverage-answer]").exists()).toBe(true);
    // No cells, no cut and no caption to read yet: the grid never guesses a
    // state before an answer.
    expect(wrapper.find("[data-coverage-cut]").exists()).toBe(false);
    expect(wrapper.find("details[data-coverage-matrix]").exists()).toBe(false);
    expect(wrapper.find("[data-coverage-caption]").exists()).toBe(false);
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

  it("does not return to loading when a repeat is in flight", async () => {
    mockAnswers(() => vector(["opencode"]));
    const range = ref<Range>({ ...RANGE });
    const wrapper = mountCoverage(range);
    await settle();

    const cells = wrapper.findAll("td.otel-coverage__cell").length;
    expect(cells).toBeGreaterThan(0);

    // The second round of answers hangs: the previous rows must stay on screen.
    const pending = new Promise<OtelQueryResult>(() => undefined);
    vi.mocked(otelQuery).mockImplementation(async (expr: string) => {
      if (!EXPRS.has(expr)) throw new Error(`unexpected query: ${expr}`);
      return pending;
    });
    range.value = { start: 0, end: 86400, step: 360 };
    await settle();

    expect(wrapper.find(".empty-state--loading").exists()).toBe(false);
    expect(wrapper.findAll("td.otel-coverage__cell")).toHaveLength(cells);

    wrapper.unmount();
  });
});

describe("OtelCoverage: the caption", () => {
  beforeEach(() => {
    // Only `Date` is faked: the panel arms a real 30-second poller on mount,
    // and faking every timer would leave it unexecutable.
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-29T12:55:00Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("names the moment the answer arrived, and denies the window", async () => {
    mockAnswers(() => vector(["opencode"]));
    const wrapper = mountCoverage();
    await settle();

    // R6.4: the text is exactly one `t()` call - the caption is compared with
    // it, not searched for forbidden words: «окно» is in the sentence, and the
    // sentence denies it.
    expect(wrapper.find("[data-coverage-caption]").text()).toBe(
      t("obs.coverage.caption", { at: "15:55" }),
    );

    wrapper.unmount();
  });

  it("is not drawn where the cut is not drawn", async () => {
    // The one field refused: the cut says so, and the moment of a refusal is
    // not the moment of a measurement.
    vi.mocked(otelQuery).mockImplementation(async (expr: string) => {
      if (!EXPRS.has(expr)) throw new Error(`unexpected query: ${expr}`);
      return { status: "error", error: "bad query" };
    });
    const wrapper = mountCoverage();
    await settle();

    expect(wrapper.find("[data-coverage-cut]").exists()).toBe(true);
    expect(wrapper.find("[data-coverage-caption]").exists()).toBe(false);

    wrapper.unmount();
  });
});

describe("OtelCoverage: the window", () => {
  it("re-asks every field exactly once on a period change, and the new values land", async () => {
    const first = answerWith([["opencode", "2"]]);
    const second = answerWith([["opencode", "3"]]);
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
    expect(wrapper.findAll("[data-coverage-cut] td.otel-coverage__value")[0].text()).toBe("3");

    wrapper.unmount();
  });
});
