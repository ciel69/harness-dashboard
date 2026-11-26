// Owner test for `features/metric-range` (task 17): the periods, the step
// rule, and the one shared window.
//
// The contract's three numbers, one `it` each:
//
//   * the step is `max(15, ceil(range / 240))` for every period - the table
//     the design pins, including the floor case where 1h meets the scrape
//     interval exactly;
//   * the window is derived from the period and the clock, and ends "now" -
//     a controlled clock stands in for time so every start/end/step is exact;
//   * a move is one fresh object and stillness is the same object, because
//     the six views watch the reference: a new identity is one re-ask, and
//     no new identity is none.
//
// No timers, no network: the composable owns neither, and a test that faked
// them would be testing something this slice never promised. The clock seam is
// the `now` option the composable itself exposes for exactly this purpose.

import { describe, expect, it } from "vitest";

import {
  DEFAULT_PERIOD,
  PERIODS,
  PERIOD_SECONDS,
  stepOf,
  useMetricRange,
  windowOf,
} from "./useMetricRange";

/** A mutable clock, the whole of "time" for these tests. */
let clock = 1_732_000_000;

/** The state under test, re-created per describe with its own clock reading. */
function makeRange() {
  return useMetricRange({ now: () => clock });
}

describe("stepOf: max(15, ceil(window / 240))", () => {
  it("gives every period the design's step, 1h at the scrape floor", () => {
    // 3600/240 = 15 exactly: the one period where the rule and the scrape
    // interval meet, so the max() floor is doing real work, not decoration.
    expect(stepOf("1h")).toBe(15);
    expect(stepOf("6h")).toBe(90);
    expect(stepOf("24h")).toBe(360);
    expect(stepOf("7d")).toBe(2520);
  });

  it("names the periods in strip order and defaults to 6h", () => {
    expect(PERIODS).toEqual(["1h", "6h", "24h", "7d"]);
    expect(DEFAULT_PERIOD).toBe("6h");
    expect(Object.keys(PERIOD_SECONDS)).toEqual([...PERIODS]);
  });
});

describe("useMetricRange: the shared window", () => {
  it("defaults to 6h and ends the window at the clock", () => {
    const state = makeRange();

    expect(state.period.value).toBe("6h");
    expect(state.range.value).toEqual({
      start: clock - PERIOD_SECONDS["6h"],
      end: clock,
      step: 90,
    });
  });

  it("moves the window to a new period and re-reads the clock in one move", () => {
    const state = makeRange();
    const before = state.range.value;

    // The user sits on the page a while before switching: the clock moved.
    clock += 300;
    state.setPeriod("24h");

    // One new object carrying both facts: the 24h span and the fresh "now" -
    // a window ending five minutes in the past would be a stale question.
    expect(state.range.value).toEqual({
      start: clock - PERIOD_SECONDS["24h"],
      end: clock,
      step: 360,
    });
    expect(state.range.value).not.toBe(before);
  });

  it("moves the window to a fresh clock on «Обновить», period untouched", () => {
    const state = makeRange();
    const before = state.range.value;

    clock += 120;
    state.refresh();

    expect(state.period.value).toBe("6h");
    expect(state.range.value).toEqual({
      start: clock - PERIOD_SECONDS["6h"],
      end: clock,
      step: 90,
    });
    expect(state.range.value).not.toBe(before);
  });

  it("keeps the same object while neither the period nor the clock moved", () => {
    const state = makeRange();
    const before = state.range.value;

    // The negative behind "one new request per move": a no-op control click
    // must not re-ask anything, and the way it must not is by keeping the
    // same reference - the very thing the views' watchers compare.
    state.refresh();

    expect(state.range.value).toBe(before);
  });
});

describe("windowOf: the pure window builder", () => {
  it("builds a fresh window object for each call at the same clock", () => {
    // A fresh object per call is what makes every move a change the views
    // can see; equal values in two objects would still be two windows.
    const left = windowOf("1h", 4000);
    const right = windowOf("1h", 4000);

    expect(left).toEqual({ start: 400, end: 4000, step: 15 });
    expect(left).not.toBe(right);
  });
});
