// Owner test for `entities/money/lib/reconciliation.ts`: the legacy
// `tests/money-recon.test.mjs`, moved to vitest with the same five checks and
// the same expected strings, in both languages.
//
// The strings are the contract, not the shape of the code: the legacy page
// prints these exact sentences today, and a reader moving between the two must
// not see a different one. Each test switches the language through the money
// module's own `t`, which resolves onto `i18n-alias.ts` and so onto the legacy
// catalogue in `legacy-messages.ts`: both dictionaries are exercised rather than
// the fallback only.

import { beforeAll, describe, expect, it } from "vitest";

import "./i18n-alias";
import * as i18n from "./i18n-harness";
import { DEMO_EN, DEMO_RU } from "./legacy-messages";

type Money = typeof import("../index");

let money: Money;

/** Registers the legacy catalogue once, then loads the money slice. */
async function load(language: "en" | "ru" = "en"): Promise<void> {
  i18n.registerMessages("en", DEMO_EN);
  i18n.registerMessages("ru", DEMO_RU);
  i18n.setLanguage(language);
  money = await import("../index");
}

beforeAll(async () => {
  await load("en");
});

describe("finiteRub", () => {
  it("keeps numbers and turns everything else into null", () => {
    expect(money.finiteRub(31555.52)).toBe(31555.52);
    expect(money.finiteRub(0)).toBe(0);
    for (const bad of [null, undefined, NaN, Infinity, "12", {}]) {
      expect(money.finiteRub(bad)).toBeNull();
    }
  });
});

describe("reconciliationLine", () => {
  it("says 'no data' for a missing estimate and never prints a zero", () => {
    for (const [language, word] of [
      ["en", "no data"],
      ["ru", "нет данных"],
    ] as const) {
      i18n.setLanguage(language);
      const line = money.reconciliationLine({ confirmedRub: 100, estimatedRub: null });
      expect(line).toContain(word);
      // The only digits left after removing the confirmed 100 must not be a bare 0.
      expect(line.replace("100", "")).not.toMatch(/(^|\s)0([.,]0+)?\s/);
    }
  });

  it("prefixes a finite estimate with the approximation sign", () => {
    i18n.setLanguage("en");
    const line = money.reconciliationLine({ confirmedRub: 100, estimatedRub: 25 });
    expect(line).toContain("\u2248 25.00");
  });

  it("names a no-counter provider and falls back to the raw id", () => {
    i18n.setLanguage("en");
    const named = money.reconciliationLine({ confirmedRub: 1, warnings: ["no-counter:deepseek"] });
    expect(named).toContain("no counter: DeepSeek");
    const unknown = money.reconciliationLine({
      confirmedRub: 1,
      warnings: ["no-counter:acme", "other:x"],
    });
    expect(unknown).toContain("no counter: acme");
    expect(unknown).not.toContain("other");
  });

  it("prints the dash for a missing block or a non-finite confirmedRub", () => {
    i18n.setLanguage("en");
    // The negative the brief names: `confirmedRub: '5'` is a dash, not a 5.
    for (const block of [
      null,
      undefined,
      {},
      { confirmedRub: null },
      { confirmedRub: NaN },
      { confirmedRub: "5" },
    ]) {
      expect(money.reconciliationLine(block)).toBe("confirmed by counters \u2014");
    }
  });

  it("renders the whole line in ru as well", () => {
    i18n.setLanguage("ru");
    expect(
      money.reconciliationLine({
        confirmedRub: 31555.52,
        estimatedRub: 271.29,
        warnings: ["no-counter:deepseek"],
      }),
    ).toBe(
      "подтверждено счётчиками 31555.52 \u20bd \u00b7 оценка: \u2248 271.29 \u20bd \u00b7 нет счётчика: DeepSeek",
    );
  });
});
