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

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { Range } from "@/shared/api";
import { registerMessages, setLanguage, t } from "@/shared/i18n";

import en from "../i18n/en.json";
import ru from "../i18n/ru.json";

import {
  DEFAULT_PERIOD,
  PERIODS,
  PERIOD_SECONDS,
  stepOf,
  useMetricRange,
  windowNameOf,
  windowOf,
} from "./useMetricRange";

// This slice's catalogues, registered the way the app's single loader does: the
// window's name is a sentence, so the test that judges it has to load it.
registerMessages("en", en);
registerMessages("ru", ru);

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

describe("windowNameOf: what a sentence calls the window", () => {
  // The page hands this name to five panels, so a wrong name is not a cosmetic
  // bug: it is four panels disagreeing with the control above them. Both shapes
  // are pinned - the four periods the control offers, and a length it does not,
  // which is the branch a saved or custom window would take.
  beforeEach(() => {
    setLanguage("ru");
  });

  afterEach(() => {
    setLanguage("en");
  });

  it("spells a period the way the control does", () => {
    for (const period of PERIODS) {
      const range: Range = { start: 1000, end: 1000 + PERIOD_SECONDS[period], step: 60 };
      expect(windowNameOf(range), period).toBe(t(`obs.range.period.${period}`));
    }
    // And the four words are the catalogue's, not a second spelling.
    expect(windowNameOf({ start: 0, end: PERIOD_SECONDS["6h"], step: 90 })).toBe("6 ч");
  });

  it("falls back to hours for a length the control does not offer", () => {
    // A 3h window (a saved link, a future period) is still named, and named in
    // the same catalogue: «3 ч», not a key and not a bare number.
    expect(windowNameOf({ start: 0, end: 3 * 3600, step: 15 })).toBe("3 ч");
    // A length between two whole hours keeps its one decimal, the way every
    // figure on this board is formatted (`num`).
    expect(windowNameOf({ start: 0, end: 1.5 * 3600, step: 15 })).toBe("1,5 ч");
    // A window that ends before it starts cannot produce a negative name.
    expect(windowNameOf({ start: 5000, end: 1000, step: 15 })).toBe("0 ч");
  });
});
