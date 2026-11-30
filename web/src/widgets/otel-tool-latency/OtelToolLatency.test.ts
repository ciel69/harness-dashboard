// Owner test for the «Задержка инструментов» panel, after the 2026-11-29 split
// into two surfaces.
//
// The panel answers two questions, and each has its own surface, so each has its
// own assertions:
//
//   * **the trend** holds exactly three line series - p50, p95, p99 - and no
//     per-tool series at all. That is the negative this task exists for: ten
//     tool columns over a 240-bucket window were an opaque wall, and a column
//     coming back would silently restore it;
//   * **the ranking** holds the eight slowest tools by p95 over the window,
//     sorted descending, printed by their full names with the value beside them.
//     Ten tools answer and eight are drawn: the cap is the contract.
//
// The three states the panel can be in keep their own sentences: "no data" is
// never what a failed stack says, and a catalogue with no tool label is a third
// thing again - no query is asked there, and the ranking says so in words
// instead of ranking nothing.
//
// The proxy seam is doubled per expression: the mock reads which quantile (or
// the `topk`) a query asks for and answers accordingly, so the requests of one
// refresh are told apart without a transport. The catalog comes through the
// widget's `catalog` prop, because `toolLabel` is the one fact the measured file
// owns and a test must be able to withhold it.

import { afterEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { nextTick, ref, type Ref } from "vue";

import type { SeriesEntry, SeriesMap } from "@/entities/otel";
import {
  OtelUnavailableError,
  otelQueryRange,
  type OtelQueryResult,
  type PromSeries,
  type Range,
} from "@/shared/api";
import { registerMessages, setLanguage } from "@/shared/i18n";
import type { EChartsType } from "@/shared/ui/chart";

import enMessages from "./i18n/en.json";
import ruMessages from "./i18n/ru.json";
import OtelToolLatency from "./OtelToolLatency.vue";

vi.mock("@/shared/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/api")>()),
  otelQueryRange: vi.fn(),
}));

registerMessages("en", enMessages);
registerMessages("ru", ruMessages);

const RANGE: Range = { start: 1732000000, end: 1732003600, step: 900 };
const STEPS = [RANGE.start, RANGE.start + 900, RANGE.start + 1800];

/** The window's own name, handed down by the page that owns the control. */
const WINDOW = "1 ч";

/** One quantile line's points, one answer each. */
const P50: Array<[number, string]> = [[STEPS[0], "120"], [STEPS[1], "125"], [STEPS[2], "130"]];
const P95: Array<[number, string]> = [[STEPS[0], "800"], [STEPS[1], "810"], [STEPS[2], "820"]];
const P99: Array<[number, string]> = [[STEPS[0], "2000"], [STEPS[1], "2100"]];

/**
 * A synthetic catalog whose `toolDuration` is split by `tool_name` - or by
 * nothing, which is the case where no per-tool query exists at all.
 */
function catalog(toolLabel: string | null): SeriesMap {
  const plain = (name: string, state: SeriesEntry["state"] = "present"): SeriesEntry => ({
    name,
    type: "counter",
    labels: [],
    runtimeLabel: null,
    state,
  });
  return {
    measuredAt: "test",
    runtimes: [],
    series: {
      cost: plain("cost"),
      tokens: plain("tokens"),
      toolDuration: {
        name: "claude_code_tool_duration_milliseconds",
        type: "histogram",
        labels: ["le", "tool_name"],
        runtimeLabel: null,
        toolLabel,
        state: "present",
      },
      sessionCount: plain("sessions"),
      retryCount: plain("retries", "absent-until-event"),
      spanCalls: plain("spans"),
      ttft: { name: null, type: "gauge", labels: [], runtimeLabel: null, state: "absent-by-design", note: "test" },
    },
  };
}

function matrix(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "matrix", result } };
}

function quantile(values: Array<[number, string]>): PromSeries {
  return { metric: {}, values };
}

function tool(name: string, values: Array<[number, string]>): PromSeries {
  return { metric: { tool_name: name }, values };
}

/**
 * Ten tools in a known order. Each series carries two points, so the ranking's
 * rule is exercised as well as its cap: the window's number is the **last**
 * finite point, not the peak and not the first.
 */
const BY_TOOL: PromSeries[] = [
  tool("Bash", [[STEPS[0], "400"], [STEPS[1], "900"]]),
  tool("Read", [[STEPS[0], "700"], [STEPS[1], "700"]]),
  tool("Edit", [[STEPS[0], "640"], [STEPS[1], "640"]]),
  tool("Grep", [[STEPS[0], "520"], [STEPS[1], "520"]]),
  tool("Glob", [[STEPS[0], "430"], [STEPS[1], "430"]]),
  tool("Write", [[STEPS[0], "350"], [STEPS[1], "350"]]),
  tool("Task", [[STEPS[0], "280"], [STEPS[1], "280"]]),
  tool("WebFetch", [[STEPS[0], "210"], [STEPS[1], "210"]]),
  tool("TodoWrite", [[STEPS[0], "120"], [STEPS[1], "120"]]),
  tool("NotebookEdit", [[STEPS[0], "60"], [STEPS[1], "60"]]),
];

/** The eight the cap keeps, slowest first. */
const TOP_EIGHT = ["Bash", "Read", "Edit", "Grep", "Glob", "Write", "Task", "WebFetch"];

/** Answers each expression by its own shape: topk first (it also says 0.95). */
function answerWith(byTool: PromSeries[]) {
  return async (expr: string): Promise<OtelQueryResult> => {
    if (expr.includes("topk")) return matrix(...byTool);
    if (expr.includes("histogram_quantile(0.5")) return matrix(quantile(P50));
    if (expr.includes("histogram_quantile(0.95")) return matrix(quantile(P95));
    if (expr.includes("histogram_quantile(0.99")) return matrix(quantile(P99));
    throw new Error(`unexpected query: ${expr}`);
  };
}

/**
 * The same seam with the p50 answer under the test's control: the median
 * caption's cases are about which p50 point counts, so the other two
 * quantiles stay the fixture and keep the panel in `ok`.
 */
function answerWithP50(p50: PromSeries[], byTool: PromSeries[] = BY_TOOL) {
  return async (expr: string): Promise<OtelQueryResult> => {
    if (expr.includes("topk")) return matrix(...byTool);
    if (expr.includes("histogram_quantile(0.5")) return matrix(...p50);
    if (expr.includes("histogram_quantile(0.95")) return matrix(quantile(P95));
    if (expr.includes("histogram_quantile(0.99")) return matrix(quantile(P99));
    throw new Error(`unexpected query: ${expr}`);
  };
}

/** The mounted wrappers `afterEach` unmounts, so no poller outlives a test. */
const mounted: VueWrapper[] = [];

function mountLatency(range: Ref<Range>, map: SeriesMap): VueWrapper {
  const wrapper = mount(OtelToolLatency, {
    props: { range, windowLabel: WINDOW, catalog: map, size: { width: 640, height: 320 } },
  });
  mounted.push(wrapper);
  return wrapper;
}

/** Lets the mounted queries land and the chart's watchers run. */
async function settle(): Promise<void> {
  await flushPromises();
  await nextTick();
}

/** The live instance through the widget's own accessor. */
function chartOf(wrapper: VueWrapper): EChartsType | null {
  return (wrapper.vm as unknown as { getInstance: () => EChartsType | null }).getInstance();
}

/** The option the live chart holds, narrowed to what the assertions read. */
function seriesOf(wrapper: VueWrapper): Array<Record<string, unknown>> {
  return (chartOf(wrapper)!.getOption() as unknown as { series: Array<Record<string, unknown>> })
    .series;
}

/** The printed name of each ranking row, top to bottom. */
function rankNames(wrapper: VueWrapper): string[] {
  return wrapper.findAll(".tool-rank__name").map((node) => node.text());
}

/** The bar's inline width, as the row draws it. */
function barWidths(wrapper: VueWrapper): string[] {
  return wrapper
    .findAll(".tool-rank__bar")
    .map((node) => /width:\s*([\d.]+%)/.exec(node.attributes("style") ?? "")?.[1] ?? "");
}

/** The trend block's printed sentence, median included. */
function trendCaptionText(wrapper: VueWrapper): string {
  return wrapper.find("[data-tool-trend-caption]").text();
}

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  setLanguage("en");
  vi.mocked(otelQueryRange).mockReset();
});

describe("otel-tool-latency: the trend", () => {
  it("draws exactly three quantile lines and no per-tool series", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(answerWith(BY_TOOL));

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    const all = seriesOf(wrapper);
    // The whole point of the split: the time canvas holds one measurement read
    // at three thresholds, and nothing per tool.
    expect(all.map((s) => s.type)).toEqual(["line", "line", "line"]);
    expect(all.map((s) => s.name)).toEqual(["p50", "p95", "p99"]);
    expect(all.some((s) => s.type === "bar")).toBe(false);
    // R7.2: a gap is a gap - the lines break instead of interpolating.
    for (const line of all) expect(line.connectNulls).toBe(false);
    // No fill under any line: three fills read as one muddy shape.
    for (const line of all) expect(line.areaStyle).toBeUndefined();

    // The legend is the three series and it is complete: a scrolling legend
    // meant thirteen tool names and a pager, and both are gone.
    const legend = (chartOf(wrapper)!.getOption() as unknown as { legend: Array<Record<string, unknown>> })
      .legend[0];
    expect(legend.type).not.toBe("scroll");
    expect(legend.data).toEqual(["p50", "p95", "p99"]);

    // Both surfaces are on the panel, and the trend is the first of them.
    expect(wrapper.find("[data-tool-trend]").exists()).toBe(true);
    expect(wrapper.find("[data-tool-rank]").exists()).toBe(true);
    // The sentence is the caption's backbone; the median rides on it, and its
    // own cases are below.
    expect(wrapper.find("[data-tool-trend-caption]").text()).toContain(
      "How latency moved over the window: median, p95 and the p99 tail.",
    );
  });
});

describe("otel-tool-latency: the median caption", () => {
  it("prints the window's last p50 beside the sentence, in the catalogue's unit", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(answerWith(BY_TOOL));

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    // The caption is one whole catalogue sentence with the number substituted -
    // not a base string composed with a tail at runtime, which is how the two
    // states drift apart after a single edit of the base.
    expect(trendCaptionText(wrapper)).toBe(
      "How latency moved over the window: median, p95 and the p99 tail. · median 130 ms",
    );
  });

  it("skips a trailing NaN and prints the last finite p50 point, like the ranking", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(
      answerWithP50(
        [quantile([[STEPS[0], "120"], [STEPS[1], "130"], [STEPS[2], "NaN"]])],
        [tool("Bash", [[STEPS[0], "800"], [STEPS[1], "NaN"]])],
      ),
    );

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    // Prometheus legitimately answers "NaN" as the trailing sample of a
    // quantile with no data; the window ends at its last real reading (130),
    // never at its last element. The ranking beside it reads Bash's p95 the
    // same way and prints 800 - so the caption cannot say "unavailable" while
    // a row in the same panel prints a number.
    expect(trendCaptionText(wrapper)).toBe(
      "How latency moved over the window: median, p95 and the p99 tail. · median 130 ms",
    );
    expect(trendCaptionText(wrapper)).not.toContain("median unavailable");
    expect(wrapper.find(".tool-rank__row").text()).toContain("800 ms");
  });

  it("says the median is unavailable, and never prints a zero, when no p50 point is finite", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(
      answerWithP50([quantile([[STEPS[0], "NaN"], [STEPS[1], "NaN"]])]),
    );

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    expect(trendCaptionText(wrapper)).toBe(
      "How latency moved over the window: median, p95 and the p99 tail. · median unavailable",
    );
    expect(trendCaptionText(wrapper)).not.toMatch(/\b0\s*(мс|ms)\b/);
  });

  it("says the median is unavailable when the p50 answer carries no series at all", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(answerWithP50([]));

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    expect(trendCaptionText(wrapper)).toBe(
      "How latency moved over the window: median, p95 and the p99 tail. · median unavailable",
    );
    expect(trendCaptionText(wrapper)).not.toMatch(/\b0\s*(мс|ms)\b/);
  });

  it("waits for a success before saying anything about the median", async () => {
    setLanguage("en");
    // The first answer never lands: the panel is `loading`, which is not a
    // window without a median.
    vi.mocked(otelQueryRange).mockImplementation(
      () => new Promise<OtelQueryResult>(() => undefined),
    );

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await nextTick();

    expect(trendCaptionText(wrapper)).toBe(
      "How latency moved over the window: median, p95 and the p99 tail.",
    );
    expect(trendCaptionText(wrapper)).not.toContain("median unavailable");
  });

  it("recomputes the median when a refresh brings a new answer", async () => {
    setLanguage("en");
    let median = "130";
    vi.mocked(otelQueryRange).mockImplementation(
      async (expr: string): Promise<OtelQueryResult> => {
        if (expr.includes("topk")) return matrix(...BY_TOOL);
        if (expr.includes("histogram_quantile(0.5")) {
          return matrix(quantile([[STEPS[0], "120"], [STEPS[1], median]]));
        }
        if (expr.includes("histogram_quantile(0.95")) return matrix(quantile(P95));
        if (expr.includes("histogram_quantile(0.99")) return matrix(quantile(P99));
        throw new Error(`unexpected query: ${expr}`);
      },
    );

    const range = ref<Range>({ ...RANGE });
    const wrapper = mountLatency(range, catalog("tool_name"));
    await settle();

    const first = trendCaptionText(wrapper);
    expect(first).toBe(
      "How latency moved over the window: median, p95 and the p99 tail. · median 130 ms",
    );

    // The next refresh answers a different window: the caption must follow the
    // answer, not a value captured at mount.
    median = "470";
    range.value = { ...RANGE, end: RANGE.end + 3600 };
    await settle();

    const second = trendCaptionText(wrapper);
    expect(second).toBe(
      "How latency moved over the window: median, p95 and the p99 tail. · median 470 ms",
    );
    expect(second).not.toBe(first);
  });
});

describe("otel-tool-latency: the ranking", () => {
  it("prints the eight slowest tools by p95, slowest first", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(answerWith(BY_TOOL));

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    // Ten answered, eight are drawn, and the two slowest of the tail are not.
    expect(rankNames(wrapper)).toEqual(TOP_EIGHT);
    expect(wrapper.findAll(".tool-rank__row")).toHaveLength(8);

    // The value at the end of each bar, in milliseconds, from the window's own
    // number - the last point of Bash is 900, not its first 400 nor a peak.
    const rows = wrapper.findAll(".tool-rank__row").map((node) => node.text());
    expect(rows[0]).toContain("900 ms");
    expect(rows[1]).toContain("700 ms");
    expect(rows[7]).toContain("210 ms");

    // One accent for every bar, and the length is the share of the leader's p95.
    const widths = barWidths(wrapper);
    expect(widths[0]).toBe("100%");
    expect(widths[3]).toBe("58%"); // Grep: 520 / 900

    // The block says what it answers, in words, above the rows.
    expect(wrapper.find("[data-tool-rank-title]").text()).toBe("Slowest tools");
    expect(wrapper.find("[data-tool-rank-caption]").text()).toBe(
      "Tools with the highest p95 over the window, slowest first.",
    );
    // No legend: a ranking is an order, not a categorical scale.
    expect(wrapper.find(".tool-rank .legend").exists()).toBe(false);
  });

  it("does not print a tool whose window holds no latency", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(
      answerWith([
        // A rate of zero answers a zero p95; a quantile with no data answers
        // `NaN`, which is the same absence in another spelling.
        tool("Silent", [[STEPS[0], "0"], [STEPS[1], "0"]]),
        tool("NaN", [[STEPS[0], "NaN"], [STEPS[1], "NaN"]]),
        tool("Bash", [[STEPS[0], "800"], [STEPS[1], "NaN"]]),
      ]),
    );

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    // Bash keeps its last finite reading; the two empty tools earn no row and
    // no bar - a zero-length bar in a list of slow tools is not a measurement.
    expect(rankNames(wrapper)).toEqual(["Bash"]);
    expect(wrapper.find(".tool-rank__row").text()).toContain("800 ms");
  });

  it("keeps a tool's key stable and translates only its printed name", async () => {
    // A tool the producer left unnamed (or spelled `unknown`) is keyed
    // `missing-tool`; the row reads the translated words. The translated
    // sentence is never the identity, or a language switch would reorder rows.
    setLanguage("ru");
    vi.mocked(otelQueryRange).mockImplementation(
      answerWith([
        tool("unknown", [[STEPS[0], "810"]]),
        tool("grep", [[STEPS[0], "500"]]),
      ]),
    );

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    expect(rankNames(wrapper)).toEqual(["инструмент не указан", "grep"]);

    setLanguage("en");
    await nextTick();

    expect(rankNames(wrapper)).toEqual(["tool not stated", "grep"]);
  });
});

describe("otel-tool-latency: the states", () => {
  it("asks no per-tool query and names the missing label when the catalog has none", async () => {
    setLanguage("ru");
    vi.mocked(otelQueryRange).mockImplementation(answerWith([]));

    const wrapper = mountLatency(ref({ ...RANGE }), catalog(null));
    await settle();

    // Three quantile questions and no fourth: without a tool label there is no
    // split to ask for, and every query reads the catalog's histogram.
    const exprs = vi.mocked(otelQueryRange).mock.calls.map(([expr]) => expr);
    expect(exprs).toHaveLength(3);
    expect(exprs.some((expr) => expr.includes("topk"))).toBe(false);
    for (const expr of exprs) {
      expect(expr).toContain("histogram_quantile(");
      expect(expr).toContain("claude_code_tool_duration_milliseconds_bucket");
    }

    // The trend is still the three lines.
    expect(seriesOf(wrapper).map((s) => s.name)).toEqual(["p50", "p95", "p99"]);

    // The ranking does not invent rows and does not say "no data": the reason
    // is the catalogue, so it says that.
    expect(wrapper.find("[data-tool-rank]").exists()).toBe(true);
    expect(wrapper.find(".empty-state--unavailable").text()).toBe(
      "В каталоге метрик нет метки инструмента; разреза по инструментам нет",
    );
    expect(wrapper.find(".tool-rank__row").exists()).toBe(false);
  });

  it("says the window's empty sentence when every answer is empty, and draws nothing", async () => {
    vi.mocked(otelQueryRange).mockResolvedValue(matrix());
    setLanguage("ru");

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    expect(wrapper.find(".empty-state--empty").text()).toBe("За окно 1 ч данных нет");
    // One statement about one request: the ranking does not repeat it.
    expect(wrapper.findAll(".empty-state")).toHaveLength(1);
    expect(wrapper.find("[data-tool-rank]").exists()).toBe(false);
    // The caption does not speak about the median here either: a window with no
    // answer is not a window whose median is missing.
    expect(trendCaptionText(wrapper)).toBe(
      "Как задержка менялась за окно: медиана, p95 и хвост p99.",
    );
    // No fabricated zero anywhere the user can read.
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(chartOf(wrapper)).toBeNull();
    expect(wrapper.find(".empty-state--empty").text()).not.toContain("0");
  });

  it("says the unavailable sentence when the stack answers 502, which is not the empty one", async () => {
    vi.mocked(otelQueryRange).mockRejectedValue(
      new OtelUnavailableError(
        "/api/otel/query_range answered 502: the metric stack is unavailable",
        502,
      ),
    );
    setLanguage("ru");

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    // R7.3: the stack failing is its own sentence, never "no data".
    expect(wrapper.find(".empty-state--unavailable").text()).toBe("метрики недоступны");
    expect(wrapper.find(".empty-state--unavailable").text()).not.toBe("За окно 1 ч данных нет");
    expect(wrapper.find(".empty-state--empty").exists()).toBe(false);
    expect(wrapper.find("[data-tool-rank]").exists()).toBe(false);
    expect(wrapper.find("svg").exists()).toBe(false);
  });

  it("re-feeds the same instance exactly once when the range changes", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(answerWith(BY_TOOL));

    const range = ref<Range>({ ...RANGE });
    const wrapper = mountLatency(range, catalog("tool_name"));
    await settle();

    const before = chartOf(wrapper)!;
    const setOption = vi.spyOn(before, "setOption");

    range.value = { ...RANGE, end: RANGE.end + 3600 };
    await settle();

    expect(chartOf(wrapper)).toBe(before);
    expect(setOption).toHaveBeenCalledTimes(1);
  });
});
