// Owner test for `entities/money/lib/reconciliation.ts`: the legacy
// `tests/money-recon.test.mjs`, moved to vitest with the same five checks and
// the same expected strings, in both languages.
//
// The strings are the contract, not the shape of the code: the legacy page
// prints these exact sentences today, and a reader moving between the two must
// not see a different one. The module resolves `t()` through the real
// `shared/i18n` runtime, so the test registers the real legacy tables into that
// same registry: no stub, no second `t()`, and both dictionaries are exercised
// rather than the fallback only.

import { beforeAll, describe, expect, it } from "vitest";

import { lang, registerMessages } from "../../../shared/i18n";

/**
 * The real legacy tables, collected the way `app/i18n-register.ts` collects
 * every catalogue. A plain `import legacyEn from ".../legacy.en.json"` would be
 * a `DEEP-IMPORT` under `scripts/check-fsd.mjs` (only a segment's `index.ts` is
 * public), and a copied fixture is exactly what the previous round was rejected
 * for; a glob is the mechanism the spec names for catalogue collection, so the
 * test registers the shipped file itself and a drifting sentence fails the
 * byte-for-byte assertions below instead of agreeing with a stale copy.
 */
const legacyTables = import.meta.glob("../../../shared/i18n/legacy.*.json", {
  eager: true,
}) as Record<string, { default: Record<string, string> }>;

/** One locale's table out of what the glob collected. */
function legacyTable(locale: "en" | "ru"): Record<string, string> {
  const found = Object.entries(legacyTables).find(([path]) => path.endsWith(`legacy.${locale}.json`));
  if (!found) throw new Error(`legacy.${locale}.json was not collected`);
  return found[1].default;
}

registerMessages("en", legacyTable("en"));
registerMessages("ru", legacyTable("ru"));

/** Switches the language the real `t()` reads. */
function use(language: "en" | "ru"): void {
  lang.value = language;
}

type Money = typeof import("../index");

let money: Money;

beforeAll(async () => {
  use("en");
  money = await import("../index");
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
  it("says 'no data' for a missing estimate in en", () => {
    use("en");
    const line = money.reconciliationLine({ confirmedRub: 100, estimatedRub: null });
    expect(line).toContain("no data");
    // The only digits left after removing the confirmed 100 must not be a bare 0.
    expect(line.replace("100", "")).not.toMatch(/(^|\s)0([.,]0+)?\s/);
  });

  it("says 'нет данных' for a missing estimate in ru", () => {
    use("ru");
    const line = money.reconciliationLine({ confirmedRub: 100, estimatedRub: null });
    expect(line).toContain("нет данных");
    expect(line.replace("100", "")).not.toMatch(/(^|\s)0([.,]0+)?\s/);
  });

  it("prefixes a finite estimate with the approximation sign", () => {
    use("en");
    const line = money.reconciliationLine({ confirmedRub: 100, estimatedRub: 25 });
    expect(line).toContain("\u2248 25,00");
  });

  it("names a no-counter provider and falls back to the raw id", () => {
    use("en");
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
    use("en");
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
    use("ru");
    expect(
      money.reconciliationLine({
        confirmedRub: 31555.52,
        estimatedRub: 271.29,
        warnings: ["no-counter:deepseek"],
      }),
    ).toBe(
      "подтверждено счётчиками 31\u00a0555,52\u00a0\u20bd \u00b7 оценка: \u2248 271,29\u00a0\u20bd \u00b7 нет счётчика: DeepSeek",
    );
  });
});
