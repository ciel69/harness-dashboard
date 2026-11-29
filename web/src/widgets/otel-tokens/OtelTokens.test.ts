// Owner test for `widgets/otel-tokens` - the panel that replaced the Grafana
// token card.
//
// What it has to prove, beyond "it renders":
//
//   * the counters are the stack's own (`claude_code_token_usage_tokens_total`,
//     `sum by (type)`), read through the catalogue, and the panel is **not** a
//     window view: the same query goes out whatever the period says;
//   * the rows are exact counts with a share of the total, largest first, and a
//     type the stack counted as `0` is still a row - it is a measurement;
//   * a series with no readable point is not a row, and an answer with no row is
//     the empty sentence, not a table of zeros;
//   * 502 is «метрики недоступны».

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import { nextTick, ref } from "vue";

vi.mock("@/shared/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/api")>()),
  otelQuery: vi.fn(),
}));

import { OtelUnavailableError, otelQuery } from "@/shared/api";
import type { OtelQueryResult, PromSeries, Range } from "@/shared/api";
import { seriesMap, tokensByTypeQuery } from "@/entities/otel";
import { setLanguage } from "@/shared/i18n";

import OtelTokens from "./OtelTokens.vue";
import { tokenRowsOf } from "./model/rows";

const RANGE: Range = { start: 1_000, end: 22_600, step: 90 };

async function settle(): Promise<void> {
  await nextTick();
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
  await nextTick();
}

function point(metric: Record<string, string>, value: string): PromSeries {
  return { metric, value: [RANGE.end, value] };
}

function vector(...result: PromSeries[]): OtelQueryResult {
  return { status: "success", data: { resultType: "vector", result } };
}

/** The live stack's own shape, measured 2026-11-29. */
function liveAnswer(): OtelQueryResult {
  return vector(
    point({ type: "cacheRead" }, "705288842"),
    point({ type: "input" }, "10679861"),
    point({ type: "reasoning" }, "1348238"),
    point({ type: "output" }, "955264"),
    point({ type: "cacheCreation" }, "0"),
  );
}

const mounted: VueWrapper[] = [];

function mountTokens(): VueWrapper {
  const wrapper = mount(OtelTokens, { props: { range: ref({ ...RANGE }) } });
  mounted.push(wrapper);
  return wrapper;
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
  vi.mocked(otelQuery).mockResolvedValue(liveAnswer());
});

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  document.body.innerHTML = "";
  vi.mocked(otelQuery).mockReset();
});

describe("OtelTokens: the token dashboard, in the page", () => {
  it("asks the catalogue's counter by type and prints one row per type, largest first", async () => {
    const wrapper = mountTokens();
    await settle();

    expect(vi.mocked(otelQuery)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(otelQuery).mock.calls[0]![0]).toBe(tokensByTypeQuery(seriesMap));
    // The counter is a running total: no `increase`, no window.
    expect(vi.mocked(otelQuery).mock.calls[0]![0]).not.toContain("increase");

    const rows = wrapper.findAll("tbody tr");
    expect(rows.map((row) => row.findAll("td")[0]!.text())).toEqual([
      "cacheRead",
      "input",
      "reasoning",
      "output",
      "cacheCreation",
    ]);
    // The exact count, grouped, and no trailing zeros in the share.
    expect(rows[0]!.findAll("td")[1]!.text()).toBe("705\xa0288\xa0842");
    expect(rows[1]!.findAll("td")[1]!.text()).toBe("10\xa0679\xa0861");
    expect(rows[0]!.find("[data-token-share]").text()).toBe("98,2\xa0%");
    // A measured zero is a row: `cacheCreation` really is zero here, and hiding
    // it would hide the fact that the counter carries the type at all.
    expect(rows[4]!.findAll("td")[1]!.text()).toBe("0");
  });

  it("negative: the window is not part of the question", async () => {
    const range = ref<Range>({ ...RANGE });
    const wrapper = mount(OtelTokens, { props: { range } });
    mounted.push(wrapper);
    await settle();
    expect(vi.mocked(otelQuery)).toHaveBeenCalledTimes(1);

    range.value = { start: 0, end: 86_400, step: 360 };
    await settle();

    // Re-asked (a period click is a refresh), with the same expression: the
    // counter answers the same question at any window, and the caption says so.
    expect(vi.mocked(otelQuery)).toHaveBeenCalledTimes(2);
    expect(vi.mocked(otelQuery).mock.calls[1]![0]).toBe(tokensByTypeQuery(seriesMap));
    expect(wrapper.find("[data-tokens-caption]").text()).toContain("окно к нему не применяется");
  });

  it("negative: an answer with no row is the empty sentence, never a table of zeros", async () => {
    vi.mocked(otelQuery).mockResolvedValue(vector());

    const wrapper = mountTokens();
    await settle();

    expect(wrapper.find(".empty-state--empty").text()).toBe("стек не насчитал ни одного токена");
    expect(wrapper.find("table").exists()).toBe(false);
  });

  it("says «метрики недоступны» on 502, distinct from empty", async () => {
    vi.mocked(otelQuery).mockRejectedValue(new OtelUnavailableError("/api/otel/query answered 502", 502));

    const wrapper = mountTokens();
    await settle();

    expect(wrapper.text()).toContain("метрики недоступны");
    expect(wrapper.find(".empty-state--empty").exists()).toBe(false);
  });
});

describe("OtelTokens: the rows behind the table", () => {
  it("keeps a measured zero and drops a series with no point", () => {
    const rows = tokenRowsOf(
      [point({ type: "input" }, "4"), { metric: { type: "output" } }, { metric: {}, value: [0, "0"] }],
      "(без типа)",
    );
    expect(rows.map((row) => [row.label, row.tokens])).toEqual([
      ["input", 4],
      ["(без типа)", 0],
    ]);
    // Four of four and none of four: the share is of the sum, not of the max.
    expect(rows[0]!.share).toBe(1);
  });

  it("has no share at all when the stack counted nothing", () => {
    const rows = tokenRowsOf([point({ type: "input" }, "0")], "(без типа)");
    expect(rows).toHaveLength(1);
    expect(rows[0]!.share).toBeNull();
  });
});
