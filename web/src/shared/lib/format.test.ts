// Owner test for item 5's `format.ts`: the strings the board prints.
//
// The port is only correct if it prints what the legacy board printed. The
// legacy `format.js` was the oracle until task 23 deleted the legacy tree; it
// is gone, so the expectations below are written down as literals, captured
// from the port while the oracle still proved it byte-identical and frozen
// here. Nothing in this file imports the legacy tree - the module under test is
// self-contained now, and so is its test.
//
// Twelve values, as item 5 names them: `null`, `NaN`, `''`, a zero, a small
// amount under one, a round amount over one, a negative, a million, a
// ten-thousand, a fraction, a negative NaN-ish string and `undefined`. Every
// one of the twelve goes through every formatter - one row per formatter - so a
// formatter that quietly disagrees on one input is red on that cell. `\u2014`
// is `DASH`, `\u20bd` the ruble label. There are two group separators, not one:
// the six mutable formatters group with U+00A0, and the frozen `exactNum`
// keeps U+2009 (the thin space).

import { afterAll, beforeAll, describe, expect, it } from "vitest";

import {
  DASH,
  cellClass,
  compactNum,
  dayRange,
  esc,
  exactNum,
  int,
  localClock,
  localDateTime,
  money,
  moneyCell,
  moneyExact,
  num,
  shortDateTime,
  shortTime,
} from "./format";

/** The twelve values item 5 names, in the item's order. */
const TWELVE: unknown[] = [
  null,
  Number.NaN,
  "",
  0,
  0.43,
  12,
  -3.5,
  1234567,
  12345,
  0.005,
  "not-a-number",
  undefined,
];

describe("format.ts: the twelve inputs, one row per formatter", () => {
  it("esc stringifies everything, including null, NaN and undefined", () => {
    expect(TWELVE.map((value) => esc(value))).toEqual([
      "null", "NaN", "", "0", "0.43", "12", "-3.5", "1234567", "12345", "0.005", "not-a-number", "undefined",
    ]);
  });

  it("num is one fixed decimal, a comma, grouped, a dash when there is no value", () => {
    expect(TWELVE.map((value) => num(value))).toEqual([
      "\u2014", "\u2014", "\u2014", "0,0", "0,4", "12,0", "-3,5",
      "1\u00a0234\u00a0567,0", "12\u00a0345,0", "0,0", "\u2014", "\u2014",
    ]);
  });

  it("int is the nearest whole number, grouped from the fourth digit", () => {
    expect(TWELVE.map((value) => int(value))).toEqual([
      "\u2014", "\u2014", "\u2014", "0", "0", "12", "-3",
      "1\u00a0234\u00a0567", "12\u00a0345", "0", "\u2014", "\u2014",
    ]);
  });

  it("money keeps a third decimal below one ruble, groups, and appends the label", () => {
    expect(TWELVE.map((value) => money(value))).toEqual([
      "\u2014", "\u2014", "\u2014", "0,00\u00a0\u20bd", "0,430\u00a0\u20bd", "12,00\u00a0\u20bd",
      "-3,50\u00a0\u20bd", "1\u00a0234\u00a0567,00\u00a0\u20bd", "12\u00a0345,00\u00a0\u20bd",
      "0,005\u00a0\u20bd", "\u2014", "\u2014",
    ]);
  });

  it("moneyCell is the same digits without the unit", () => {
    expect(TWELVE.map((value) => moneyCell(value))).toEqual([
      "\u2014", "\u2014", "\u2014", "0,00", "0,430", "12,00",
      "-3,50", "1\u00a0234\u00a0567,00", "12\u00a0345,00", "0,005", "\u2014", "\u2014",
    ]);
  });

  it("moneyExact keeps billing's four decimals, grouped like money", () => {
    expect(TWELVE.map((value) => moneyExact(value))).toEqual([
      "\u2014", "\u2014", "\u2014", "0,0000\u00a0\u20bd", "0,4300\u00a0\u20bd", "12,0000\u00a0\u20bd",
      "-3,5000\u00a0\u20bd", "1\u00a0234\u00a0567,0000\u00a0\u20bd", "12\u00a0345,0000\u00a0\u20bd",
      "0,0050\u00a0\u20bd", "\u2014", "\u2014",
    ]);
  });

  it("compactNum shortens to млн and тыс., rounds and groups below ten thousand", () => {
    expect(TWELVE.map((value) => compactNum(value))).toEqual([
      "\u2014", "\u2014", "\u2014", "0", "0", "12", "-3",
      "1,23\u00a0млн", "12,3\u00a0тыс.", "0", "\u2014", "\u2014",
    ]);
  });

  it("exactNum groups with a thin space and nothing else", () => {
    expect(TWELVE.map((value) => exactNum(value))).toEqual([
      "\u2014", "\u2014", "0", "0", "0", "12", "-3",
      "1\u2009234\u2009567", "12\u2009345", "0", "\u2014", "\u2014",
    ]);
  });

  it("shortTime prints an ISO date, escapes anything else, dash when empty", () => {
    expect(TWELVE.map((value) => shortTime(value))).toEqual([
      "\u2014", "\u2014", "\u2014", "\u2014", "0.43", "12", "-3.5", "1234567", "12345", "0.005",
      "not-a-number", "\u2014",
    ]);
  });

  it("shortDateTime prints the same non-ISO text as-is", () => {
    expect(TWELVE.map((value) => shortDateTime(value))).toEqual([
      "\u2014", "\u2014", "\u2014", "\u2014", "0.43", "12", "-3.5", "1234567", "12345", "0.005",
      "not-a-number", "\u2014",
    ]);
  });
});

describe("format.ts: the local pair beside the frozen one", () => {
  // The zone is set **in the test**, not on the machine: a suite whose
  // expectations change with the host's clock is not a test. `Europe/Moscow` is
  // the reader the owner reported the defect on (UTC+3, no DST since 2014).
  const ORIGINAL_TZ = process.env.TZ;

  beforeAll(() => {
    process.env.TZ = "Europe/Moscow";
  });

  afterAll(() => {
    process.env.TZ = ORIGINAL_TZ;
  });

  it("localDateTime prints the instant in the browser's own zone", () => {
    // 12:26 UTC on the wire, 15:26 on the reader's clock.
    expect(localDateTime("2026-11-29T12:26:00Z")).toBe("29.11 15:26");
    // The frozen formatter keeps printing the same instant as it always did.
    expect(shortDateTime("2026-11-29T12:26:00Z")).toBe("29.11 12:26");
  });

  it("localClock prints the time of day, and rolls over at local midnight", () => {
    expect(localClock("2026-11-29T12:26:00Z")).toBe("15:26");
    // 21:05 UTC is 00:05 on the next local day: the clock is the zone's, and
    // the date is somebody else's question (`localDateTime`).
    expect(localClock("2026-11-29T21:05:00Z")).toBe("00:05");
    expect(localClock("2026-11-29T07:03:00Z")).toBe("10:03");
  });

  it("refuses a value that is not an instant, and never prints a dash as one", () => {
    expect(localDateTime("")).toBe(DASH);
    expect(localDateTime(null)).toBe(DASH);
    expect(localClock(undefined)).toBe(DASH);
    // A non-ISO string is the text it was, not a date parsed out of it:
    // `Date.parse("12")` answers a day in 2001.
    expect(localDateTime("not-a-date")).toBe("not-a-date");
    expect(localClock("12")).toBe("12");
  });
});

describe("format.ts: the rules behind those strings", () => {
  it("reads null, undefined and NaN as no value, never as zero", () => {
    for (const value of [null, undefined, Number.NaN]) {
      expect(num(value)).toBe(DASH);
      expect(int(value)).toBe(DASH);
      expect(money(value)).toBe(DASH);
      expect(compactNum(value)).toBe(DASH);
    }
    // A real zero is a measurement and prints as one.
    expect(money(0)).toBe("0,00\u00a0\u20bd");
    expect(int(0)).toBe("0");
  });

  it("reads '' as no value in the six mutable formatters (R17.2)", () => {
    // `Number('')` is 0, and the legacy board printed 0 for an empty string.
    // The six mutable formatters now refuse to make that claim: an absent
    // value and a measured zero look different on the page.
    expect(Number("")).toBe(0);
    expect(num("")).toBe(DASH);
    expect(int("")).toBe(DASH);
    expect(money("")).toBe(DASH);
    expect(moneyCell("")).toBe(DASH);
    expect(moneyExact("")).toBe(DASH);
    expect(compactNum("")).toBe(DASH);
    // The frozen `exactNum` keeps the legacy reading: it is allowed only in a
    // `title`, and must stay byte-identical to the ported module.
    expect(exactNum("")).toBe("0");
    // A string that is not a number is still a dash.
    expect(num("not-a-number")).toBe(DASH);
  });

  it("keeps the legacy two-argument forms of num", () => {
    expect(num(12.345, 2)).toBe("12,35");
    expect(num(0.43, 0)).toBe("0");
    expect(num("7.5", 3)).toBe("7,500");
  });

  it("groups the rounded string, not the input (money(999.995) is 1 000)", () => {
    expect(money(999.995)).toBe("1\u00a0000,00\u00a0\u20bd");
    expect(num(999.95)).toBe("1\u00a0000,0");
  });

  it("keeps the sign of the rounded string, including a negative zero", () => {
    // `(-0.04).toFixed(1)` is "-0.0": the minus survives, the magnitude is zero.
    expect(num(-0.04)).toBe("-0,0");
    expect(num(-0)).toBe("0,0");
    expect(num(-0.05)).toBe("-0,1");
    // `Math.round(-0.5)` is `-0`, and `String(-0)` is "0": no minus is printed.
    expect(int(-0.4)).toBe("0");
    expect(int(-0.5)).toBe("0");
  });

  it("keeps three decimals for any amount under one ruble, even rounded up", () => {
    expect(money(0.9996)).toBe("1,000\u00a0\u20bd");
    expect(money(-0.0004)).toBe("-0,000\u00a0\u20bd");
  });

  it("chooses the compactNum branch before rounding, so thresholds do not shift", () => {
    expect(compactNum(999999)).toBe("1000,0\u00a0тыс.");
    expect(compactNum(999995000)).toBe("1000,00\u00a0млн");
    expect(compactNum(999999999)).toBe("1000,00\u00a0млн");
    expect(compactNum(9999.6)).toBe("10\u00a0000");
    expect(compactNum(9999.5)).toBe("10\u00a0000");
    expect(compactNum(-9999.6)).toBe("-10\u00a0000");
  });

  it("has a млрд branch above a thousand million, and never prints a Latin suffix", () => {
    expect(compactNum(1e9)).toBe("1,00\u00a0млрд");
    expect(compactNum(2.5e9)).toBe("2,50\u00a0млрд");
    expect(compactNum(-1e9)).toBe("-1,00\u00a0млрд");
    expect(compactNum(1e6)).toBe("1,00\u00a0млн");
    expect(compactNum(1e4)).toBe("10,0\u00a0тыс.");
    expect(compactNum(9999)).toBe("9\u00a0999");
    for (const value of [1234567, 12345, 1e9]) {
      expect(compactNum(value)).not.toMatch(/[Mk]$/);
    }
  });

  it("prints a same-year span with the year once, and junk as it came", () => {
    expect(dayRange("2026-11-13", "2026-11-18")).toBe("13.11 \u2013 18.11.2026");
    expect(dayRange("2025-12-30", "2026-01-02")).toBe("30.12.2025 \u2013 02.01.2026");
    // A missing or unusable end keeps the dash rule rather than guessing a date.
    expect(dayRange("", "2026-01-02")).toBe("\u2014 \u2013 2026-01-02");
    expect(dayRange("2026-11-13", "")).toBe("2026-11-13 \u2013 \u2014");
    expect(dayRange("2026-11-13", "nonsense")).toBe("2026-11-13 \u2013 nonsense");
    expect(dayRange("2026-11-13", null)).toBe("2026-11-13 \u2013 \u2014");
    expect(dayRange(null, null)).toBe("\u2014 \u2013 \u2014");
  });

  it("joins the non-empty cell classes with one space", () => {
    expect(cellClass("num", "", "warn")).toBe("num warn");
    expect(cellClass(null, "x", undefined, false)).toBe("x");
    expect(cellClass()).toBe("");
  });

  it("exports the em dash and escapes the legacy five characters", () => {
    expect(DASH).toBe("\u2014");
    expect(esc(`<a href="x">'&'</a>`)).toBe("&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;");
  });
});
