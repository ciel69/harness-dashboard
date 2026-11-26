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
// is `DASH`, `\u20bd` the ruble label, `\u2009` the thin group separator.

import { describe, expect, it } from "vitest";

import {
  DASH,
  cellClass,
  compactNum,
  dayRange,
  esc,
  exactNum,
  int,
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

  it("num is one fixed decimal, a dash when there is no value", () => {
    expect(TWELVE.map((value) => num(value))).toEqual([
      "\u2014", "\u2014", "0.0", "0.0", "0.4", "12.0", "-3.5", "1234567.0", "12345.0", "0.0", "\u2014", "\u2014",
    ]);
  });

  it("int is the nearest whole number, no group separators", () => {
    expect(TWELVE.map((value) => int(value))).toEqual([
      "\u2014", "\u2014", "0", "0", "0", "12", "-3", "1234567", "12345", "0", "\u2014", "\u2014",
    ]);
  });

  it("money keeps a third decimal below one ruble and appends the label", () => {
    expect(TWELVE.map((value) => money(value))).toEqual([
      "\u2014", "\u2014", "0.00 \u20bd", "0.00 \u20bd", "0.430 \u20bd", "12.00 \u20bd",
      "-3.50 \u20bd", "1234567.00 \u20bd", "12345.00 \u20bd", "0.005 \u20bd", "\u2014", "\u2014",
    ]);
  });

  it("moneyCell is the same digits without the unit", () => {
    expect(TWELVE.map((value) => moneyCell(value))).toEqual([
      "\u2014", "\u2014", "0.00", "0.00", "0.430", "12.00",
      "-3.50", "1234567.00", "12345.00", "0.005", "\u2014", "\u2014",
    ]);
  });

  it("moneyExact keeps billing's four decimals", () => {
    expect(TWELVE.map((value) => moneyExact(value))).toEqual([
      "\u2014", "\u2014", "0.0000 \u20bd", "0.0000 \u20bd", "0.4300 \u20bd", "12.0000 \u20bd",
      "-3.5000 \u20bd", "1234567.0000 \u20bd", "12345.0000 \u20bd", "0.0050 \u20bd", "\u2014", "\u2014",
    ]);
  });

  it("compactNum shortens millions and thousands, rounds below ten thousand", () => {
    expect(TWELVE.map((value) => compactNum(value))).toEqual([
      "\u2014", "\u2014", "0", "0", "0", "12", "-3", "1.23M", "12.3k", "0", "\u2014", "\u2014",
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

describe("format.ts: the rules behind those strings", () => {
  it("reads null, undefined and NaN as no value, never as zero", () => {
    for (const value of [null, undefined, Number.NaN]) {
      expect(num(value)).toBe(DASH);
      expect(int(value)).toBe(DASH);
      expect(money(value)).toBe(DASH);
      expect(compactNum(value)).toBe(DASH);
    }
    // A real zero is a measurement and prints as one.
    expect(money(0)).toBe("0.00 \u20bd");
    expect(int(0)).toBe("0");
  });

  it("keeps the legacy reading of '' - which is zero, because Number('') is", () => {
    // The one place "reproduce exactly" and "'' is missing" disagree: the
    // legacy board printed 0, and this port prints the same.
    expect(Number("")).toBe(0);
    expect(num("")).toBe("0.0");
    expect(int("")).toBe("0");
    expect(money("")).toBe("0.00 \u20bd");
    // A string that is not a number is still a dash.
    expect(num("not-a-number")).toBe(DASH);
  });

  it("keeps the legacy two-argument forms of num", () => {
    expect(num(12.345, 2)).toBe("12.35");
    expect(num(0.43, 0)).toBe("0");
    expect(num("7.5", 3)).toBe("7.500");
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
