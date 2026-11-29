// Owner test for `widgets/otel-console` - the console that replaced the
// «Explore: Prometheus» card (owner's question, 2026-11-29).
//
// The five states the brief names, one `it` each, plus the two rules the panel
// documents and a reader would notice at once:
//
//   * a blank field asks nothing - no round trip to learn what the field already
//     says;
//   * a `400 {kind: "otel"}` / Prometheus `400` is a **refusal**, printed under
//     the field with the producer's own words, and it is not the same sentence
//     as any 5xx (502/504 from the proxy, a producer's own 503) - `unavailable`;
//   * an instant answer is a table, sorted largest first; a range answer is a
//     chart in the panel's ink;
//   * a range answer of **zeros** is drawn, not replaced by "no data": the
//     console shows what was asked, and `useRangeQuery`'s counter rule (a window
//     of zeros is "nothing happened") is a curated-panel rule, not a law.
//
// `otelQueryOutcome` is the one doubled function: it is the seam the widget
// reads its answer through, and doubling it keeps HTTP out of the test while
// the refusal type stays the real one.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";

vi.mock("@/shared/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/api")>()),
  otelQueryOutcome: vi.fn(),
}));

import { OtelUnavailableError, otelQueryOutcome } from "@/shared/api";
import type { OtelQueryOutcome, OtelQueryResult, PromSeries, Range } from "@/shared/api";
import { consoleExampleQuery, seriesMap } from "@/entities/otel";
import { setLanguage } from "@/shared/i18n";

import OtelConsole from "./OtelConsole.vue";
import { MODES } from "./model/props";
import { labelTextOf, valueTextOf } from "./model/rows";
import { toConsoleOption } from "./model/option";

const RANGE: Range = { start: 1_000, end: 22_600, step: 90 };
const WINDOW = "6 ч";

async function settle(): Promise<void> {
  await nextTick();
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
  await nextTick();
}

/** One point of an instant answer. */
function point(metric: Record<string, string>, value: string): PromSeries {
  return { metric, value: [RANGE.end, value] };
}

/** A vector answer. */
function vector(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "vector", result } };
}

/** A matrix answer. */
function matrix(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "matrix", result } };
}

function answered(result: OtelQueryResult): OtelQueryOutcome {
  return { kind: "answer", result };
}

function mountConsole() {
  return mount(OtelConsole, {
    props: { range: ref({ ...RANGE }), windowLabel: WINDOW, size: { width: 480, height: 220 } },
  });
}

/** The example's own answer: two agents, one bigger than the other. */
function exampleAnswer(): OtelQueryResult {
  return vector(point({ agent: "build" }, "124504414"), point({ agent: "conductor" }, "405818991"));
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
  vi.mocked(otelQueryOutcome).mockResolvedValue(answered(exampleAnswer()));
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.mocked(otelQueryOutcome).mockReset();
});

describe("OtelConsole: one input, one run, one result", () => {
  it("opens with the catalogue's example, already answered", async () => {
    const wrapper = mountConsole();
    await settle();

    // The prefill comes from the catalogue, never from a literal (R6.4), and it
    // is asked once on mount: the panel demonstrates itself instead of showing
    // an empty box under a prefilled field.
    expect(wrapper.find("input").element.value).toBe(consoleExampleQuery(seriesMap));
    expect(vi.mocked(otelQueryOutcome)).toHaveBeenCalledTimes(1);
    const [expr, range] = vi.mocked(otelQueryOutcome).mock.calls[0]!;
    expect(expr).toBe(consoleExampleQuery(seriesMap));
    // Instant mode sends no window at all: the two endpoints of the proxy are
    // chosen by the mode, not by the presence of a parameter.
    expect(range).toBeUndefined();

    // The answer is a table, largest first, with the label set spelled out.
    const rows = wrapper.findAll("[data-console-table] tbody tr");
    expect(rows.map((row) => row.text())).toEqual([
      'agent="conductor"405\xa0818\xa0991',
      'agent="build"124\xa0504\xa0414',
    ]);
    expect(wrapper.find("[data-console-caption]").text()).toContain("рядов: 2");
  });

  it("negative: a blank field asks nothing", async () => {
    const wrapper = mountConsole();
    await settle();
    expect(vi.mocked(otelQueryOutcome)).toHaveBeenCalledTimes(1);

    await wrapper.find("input").setValue("   ");
    await wrapper.find("form").trigger("submit");
    await settle();

    // Whitespace is not a query: the stack would answer the proxy's
    // `query must not be empty` in a round trip for nothing.
    expect(vi.mocked(otelQueryOutcome)).toHaveBeenCalledTimes(1);
  });

  it("busy: the button says so and refuses a second press while an answer is in flight", async () => {
    let release: (outcome: OtelQueryOutcome) => void = () => {};
    vi.mocked(otelQueryOutcome).mockImplementation(
      () => new Promise<OtelQueryOutcome>((resolve) => {
        release = resolve;
      }),
    );

    const wrapper = mountConsole();
    await settle();

    const button = wrapper.find("[data-console-run]");
    expect(button.attributes("disabled")).toBeDefined();
    expect(button.text()).toBe("Выполняю…");
    // Nothing has answered yet, so the result region carries the loading block
    // and not a fabricated empty table.
    expect(wrapper.find(".empty-state--loading").exists()).toBe(true);

    release(answered(exampleAnswer()));
    await settle();

    expect(wrapper.find("[data-console-run]").attributes("disabled")).toBeUndefined();
    expect(wrapper.find("[data-console-run]").text()).toBe("Выполнить");
    expect(wrapper.find("[data-console-table]").exists()).toBe(true);
  });

  it("prints a 400 refusal in the shared error box, with the producer's own words", async () => {
    vi.mocked(otelQueryOutcome).mockResolvedValue({
      kind: "refused",
      refusal: { status: 400, message: "parse error at char 5: unexpected end of input" },
    });

    const wrapper = mountConsole();
    await settle();

    const refusal = wrapper.find("[data-console-refusal]");
    expect(refusal.exists()).toBe(true);
    // The shared error state for the proxy's `400 {kind: "otel"}` and for
    // Prometheus's own refusal: what happened, then where.
    expect(refusal.classes()).toContain("empty-state--unavailable");
    expect(refusal.text()).toContain("запрос отклонён");
    expect(refusal.text()).toContain("parse error at char 5");
    // A refusal is not a table and not an "empty answer" - its dot is the
    // failure's, not the neutral one.
    expect(wrapper.find("[data-console-table]").exists()).toBe(false);
    expect(wrapper.find(".empty-state--empty").exists()).toBe(false);
  });

  it("negative: 502 is «unavailable», never a refusal", async () => {
    vi.mocked(otelQueryOutcome).mockRejectedValue(
      new OtelUnavailableError("/api/otel/query answered 502", 502),
    );

    const wrapper = mountConsole();
    await settle();

    const text = wrapper.text();
    expect(text).toContain("метрики недоступны");
    expect(text).not.toContain("запрос отклонён");
    expect(wrapper.find("[data-console-refusal]").exists()).toBe(false);
    expect(wrapper.find(".empty-state--unavailable").exists()).toBe(true);
  });

  it("negative: a producer's 503 is the same unavailable notice, not a refusal", async () => {
    // The proxy forwards the upstream's status verbatim, so a Prometheus 503
    // reaches this panel through the same `OtelUnavailableError` - and the
    // sentence has to stay the stack's. Regression: it once printed «запрос
    // отклонён», blaming an expression nothing was wrong with.
    vi.mocked(otelQueryOutcome).mockRejectedValue(
      new OtelUnavailableError("/api/otel/query answered 503: upstream is restarting", 503),
    );

    const wrapper = mountConsole();
    await settle();

    expect(wrapper.text()).toContain("метрики недоступны");
    expect(wrapper.text()).not.toContain("запрос отклонён");
    expect(wrapper.find("[data-console-refusal]").exists()).toBe(false);
    expect(wrapper.find(".empty-state--unavailable").exists()).toBe(true);
  });

  it("draws a chart for a range answer, under a caption that names the window", async () => {
    const wrapper = mountConsole();
    await settle();

    vi.mocked(otelQueryOutcome).mockResolvedValue(
      answered(
        matrix(
          { metric: { agent: "build" }, values: [[RANGE.start, "1"], [RANGE.end, "2"]] },
          { metric: { agent: "conductor" }, values: [[RANGE.start, "3"], [RANGE.end, "4"]] },
        ),
      ),
    );

    await wrapper.find('[data-mode="range"]').trigger("click");
    await settle();

    // The switch is a re-ask of the same expression, with the window this time.
    const [expr, range] = vi.mocked(otelQueryOutcome).mock.calls[1]!;
    expect(expr).toBe(consoleExampleQuery(seriesMap));
    expect(range).toEqual({ start: RANGE.start, end: RANGE.end, step: RANGE.step });

    expect(wrapper.find("[data-console-chart]").exists()).toBe(true);
    expect(wrapper.find("[data-console-table]").exists()).toBe(false);
    expect(
      (wrapper.vm as unknown as { getInstance: () => unknown }).getInstance(),
    ).not.toBeNull();
    expect(wrapper.find("[data-console-caption]").text()).toBe(
      "за окно 6 ч · шаг 90 с · рядов: 2",
    );
  });

  it("negative: a range answer of zeros is drawn - the console shows what was asked", async () => {
    const zeros = matrix({
      metric: { agent: "build" },
      values: [[RANGE.start, "0"], [RANGE.end, "0"]],
    });
    vi.mocked(otelQueryOutcome).mockResolvedValue(answered(zeros));

    const wrapper = mountConsole();
    await settle();
    await wrapper.find('[data-mode="range"]').trigger("click");
    await settle();

    // `useRangeQuery` would call this "empty" for a curated counter panel. A
    // console answer of zeros is an answer.
    expect(wrapper.find("[data-console-chart]").exists()).toBe(true);
    expect(wrapper.find(".empty-state").exists()).toBe(false);
    expect(toConsoleOption(zeros.data!.result)).not.toBeNull();
  });

  it("negative: an older answer never overwrites the newer question's answer", async () => {
    // Measured 2026-11-29 on the running page: the mount run (instant) landed
    // *after* the range switch had drawn its chart, and `shown` read "empty"
    // over a chart of eight series that had already arrived.
    const pending: Array<(outcome: OtelQueryOutcome) => void> = [];
    vi.mocked(otelQueryOutcome).mockImplementation(
      () => new Promise<OtelQueryOutcome>((resolve) => {
        pending.push(resolve);
      }),
    );

    const wrapper = mountConsole();
    await settle();
    await wrapper.find('[data-mode="range"]').trigger("click");
    await settle();
    expect(pending).toHaveLength(2);

    // The range answer first, the instant one second - the losing order.
    pending[1]!(
      answered(
        matrix({ metric: { agent: "build" }, values: [[RANGE.start, "1"], [RANGE.end, "2"]] }),
      ),
    );
    await settle();
    pending[0]!(answered(exampleAnswer()));
    await settle();

    expect(wrapper.find("[data-console-chart]").exists()).toBe(true);
    expect(wrapper.find(".empty-state").exists()).toBe(false);
  });

  it("an empty answer names the moment or the window, never a zero", async () => {
    vi.mocked(otelQueryOutcome).mockResolvedValue(answered(vector()));

    const wrapper = mountConsole();
    await settle();

    expect(wrapper.find(".empty-state--empty").text()).toBe(
      "запрос ничего не выбрал в это мгновение",
    );
    expect(wrapper.find("[data-console-table]").exists()).toBe(false);
  });
});

describe("OtelConsole: the model behind the table and the chart", () => {
  it("spells a label set completely, `__name__` first", () => {
    expect(labelTextOf({ job: "prometheus", __name__: "up" })).toBe('__name__="up", job="prometheus"');
    expect(labelTextOf({})).toBe("");
  });

  it("never rounds a small non-zero value into zero", () => {
    expect(valueTextOf("0.0000000341")).toBe("3.41e-8");
    expect(valueTextOf("0.0034")).toBe("0,0034");
    expect(valueTextOf("10679861")).toBe("10\xa0679\xa0861");
    // The stack's own spellings of "not a number" are answers, not absences.
    expect(valueTextOf("NaN")).toBe("NaN");
    expect(valueTextOf("+Inf")).toBe("+Inf");
  });

  it("draws one line per series, in the ramp order, with no smoothing", () => {
    const option = toConsoleOption(
      [
        { metric: { agent: "a" }, values: [[1_000, "1"], [1_090, "2"]] },
        { metric: { agent: "b" }, values: [[1_090, "3"]] },
      ],
      false,
      "ряд",
    );
    expect(option).not.toBeNull();
    const series = option!.series as Array<{ name: string; smooth: boolean; data: unknown[] }>;
    // One shared label names every series, so the legend prints its value: eight
    // `agent="…"` pairs page the legend six times on a phone.
    expect(series.map((item) => item.name)).toEqual(["a", "b"]);
    expect(series.every((item) => item.smooth === false)).toBe(true);
    // A series that starts later starts with a hole, not with a line back to
    // the beginning of the window.
    expect(series[1]!.data).toEqual([null, 3]);
  });

  it("keeps the full label set when a value alone would not identify the series", () => {
    const option = toConsoleOption([
      { metric: { agent: "a", model: "m1" }, values: [[1_000, "1"]] },
      { metric: { agent: "b", model: "m2" }, values: [[1_000, "2"]] },
    ]);
    const names = (option!.series as Array<{ name: string }>).map((item) => item.name);
    expect(names).toEqual(['agent="a", model="m1"', 'agent="b", model="m2"']);
  });

  it("does not shorten a mixed set either: one series with two labels keeps every name long", () => {
    const option = toConsoleOption([
      { metric: { agent: "a" }, values: [[1_000, "1"]] },
      { metric: { agent: "b", model: "m2" }, values: [[1_000, "2"]] },
    ]);
    const names = (option!.series as Array<{ name: string }>).map((item) => item.name);
    expect(names).toEqual(['agent="a"', 'agent="b", model="m2"']);
  });

  it("has no chart at all when nothing can be drawn", () => {
    expect(toConsoleOption([])).toBeNull();
    expect(toConsoleOption([{ metric: {}, values: [] }])).toBeNull();
    expect(toConsoleOption([{ metric: {}, values: [[1_000, "NaN"]] }])).toBeNull();
  });

  it("offers exactly the two questions", () => {
    expect([...MODES]).toEqual(["instant", "range"]);
  });
});
