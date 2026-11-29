// Owner test for item 5's `useRangeQuery`: four states, a 30 s timer, a pause.
//
// The states are the item's acceptance, one case each:
//
//   ok           a 2xx answer with series that carry a non-zero point;
//   empty        a **successful** answer with nothing to draw - an empty
//                `result`, or a matrix whose every point is zero - and NOT `ok`
//                with zeros, which is the mistake the item names;
//   unavailable  a 502/504/network error and a `status: "error"` body - and
//                NOT `empty`, which would read as "you spent nothing";
//   loading      before the first answer.
//
// The timer: a tick every `intervalMs` (default 30000), no timer while
// `document.visibilityState !== 'visible'` (a hidden tab really stops: the
// assertion is on the pending timers, not on a flag), and `refresh()` runs on
// demand.
//
// The clock is Vitest's fake timers and the visibility is jsdom's
// `document.visibilityState`, replaced per test; the query function is a spy,
// so "how many requests were made" is counted rather than inferred.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { nextTick, ref } from "vue";

import { OtelUnavailableError, otelQueryRange } from "@/shared/api";
import type { OtelQueryResult, Range } from "@/shared/api";

import { classifyAnswer, isRangeEmpty, useRangeQuery } from "./useRangeQuery";

/** A successful answer carrying `n` series. */
function series(n: number): OtelQueryResult {
  return {
    status: "success",
    data: {
      resultType: "matrix",
      result: Array.from({ length: n }, (_, index) => ({
        metric: { index: String(index) },
        values: [[1, "2"] as [number, string]],
      })),
    },
  };
}

/** The empty answer, as Prometheus spells it. */
const EMPTY: OtelQueryResult = { status: "success", data: { resultType: "matrix", result: [] } };

const RANGE: Range = { start: 0, end: 3600, step: 15 };

/** Replaces `document.visibilityState` for one test. */
function setVisibility(state: "visible" | "hidden"): void {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  setVisibility("visible");
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

/** Lets a resolved promise chain settle inside fake timers. */
async function settle(): Promise<void> {
  await nextTick();
  await Promise.resolve();
  await Promise.resolve();
}

describe("useRangeQuery: the four states", () => {
  it("answers ok for a 2xx with series", async () => {
    const run = vi.fn(async () => series(2));
    const range = ref<Range>({ ...RANGE });
    const query = useRangeQuery(run, { range, immediate: false });

    await query.refresh();

    expect(query.state.value).toBe("ok");
    expect(query.data.value).toHaveLength(2);
    expect(query.error.value).toBeNull();
    expect(run).toHaveBeenCalledWith(range.value);
  });

  it("answers empty - not ok with zeros - for a successful empty result", async () => {
    const query = useRangeQuery(async () => EMPTY, { range: ref({ ...RANGE }), immediate: false });

    await query.refresh();

    expect(query.state.value).toBe("empty");
    // The distinction the item demands: no fabricated series, and the state is
    // not `ok`.
    expect(query.state.value).not.toBe("ok");
    expect(query.data.value).toEqual([]);
    expect(query.error.value).toBeNull();
  });

  it("answers unavailable - not empty - for a 502 from the client", async () => {
    const query = useRangeQuery(
      async () => {
        throw new OtelUnavailableError("/api/otel/query_range answered 502", 502);
      },
      { range: ref({ ...RANGE }), immediate: false },
    );

    await query.refresh();

    expect(query.state.value).toBe("unavailable");
    expect(query.state.value).not.toBe("empty");
    expect(query.error.value).toContain("502");
    expect(query.data.value).toBeNull();
  });

  it("answers unavailable for a network failure with no status", async () => {
    const query = useRangeQuery(
      async () => {
        throw new OtelUnavailableError("cannot reach /api/otel/query_range: network down", 0);
      },
      { range: ref({ ...RANGE }), immediate: false },
    );

    await query.refresh();

    expect(query.state.value).toBe("unavailable");
    expect(query.state.value).not.toBe("empty");
  });

  it("answers unavailable for a status:error body, keeping its message", async () => {
    const query = useRangeQuery(
      async () => ({ status: "error", error: "parse error at char 4" }),
      { range: ref({ ...RANGE }), immediate: false },
    );

    await query.refresh();

    expect(query.state.value).toBe("unavailable");
    expect(query.error.value).toBe("parse error at char 4");
  });

  it("is loading before the first answer and keeps the last one during a refresh", async () => {
    let resolve!: (value: OtelQueryResult) => void;
    const run = vi.fn(() => new Promise<OtelQueryResult>((r) => { resolve = r; }));
    const query = useRangeQuery(run, { range: ref({ ...RANGE }), immediate: false });

    expect(query.state.value).toBe("loading");

    const pending = query.refresh();
    expect(query.state.value).toBe("loading");

    resolve(series(1));
    await pending;
    expect(query.state.value).toBe("ok");

    // A refresh in flight must not blank the chart, and must not queue a
    // second request either.
    void query.refresh();
    expect(query.state.value).toBe("ok");
    expect(query.data.value).toHaveLength(1);
    expect(run).toHaveBeenCalledTimes(2);

    resolve(series(1));
    await settle();
  });

  it("drops a refresh while one is in flight instead of overlapping it", async () => {
    let resolve!: (value: OtelQueryResult) => void;
    const run = vi.fn(() => new Promise<OtelQueryResult>((r) => { resolve = r; }));
    const query = useRangeQuery(run, { range: ref({ ...RANGE }), immediate: false });

    const first = query.refresh();
    const second = query.refresh();

    expect(run).toHaveBeenCalledTimes(1);

    resolve(series(1));
    await first;
    await second;
  });
});

describe("useRangeQuery: the timer", () => {
  it("runs every intervalMs (30000) while the tab is visible", async () => {
    vi.useFakeTimers();
    const run = vi.fn(async () => series(1));
    const query = useRangeQuery(run, { range: ref({ ...RANGE }) });

    // `start()` asks at once.
    await settle();
    expect(run).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(30000);
    expect(run).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(60000);
    expect(run).toHaveBeenCalledTimes(4);

    expect(query.state.value).toBe("ok");
  });

  it("arms no timer at all while the tab is hidden, and resumes when shown", async () => {
    vi.useFakeTimers();
    setVisibility("hidden");

    const run = vi.fn(async () => series(1));
    useRangeQuery(run, { range: ref({ ...RANGE }) });

    await vi.advanceTimersByTimeAsync(90000);
    // The negative the item names: a hidden tab makes no request, and this is
    // the timer being cleared rather than its callback deciding not to run.
    expect(run).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);

    setVisibility("visible");
    await vi.advanceTimersByTimeAsync(0);
    expect(run).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(30000);
    expect(run).toHaveBeenCalledTimes(2);
  });

  it("stops the timer when the tab goes hidden and starts it again on return", async () => {
    vi.useFakeTimers();
    const run = vi.fn(async () => series(1));
    useRangeQuery(run, { range: ref({ ...RANGE }) });

    await vi.advanceTimersByTimeAsync(0);
    expect(run).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(1);

    setVisibility("hidden");
    // The pending tick is cleared, not left to fire into a hidden tab.
    expect(vi.getTimerCount()).toBe(0);
    await vi.advanceTimersByTimeAsync(120000);
    expect(run).toHaveBeenCalledTimes(1);

    setVisibility("visible");
    await vi.advanceTimersByTimeAsync(0);
    expect(run).toHaveBeenCalledTimes(2);
  });

  it("honours a custom intervalMs", async () => {
    vi.useFakeTimers();
    const run = vi.fn(async () => series(1));
    useRangeQuery(run, { range: ref({ ...RANGE }), intervalMs: 1000 });

    await vi.advanceTimersByTimeAsync(0);
    expect(run).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(3000);
    expect(run).toHaveBeenCalledTimes(4);
  });

  it("asks again at once when the range changes", async () => {
    const run = vi.fn(async () => series(1));
    const range = ref<Range>({ ...RANGE });
    useRangeQuery(run, { range, immediate: false });

    const before = run.mock.calls.length;
    range.value = { start: 0, end: 86400, step: 60 };
    await settle();

    expect(run).toHaveBeenCalledTimes(before + 1);
    expect(run).toHaveBeenLastCalledWith({ start: 0, end: 86400, step: 60 });
  });
});

describe("useRangeQuery: the predicates the widgets reuse", () => {
  it("isRangeEmpty is success + nothing to draw, and nothing else", () => {
    expect(isRangeEmpty(EMPTY)).toBe(true);
    expect(isRangeEmpty({ status: "success" })).toBe(true);
    expect(isRangeEmpty(series(1))).toBe(false);
    expect(isRangeEmpty({ status: "error", error: "x" })).toBe(false);
  });

  it("calls a matrix of zeros empty: an all-zero window is nothing to draw", () => {
    // Measured on the live stack 2026-11-29: `sum by (harness_runtime)
    // (increase(...[90s]))` over six hours answered 121 zeros per runtime, and
    // `sum(increase(claude_code_retry_count_total[90s]))` answered 241. Drawing
    // those is a flat line over an empty grid, which reads as a broken chart.
    const zeros: OtelQueryResult = {
      status: "success",
      data: {
        resultType: "matrix",
        result: [
          { metric: { harness_runtime: "opencode" }, values: [[1, "0"], [2, "0"]] },
          { metric: { harness_runtime: "kiro" }, values: [[1, "0"]] },
        ],
      },
    };
    expect(isRangeEmpty(zeros)).toBe(true);
    expect(classifyAnswer(zeros).state).toBe("empty");
    // One non-zero point is enough to make the window a measurement.
    const one: OtelQueryResult = {
      status: "success",
      data: {
        resultType: "matrix",
        result: [
          { metric: {}, values: [[1, "0"]] },
          { metric: {}, values: [[1, "0.4"]] },
        ],
      },
    };
    expect(isRangeEmpty(one)).toBe(false);
    // A hole and a NaN from `histogram_quantile` are not zeros and not signal.
    const holes: OtelQueryResult = {
      status: "success",
      data: {
        resultType: "matrix",
        result: [{ metric: {}, values: [[1, "NaN"], [2, ""]] }],
      },
    };
    expect(isRangeEmpty(holes)).toBe(true);
  });

  it("classifyAnswer maps every shape to one state", () => {
    expect(classifyAnswer(series(1)).state).toBe("ok");
    expect(classifyAnswer(EMPTY).state).toBe("empty");
    expect(classifyAnswer({ status: "error", error: "x" }).state).toBe("unavailable");
  });

  it("keeps a zero when the view counts events, and only then loses nothing", () => {
    // «Ретраи» and «Сессии» ask for a count over the window
    // (`retriesInWindowQuery`, `sessionsInWindowQuery`), so `0` is "no retry
    // happened", a measurement. With
    // `zerosAreData` the same all-zero answer is data...
    const zero: OtelQueryResult = {
      status: "success",
      data: { resultType: "vector", result: [{ metric: {}, value: [1, "0"] }] },
    };
    expect(classifyAnswer(zero, true).state).toBe("ok");
    expect(classifyAnswer(zero, true).data).toHaveLength(1);
    // ...while an answer with no series at all stays empty in both readings:
    // the sentence belongs to the silence, not to the count.
    expect(classifyAnswer(EMPTY, true).state).toBe("empty");
    expect(classifyAnswer({ status: "error", error: "x" }, true).state).toBe("unavailable");
    // And the default reading is untouched: a rate panel still calls it empty.
    expect(classifyAnswer(zero).state).toBe("empty");
  });
});

describe("useRangeQuery over the real client", () => {
  it("reads a 502 proxy answer as unavailable through otelQueryRange", async () => {
    // The seam that matters in production: the proxy's 502 body, parsed by the
    // real client, must reach the composable as `unavailable` - not as an empty
    // answer. Only `fetch` is doubled.
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(
        JSON.stringify({ error: "prometheus-unreachable", kind: "otel" }),
        { status: 502, headers: { "Content-Type": "application/json" } },
      )),
    );

    const query = useRangeQuery((r) => otelQueryRange("up", r), { range: ref({ ...RANGE }), immediate: false });
    await query.refresh();

    expect(query.state.value).toBe("unavailable");
    expect(query.state.value).not.toBe("empty");
    vi.unstubAllGlobals();
  });
});
