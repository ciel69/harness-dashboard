// Owner test for `entities/money/lib/provider-spend.ts`: the legacy
// `tests/spend-providers.test.mjs`, moved to vitest with the same fixtures, the
// same expected strings and the same groups.
//
// The legacy suite printed every fixture in both locales and checked the
// rendered lines; here each group is one `it`, and the eight fixtures run in
// both languages inside their own test. The extra groups the legacy file kept
// apart - the gap sign, the stale single line, the estimate in en/ru, the
// zero / null / absent / negative estimate, the empty states and the "+N
// without a daily figure" counter - stay apart too, one test each.
//
// The behaviour the negatives protect: a missing figure never prints as a bare
// `0`, a confirmed string prints the dash, and a zero or negative estimate adds
// no line at all.

import { beforeAll, describe, expect, it } from "vitest";

// Every import here is a relative path on purpose, not a `@/` alias: the
// aliases live in `web/vite.config.ts`, which `npm test` loads but a bare
// `npx vitest run <path>` does not, and this owner test has to answer for the
// module in both ways. `./i18n-alias` mocks `shared/i18n` onto the harness (see
// that file for why the production registry cannot be imported here).

import "./i18n-alias";
import * as i18n from "./i18n-harness";
import { DEMO_EN, DEMO_RU } from "./legacy-messages";

type Money = typeof import("../index");
type ProviderSpend = import("../index").ProviderSpend;

let money: Money;

/** Registers the legacy catalogue once, then loads the money slice. */
async function load(language: "en" | "ru" = "en"): Promise<void> {
  i18n.registerMessages("en", DEMO_EN);
  i18n.registerMessages("ru", DEMO_RU);
  i18n.setLanguage(language);
  money = await import("../index");
}

/** The legacy `render()`: the block's lines for one fixture in one language. */
function render(fixture: ProviderSpend | null, language: "en" | "ru"): string[] {
  i18n.setLanguage(language);
  return money.providerBlockView(fixture, TODAY).lines;
}

beforeAll(async () => {
  await load("en");
});

const TODAY = "2026-11-20T09:00:00Z";

/* The data as the backend task ls-25 delivers it. */
const twoProviders: ProviderSpend = {
  providers: [
    {
      id: "plusvibe", currency: "RUB", providerTodayRub: 594.533, measuredTodayRub: 404.5862,
      gapRub: 189.9468, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: "deepseek", currency: "USD", providerTodayRub: null, measuredTodayRub: 17.3748,
      gapRub: null, balanceRub: null, balanceUsd: 0.70, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 594.533,
  totalMeasuredTodayRub: 422.0,
  totalGapRub: 189.9468,
};

/* A server older than the list: one PlusVibe account line, nothing else. */
const oldSingle: ProviderSpend = {
  provider: {
    at: "2026-11-20T08:40:00Z", spendTodayRub: 594.533, spendMonthRub: 1271.02,
    requestsToday: 2520, balanceRub: 864.07, currency: "RUB", source: "provider",
  },
  measuredTodayRub: 404.5862,
  unattributedTodayRub: 189.9468,
};

/* A server older than the list, with the same figure on the single line and a
   day it could not attribute at all. */
const oldSingleHoles: ProviderSpend = {
  provider: {
    at: "2026-11-20T08:40:00Z", spendTodayRub: 594.533, spendMonthRub: 1271.02,
    requestsToday: 2520, balanceRub: 864.07, currency: "RUB", source: "provider",
  },
  measuredTodayRub: null,
  unattributedTodayRub: null,
};

/* No gap for the priced provider, no balance at all for DeepSeek, and the
   totals the server did not send. */
const holes: ProviderSpend = {
  providers: [
    {
      id: "plusvibe", currency: "RUB", providerTodayRub: 594.533, measuredTodayRub: 404.5862,
      gapRub: null, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: "deepseek", currency: "USD", providerTodayRub: null, measuredTodayRub: 17.3748,
      gapRub: null, balanceRub: null, balanceUsd: null, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 594.533,
  totalMeasuredTodayRub: 422.0,
  totalGapRub: null,
};

/* One provider publishes a daily figure and one does not: the total names the
   providers it could not include, so "attributed" may legitimately exceed the
   provider figure without the line reading as a mistake. */
const oneWithOneWithout: ProviderSpend = {
  providers: [
    {
      id: "plusvibe", currency: "RUB", providerTodayRub: 699.92, measuredTodayRub: 429.09,
      gapRub: 270.83, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: "deepseek", currency: "USD", providerTodayRub: null, measuredTodayRub: 287.23,
      gapRub: 0.55, balanceRub: null, balanceUsd: 0.55, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 699.92,
  totalMeasuredTodayRub: 716.32,
  totalGapRub: 270.83,
};

/* Every provider published its figure: nothing is missing from the sum, so the
   total keeps the plain three-part sentence. */
const allWithFigures: ProviderSpend = {
  providers: [
    {
      id: "plusvibe", currency: "RUB", providerTodayRub: 500, measuredTodayRub: 400,
      gapRub: 100, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: "deepseek", currency: "USD", providerTodayRub: 20, measuredTodayRub: 19,
      gapRub: 1, balanceRub: null, balanceUsd: 0.55, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 520,
  totalMeasuredTodayRub: 419,
  totalGapRub: 101,
};

/* Two providers without a figure out of three: the suffix carries a count, not
   a yes/no, so it cannot be satisfied by a flag. */
const twoWithoutFigures: ProviderSpend = {
  providers: [
    {
      id: "plusvibe", currency: "RUB", providerTodayRub: 300, measuredTodayRub: 300,
      gapRub: 0, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: "deepseek", currency: "USD", providerTodayRub: null, measuredTodayRub: null,
      gapRub: null, balanceRub: null, balanceUsd: 0.55, requestsToday: null,
    },
    {
      id: "routerai", currency: "RUB", providerTodayRub: null, measuredTodayRub: 10,
      gapRub: null, balanceRub: 50, balanceUsd: null, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 300,
  totalMeasuredTodayRub: 310,
  totalGapRub: 0,
};

/* Nothing the server could measure today: the list is there, every figure is
   not, and the total prints its own words instead of a zero. The suffix still
   counts the providers the sum could not include - the rule keys on the entries,
   not on whether a total survived, and it is the same sentence either way. */
const nothingMeasured: ProviderSpend = {
  providers: [
    { id: "plusvibe", currency: "RUB", providerTodayRub: null, measuredTodayRub: null, gapRub: null, balanceRub: null, balanceUsd: null },
    { id: "deepseek", currency: "USD", providerTodayRub: null, measuredTodayRub: null, gapRub: null, balanceRub: null, balanceUsd: null },
  ],
  totalProviderTodayRub: null,
  totalMeasuredTodayRub: null,
  totalGapRub: null,
};

const expected: Record<string, Record<"ru" | "en", string[]>> = {
  "two-providers": {
    ru: [
      "PlusVibe: провайдер 594.53 \u20bd \u00b7 распределено 404.59 \u20bd \u00b7 не отнесено 189.95 \u20bd",
      "DeepSeek: распределено 17.37 \u20bd \u00b7 баланс 0.70 $ \u00b7 провайдер дневную сумму не отдаёт",
      "итого: провайдер 594.53 \u20bd + 1 без дневной цифры \u00b7 распределено 422.00 \u20bd \u00b7 не отнесено 189.95 \u20bd",
    ],
    en: [
      "PlusVibe: provider 594.53 \u20bd \u00b7 attributed 404.59 \u20bd \u00b7 unattributed 189.95 \u20bd",
      "DeepSeek: attributed 17.37 \u20bd \u00b7 balance 0.70 $ \u00b7 the provider does not publish a daily figure",
      "total: provider 594.53 \u20bd + 1 without a daily figure \u00b7 attributed 422.00 \u20bd \u00b7 unattributed 189.95 \u20bd",
    ],
  },
  "one-with-one-without": {
    ru: [
      "PlusVibe: провайдер 699.92 \u20bd \u00b7 распределено 429.09 \u20bd \u00b7 не отнесено 270.83 \u20bd",
      "DeepSeek: распределено 287.23 \u20bd \u00b7 баланс 0.55 $ \u00b7 провайдер дневную сумму не отдаёт",
      "итого: провайдер 699.92 \u20bd + 1 без дневной цифры \u00b7 распределено 716.32 \u20bd \u00b7 не отнесено 270.83 \u20bd",
    ],
    en: [
      "PlusVibe: provider 699.92 \u20bd \u00b7 attributed 429.09 \u20bd \u00b7 unattributed 270.83 \u20bd",
      "DeepSeek: attributed 287.23 \u20bd \u00b7 balance 0.55 $ \u00b7 the provider does not publish a daily figure",
      "total: provider 699.92 \u20bd + 1 without a daily figure \u00b7 attributed 716.32 \u20bd \u00b7 unattributed 270.83 \u20bd",
    ],
  },
  "all-with-figures": {
    ru: [
      "PlusVibe: провайдер 500.00 \u20bd \u00b7 распределено 400.00 \u20bd \u00b7 не отнесено 100.00 \u20bd",
      "DeepSeek: провайдер 20.00 \u20bd \u00b7 распределено 19.00 \u20bd \u00b7 не отнесено 1.00 \u20bd",
      "итого: провайдер 520.00 \u20bd \u00b7 распределено 419.00 \u20bd \u00b7 не отнесено 101.00 \u20bd",
    ],
    en: [
      "PlusVibe: provider 500.00 \u20bd \u00b7 attributed 400.00 \u20bd \u00b7 unattributed 100.00 \u20bd",
      "DeepSeek: provider 20.00 \u20bd \u00b7 attributed 19.00 \u20bd \u00b7 unattributed 1.00 \u20bd",
      "total: provider 520.00 \u20bd \u00b7 attributed 419.00 \u20bd \u00b7 unattributed 101.00 \u20bd",
    ],
  },
  "two-without-figures": {
    ru: [
      "PlusVibe: провайдер 300.00 \u20bd \u00b7 распределено 300.00 \u20bd \u00b7 не отнесено 0.00 \u20bd",
      "DeepSeek: распределено не измерено \u00b7 баланс 0.55 $ \u00b7 провайдер дневную сумму не отдаёт",
      "routerai: провайдер не измерено \u00b7 распределено 10.00 \u20bd \u00b7 не отнесено не измерено",
      "итого: провайдер 300.00 \u20bd + 2 без дневной цифры \u00b7 распределено 310.00 \u20bd \u00b7 не отнесено 0.00 \u20bd",
    ],
    en: [
      "PlusVibe: provider 300.00 \u20bd \u00b7 attributed 300.00 \u20bd \u00b7 unattributed 0.00 \u20bd",
      "DeepSeek: attributed not measured \u00b7 balance 0.55 $ \u00b7 the provider does not publish a daily figure",
      "routerai: provider not measured \u00b7 attributed 10.00 \u20bd \u00b7 unattributed not measured",
      "total: provider 300.00 \u20bd + 2 without a daily figure \u00b7 attributed 310.00 \u20bd \u00b7 unattributed 0.00 \u20bd",
    ],
  },
  "old-single": {
    ru: ["провайдер: 594.53 \u20bd сегодня \u00b7 распределено 404.59 \u20bd \u00b7 не отнесено 189.95 \u20bd"],
    en: ["provider: 594.53 \u20bd today \u00b7 attributed 404.59 \u20bd \u00b7 unattributed 189.95 \u20bd"],
  },
  "old-single-holes": {
    ru: ["провайдер: 594.53 \u20bd сегодня \u00b7 распределено не измерено \u00b7 не отнесено не измерено"],
    en: ["provider: 594.53 \u20bd today \u00b7 attributed not measured \u00b7 unattributed not measured"],
  },
  holes: {
    ru: [
      "PlusVibe: провайдер 594.53 \u20bd \u00b7 распределено 404.59 \u20bd \u00b7 не отнесено не измерено",
      "DeepSeek: распределено 17.37 \u20bd \u00b7 баланс не измерено \u00b7 провайдер дневную сумму не отдаёт",
      "итого: провайдер 594.53 \u20bd + 1 без дневной цифры \u00b7 распределено 422.00 \u20bd \u00b7 не отнесено не измерено",
    ],
    en: [
      "PlusVibe: provider 594.53 \u20bd \u00b7 attributed 404.59 \u20bd \u00b7 unattributed not measured",
      "DeepSeek: attributed 17.37 \u20bd \u00b7 balance not measured \u00b7 the provider does not publish a daily figure",
      "total: provider 594.53 \u20bd + 1 without a daily figure \u00b7 attributed 422.00 \u20bd \u00b7 unattributed not measured",
    ],
  },
  "nothing-measured": {
    ru: [
      "PlusVibe: провайдер не измерено \u00b7 распределено не измерено \u00b7 не отнесено не измерено",
      "DeepSeek: распределено не измерено \u00b7 баланс не измерено \u00b7 провайдер дневную сумму не отдаёт",
      "итого: провайдер не измерено + 2 без дневной цифры \u00b7 распределено не измерено \u00b7 не отнесено не измерено",
    ],
    en: [
      "PlusVibe: provider not measured \u00b7 attributed not measured \u00b7 unattributed not measured",
      "DeepSeek: attributed not measured \u00b7 balance not measured \u00b7 the provider does not publish a daily figure",
      "total: provider not measured + 2 without a daily figure \u00b7 attributed not measured \u00b7 unattributed not measured",
    ],
  },
};

const fixtures: Record<string, ProviderSpend> = {
  "two-providers": twoProviders,
  "one-with-one-without": oneWithOneWithout,
  "all-with-figures": allWithFigures,
  "two-without-figures": twoWithoutFigures,
  "old-single": oldSingle,
  "old-single-holes": oldSingleHoles,
  holes,
  "nothing-measured": nothingMeasured,
};
const languages = ["ru", "en"] as const;
const names = Object.keys(fixtures);

describe("providerBlockView fixtures", () => {
  // One test per language, eight fixtures inside: the exact expected lines.
  for (const language of languages) {
    it(`renders every fixture in ${language}`, () => {
      for (const name of names) {
        expect(render(fixtures[name], language), name).toEqual(expected[name][language]);
      }
    });
  }
});

describe("the gap sign", () => {
  it("keeps a negative gap negative instead of clamping it to zero", () => {
    i18n.setLanguage("ru");
    const [positive, negative] = money.providerBlockView(
      {
        providers: [
          { id: "plusvibe", providerTodayRub: 594.533, measuredTodayRub: 404.5862, gapRub: 189.9468 },
          { id: "plusvibe", providerTodayRub: 10, measuredTodayRub: 12.5, gapRub: -2.5 },
        ],
      },
      TODAY,
    ).lines;
    expect(positive.endsWith("не отнесено 189.95 \u20bd")).toBe(true);
    expect(negative.endsWith("не отнесено -2.50 \u20bd")).toBe(true);
  });
});

describe("the stale single line", () => {
  it("falls back to the honest empty state instead of printing yesterday's number", () => {
    i18n.setLanguage("en");
    const view = money.providerLineView(
      {
        provider: { at: "2026-11-19T08:40:00Z", spendTodayRub: 594.533 },
        measuredTodayRub: 404.5862,
        unattributedTodayRub: 189.9468,
      },
      TODAY,
    );
    expect(view.text).toBe("provider: not measured");
  });
});

/* The estimate block: the sessions the provider invoice covers only in bulk,
   priced by the rate blended from the priced dispatches. It keeps its own line
   under the total - never mixed into a measured figure - and its breakdown lives
   in the caption's tooltip, one line per model, closing with the sentence that
   says the estimate never enters a measured total. */
const estimateBlock: ProviderSpend = {
  providers: [
    {
      id: "plusvibe", currency: "RUB", providerTodayRub: 699.92, measuredTodayRub: 429.09,
      gapRub: 270.83, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: "deepseek", currency: "USD", providerTodayRub: null, measuredTodayRub: 287.23,
      gapRub: 0.55, balanceRub: null, balanceUsd: 0.55, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 699.92,
  totalMeasuredTodayRub: 716.32,
  totalGapRub: 270.83,
  estimatedRub: 271.29,
  estimatedSessions: 16,
  estimatedConfidence: "blended",
  estimatedReason: "rate-from-priced-dispatches",
  estimatedByModel: [
    {
      model: "plusvibe/claude-sonnet-5.5", rate: 4.02e-06, rows: 6, tokens: 71987997,
      rub: 269.83, sessions: 8, confidence: "blended",
    },
    {
      model: "plusvibe/deepseek-v4.1-flash-1017", rate: 2.35e-07, rows: 31, tokens: 358951356,
      rub: 1.46, sessions: 8, confidence: "blended",
    },
  ],
};

describe("the estimate", () => {
  it("adds its line and its per-model breakdown in ru", () => {
    i18n.setLanguage("ru");
    const view = money.providerBlockView(estimateBlock, TODAY);
    expect(view.lines).toEqual([
      "PlusVibe: провайдер 699.92 \u20bd \u00b7 распределено 429.09 \u20bd \u00b7 не отнесено 270.83 \u20bd",
      "DeepSeek: распределено 287.23 \u20bd \u00b7 баланс 0.55 $ \u00b7 провайдер дневную сумму не отдаёт",
      "итого: провайдер 699.92 \u20bd + 1 без дневной цифры \u00b7 распределено 716.32 \u20bd \u00b7 не отнесено 270.83 \u20bd",
      "\u2248 271.29 \u20bd в 16 сессиях не распределено: ставка выведена из оплаченных диспатчей",
    ]);
    const tip = view.title.split("\n");
    expect(tip.slice(-3)).toEqual([
      "plusvibe/claude-sonnet-5.5: 269.83 \u20bd за 71\u2009987\u2009997 токенов (8 сессий, смешанная ставка)",
      "plusvibe/deepseek-v4.1-flash-1017: 1.46 \u20bd за 358\u2009951\u2009356 токенов (8 сессий, смешанная ставка)",
      "оценка приблизительна и никогда не входит в измеренный итог",
    ]);
    expect(tip[0]).toBeTruthy();
  });

  it("renders the same estimate in en", () => {
    i18n.setLanguage("en");
    const en = money.providerBlockView(estimateBlock, TODAY);
    expect(en.lines[en.lines.length - 1]).toBe(
      "\u2248 271.29 \u20bd across 16 sessions unattributed: rate derived from priced dispatches",
    );
    expect(en.title.split("\n").slice(-3)).toEqual([
      "plusvibe/claude-sonnet-5.5: 269.83 \u20bd over 71\u2009987\u2009997 tokens (8 sessions, blended rate)",
      "plusvibe/deepseek-v4.1-flash-1017: 1.46 \u20bd over 358\u2009951\u2009356 tokens (8 sessions, blended rate)",
      "the estimate is an approximation and never enters a measured total",
    ]);
  });
});

describe("an estimate of nothing", () => {
  it("renders no line for zero, null, an absent block or a negative figure", () => {
    i18n.setLanguage("en");
    const baseline = money.providerBlockView(estimateBlock, TODAY).lines.slice(0, -1);
    const variants: Record<string, ProviderSpend> = {
      zero: { ...estimateBlock, estimatedRub: 0 },
      null: { ...estimateBlock, estimatedRub: null },
      absent: { ...estimateBlock },
      negative: { ...estimateBlock, estimatedRub: -5 },
    };
    delete variants.absent.estimatedRub;
    for (const [name, fixture] of Object.entries(variants)) {
      const view = money.providerBlockView(fixture, TODAY);
      expect(view.lines, `${name} must render no estimate line`).toEqual(baseline);
      expect(view.title.includes("never enters a measured total"), name).toBe(false);
      // The negative the brief names: no bare `0` from an absent estimate.
      expect(view.lines.join("\n")).not.toMatch(/(^|\s)0(\.0+)?\s\u20bd/);
    }
  });
});

describe("the empty states", () => {
  it("says nothing without a spend block and the honest empty word with one", () => {
    i18n.setLanguage("en");
    expect(money.providerBlockView(null, TODAY).lines).toEqual([]);
    expect(money.providerBlockView({}, TODAY).lines).toEqual(["provider: not measured"]);
    expect(money.providerBlockView({ providers: [] }, TODAY).lines).toEqual([
      "provider: not measured",
    ]);
    expect(
      money.providerBlockView({ providers: [null, "plusvibe"], totalGapRub: 3 }, TODAY).lines,
    ).toEqual(["provider: not measured"]);
  });
});

describe("the '+N without a daily figure' counter", () => {
  it("keys on the figure's content, not the payload's shape", () => {
    i18n.setLanguage("en");
    const suffix = (providers: unknown[]) =>
      money
        .providerBlockView({ providers, totalProviderTodayRub: 500 }, TODAY)
        .lines.slice(-1)[0];
    expect(
      suffix([
        { id: "plusvibe", providerTodayRub: "594.533" },
        { id: "deepseek", providerTodayRub: "0" },
      ]),
    ).toBe(
      "total: provider 500.00 \u20bd \u00b7 attributed not measured \u00b7 unattributed not measured",
    );
    expect(suffix([{ id: "plusvibe", providerTodayRub: 0 }, { id: "deepseek" }])).toBe(
      "total: provider 500.00 \u20bd + 1 without a daily figure \u00b7 attributed not measured \u00b7 unattributed not measured",
    );
    i18n.setLanguage("ru");
    expect(
      suffix([
        { id: "plusvibe", providerTodayRub: "" },
        { id: "deepseek", providerTodayRub: null },
      ]),
    ).toBe(
      "итого: провайдер 500.00 \u20bd + 2 без дневной цифры \u00b7 распределено не измерено \u00b7 не отнесено не измерено",
    );
  });
});
