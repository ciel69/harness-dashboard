// Owner test for `widgets/otel-ttft` (frontend-vue task 14, R8.4, R7.1, R7.3).
//
// Acceptance criteria:
//   - with `absent-by-design` (the measured catalog's state), shows one short
//     sentence - «Провайдер не отдаёт TTFT» - and calls `otelQueryRange` ZERO
//     times. The catalog's `note` (repository paths, predicate fields) is data
//     for the next person who edits the collector and never reaches the panel
//     (`docs/frontend.md`, R12.1) - the negative below asserts it stays out;
//   - with a synthetic `present` entry in the catalog, calls `otelQueryRange`
//     with the strings produced by `ttftQuery`;
//   - an empty answer when `present` names the window; a 502 shows
//     «метрики недоступны»;
//   - changing `range` when `present` keeps the same ECharts instance.
//
// The measured-artifact branch (ttft-measured R4, R5) has its own `describe`
// below with this spec's numbering: the artifact is replaced through the same
// module seam the panel imports, and the mutable carrier lets one `vi.mock`
// (hoisted, one factory per file) serve every fixture.

// The caption test pins the zone: `localDateTime` prints the browser's own
// time, and Europe/Moscow turns 12:55Z into 15:55 and 29.11 into a date.
process.env.TZ = "Europe/Moscow";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { nextTick, ref } from "vue";

import {
  seriesMap,
  ttftQuery,
  type SeriesMap,
  type TtftMeasuredRow,
} from "@/entities/otel";
import { OtelUnavailableError, type OtelQueryResult, type Range } from "@/shared/api";
import * as api from "@/shared/api";
import { setLanguage } from "@/shared/i18n";

import OtelTtft, { TTFT_QUANTILES, toTtftOption } from "./OtelTtft.vue";

/**
 * The mutable carrier. The `vi.mock` factory is hoisted and runs once per
 * file, so it captures this object - tests mutate its FIELDS and `beforeEach`
 * resets them; the carrier itself is never reassigned (the factory would keep
 * the old reference and the new fixture would never reach the module).
 */
const artifact = vi.hoisted(() => ({
  current: {
    measuredAt: "2026-11-29T12:55:00Z",
    sample: { kind: "newest-assistant-messages", limit: 400, kept: 400 },
    runtimes: [] as unknown[],
  },
}));

vi.mock("@/entities/otel/model/ttft-measured", async (importOriginal) => ({
  // The real `ttftRows` survives: the mock replaces the data, not the model.
  ...(await importOriginal<Record<string, unknown>>()),
  ttftMeasured: artifact.current,
}));

/** One measured row; overrides carry the second sort and the edge cases. */
function measuredRow(overrides: Partial<TtftMeasuredRow> = {}): TtftMeasuredRow {
  return {
    runtime: "opencode",
    provenance: "measured",
    mechanism: "firstToken-created",
    source: "store:opencode.db/session_message",
    n: 399,
    p50: 1557,
    p90: 2273,
    ...overrides,
  };
}

const RANGE_A: Range = { start: 1000, end: 4600, step: 60 };
const RANGE_B: Range = { start: 1000, end: 8200, step: 120 };

/** The window's own name, handed down by the page that owns the control. */
const WINDOW = "1 ч";

const SYNTHETIC_PRESENT_CATALOG: SeriesMap = {
  ...seriesMap,
  series: {
    ...seriesMap.series,
    ttft: {
      name: "synthetic_ttft_milliseconds",
      type: "histogram",
      labels: ["le"],
      runtimeLabel: null,
      state: "present",
    },
  },
};

async function settle(): Promise<void> {
  await nextTick();
  await Promise.resolve();
  await Promise.resolve();
  await nextTick();
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
  // Back to the empty artifact: a test that wants rows fills them in.
  artifact.current.measuredAt = "2026-11-29T12:55:00Z";
  artifact.current.sample.kind = "newest-assistant-messages";
  artifact.current.sample.limit = 400;
  artifact.current.sample.kept = 400;
  artifact.current.runtimes = [];
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

describe("OtelTtft: «TTFT» view (R8.4)", () => {
  it("negative: with absent-by-design, otelQueryRange is never called and the panel says one short sentence", async () => {
    // Rewritten, not deleted (R6.3): after task 1 the real artifact carries an
    // `opencode` row, so the absent branch is exercised on an empty artifact.
    // With `showMeasured = isAbsent && rows.length > 0`, this is the same
    // branch the panel had before, and its sentence must stay.
    artifact.current.runtimes = [];

    const spy = vi.spyOn(api, "otelQueryRange");

    const range = ref<Range>({ ...RANGE_A });
    const wrapper = mount(OtelTtft, {
      props: { range, windowLabel: WINDOW },
    });
    await settle();

    // Even changing range must not trigger any request when absent-by-design.
    range.value = { ...RANGE_B };
    await settle();

    expect(spy).not.toHaveBeenCalled();

    const text = wrapper.text();
    expect(text).toContain("Провайдер не отдаёт TTFT");
    // The catalog's `note` is a measurement record, not interface text: it names
    // `ops/otel/predicates.json` and `llm_span.carries.ttft_ms`, and the panel
    // must carry neither (R12.1). This is the deliberate reversal of the old
    // assertion, which required the note on screen.
    expect(text).not.toContain(seriesMap.series.ttft.note!);
    expect(text).not.toContain("ops/otel");
    expect(text).not.toContain("predicates");
    expect(wrapper.find("svg").exists()).toBe(false);
  });

  it("calls otelQueryRange with ttftQuery quantiles for a synthetic present catalog entry", async () => {
    const answer: OtelQueryResult = {
      status: "success",
      data: {
        resultType: "matrix",
        result: [
          {
            metric: {},
            values: [
              [1000, "120"],
              [1060, "145"],
            ],
          },
        ],
      },
    };
    const spy = vi.spyOn(api, "otelQueryRange").mockResolvedValue(answer);

    const range = ref<Range>({ ...RANGE_A });
    const wrapper = mount(OtelTtft, {
      props: {
        range,
        windowLabel: WINDOW,
        catalog: SYNTHETIC_PRESENT_CATALOG,
        size: { width: 480, height: 220 },
      },
    });
    await settle();

    const expectedQueries = TTFT_QUANTILES.map(({ q }) => ttftQuery(SYNTHETIC_PRESENT_CATALOG, q));
    expect(spy).toHaveBeenCalledTimes(TTFT_QUANTILES.length);
    for (const expr of expectedQueries) {
      expect(expr).not.toBeNull();
      expect(spy).toHaveBeenCalledWith(expr!, RANGE_A);
    }

    const instance = (wrapper.vm as InstanceType<typeof OtelTtft>).getInstance();
    expect(instance).not.toBeNull();
    const setOptionSpy = vi.spyOn(instance!, "setOption");

    range.value = { ...RANGE_B };
    await settle();

    expect((wrapper.vm as InstanceType<typeof OtelTtft>).getInstance()).toBe(instance);
    expect(setOptionSpy).toHaveBeenCalledTimes(1);
  });

  it("renders unavailable text on 502 when present", async () => {
    vi.spyOn(api, "otelQueryRange").mockRejectedValue(
      new OtelUnavailableError("/api/otel/query_range answered 502", 502),
    );

    const wrapper = mount(OtelTtft, {
      props: {
        range: ref({ ...RANGE_A }),
        windowLabel: WINDOW,
        catalog: SYNTHETIC_PRESENT_CATALOG,
      },
    });
    await settle();

    expect(wrapper.text().toLowerCase()).toContain("метрики недоступны");
  });
});

describe("OtelTtft: measured TTFT (R4.1-R4.5, R5.1-R5.2)", () => {
  it("prints one row per runtime with p50/p90/n from the artifact (R4.1)", async () => {
    artifact.current.runtimes = [measuredRow()];

    const wrapper = mount(OtelTtft, {
      props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW },
    });
    await settle();

    expect(wrapper.find("[data-ttft-measured]").exists()).toBe(true);
    const rows = wrapper.findAll("[data-ttft-row]");
    expect(rows).toHaveLength(1);
    expect(rows[0].attributes("data-ttft-runtime")).toBe("opencode");
    expect(rows[0].attributes("data-ttft-provenance")).toBe("measured");
    expect(rows[0].text()).toContain("p50 1\u00a0557 мс");
    expect(rows[0].text()).toContain("p90 2\u00a0273 мс");
    expect(rows[0].text()).toContain("399 сообщений");
  });

  it("keeps the provenance word in the line once and the mechanism in its title (R4.2)", async () => {
    artifact.current.runtimes = [measuredRow()];

    const wrapper = mount(OtelTtft, {
      props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW },
    });
    await settle();

    const row = wrapper.find("[data-ttft-row]");
    expect(row.text().split("измерено")).toHaveLength(2); // exactly one occurrence
    expect(row.text()).not.toContain("firstToken-created");
    expect(row.attributes("title")).toContain("firstToken-created");
    expect(row.attributes("title")).toContain("наблюдение клиента");
  });

  it("prints two sorts as two rows, the higher p50 first, and no total (R4.3)", async () => {
    artifact.current.runtimes = [
      measuredRow(),
      measuredRow({
        runtime: "claude-code",
        provenance: "estimated",
        mechanism: "api-request->assistant",
        source: "docs:otel-stack",
        n: 12,
        p50: 900,
        p90: 1200,
      }),
    ];

    const wrapper = mount(OtelTtft, {
      props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW },
    });
    await settle();

    const rows = wrapper.findAll("[data-ttft-row]");
    expect(rows).toHaveLength(2);
    expect(rows[0].attributes("data-ttft-runtime")).toBe("opencode");
    expect(rows[0].text()).toContain("измерено");
    expect(rows[1].attributes("data-ttft-runtime")).toBe("claude-code");
    expect(rows[1].text()).toContain("оценка");
    // No aggregate: the panel adds no third row and no total line.
    expect(wrapper.findAll("[data-ttft-row]")).toHaveLength(2);
  });

  it("orders equal p50 rows by runtime (tie-break)", async () => {
    artifact.current.runtimes = [
      measuredRow({ runtime: "zeta", p50: 1500, n: 1 }),
      measuredRow({ runtime: "alpha", p50: 1500, n: 1 }),
    ];

    const wrapper = mount(OtelTtft, {
      props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW },
    });
    await settle();

    const runtimes = wrapper
      .findAll("[data-ttft-row]")
      .map((row) => row.attributes("data-ttft-runtime"));
    expect(runtimes).toEqual(["alpha", "zeta"]);
  });

  it("keeps the catalog ahead of the artifact: an announced series shows the chart (R4.4)", async () => {
    artifact.current.runtimes = [measuredRow()];
    vi.spyOn(api, "otelQueryRange").mockResolvedValue({
      status: "success",
      data: {
        resultType: "matrix",
        result: [{ metric: {}, values: [[1000, "120"], [1060, "145"]] }],
      },
    } satisfies OtelQueryResult);

    const wrapper = mount(OtelTtft, {
      props: {
        range: ref({ ...RANGE_A }),
        windowLabel: WINDOW,
        catalog: SYNTHETIC_PRESENT_CATALOG,
        size: { width: 480, height: 220 },
      },
    });
    await settle();

    expect(wrapper.find("[data-ttft-measured]").exists()).toBe(false);
    expect((wrapper.vm as InstanceType<typeof OtelTtft>).getInstance()).not.toBeNull();
  });

  it("leaves the absent sentence when the artifact is empty or has no runtimes array (R4.5)", async () => {
    for (const empty of [[], null]) {
      artifact.current.runtimes = empty as unknown[];

      const wrapper = mount(OtelTtft, {
        props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW },
      });
      await settle();

      expect(wrapper.find("[data-ttft-measured]").exists()).toBe(false);
      expect(wrapper.text()).toContain("Провайдер не отдаёт TTFT");
      wrapper.unmount();
    }
  });

  it("names the probe instant and the sample, and a period change refetches nothing (R5.1)", async () => {
    artifact.current.runtimes = [measuredRow()];
    artifact.current.measuredAt = "2026-11-29T12:55:00Z";
    artifact.current.sample.kept = 400;
    const spy = vi.spyOn(api, "otelQueryRange");

    const range = ref<Range>({ ...RANGE_A });
    const wrapper = mount(OtelTtft, {
      props: { range, windowLabel: WINDOW },
    });
    await settle();

    const caption = wrapper.find("[data-ttft-caption]").text();
    expect(caption).toContain("29.11 15:55"); // date AND time, not "15:55"
    expect(caption).toContain("выборка: 400 новейших сообщений");
    expect(caption).toContain("окно страницы не применяется");

    range.value = { ...RANGE_B };
    await settle();
    expect(spy).not.toHaveBeenCalled();
  });

  it("names the catalog runtimes with no row in one sentence, without numbers or sorts (R5.2)", async () => {
    artifact.current.runtimes = [measuredRow()];

    const wrapper = mount(OtelTtft, {
      props: { range: ref({ ...RANGE_A }), windowLabel: WINDOW },
    });
    await settle();

    const notMeasured = wrapper.find("[data-ttft-not-measured]");
    expect(notMeasured.exists()).toBe(true);
    const text = notMeasured.text();
    for (const runtime of ["claude-code", "codex", "kiro-cli", "kiro-ide", "hermes"]) {
      expect(text).toContain(runtime);
    }
    expect(text).not.toContain("opencode");
    expect(text).not.toMatch(/\d/);
    expect(text).not.toContain("измерено");
    expect(text).not.toContain("оценка");
  });
});

describe("the latency axis", () => {
  it("prints the y axis through the shared formatter, grouped with U+00A0", () => {
    const option = toTtftOption(
      [{ metric: { quantile: "p50" }, values: [[0, "1557"]] }] as unknown as Parameters<typeof toTtftOption>[0],
    );
    const axis = (option as unknown as { yAxis: { axisLabel: { formatter: (value: number) => string } } }).yAxis;
    expect(axis.axisLabel.formatter(1557)).toBe("1\u00a0557");
    expect(axis.axisLabel.formatter(Number.NaN)).toBe("\u2014");
  });
});
