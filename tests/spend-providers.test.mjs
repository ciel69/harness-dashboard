// The provider caption under the spend chart: one line per provider, then the
// total. Run with `node tests/spend-providers.test.mjs`; it prints the rendered
// text of every fixture in both locales and exits 1 on the first mismatch.
//
// The module under test is the client bundle's entry, which touches `document`
// on import. A two-property stub keeps `init()` from running: it is registered
// for DOMContentLoaded and never fired here.

import assert from 'node:assert/strict';

const noop = () => {};
globalThis.document = {
  readyState: 'loading',
  addEventListener: noop,
  getElementById: () => null,
  querySelectorAll: () => [],
  querySelector: () => null,
};

const { state } = await import('../src/state.js');
const { providerBlockView, providerLineView } = await import('../src/main.js');

const TODAY = '2026-11-20T09:00:00Z';

function render(fixture, lang) {
  state.lang = lang;
  return providerBlockView(fixture, TODAY).lines;
}

/* The data as the backend task ls-25 delivers it. */
const twoProviders = {
  providers: [
    {
      id: 'plusvibe', currency: 'RUB', providerTodayRub: 594.533, measuredTodayRub: 404.5862,
      gapRub: 189.9468, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: 'deepseek', currency: 'USD', providerTodayRub: null, measuredTodayRub: 17.3748,
      gapRub: null, balanceRub: null, balanceUsd: 0.70, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 594.533,
  totalMeasuredTodayRub: 422.0,
  totalGapRub: 189.9468,
};

/* A server older than the list: one PlusVibe account line, nothing else. */
const oldSingle = {
  provider: {
    at: '2026-11-20T08:40:00Z', spendTodayRub: 594.533, spendMonthRub: 1271.02,
    requestsToday: 2520, balanceRub: 864.07, currency: 'RUB', source: 'provider',
  },
  measuredTodayRub: 404.5862,
  unattributedTodayRub: 189.9468,
};

/* A server older than the list, with the same figure on the single line and a
   day it could not attribute at all. */
const oldSingleHoles = {
  provider: {
    at: '2026-11-20T08:40:00Z', spendTodayRub: 594.533, spendMonthRub: 1271.02,
    requestsToday: 2520, balanceRub: 864.07, currency: 'RUB', source: 'provider',
  },
  measuredTodayRub: null,
  unattributedTodayRub: null,
};

/* No gap for the priced provider, no balance at all for DeepSeek, and the
   totals the server did not send. */
const holes = {
  providers: [
    {
      id: 'plusvibe', currency: 'RUB', providerTodayRub: 594.533, measuredTodayRub: 404.5862,
      gapRub: null, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: 'deepseek', currency: 'USD', providerTodayRub: null, measuredTodayRub: 17.3748,
      gapRub: null, balanceRub: null, balanceUsd: null, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 594.533,
  totalMeasuredTodayRub: 422.0,
  totalGapRub: null,
};

/* Nothing the server could measure today: the list is there, every figure is
   not, and the total prints its own words instead of a zero. */
const nothingMeasured = {
  providers: [
    { id: 'plusvibe', currency: 'RUB', providerTodayRub: null, measuredTodayRub: null, gapRub: null, balanceRub: null, balanceUsd: null },
    { id: 'deepseek', currency: 'USD', providerTodayRub: null, measuredTodayRub: null, gapRub: null, balanceRub: null, balanceUsd: null },
  ],
  totalProviderTodayRub: null,
  totalMeasuredTodayRub: null,
  totalGapRub: null,
};

const expected = {
  'two-providers': {
    ru: [
      'PlusVibe: провайдер 594.53 \u20bd \u00b7 распределено 404.59 \u20bd \u00b7 не отнесено 189.95 \u20bd',
      'DeepSeek: распределено 17.37 \u20bd \u00b7 баланс 0.70 $ \u00b7 провайдер дневную сумму не отдаёт',
      'итого: провайдер 594.53 \u20bd \u00b7 распределено 422.00 \u20bd \u00b7 не отнесено 189.95 \u20bd',
    ],
    en: [
      'PlusVibe: provider 594.53 \u20bd \u00b7 attributed 404.59 \u20bd \u00b7 unattributed 189.95 \u20bd',
      'DeepSeek: attributed 17.37 \u20bd \u00b7 balance 0.70 $ \u00b7 the provider does not publish a daily figure',
      'total: provider 594.53 \u20bd \u00b7 attributed 422.00 \u20bd \u00b7 unattributed 189.95 \u20bd',
    ],
  },
  'old-single': {
    ru: ['провайдер: 594.53 \u20bd сегодня \u00b7 распределено 404.59 \u20bd \u00b7 не отнесено 189.95 \u20bd'],
    en: ['provider: 594.53 \u20bd today \u00b7 attributed 404.59 \u20bd \u00b7 unattributed 189.95 \u20bd'],
  },
  'old-single-holes': {
    ru: ['провайдер: 594.53 \u20bd сегодня \u00b7 распределено не измерено \u00b7 не отнесено не измерено'],
    en: ['provider: 594.53 \u20bd today \u00b7 attributed not measured \u00b7 unattributed not measured'],
  },
  holes: {
    ru: [
      'PlusVibe: провайдер 594.53 \u20bd \u00b7 распределено 404.59 \u20bd \u00b7 не отнесено не измерено',
      'DeepSeek: распределено 17.37 \u20bd \u00b7 баланс не измерено \u00b7 провайдер дневную сумму не отдаёт',
      'итого: провайдер 594.53 \u20bd \u00b7 распределено 422.00 \u20bd \u00b7 не отнесено не измерено',
    ],
    en: [
      'PlusVibe: provider 594.53 \u20bd \u00b7 attributed 404.59 \u20bd \u00b7 unattributed not measured',
      'DeepSeek: attributed 17.37 \u20bd \u00b7 balance not measured \u00b7 the provider does not publish a daily figure',
      'total: provider 594.53 \u20bd \u00b7 attributed 422.00 \u20bd \u00b7 unattributed not measured',
    ],
  },
  'nothing-measured': {
    ru: [
      'PlusVibe: провайдер не измерено \u00b7 распределено не измерено \u00b7 не отнесено не измерено',
      'DeepSeek: распределено не измерено \u00b7 баланс не измерено \u00b7 провайдер дневную сумму не отдаёт',
      'итого: провайдер не измерено \u00b7 распределено не измерено \u00b7 не отнесено не измерено',
    ],
    en: [
      'PlusVibe: provider not measured \u00b7 attributed not measured \u00b7 unattributed not measured',
      'DeepSeek: attributed not measured \u00b7 balance not measured \u00b7 the provider does not publish a daily figure',
      'total: provider not measured \u00b7 attributed not measured \u00b7 unattributed not measured',
    ],
  },
};

const fixtures = {
  'two-providers': twoProviders,
  'old-single': oldSingle,
  'old-single-holes': oldSingleHoles,
  holes,
  'nothing-measured': nothingMeasured,
};

let failures = 0;
for (const [name, fixture] of Object.entries(fixtures)) {
  for (const lang of ['ru', 'en']) {
    let lines;
    try {
      lines = render(fixture, lang);
      assert.deepEqual(lines, expected[name][lang]);
      console.log(`${name} [${lang}]`);
      lines.forEach((line) => console.log(`  ${line}`));
    } catch (error) {
      failures += 1;
      console.error(`${name} [${lang}] FAILED: ${error.message}`);
      console.error(`  got: ${JSON.stringify(lines)}`);
    }
  }
}

/* A negative gap keeps its sign; a stale single line falls back to the honest
   empty state instead of printing yesterday's number. */
try {
  state.lang = 'ru';
  const [positive, negative] = providerBlockView({
    providers: [
      { id: 'plusvibe', providerTodayRub: 594.533, measuredTodayRub: 404.5862, gapRub: 189.9468 },
      { id: 'plusvibe', providerTodayRub: 10, measuredTodayRub: 12.5, gapRub: -2.5 },
    ],
  }, TODAY).lines;
  assert.ok(positive.endsWith('не отнесено 189.95 \u20bd'), positive);
  assert.ok(negative.endsWith('не отнесено -2.50 \u20bd'), negative);
  console.log('sign');
  console.log(`  ${negative}`);
} catch (error) {
  failures += 1;
  console.error(`sign FAILED: ${error.message}`);
}

try {
  state.lang = 'en';
  const view = providerLineView({
    provider: { at: '2026-11-19T08:40:00Z', spendTodayRub: 594.533 },
    measuredTodayRub: 404.5862,
    unattributedTodayRub: 189.9468,
  }, TODAY);
  assert.equal(view.text, 'provider: not measured');
  console.log('stale');
  console.log(`  ${view.text}`);
} catch (error) {
  failures += 1;
  console.error(`stale FAILED: ${error.message}`);
}

/* A payload with no spend block says nothing, one with a spend block but no
   provider list keeps the old single line, and an empty list is the honest
   empty state rather than a blank caption. A malformed entry is skipped, and a
   nameless one still prints the words instead of throwing. */
try {
  state.lang = 'en';
  assert.deepEqual(providerBlockView(null, TODAY).lines, []);
  assert.deepEqual(providerBlockView({}, TODAY).lines, ['provider: not measured']);
  assert.deepEqual(providerBlockView({ providers: [] }, TODAY).lines, ['provider: not measured']);
  assert.deepEqual(
    providerBlockView({ providers: [null, 'plusvibe'], totalGapRub: 3 }, TODAY).lines,
    ['provider: not measured'],
  );
  console.log('empty');
} catch (error) {
  failures += 1;
  console.error(`empty FAILED: ${error.message}`);
}

if (failures) {
  console.error(`\n${failures} check(s) failed`);
  process.exit(1);
}
console.log('\nall checks passed');
