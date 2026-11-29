// Owner test for frontend-vue item 13, the "Tool latency" half: three quantile
// lines that stay when the per-tool split cannot exist, at most ten per-tool
// p95 columns when it can, and the same two failure sentences as the cost
// view - "no data" is never what a failed stack says. The proxy seam is
// doubled per expression: the mock reads which quantile (or the topk) a query
// asks for and answers accordingly, so the requests of one refresh are told
// apart without a transport. The catalog comes through the widget's `catalog`
// prop, because `toolLabel` is the one fact the measured file owns and a test
// must be able to withhold it.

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
 * nothing, which is the case that must still draw the quantile lines.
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

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  setLanguage("en");
  vi.mocked(otelQueryRange).mockReset();
});

describe("otel-tool-latency", () => {
  it("draws three quantile lines plus at most ten per-tool p95 columns", async () => {
    setLanguage("en");
    // Twelve tools answer; the view holds the contract's ten, slowest first.
    const byTool = Array.from({ length: 12 }, (_, index) =>
      tool(`tool-${index}`, [[STEPS[0], String(100 + index)]]),
    );
    vi.mocked(otelQueryRange).mockImplementation(answerWith(byTool));

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    const all = seriesOf(wrapper);
    const lines = all.filter((s) => s.type === "line");
    const bars = all.filter((s) => s.type === "bar");

    expect(lines.map((s) => s.name)).toEqual(["p50", "p95", "p99"]);
    // R7.2: a gap is a gap - the lines break instead of interpolating.
    for (const line of lines) expect(line.connectNulls).toBe(false);

    expect(bars).toHaveLength(10);
    // Ranked by peak latency, so the slowest tool leads the columns.
    expect(bars[0].name).toBe("tool-11 (p95)");
  });

  it("keeps a tool's key stable and translates only its legend name", async () => {
    // A tool the producer left unnamed (or spelled `unknown`) is keyed
    // `missing-tool`; the legend reads the translated words. The translated
    // sentence is never the identity, or a language switch would rename the
    // column and restart its growth.
    setLanguage("ru");
    vi.mocked(otelQueryRange).mockImplementation(
      answerWith([tool("unknown", [[STEPS[0], "810"]]), tool("grep", [[STEPS[0], "500"]])]),
    );

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    const bars = seriesOf(wrapper).filter((s) => s.type === "bar");
    const missing = bars.find((s) => s.id === "missing-tool");
    expect(missing).toBeDefined();
    expect(missing!.name).toBe("инструмент не указан (p95)");
    // The named tool keeps its own key, so the two columns stay two columns.
    expect(bars.find((s) => s.id === "grep")!.name).toBe("grep (p95)");

    setLanguage("en");
    await nextTick();

    const after = seriesOf(wrapper).filter((s) => s.type === "bar");
    expect(after.find((s) => s.id === "missing-tool")!.name).toBe("tool not stated (p95)");
    expect(after).toHaveLength(bars.length);
  });

  it("asks no per-tool query and draws no columns when the catalog knows no tool label", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(answerWith([]));

    const wrapper = mountLatency(ref({ ...RANGE }), catalog(null));
    await settle();

    // Three quantile questions and no fourth: without a tool label there is
    // no split to ask for, and every query reads the catalog's histogram.
    const exprs = vi.mocked(otelQueryRange).mock.calls.map(([expr]) => expr);
    expect(exprs).toHaveLength(3);
    expect(exprs.some((expr) => expr.includes("topk"))).toBe(false);
    for (const expr of exprs) {
      expect(expr).toContain("histogram_quantile(");
      expect(expr).toContain("claude_code_tool_duration_milliseconds_bucket");
    }

    // The lines are all that is left, and they are the contract's three.
    const all = seriesOf(wrapper);
    expect(all.map((s) => s.type)).toEqual(["line", "line", "line"]);
    expect(all.map((s) => s.name)).toEqual(["p50", "p95", "p99"]);
  });

  it("says the empty sentence when every answer is empty and draws nothing", async () => {
    vi.mocked(otelQueryRange).mockResolvedValue(matrix());
    setLanguage("ru");

    const wrapper = mountLatency(ref({ ...RANGE }), catalog("tool_name"));
    await settle();

    expect(wrapper.find(".empty-state--empty").text()).toBe("За окно 1 ч данных нет");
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
    expect(wrapper.find("svg").exists()).toBe(false);
  });

  it("re-feeds the same instance exactly once when the range changes", async () => {
    setLanguage("en");
    vi.mocked(otelQueryRange).mockImplementation(answerWith([tool("bash", [[STEPS[0], "500"]])]));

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
