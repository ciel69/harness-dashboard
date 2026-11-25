// Owner test for item 5's `format.ts`: the legacy strings, byte for byte.
//
// The port is only correct if it prints what `src/format.js` printed, so the
// expected strings are not transcribed here by hand - they are computed by
// running the legacy module itself (`src/format.js`) over the same twelve
// inputs, and the port must equal it. Twelve values, as the item names them:
// `null`, `NaN`, `''`, a zero, a small amount under one, a round amount over
// one, a negative, a million, a ten-thousand, a fraction, a negative NaN-ish
// string and `undefined`. Every one of the twelve goes through every formatter,
// so a formatter that quietly disagrees on one input is red on that cell.
//
// The legacy file imports `./i18n.js`, which reads `state.lang` and (for
// `initialLang`) `navigator.language`; both exist under jsdom, and the legacy
// module is loaded as it ships, not re-implemented.

import { describe, expect, it } from "vitest";

// The legacy source, loaded by path: it is not part of the `@/` tree and must
// not be - it is the oracle, not a dependency of the client. It ships as plain
// JavaScript with no types, and the table below is the boundary where its
// `(unknown) => string` shape is asserted.
// @ts-expect-error - the legacy module carries no declaration file.
import * as legacy from "../../../../src/format.js";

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

/** The twelve values the item names, in the item's order. */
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

/** The unary formatters: one value in, one string out. */
const UNARY = {
  esc,
  num,
  int,
  money,
  moneyCell,
  moneyExact,
  compactNum,
  exactNum,
  shortTime,
  shortDateTime,
} as const;

const LEGACY_UNARY = legacy as unknown as Record<string, (value: unknown, digits?: number) => string>;

describe("format.ts is the legacy formatter, input for input", () => {
  for (const [name, fn] of Object.entries(UNARY)) {
    it(`${name} matches src/format.js on the twelve-value table`, () => {
      const rows = TWELVE.map((value) => ({ value, ours: fn(value), legacy: LEGACY_UNARY[name](value) }));
      // One assertion over the table, with the disagreeing rows named, so a
      // failure says which input broke rather than just "strings differ".
      expect(rows.filter((row) => row.ours !== row.legacy)).toEqual([]);
    });
  }

  it("matches the legacy two-argument forms", () => {
    expect(num(12.345, 2)).toBe(legacy.num(12.345, 2));
    expect(num(0.43, 0)).toBe(legacy.num(0.43, 0));
    expect(num("7.5", 3)).toBe(legacy.num("7.5", 3));
  });

  it("matches dayRange on a same-year span, a cross-year span and junk", () => {
    const pairs: [unknown, unknown][] = [
      ["2026-11-13", "2026-11-18"],
      ["2025-12-30", "2026-01-02"],
      ["", "2026-01-02"],
      ["2026-11-13", ""],
      ["2026-11-13", "nonsense"],
      ["2026-11-13", null],
    ];
    for (const [from, to] of pairs) {
      expect(dayRange(from, to)).toBe(legacy.dayRange(from, to));
    }
  });

  it("matches cellClass on the same argument shapes", () => {
    expect(cellClass("num", "", "warn")).toBe(legacy.cellClass("num", "", "warn"));
    expect(cellClass(null, "x", undefined, false)).toBe(legacy.cellClass(null, "x", undefined, false));
    expect(cellClass()).toBe(legacy.cellClass());
  });

  it("exports the legacy DASH and escapes the legacy five characters", () => {
    expect(DASH).toBe(legacy.DASH);
    // Named explicitly too: the entities are what a template inserts, and a
    // legacy change to them is a change this port must follow.
    expect(esc(`<a href="x">'&'</a>`)).toBe("&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;");
  });
});

describe("format.ts: the cases the legacy module decided", () => {
  // These pin the *behaviour* the twelve-value table proves by equality, so a
  // reader can see the rule without diffing two modules.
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
    // The one place "reproduce exactly" and "'' is missing" disagree. The
    // legacy module answered 0, the board has always printed 0, and a port
    // that changed it would change a number on screen. Pinned here so the
    // decision is visible rather than accidental.
    expect(Number("")).toBe(0);
    expect(num("")).toBe("0.0");
    expect(int("")).toBe("0");
    expect(money("")).toBe("0.00 \u20bd");
    // A string that is not a number is still a dash, as in the legacy file.
    expect(num("not-a-number")).toBe(DASH);
  });

  it("keeps a third decimal below one ruble and two above it", () => {
    expect(moneyCell(0.43)).toBe("0.430");
    expect(moneyCell(0.47)).toBe("0.470");
    expect(moneyCell(1)).toBe("1.00");
    expect(moneyExact(0.4)).toBe("0.4000 \u20bd");
  });

  it("groups thousands with a thin space and shortens millions", () => {
    expect(exactNum(1234567)).toBe("1\u2009234\u2009567");
    expect(compactNum(1234567)).toBe("1.23M");
    expect(compactNum(12345)).toBe("12.3k");
    expect(compactNum(9999)).toBe("9999");
  });
});
